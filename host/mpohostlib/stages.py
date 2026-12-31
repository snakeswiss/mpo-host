# SPDX-License-Identifier: GPL-2.0-or-later
"""The custom maps a host plays: taken from SaveMGO's public list, kept whole, checked against the dolls' meshes (the project's notes).

A custom map is on no disc. Every player's game or plugin loads it from SaveMGO's list (<UPDATE_URL>files.txt, "files/<path>:CRC32" a
line); the host and its dolls need the same files, laid on their games' memory sticks. What the players have must be what the host has:
that list decides, not our package.

  <STATE>/maps/list.txt, state.json    the list as it came last, when, and what went wrong
  <STATE>/maps/store/<CRC32>-<name>    every file loaded, by its checksum: nothing is loaded twice
  <STATE>/maps/<12 hex>/               a set, whole and never changed: savempo/files.txt, files.sig, files/stage/<map>/..., set.json
  <STATE>/maps/own/                    the owner's own maps (add): the second way, without SaveMGO

The other side's server is treated with care: asked only when the rotation holds a custom map or the owner pressed the button (force),
one file after the other, the list at most once a day, 1 h, 4 h and 24 h of silence after errors, none at all after a refusal until the
owner presses the button; reading only, under our own name. A server with its own network (NETWORK_CUSTOM=1) and no address of its own
for the maps asks nobody. Nothing here raises for the network: the answer says what is there and why.
Standard library only."""
import contextlib
import fcntl
import hashlib
import http.client
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib

from . import own
from . import paths as P
from . import table as T
from .util import Fail, read_json, read_text, write_atomic, write_json

AGENT = "MPO-Host/1.00 (host bot for SaveMGO; custom maps)"
DAY = 86400
PAUSES = (3600, 4 * 3600, DAY)                  # after the 1st, 2nd and every further error in a row
LATER_S, LATER_GAP_S = 6 * 3600, 5               # behind a room: until the maps are all here
SHORT_S, LONG_S = 60, 600                       # how long a start may wait for the maps: with something else to play / with nothing else
LIST_MAX, FILE_MAX, SET_MAX = 1 << 20, 16 << 20, 256 << 20
TIMEOUT_S = 20                                  # without a byte from the other side
STORE_KEEP_S = 7 * DAY
MAP_MB = 3.6                                    # one map for one region, about (the 13 maps of 12/2026: 47 MB)
REGION = {"ULUS10290": "us", "ULES01003": "eu", "ULJM05261": "jp"}      # custom maps are MPO+'s
CUSTOM = {m["stage"]: m for m in T.MAPS if m["custom"]}
NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63}$")
LINE = re.compile(r"^files/stage/([A-Za-z0-9_-]{1,31})/([^/\\]+):([0-9A-Fa-f]{1,8})$")
SAVEMGO_URL = "http://mgo2pc.com/files/mpo/"
REFUSED = (401, 403, 406, 407, 410, 429, 451)
BUILD_S, BUILD_LONG_S = 60, 900                 # a mesh made here takes 4 to 7 s of one free core: what a start waits, and what the work behind
                                                # a room (nice 15) may take on a server that is busy with other rooms


def root():
    return os.path.join(P.STATE, "maps")


def crc(b, start=0):
    return zlib.crc32(b, start) & 0xFFFFFFFF


def quiet(text, level="I", code="", *args):
    """say() for callers that need no word."""


def meshlist():
    """brain/meshlist.py: the installed one (MPOHOST_LIB or py/), or the repo's."""
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.environ.get("MPOHOST_LIB", ""), os.path.join(here, "..", "py"), os.path.join(here, "..", "..")):
        if d and os.path.isfile(os.path.join(d, "brain", "meshlist.py")):
            if os.path.abspath(d) not in sys.path:
                sys.path.insert(0, os.path.abspath(d))
            return importlib.import_module("brain.meshlist")
    raise Fail("brain/meshlist.py is not installed", "error", "brain")


def nav_stages(srv):
    return srv.get("MPO_NAV_STAGES") or os.environ.get("MPO_NAV_STAGES") or os.path.join(P.STATE, "nav", "stages")


# ---- what is wanted ------------------------------------------------------------------------------------------------------

def part():
    """Whether this server's game program can load custom maps: a build without that part says so (BUILD_INFO.txt custom_maps: 0)."""
    info = read_text(os.path.join(P.HOME, "bin", "BUILD_INFO.txt"), "") or ""
    return not re.search(r"^custom_maps: 0\s*$", info, re.M)


def custom_of(rotation):
    """The folders of the custom maps in a rotation [[rule, map id], ...], each once, in its order."""
    out = []
    for p in rotation or []:
        m = T.MAP.get(p[1])
        if m and m["custom"] and m["stage"] not in out:
            out.append(m["stage"])
    return out


def source(srv):
    """Whose maps the hosts play: "savemgo" (its public list), or "own" (the ones the owner gave, add)."""
    return "own" if str(srv.get("MAPS_SOURCE") or "savemgo").strip().lower() == "own" else "savemgo"


def address(srv):
    """Where the list is, or "": nowhere to ask (a network of its own without an address for the maps)."""
    u = str(srv.get("UPDATE_URL") or "").strip()
    if str(srv.get("NETWORK_CUSTOM", "0")) == "1" and u.rstrip("/") == SAVEMGO_URL.rstrip("/"):
        return ""
    p = urllib.parse.urlsplit(u)
    if p.scheme not in ("http", "https") or not p.hostname:
        return ""
    return u if u.endswith("/") else u + "/"


def parse(text):
    """{map: {file name: CRC32}} of a list; only the custom maps we know, only plain names."""
    out = {}
    for ln in text.splitlines():
        m = LINE.match(ln.strip())
        if m and m.group(1) in CUSTOM and NAME.match(m.group(2)):
            out.setdefault(m.group(1), {})[m.group(2)] = int(m.group(3), 16)
    return out


def of_region(files, region):
    """The files one region's game reads: without a region's ending, or with its own."""
    return {n: c for n, c in files.items() if not n.endswith(("_us", "_eu", "_jp")) or (region and n.endswith("_" + region))}


# ---- the store, the sets -------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def lock(wait_s=30.0):
    """One host at a time: two that start together would ask twice. Gives whether it is ours: another one may be loading for minutes."""
    own.make_dirs(root())
    fn = os.path.join(root(), ".lock")
    fd = os.open(fn, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    own.give(fn)
    until, mine = time.monotonic() + wait_s, False
    try:
        while not mine:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                mine = True
            except OSError:
                if time.monotonic() >= until:
                    break
                time.sleep(0.2)
        yield mine
    finally:
        os.close(fd)


def stored(name, c):
    return os.path.join(root(), "store", "%08X-%s" % (c, name))


def put(name, c, data):
    """Into the store, whole; the caller has checked the CRC32."""
    fn = stored(name, c)
    own.make_dirs(os.path.dirname(fn))
    tmp = "%s.%d.tmp" % (fn, os.getpid())
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        own.give(tmp)
        os.replace(tmp, fn)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
    return fn


def have(name, c, checked={}):  # noqa: B006 - the files checked in this process
    """Whether the store holds this file, and holds it right (a cut disk, a hand edit)."""
    fn = stored(name, c)
    try:
        st = os.stat(fn)
    except OSError:
        return False
    key = (fn, st.st_size, st.st_mtime_ns)
    if key not in checked:
        with open(fn, "rb") as f:
            checked[key] = crc(f.read()) == c
        if not checked[key]:
            with contextlib.suppress(OSError):
                os.unlink(fn)
    return checked[key]


def whole(files):
    """Whether a map is complete: its data.cnf, one .geom, and every file in the store."""
    return "data.cnf" in files and sum(n.endswith(".geom") for n in files) == 1 and all(have(n, c) for n, c in files.items())


def make_set(maps, src, left):
    """The set of these complete maps {map: files}, under its own name; made aside and renamed whole. "" when there is none."""
    lines = ["files/stage/%s/%s:%08X" % (m, n, c) for m in sorted(maps) for n, c in sorted(maps[m].items())]
    if not lines:
        return ""
    text = "\n".join(lines) + "\n"
    name = hashlib.sha256(text.encode()).hexdigest()[:12]
    dst = os.path.join(root(), name)
    info = {"source": src, "maps": sorted(maps), "left": left, "bytes": 0, "made": int(time.time())}
    if os.path.isfile(os.path.join(dst, "set.json")):
        old = read_json(os.path.join(dst, "set.json"), {}) or {}
        if old.get("left") != left or old.get("source") != src:
            write_json(os.path.join(dst, "set.json"), dict(old, left=left, source=src))
        return name
    tmp = tempfile.mkdtemp(prefix=".new.", dir=root())
    try:
        sig = []
        for m in sorted(maps):
            d = os.path.join(tmp, "savempo", "files", "stage", m)
            os.makedirs(d)
            for n, c in sorted(maps[m].items()):
                with open(stored(n, c), "rb") as f:
                    b = f.read()
                info["bytes"] += len(b)
                sig.append("sha256 %s files/stage/%s/%s" % (hashlib.sha256(b).hexdigest(), m, n))
                try:
                    os.link(stored(n, c), os.path.join(d, n))
                except OSError:
                    shutil.copyfile(stored(n, c), os.path.join(d, n))
        with open(os.path.join(tmp, "savempo", "files.txt"), "w", encoding="ascii") as f:
            f.write(text)
        with open(os.path.join(tmp, "savempo", "files.sig"), "w", encoding="ascii") as f:
            f.write("\n".join(sig) + "\n")
        with open(os.path.join(tmp, "set.json"), "w", encoding="utf-8") as f:
            json.dump(info, f)
        os.chmod(tmp, 0o755)
        shutil.rmtree(dst, ignore_errors=True)      # one without its set.json: a power cut while it was moved
        try:
            os.rename(tmp, dst)
        except OSError:
            if not os.path.isfile(os.path.join(dst, "set.json")):       # not another host's that was a moment earlier
                raise
        own.give_tree(dst)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return name


def set_dir(name):
    """The folder of a set (its name or its folder), or "" when it is not whole here."""
    name = os.path.basename(name or "")
    d = os.path.join(root(), name)
    return d if re.match(r"^[0-9a-f]{12}$", name) and os.path.isfile(os.path.join(d, "set.json")) else ""


def keep(run_dir, name):
    """The set this host plays: its dolls take the same (kept), never the newest."""
    write_atomic(os.path.join(run_dir, "maps"), (name or "") + "\n")


def kept(run_dir):
    return set_dir((read_text(os.path.join(run_dir, "maps"), "") or "").strip())


def prune(names):
    """Away with the sets nobody plays, and with the files no set holds that were not loaded lately. names: the sets of the hosts that run."""
    with lock(1.0) as mine:
        if not mine:
            return                                  # somebody loads: at the next start
        used = set()
        for n in os.listdir(root()):
            d = os.path.join(root(), n)
            if n.startswith(".new."):
                shutil.rmtree(d, ignore_errors=True)
            elif re.match(r"^[0-9a-f]{12}$", n) and n not in names:
                shutil.rmtree(d, ignore_errors=True)
            elif os.path.isfile(os.path.join(d, "savempo", "files.txt")):
                for files in parse(read_text(os.path.join(d, "savempo", "files.txt"), "") or "").values():
                    used.update("%08X-%s" % (c, f) for f, c in files.items())
        st = os.path.join(root(), "store")
        for n in os.listdir(st) if os.path.isdir(st) else []:
            fn = os.path.join(st, n)
            with contextlib.suppress(OSError):
                if n not in used and time.time() - os.stat(fn).st_mtime > STORE_KEEP_S:
                    os.unlink(fn)


# ---- the other side ------------------------------------------------------------------------------------------------------

class Refused(Exception):
    """The other side answered and does not give us the maps."""


class Late(Exception):
    """This start's time is up; what is loaded stays."""


class _SameHost(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        a, b = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if b.scheme not in ("http", "https") or b.hostname != a.hostname:
            raise Refused("it sends us to another address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def get(url, limit, until, part=""):
    """One file, whole. Refused, Late, or an OSError (urllib's are). part: a file that keeps what came when it ends early: the next call
    asks for the rest only (a slow line got no further than the same first files at every start, 23/12)."""
    host = urllib.parse.urlsplit(url).hostname or ""
    old = b""
    if part:
        with contextlib.suppress(OSError), open(part, "rb") as f:
            old = f.read(limit + 1)
    handlers = [_SameHost()]
    if host == "localhost" or host.startswith("127."):
        handlers.append(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "*/*", "Accept-Encoding": "identity"})
    if old:
        req.add_header("Range", "bytes=%d-" % len(old))
    out = []
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=max(1.0, min(TIMEOUT_S, until - time.monotonic()))) as r:
            if r.status == 206 and (r.headers.get("Content-Range") or "").startswith("bytes %d-" % len(old)):
                out = [old]
            n = first = sum(map(len, out))
            while True:
                b = r.read(1 << 16)
                if not b:
                    break
                n += len(b)
                if n > limit:
                    raise OSError("a file larger than any map's")
                out.append(b)
                if time.monotonic() > until:
                    raise Late()
            want = r.headers.get("Content-Length")
            if want and want.isdigit() and int(want) != n - first:
                raise OSError("a file cut on its way")
            if part:
                with contextlib.suppress(OSError):
                    os.unlink(part)
            return b"".join(out)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 416 and old:                  # nothing after what is here: not the file it began as
            os.unlink(part)
            return get(url, limit, until, part)
        if e.code in REFUSED:
            raise Refused("it answers %d" % e.code) from None
        raise OSError("it answers %d" % e.code) from None
    except (Late, OSError, http.client.HTTPException):
        b = b"".join(out)
        if part and len(old) < len(b) <= limit:
            with contextlib.suppress(OSError):
                own.make_dirs(os.path.dirname(part))
                with open(part, "wb") as f:
                    f.write(b)
        raise


def state():
    """What the program shows: {source is the caller's; checked, next, error, refused, sets: [...], own}."""
    st = read_json(os.path.join(root(), "state.json"), {}) or {}
    out = {"checked": int(st.get("checked") or 0), "next": int(st.get("next") or 0), "error": st.get("error") or "",
           "refused": bool(st.get("refused")), "listed": sorted(parse(read_text(os.path.join(root(), "list.txt"), "") or "")), "sets": []}
    for n in sorted(os.listdir(root())) if os.path.isdir(root()) else []:
        if set_dir(n):
            i = read_json(os.path.join(root(), n, "set.json"), {}) or {}
            out["sets"].append({"name": n, "source": i.get("source"), "maps": i.get("maps") or [], "bytes": i.get("bytes") or 0,
                                "made": i.get("made") or 0})
    w = st.get("work") or {}
    out["work"] = w if w.get("done") or _alive(w.get("pid")) else dict(w, done=int(time.time()), state="broken") if w else {}
    out["own"] = sorted(parse(read_text(os.path.join(root(), "own", "files.txt"), "") or ""))
    return out


def _alive(pid):
    try:
        os.kill(int(pid or 0) or 1 << 30, 0)
        return True
    except PermissionError:
        return True
    except (OSError, ValueError, OverflowError):
        return False


def _state(**new):
    st = read_json(os.path.join(root(), "state.json"), {}) or {}
    if new:
        st.update(new)
        write_json(os.path.join(root(), "state.json"), st)
    return st


def _failed(e, refused=False):
    st = _state()
    n = int(st.get("fails") or 0) + 1
    _state(fails=n, next=int(time.time()) + PAUSES[min(n, len(PAUSES)) - 1], error=str(e)[:160], refused=refused)


def _why(e):
    """An error in words without an address or a path (it goes into problem reports)."""
    e = getattr(e, "reason", e)
    if isinstance(e, TimeoutError) or "timed out" in str(e):
        return "no answer in time"
    if isinstance(e, OSError) and e.errno:
        return e.strerror or "no connection"
    t = str(e)
    return t if t.startswith(("it ", "a file ")) else "no connection"


def fetch(srv, disc, stages, say=quiet, force=False, limit_s=None):
    """The set of these custom maps for this disc: {dir, name, state, why, bytes}. state: fresh (loaded something new), same, kept (nobody
    asked: too early, or a pause after an error), own, off (nowhere to ask), refused, unreachable, late (time is up, the rest at the next
    start), none (no custom map wanted, or an MPO disc). dir is "" when no map is complete."""
    region = REGION.get(disc, "")
    if not stages or not region or not part():
        return {"dir": "", "name": "", "state": "none", "why": "", "bytes": 0}
    limit = SHORT_S if limit_s is None else limit_s
    with lock(limit) as mine:
        if mine or source(srv) == "own":
            return _fetch(srv, region, list(stages), say, force, limit)
    # another host of this server is loading them now: what is here already, without a word to the other side
    r = _result(_set_of(parse(read_text(os.path.join(root(), "list.txt"), "") or ""), stages, region, "savemgo"), "late",
                "another host of this server is loading them")
    say("the custom maps are not all here yet: another host is loading them", "W", "@w_maps_late")
    return r


def _result(name, state_, why="", n=0):
    return {"dir": set_dir(name), "name": name, "state": state_, "why": why, "bytes": n}


def _set_of(lst, stages, region, src):
    """The set of the wanted maps that are complete by this list, and why the others are not in it."""
    maps, left = {}, {}
    for m in stages:
        files = of_region(lst.get(m, {}), region)
        if not files:
            left[m] = "not_listed"
        elif whole(files):
            maps[m] = files
        else:
            left[m] = "incomplete"
    return make_set(maps, src, left)


def _fetch(srv, region, stages, say, force, limit):
    if source(srv) == "own":
        lst = parse(read_text(os.path.join(root(), "own", "files.txt"), "") or "")
        return _result(_set_of(lst, stages, region, "own"), "own")
    url, now, st = address(srv), time.time(), _state()
    fn = os.path.join(root(), "list.txt")
    if not url:
        return _result(_set_of(parse(read_text(fn, "") or ""), stages, region, "savemgo"), "off", "there is no address for the custom maps")
    if st.get("url") not in (None, hashlib.sha256(url.encode()).hexdigest()[:12]):        # another server now: its own list, no old pause
        with contextlib.suppress(OSError):
            os.unlink(fn)
        st = _state(checked=0, next=0, fails=0, refused=False, error="")
    _state(url=hashlib.sha256(url.encode()).hexdigest()[:12])
    text = read_text(fn, "") or ""

    def done(kind, why="", n=0):
        return _result(_set_of(parse(text), stages, region, "savemgo"), kind, why, n)
    if not force:
        if st.get("refused"):
            say("the custom maps' server refuses us (%s): nobody asks it again until you press the button" % (st.get("error") or "no reason"),
                "W", "@w_maps_refused")
            return done("refused", st.get("error") or "")
        if now < (st.get("next") or 0):
            say("the custom maps' server is not asked again before %s UTC (%s)" % (
                time.strftime("%d.%m. %H:%M", time.gmtime(st["next"])), st.get("error") or "an error"), "W", "@w_maps_unreachable")
            return done("unreachable", st.get("error") or "")
    until = time.monotonic() + limit
    got, look = 0, force or not text or now - (st.get("checked") or 0) >= DAY
    try:
        for turn in range(2):                   # once more with a new list when a file is not the one the old list names
            if look:
                b = get(url + "files.txt", LIST_MAX, until)
                new = b.decode("utf-8", "replace")
                if not parse(new):
                    raise Refused("it answers with something else than its list of maps")
                if new != text:
                    write_atomic(fn, new)
                    text = new
                _state(checked=int(time.time()), next=0, fails=0, refused=False, error="")
            lst = parse(text)
            want, seen = [], set()
            for m in stages:
                for n, c in of_region(lst.get(m, {}), region).items():
                    if (n, c) not in seen and not have(n, c):
                        seen.add((n, c))
                        want.append((m, n, c))
            if not want:
                break
            if got == 0:
                mb = max(1, round(MAP_MB * len({m for m, _, _ in want})))
                say("downloading the custom maps from SaveMGO, about %d MB" % mb, "I", "@st_maps_load", mb)
            wrong = False
            for m, n, c in want:
                b = get("%sfiles/stage/%s/%s" % (url, m, n), FILE_MAX, until, stored(n, c) + ".part")
                got += len(b)
                if got > SET_MAX:
                    raise OSError("a file larger than any map's")
                if crc(b) != c:
                    wrong = True
                    break
                put(n, c, b)
            if not wrong:
                break
            if look:
                raise OSError("a file is not the one its list names")
            look = True
    except Late:
        why = "the time for this start is up"
        say("the custom maps are not all here yet: the rest comes later", "W", "@w_maps_late")
        return done("late", why, got)
    except Refused as e:
        _failed(e, refused=True)
        say("SaveMGO does not give us the custom maps (%s): nobody asks it again until you press the button" % e, "W", "@w_maps_refused")
        return done("refused", str(e), got)
    except (OSError, ValueError) as e:
        why = _why(e)
        _failed(why)
        say("the custom maps' server cannot be reached (%s): the maps already here are played" % why, "W", "@w_maps_unreachable")
        return done("unreachable", why, got)
    if st.get("fails") or st.get("error"):
        _state(next=0, fails=0, refused=False, error="")
    r = done("fresh" if got else "same" if look else "kept", "", got)
    if got:
        say("the custom maps are here: %.1f MB loaded" % (got / 1e6), "I", "@st_maps_here", round(got / 1e6, 1))
    return r


def _less(say):
    return lambda text, level="I", code="", *args: None if code in ("@w_maps_late", "@st_maps_load") else say(text, level, code, *args)


def later(srv, disc, stages, say=quiet, limit_s=LONG_S, done=None):
    """The rest of the maps, and the meshes a start had no time for, in the background while the room runs on the others: for the next
    start. Until all of them are here, however slow the line is (LATER_S at most). done(folder): called at the end. The thread, already
    started."""
    def work():
        end = time.monotonic() + LATER_S
        tell = say
        while True:
            r = fetch(srv, disc, stages, tell, False, limit_s)
            if r["state"] != "late" or time.monotonic() > end:
                break
            tell = _less(say)                      # (the same two sentences every ten minutes say nothing new)
            time.sleep(LATER_GAP_S)
        meshes(srv, disc, r["dir"], stages, say)
        if done:
            done(r["dir"])
    t = threading.Thread(target=work, daemon=True, name="maps")
    t.start()
    return t


def everything(srv, discs, limit_s=LONG_S):
    """The owner's button: every custom map of SaveMGO's list for these discs, asked now, and the meshes they need. It runs by itself (the
    agent starts it and answers at once); how it stands is in state()["work"]: {pid, since, discs, said: [{t, text, code, args}], done, state}."""
    srv = dict(srv, MAPS_SOURCE="savemgo")
    work = {"pid": os.getpid(), "since": int(time.time()), "discs": list(discs), "said": [], "done": 0, "state": ""}

    def say(text, level="I", code="", *args):
        work["said"] = (work["said"] + [{"t": int(time.time()), "text": text, "level": level, "code": code, "args": [str(a) for a in args]}])[-12:]
        _state(work=work)
    _state(work=work)
    kinds = []
    for n, disc in enumerate(discs):
        r = fetch(srv, disc, sorted(CUSTOM), say, force=not n, limit_s=limit_s)       # the list is asked once, for the first disc
        kinds.append(r["state"])
        if r["state"] in ("refused", "unreachable", "off"):
            break
        meshes(srv, disc, r["dir"], sorted(CUSTOM), say)
    work["done"], work["state"] = int(time.time()), next((k for k in kinds if k in ("refused", "unreachable", "off", "late")), kinds[-1] if kinds else "none")
    _state(work=work)
    return work


# ---- the owner's own maps ------------------------------------------------------------------------------------------------

def _folders(top):
    """{map: folder} under `top`, the shallowest first: a folder named after a custom map that holds a data.cnf and one .geom."""
    out = {}
    for d, dirs, files in os.walk(top, followlinks=False):
        dirs[:] = sorted(x for x in dirs if not os.path.islink(os.path.join(d, x)))
        m = os.path.basename(d)
        if m in CUSTOM and "data.cnf" in files and sum(f.endswith(".geom") for f in files) == 1 and m not in out:
            out[m] = d
        if d[len(top):].count(os.sep) >= 8:
            dirs[:] = []
    return out


def _entries(f, deep=0):
    """(path in the archive, size, reader) of a zip's or tar's plain files; a map's own zip in it (stage/<map>.zip of a pack) is opened."""
    try:
        with zipfile.ZipFile(f) as z:
            for i in z.infolist():
                n = i.filename.replace("\\", "/")
                if i.is_dir() or (i.external_attr >> 28) == 0xA:           # a link
                    continue
                if n.endswith(".zip") and os.path.basename(n)[:-4] in CUSTOM and not deep and i.file_size <= SET_MAX:
                    yield from _entries(io.BytesIO(z.read(i)), 1)
                else:
                    yield n, i.file_size, lambda i=i: z.read(i)
        return
    except zipfile.BadZipFile:
        if deep:
            return
    f = open(f, "rb") if isinstance(f, str) else f
    try:
        with tarfile.open(fileobj=f, mode="r:*") as t:
            for i in t:
                if i.isfile() and i.name.endswith(".zip") and os.path.basename(i.name)[:-4] in CUSTOM and i.size <= SET_MAX:
                    yield from _entries(io.BytesIO(t.extractfile(i).read()), 1)
                elif i.isfile():
                    yield i.name, i.size, lambda i=i: t.extractfile(i).read()
    except (tarfile.TarError, EOFError, zlib.error):
        raise Fail("not a .zip or .tar.gz", "maps_bad", "archive") from None
    finally:
        f.close()


def _unpack(fn, to):
    """The custom maps of an archive into `to`/<map>/<file>: plain files by their last two names, so no path leads anywhere else."""
    total = 0
    for n, size, read in _entries(fn):
        q = n.split("/")
        if len(q) < 2 or q[-2] not in CUSTOM or not NAME.match(q[-1]):
            continue
        total += size
        if size > FILE_MAX or total > SET_MAX:
            raise Fail("the archive holds more than any map", "maps_bad", "size")
        own.make_dirs(os.path.join(to, q[-2]))
        with open(os.path.join(to, q[-2], q[-1]), "wb") as f:
            f.write(read())


def needed(folder):
    """The names a map's data.cnf lists, without the region's ending."""
    with open(os.path.join(folder, "data.cnf"), "rb") as f:
        b = f.read(1 << 16)
    names = {t.decode("latin1").lstrip("@") for t in re.findall(rb"[A-Za-z0-9_.@-]+", b)}
    return {n for n in names if "." in n and not n.startswith(".")}


def add(path):
    """The owner's own maps from a folder, a memory stick, a pack (final4: stage/<map>.zip), or a .zip / .tar.gz of one of them. They are kept beside SaveMGO's and
    played while MAPS_SOURCE is own. Returns {maps: [...], bytes, incomplete: [...]}; Fail maps_none when there is not one whole map."""
    own.make_dirs(root())
    tmp = tempfile.mkdtemp(prefix=".new.", dir=root())
    try:
        if os.path.isfile(path):
            _unpack(path, os.path.join(tmp, "zip"))
            tops = [os.path.join(tmp, "zip")]
        elif os.path.isdir(path):
            tops = [path]
            for d, dirs, files in os.walk(path, followlinks=False):
                for f in sorted(files):
                    if f.endswith(".zip") and f[:-4] in CUSTOM:
                        with contextlib.suppress(Fail, OSError):
                            _unpack(os.path.join(d, f), os.path.join(tmp, "zip"))
                if d[len(path):].count(os.sep) >= 6:
                    dirs[:] = []
            if os.path.isdir(os.path.join(tmp, "zip")):
                tops.append(os.path.join(tmp, "zip"))
        else:
            raise Fail("no such folder or file", "maps_none")
        lines, bad, size = {}, [], 0
        with lock(60.0) as mine:
            if not mine:
                raise Fail("the custom maps are being loaded now: again in a few minutes", "maps_busy")
            for top in tops:
                for m, d in _folders(top).items():
                    if m in lines:
                        continue
                    names = [n for n in sorted(os.listdir(d)) if NAME.match(n) and os.path.isfile(os.path.join(d, n))
                             and not os.path.islink(os.path.join(d, n)) and os.path.getsize(os.path.join(d, n)) <= FILE_MAX]
                    want = needed(d)
                    names = [n for n in names if n == "data.cnf" or n in want or re.sub(r"_(us|eu|jp)$", "", n) in want]
                    got = {n for n in names} | {re.sub(r"_(us|eu|jp)$", "", n) for n in names}
                    if want - got:
                        bad.append(m)
                        continue
                    lines[m] = {}
                    for n in names:
                        with open(os.path.join(d, n), "rb") as f:
                            b = f.read()
                        lines[m][n] = crc(b)
                        size += len(b)
                        if not have(n, crc(b)):
                            put(n, crc(b), b)
            if not lines:
                raise Fail("no whole custom map in it", "maps_none")
            old = parse(read_text(os.path.join(root(), "own", "files.txt"), "") or "")
            old.update(lines)                       # a second pack adds to the first or replaces its maps
            write_atomic(os.path.join(root(), "own", "files.txt"), "".join(
                "files/stage/%s/%s:%08X\n" % (m, n, c) for m in sorted(old) for n, c in sorted(old[m].items())))
        return {"maps": sorted(lines), "incomplete": sorted(set(bad) - set(lines)), "bytes": size}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- the meshes ----------------------------------------------------------------------------------------------------------

def _tools(srv):
    """(mpo_navtool, folder of the stage scripts, the project's map readers) for a mesh made here, or None."""
    tool = srv.get("MPO_NAVTOOL") or os.path.join(P.HOME, "bin", "mpo_navtool")
    here = os.path.dirname(os.path.abspath(__file__))
    py = next((d for d in (os.path.join(P.HOME, "py", "tools", "nav"), os.path.join(here, "..", "py", "tools", "nav"),
                           os.path.join(here, "..", "..", "tools", "nav")) if os.path.isfile(os.path.join(d, "spawns.py"))), "")
    src = next((d for d in (os.environ.get("MPO_PC_SRC", ""), os.path.join(P.HOME, "build", "mpo"))
                if d and os.path.isdir(os.path.join(d, "tools", "mapaudit"))), "")
    return (tool, os.path.abspath(py), src) if os.access(tool, os.X_OK) and py and src else None


def _stamp(tool):
    """What decides whether a mesh made here is still good: the number of the tool's rules (`mpo_navtool version`: the number alone), or the
    tool's checksum when it says none."""
    try:
        r = subprocess.run([tool, "version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=10)
        m = re.match(r"(\d+)\s*$", r.stdout) if not r.returncode else None
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
        m = None
    return "rules " + m.group(1) if m else meshlist().sha256(tool)[:16]


def build(srv, disc, stage, folder, say=quiet, limit_s=None, gentle=False):
    """The dolls' mesh of a map nobody of us has seen, from the served files: its folder, or "" when it cannot be made (in limit_s, BUILD_S
    without one)."""
    limit_s = limit_s or BUILD_S
    ml, t = meshlist(), _tools(srv)
    geom = ml.geom_of(folder)
    if not t or not geom:
        return ""
    tool, py, src = t
    sha, stages, region = ml.sha256(geom), nav_stages(srv), REGION.get(disc, "us")
    dst, t0 = ml.made_dir(stages, stage, sha), time.monotonic()
    own.make_dirs(os.path.dirname(dst))
    work = tempfile.mkdtemp(prefix=".new.", dir=ml.made_root(stages))
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "NAV_WORK": work, "MPO_PC_SRC": src, "NAV_STOCK": "/nonexistent",
           "NAV_CUSTOM": "/nonexistent", "NAV_SMGO_TREE": "/nonexistent", "NAV_FIXES": os.path.join(work, "nofix")}
    d = os.path.join(work, "stages", "smgo", stage)
    try:
        os.makedirs(d)
        os.makedirs(env["NAV_FIXES"])
        shutil.copyfile(geom, os.path.join(d, "stage.geom"))
        for r in ("us", "eu", "jp"):
            g = os.path.join(folder, "scenerio.gcx_" + r)
            if os.path.isfile(g):
                shutil.copyfile(g, os.path.join(d, "scenerio.gcx_" + r))
                if r == region or not os.path.isfile(os.path.join(d, "scenerio.gcx")):
                    shutil.copyfile(g, os.path.join(d, "scenerio.gcx"))
        with open(os.path.join(d, "source.json"), "w", encoding="utf-8") as f:
            json.dump({"key": "smgo/" + stage, "set": "smgo", "id": stage, "name": CUSTOM[stage]["name"], "variant": "served",
                       "geom_name": os.path.basename(geom), "format": "mpo", "geom_sha256": sha}, f)
        gently = ["nice", "-n", "15"] if gentle else []
        for argv in ([sys.executable, "-I", os.path.join(py, "spawns.py"), "smgo/" + stage],
                     [sys.executable, "-I", os.path.join(py, "objects.py"), "smgo/" + stage], [tool, "build", d]):
            r = subprocess.run(gently + argv, env=env, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, errors="replace", timeout=max(1.0, limit_s - (time.monotonic() - t0)))
            if r.returncode:
                raise OSError("%s ended with %d: %s" % (os.path.basename(argv[2] if argv[0] == sys.executable else argv[0]), r.returncode,
                                                        (r.stdout or "").strip()[-200:].replace(work, "")))
        if not ml.usable(d):
            raise OSError("no mesh came out")
        for n in os.listdir(d):
            if n.endswith(".obj"):
                os.unlink(os.path.join(d, n))
        with open(os.path.join(d, "made.json"), "w", encoding="utf-8") as f:
            json.dump({"tool": _stamp(tool), "sha256": sha, "made": int(time.time())}, f)
        shutil.rmtree(dst, ignore_errors=True)
        os.rename(d, dst)
        own.give_tree(ml.made_root(stages))
        say("a new version of %s: the dolls' way through it was made here in %.0f s" % (CUSTOM[stage]["name"], time.monotonic() - t0), "I",
            "@st_map_made", CUSTOM[stage]["id"])
        return dst
    except (OSError, subprocess.TimeoutExpired) as e:
        if ml.usable(dst) and (read_json(os.path.join(dst, "made.json"), {}) or {}).get("tool") == _stamp(tool):      # another start was quicker
            return dst
        say("a new version of %s: its way for the dolls could not be made (%s)" % (
            CUSTOM[stage]["name"], "more than %.0f s" % limit_s if isinstance(e, subprocess.TimeoutExpired) else str(e)[:240]), "W",
            "@w_map_nomesh", CUSTOM[stage]["id"])
        return ""
    finally:
        shutil.rmtree(work, ignore_errors=True)


def mesh(srv, disc, stage, folder, say=quiet, may_build=True, limit_s=None, gentle=False):
    """(folder, version) of the mesh for the map in `folder`; a mesh made here by an older tool is made again."""
    ml = meshlist()
    geom = ml.geom_of(folder)
    if not geom:
        return "", ""
    d, version = ml.find(nav_stages(srv), stage, ml.sha256(geom))
    t = _tools(srv)
    if d and version == "made here" and t and may_build:
        if (read_json(os.path.join(d, "made.json"), {}) or {}).get("tool") != _stamp(t[0]):
            d = build(srv, disc, stage, folder, say, limit_s, gentle) or d
    elif not d and may_build:
        d, version = build(srv, disc, stage, folder, say, limit_s, gentle), "made here"
    return d or "", version if d else ""


def meshes(srv, disc, folder, stages, say=quiet):
    """A mesh for each of these maps in the set, without haste: for the next start."""
    for m in stages if folder else ():
        d = os.path.join(folder, "savempo", "files", "stage", m)
        if os.path.isdir(d):
            mesh(srv, disc, m, d, say, limit_s=BUILD_LONG_S, gentle=True)


def unusable(folder, disc, rotation, srv, say=quiet, build=True):  # noqa: A002
    """{map id: reason} of the custom maps of a rotation this host cannot play: not_listed, incomplete, no_mesh, no_set, no_part. folder: the set
    (fetch's dir). Missing meshes are made here first, in BUILD_S for all of them together: what does not fit in is left to later().
    Only when there is nothing else to play the first one gets the time it needs. Each map left out is said once."""
    out, todo, ready = {}, [], any(m not in {c["id"] for c in CUSTOM.values()} for _, m in rotation)
    info = (read_json(os.path.join(folder, "set.json"), {}) or {}) if folder else {}
    can = part()
    for m in custom_of(rotation):
        d = os.path.join(folder, "savempo", "files", "stage", m) if folder else ""
        if not can:
            out[m] = "no_part"
        elif not d or not os.path.isdir(d):
            out[m] = (info.get("left") or {}).get(m) or "no_set"
        elif mesh(srv, disc, m, d, say, False)[0]:
            ready = True
            todo.append((m, d, False))          # one made here by older rules is made again, when there is time
        else:
            todo.insert(0, (m, d, True))
    until = time.monotonic() + BUILD_S
    for m, d, missing in todo:
        left_s = until - time.monotonic() if ready else BUILD_LONG_S
        if build and left_s > 0.5:
            found = mesh(srv, disc, m, d, say, True, left_s)[0]
        else:
            found = not missing
        if not found:
            out[m] = "no_mesh"
        elif not ready:
            ready, until = True, time.monotonic() + BUILD_S
    for m, why in out.items():
        say("%s is left out of this room's rotation: %s" % (CUSTOM[m]["name"], WORDS[why]), "W", "@w_map_out", CUSTOM[m]["id"], why)
    return {CUSTOM[m]["id"]: why for m, why in out.items()}


WORDS = {"not_listed": "SaveMGO does not have it", "incomplete": "not all of its files are here", "no_set": "its files are not here",
         "no_mesh": "the dolls have no way through this version of it", "no_part": "this server's game program plays the disc's maps only"}
