#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""python3 -B tests/hostops/test_maps.py: the custom maps (host/mpohostlib/stages.py, brain/meshlist.py) against a map server made here
(127.0.0.1; no word to anybody else), with invented files."""
import base64
import http.server
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="mpo_maps.")
os.environ["MPOHOST_ROOT"] = TMP
os.environ.pop("MPO_NAV_STAGES", None)
from common import FAILS, HOST, REPO, Program, check  # noqa: E402

sys.path[:0] = [HOST, REPO]
from brain import meshlist as ML  # noqa: E402
from brain import nav as NAV  # noqa: E402
from mpohostlib import paths as P  # noqa: E402
from mpohostlib import stages as S  # noqa: E402
from mpohostlib.util import Fail  # noqa: E402

US, EU = "ULUS10290", "ULES01003"


def crc(b):
    return "%08X" % (zlib.crc32(b) & 0xFFFFFFFF)


def a_map(m, version, geom="n24.geom"):
    """{name: bytes} of an invented map, its data.cnf in the game's form."""
    tail = (m + version).encode()
    f = {"data.cnf": b"n24.rlc\n@cache.dar\n@cache.qar\n@%s\n.\nscenerio.gcx\nminifont.fcx\n" % geom.encode(), geom: b"GEOM" + tail,
         "cache.dar": b"DAR" + tail, "cache.qar": b"QAR" + tail}
    for r in ("us", "eu", "jp"):
        f.update({"scenerio.gcx_" + r: b"GCX" + r.encode() + tail, "minifont.fcx_" + r: b"FCX" + r.encode(), "n24.rlc_" + r: b"RLC" + r.encode()})
    return f


class Side:
    """The other side: serves files, keeps what was asked, and can misbehave."""

    def __init__(self):
        self.maps, self.asked, self.agents, self.status, self.break_at, self.slow, self.html = {}, [], set(), {}, None, 0, False
        self.ranges, self.ranged = False, []
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                p = self.path.split("/files/mpo/", 1)[-1]
                me.asked.append(p)
                me.agents.add(self.headers.get("User-Agent"))
                time.sleep(me.slow)
                code = me.status.get(p) or me.status.get("*") or 200
                b = me.body(p)
                if b is None and code == 200:
                    code = 404
                ask, first = self.headers.get("Range") or "", 0
                if code == 200 and me.ranges and ask:
                    me.ranged.append((p, ask))
                    first = int(ask[6:].rstrip("-"))
                    code = 206 if first < len(b) else 416
                self.send_response(code)
                if code == 206:
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (first, len(b) - 1, len(b)))
                    b = b[first:]
                if code == 302:
                    self.send_header("Location", "http://localhost:%d/files/mpo/files.txt" % me.port)
                b = b"" if code not in (200, 206) else b
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b[:len(b) // 2] if me.break_at == p else b)

            def log_message(self, *a):
                pass
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def list(self):
        return "".join("files/stage/%s/%s:%s\r\n" % (m, n, crc(b)) for m in sorted(self.maps) for n, b in sorted(self.maps[m].items())) \
            + "files/slot/0_us:7549E925\nnonsense\nfiles/stage/../../etc/passwd:00000001\nfiles/stage/n16/../x:00000001\nfiles/stage/zz9/a:1\n"

    def body(self, p):
        if self.html:
            return b"<html>Checking your browser</html>"
        if p == "files.txt":
            return self.list().encode()
        q = p.split("/")
        return self.maps.get(q[2], {}).get(q[3]) if len(q) == 4 and q[:2] == ["files", "stage"] else None


side = Side()
SRV = {"UPDATE_URL": "http://127.0.0.1:%d/files/mpo/" % side.port, "MPO_NAV_STAGES": os.path.join(P.STATE, "nav", "stages")}
said = []


def say(text, level="I", code="", *args):
    said.append((level, code, args, text))


def fetch(stages, disc=US, **k):
    side.asked, said[:] = [], []
    return S.fetch(dict(SRV, **k.pop("srv", {})), disc, stages, say, **k)


def fresh():
    shutil.rmtree(S.root(), ignore_errors=True)
    side.status, side.break_at, side.slow, side.html = {}, None, 0, False


def codes():
    return [c for _, c, _, _ in said]


def files_of(r):
    top = os.path.join(r["dir"], "savempo")
    return sorted(os.path.relpath(os.path.join(d, f), top) for d, _, q in os.walk(top) for f in q)


def ago(**k):
    """As if the last look, or the end of the pause, were so long ago."""
    st = json.load(open(os.path.join(S.root(), "state.json")))
    for a, b in k.items():
        st[a] = st.get(a, 0) - b
    json.dump(st, open(os.path.join(S.root(), "state.json"), "w"))


def t_wanted():
    rot = [[0, 1], [1, 0x13], [3, 0x13], [2, 0x20], [0, 99]]
    check("the custom maps of a rotation, once each, in its order", S.custom_of(rot) == ["n16", "n003a"], S.custom_of(rot))
    check("no custom map: nobody is asked", fetch(S.custom_of([[0, 1]]))["state"] == "none" and not side.asked)
    check("an MPO disc: nobody is asked", fetch(["n16"], "ULUS10202")["state"] == "none" and not side.asked)
    lst = S.parse(side.list())
    check("the list: only custom maps, only plain names", set(lst) == {"n16", "n003a"} and all(".." not in n for f in lst.values() for n in f), lst)
    check("a network of its own without an address asks nobody", S.address({"NETWORK_CUSTOM": "1", "UPDATE_URL": S.SAVEMGO_URL}) == ""
          and S.address({"NETWORK_CUSTOM": "1", "UPDATE_URL": "http://10.0.0.1/m"}) == "http://10.0.0.1/m/"
          and S.address({"UPDATE_URL": "ftp://x/"}) == "" and S.address({"UPDATE_URL": S.SAVEMGO_URL}) == S.SAVEMGO_URL)
    r = fetch(["n16"], srv={"NETWORK_CUSTOM": "1", "UPDATE_URL": S.SAVEMGO_URL})
    check("... and says so", r["state"] == "off" and not r["dir"], r)


def t_fetch():
    fresh()
    r = fetch(["n16"])
    n = len(S.of_region(side.maps["n16"], "us"))
    check("the first time: the list, then this map's files of this region, one after the other", r["state"] == "fresh" and side.asked[0] == "files.txt"
          and len(side.asked) == 1 + n and all("n16" in a and not a.endswith(("_eu", "_jp")) for a in side.asked[1:]), side.asked)
    check("said before it loads, with a size", codes()[:1] == ["@st_maps_load"] and said[0][2][0] >= 1, said)
    check("our own name in the request", side.agents == {S.AGENT} and "MPO-Host" in S.AGENT, side.agents)
    check("the set is whole: the map's files, the list and the checksums", len(files_of(r)) == n + 2 and "files.txt" in files_of(r), files_of(r))
    lines = open(os.path.join(r["dir"], "savempo", "files.txt")).read().split()
    check("the set's own list names every file with its checksum", len(lines) == n and all(
        crc(open(os.path.join(r["dir"], "savempo", ln.split(":")[0]), "rb").read()) == ln.split(":")[1] for ln in lines))
    a = fetch(["n16"])
    check("again the same day: nobody is asked, the same set", a["state"] == "kept" and not side.asked and a["name"] == r["name"], (a, side.asked))
    a = fetch(["n16", "n003a"])
    check("a new map in the rotation: its files by today's list", a["state"] == "fresh" and "files.txt" not in side.asked
          and all("n003a" in x or "n16" not in x for x in side.asked) and set(os.listdir(os.path.join(a["dir"], "savempo", "files", "stage"))) == {"n16", "n003a"}, side.asked)
    check("a file two maps share is loaded once", not any("minifont" in x for x in side.asked), side.asked)
    e = fetch(["n16"], EU)
    check("another region's disc: only its own files are missing", e["state"] == "fresh" and side.asked and all(x.endswith("_eu") for x in side.asked), side.asked)
    check("... in another set", e["name"] != r["name"] and not any(f.endswith("_us") for f in files_of(e)))
    ago(checked=S.DAY + 5)
    a = fetch(["n16"])
    check("a day later: the list alone", a["state"] == "same" and side.asked == ["files.txt"], side.asked)
    a = fetch(["n16"], force=True)
    check("the button: the list now", side.asked == ["files.txt"] and a["state"] == "same", side.asked)


def t_update():
    fresh()
    old = fetch(["n16", "n003a"])
    side.maps["n16"] = a_map("n16", "new")
    ago(checked=S.DAY + 5)
    r = fetch(["n16", "n003a"])
    check("a new version there: only what changed", r["state"] == "fresh" and sorted(x.split("/")[-1] for x in side.asked[1:]) == [
        "cache.dar", "cache.qar", "n24.geom", "scenerio.gcx_us"], side.asked)
    check("the old set stays beside the new one", r["name"] != old["name"] and S.set_dir(old["name"]) and open(
        os.path.join(old["dir"], "savempo/files/stage/n16/n24.geom"), "rb").read() == b"GEOMn16old")
    run = os.path.join(P.STATE, "bot1", "run")
    os.makedirs(run, exist_ok=True)
    S.keep(run, old["name"])
    check("the host's set, for its dolls", S.kept(run) == old["dir"], S.kept(run))
    check("... by its name or its folder", S.set_dir(S.kept(run)) == S.set_dir(old["name"]) == old["dir"])
    S.prune([old["name"]])
    check("prune: the sets nobody plays go", S.set_dir(old["name"]) and not S.set_dir(r["name"]) and S.kept(run))
    check("... the files loaded lately stay, so nothing is loaded again", fetch(["n16", "n003a"])["name"] == r["name"] and not side.asked, side.asked)
    S.prune([])
    check("no set: no maps", S.kept(run) == "")
    side.maps["n16"] = a_map("n16", "changed under the old list")
    fetch(["n16", "w00a"])
    shutil.rmtree(os.path.join(S.root(), "store"))
    r = fetch(["n16"])
    check("a file other than today's list names: the list once more, then right", r["state"] == "fresh" and side.asked.count("files.txt") == 1 and r["dir"], side.asked)
    side.maps["n16"] = a_map("n16", "old")


def t_broken():
    fresh()
    side.break_at = "files/stage/n16/cache.qar"
    r = fetch(["n003a", "n16"])
    check("a file cut on its way is not taken, the whole map stays out", r["state"] == "unreachable" and os.path.isdir(
        os.path.join(r["dir"], "savempo/files/stage/n003a")) and not os.path.isdir(os.path.join(r["dir"], "savempo/files/stage/n16")), r)
    check("said in words without an address", codes()[-1] == "@w_maps_unreachable" and "127.0.0.1" not in str(said) and "127.0.0.1" not in r["why"], said)
    check("the map left out, with its reason", S.unusable(r["dir"], US, [[0, 0x13]], SRV, say, build=False) == {0x13: "incomplete"})
    side.break_at = None
    a = fetch(["n003a", "n16"])
    check("in the pause nobody is asked", a["state"] == "unreachable" and not side.asked, side.asked)
    st = S.state()
    check("the first pause is an hour", 3500 < st["next"] - time.time() <= 3600, st["next"] - time.time())
    ago(next=3601)
    a = fetch(["n003a", "n16"])
    check("after it: only what is missing", a["state"] == "fresh" and 0 < len(side.asked) < 8 and not any("n003a" in x for x in side.asked), side.asked)
    check("and the pause is forgotten", S.state()["next"] == 0 and S.state()["error"] == "", S.state())
    fresh()
    side.status = {"files.txt": 500}
    pauses = []
    for _ in range(4):
        r = fetch(["n16"])
        n = S.state()["next"]
        pauses.append(round((n - time.time()) / 3600))
        ago(next=n)
    check("1 h, 4 h, then a day", pauses == [1, 4, 24, 24] and r["dir"] == "", pauses)


def t_refused():
    fresh()
    good = fetch(["n16"])
    ago(checked=S.DAY + 5)
    side.status = {"files.txt": 403}
    r = fetch(["n16"])
    check("a refusal: said plainly, the maps already here stay", r["state"] == "refused" and codes()[-1] == "@w_maps_refused" and r["name"] == good["name"], (r, said))
    ago(next=10 * S.DAY, checked=10 * S.DAY)
    r = fetch(["n16"])
    check("and nobody asks again by himself", r["state"] == "refused" and not side.asked, side.asked)
    side.status = {}
    r = fetch(["n16"], force=True)
    check("until the button", r["state"] == "same" and side.asked == ["files.txt"] and not S.state()["refused"], side.asked)
    for what, k in (("a page instead of the list", dict(html=True)), ("sent to another address", dict(status={"files.txt": 302}))):
        ago(checked=S.DAY + 5)
        side.html, side.status = k.get("html", False), k.get("status", {})
        r = fetch(["n16"])
        check("%s is a refusal" % what, r["state"] == "refused" and len(side.asked) == 1, (r, side.asked))
        side.html, side.status = False, {}
        fetch(["n16"], force=True)


def t_time():
    fresh()
    side.slow = 0.25
    r = fetch(["n16", "n003a"], limit_s=1.4)
    check("this start's time is up: said, no pause", r["state"] == "late" and codes()[-1] == "@w_maps_late" and not S.state()["next"], (r, said))
    n = len(side.asked)
    side.slow = 0
    S.later(SRV, US, ["n16", "n003a"], say).join(20)
    check("the rest comes in the background, nothing twice", len(side.asked) > n and len(side.asked) - len(set(side.asked)) <= 1, side.asked)     # (the file it was cut in)
    r = fetch(["n16", "n003a"])
    check("the next start has them all", r["state"] == "kept" and len(json.load(open(os.path.join(r["dir"], "set.json")))["maps"]) == 2 and not side.asked, r)
    with S.lock() as mine:
        t0 = time.time()
        out = []
        t = threading.Thread(target=lambda: out.append(S.fetch(SRV, US, ["n16"], say, limit_s=0.5)))
        t.start()
        t.join(10)
        check("while another host loads: what is here, after a short wait", mine and out and out[0]["state"] == "late" and out[0]["dir"] and time.time() - t0 < 5, out)


def t_slow_line():
    """A line so slow that no start gets further than a few files (the first rented server, 23/12): the rest behind the room, a file goes on
    where it stopped, and the host is told when all of it is here."""
    fresh()
    side.ranges, side.ranged = True, []
    side.maps["n16"]["cache.dar"] = b"D" * 200000
    side.break_at = "files/stage/n16/cache.dar"
    r = fetch(["n16"])
    check("a file cut on its way is kept as far as it came", r["state"] == "unreachable" and any(x.endswith(".part") for x in os.listdir(S.root() + "/store")), r)
    ago(next=10 * S.DAY)
    side.break_at = None
    r = fetch(["n16"])
    check("... and goes on from there", r["dir"] and side.ranged == [("files/stage/n16/cache.dar", "bytes=100000-")]
          and not any(x.endswith(".part") for x in os.listdir(S.root() + "/store")), (r, side.ranged))
    fresh()
    side.ranges, side.slow, was = True, 0.25, S.LATER_GAP_S
    S.LATER_GAP_S, told, said[:] = 0.05, [], []
    S.later(SRV, US, ["n16", "n003a"], say, limit_s=1.0, done=told.append).join(60)
    check("behind the room: again and again until all of it is here, said once, then the host is told", len(told) == 1 and told[0]
          and len(json.load(open(os.path.join(told[0], "set.json")))["maps"]) == 2 and codes().count("@st_maps_load") == 1, (told, said))
    S.LATER_GAP_S, side.ranges = was, False
    fresh()


def zipped(maps, inner=False):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        for m, fs in maps.items():
            if inner:
                z.writestr("MPO_final/stage/%s.zip" % m, zipped({m: fs}))
            else:
                for n, b in fs.items():
                    z.writestr("%s/%s" % (m, n), b)
        z.writestr("../../evil/n16/../../x", b"x")
    return f.getvalue()


def t_own():
    fresh()
    mine = {"n16": a_map("n16", "mine"), "n003a": a_map("n003a", "mine"), "n11": {k: v for k, v in a_map("n11", "x").items() if k != "cache.dar"}}
    fn = os.path.join(TMP, "pack.zip")
    open(fn, "wb").write(zipped(mine, inner=True))
    r = S.add(fn)
    check("a pack of map zips: the whole maps are taken, the others named", r["maps"] == ["n003a", "n16"] and r["incomplete"] == ["n11"], r)
    r = fetch(["n16", "n003a", "n11"], srv={"MAPS_SOURCE": "own"})
    check("own maps: nobody is asked", r["state"] == "own" and not side.asked and open(os.path.join(r["dir"], "savempo/files/stage/n16/n24.geom"), "rb").read() == b"GEOMn16mine", r)
    check("what is not among them stays out", S.unusable(r["dir"], US, [[0, 0x15]], SRV, say, build=False) == {0x15: "not_listed"})
    check("SaveMGO's are another set", fetch(["n16"])["name"] != r["name"])
    fresh()
    stick = os.path.join(TMP, "stick", "PSP", "PLUGINS", "savempo", "files", "stage", "n16")
    os.makedirs(stick)
    for n, b in mine["n16"].items():
        open(os.path.join(stick, n), "wb").write(b)
    os.symlink("/etc/passwd", os.path.join(stick, "cache.dar_us"))
    check("a memory stick", S.add(os.path.join(TMP, "stick"))["maps"] == ["n16"] and "cache.dar_us" not in S.parse(open(os.path.join(S.root(), "own", "files.txt")).read())["n16"])
    f = io.BytesIO()
    with tarfile.open(fileobj=f, mode="w:gz") as t:
        for n, b in mine["n003a"].items():
            i = tarfile.TarInfo("x/files/stage/n003a/" + n)
            i.size = len(b)
            t.addfile(i, io.BytesIO(b))
    open(fn, "wb").write(f.getvalue())
    check("a .tar.gz adds to the maps already there", S.add(fn)["maps"] == ["n003a"] and S.state()["own"] == ["n003a", "n16"], S.state())
    for what, b in (("no archive", b"hello"), ("a zip without a map", zipped({}))):
        open(fn, "wb").write(b)
        try:
            S.add(fn)
            check(what + " is refused", False)
        except Fail as e:
            check(what + " is refused", e.code in ("maps_bad", "maps_none"), e.code)


def mesh_at(folder, geom):
    os.makedirs(folder, exist_ok=True)
    for n, b in (("navmesh.bin", b"m"), ("rules.tsv", b""), ("stage.geom", geom)):
        open(os.path.join(folder, n), "wb").write(b)


def t_mesh():
    fresh()
    st = SRV["MPO_NAV_STAGES"]
    shutil.rmtree(os.path.dirname(st), ignore_errors=True)
    mesh_at(st + "/smgo/n16", b"GEOMn16new")
    mesh_at(st + "/smgo/n16@final3", b"GEOMn16old")
    mesh_at(st + "/smgo/n003a", b"GEOMn003aold")
    mesh_at(st + "/mpop/n16", b"another game's n16")
    json.dump({"id": "n16", "version": "final4"}, open(st + "/smgo/n16/source.json", "w"))
    ML.main([st])
    rows = ML.read(st)
    check("the list of the meshes: checksum, map, version, folder", len(rows) == 4 and [("n16", "final4", "smgo/n16")] in rows.values()
          and [("n16", "final3", "smgo/n16@final3")] in rows.values(), rows)
    check("... and no game data in it", os.path.getsize(os.path.join(st, "meshes.tsv")) < 200 * 5)
    r = fetch(["n16", "n003a"])
    check("both maps known: nothing left out", S.unusable(r["dir"], US, [[0, 0x13], [1, 0x20], [0, 1]], SRV, say) == {}, said)
    NAV.STAGES = st
    stick = os.path.join(TMP, "memstick")
    shutil.copytree(os.path.join(r["dir"], "savempo"), os.path.join(stick, "savempo"))
    d, v, sha = NAV.stage_mesh("n16", US, stick)
    check("the doll takes the older version's mesh for the older map", d == st + "/smgo/n16@final3" and v == "final3" and len(sha) == 64, (d, v))
    check("a stock map goes by its name", NAV.stage_mesh("n02kai", US, stick)[0] is None and NAV.stage_mesh("n16", US, "")[0] == st + "/smgo/n16")
    side.maps["n16"] = a_map("n16", "unknown")
    ago(checked=S.DAY + 5)
    r = fetch(["n16", "n003a"])
    said[:] = []
    check("an unknown version without a tool: out of the rotation, said once", S.unusable(r["dir"], US, [[0, 0x13], [3, 0x13], [1, 0x20]], SRV, say)
          == {0x13: "no_mesh"} and [x[1:3] for x in said if x[1]] == [("@w_map_out", (0x13, "no_mesh"))], said)
    shutil.copyfile(os.path.join(r["dir"], "savempo/files/stage/n16/n24.geom"), os.path.join(stick, "savempo/files/stage/n16/n24.geom.new"))
    os.replace(os.path.join(stick, "savempo/files/stage/n16/n24.geom.new"), os.path.join(stick, "savempo/files/stage/n16/n24.geom"))
    check("... and the doll takes no wrong mesh", NAV.stage_mesh("n16", US, stick)[0] is None)
    # the server's own mesh: with stand-ins for the tool and the scripts
    py, src, tool = os.path.join(TMP, "py"), os.path.join(TMP, "src"), os.path.join(TMP, "navtool")
    os.makedirs(py)
    os.makedirs(src)
    for n in ("spawns.py", "objects.py"):
        open(os.path.join(py, n), "w").write("import os,sys\nd=os.environ['NAV_WORK']+'/stages/'+sys.argv[1]\nassert os.path.isfile(d+'/scenerio.gcx')\nopen(d+'/rules.tsv','w').close()\n")
    good = "#!/bin/sh\n[ $1 = version ] && { echo %s; exit 0; }\necho m > $2/navmesh.bin; echo o > $2/navmesh.obj\n"
    open(tool, "w").write(good % 2)
    os.chmod(tool, 0o755)
    S._tools = lambda srv: (tool, py, src)
    said[:] = []
    check("an unknown version with the tool: a mesh made here, the map stays in", S.unusable(r["dir"], US, [[0, 0x13]], SRV, say) == {}
          and [x[1] for x in said] == ["@st_map_made"], said)
    d, v, sha = NAV.stage_mesh("n16", US, stick)
    check("the doll finds it", d and "/made/smgo/n16@" in d and v == "made here" and not os.path.exists(d + "/navmesh.obj"), (d, v))
    said[:] = []
    check("made once", S.unusable(r["dir"], US, [[0, 0x13]], SRV, say) == {} and not said, said)
    open(tool, "a").write("# another build of it\n")
    check("the same rules in another build of the tool: kept", S.unusable(r["dir"], US, [[0, 0x13]], SRV, say) == {} and not said, said)
    open(tool, "w").write(good % 3)
    check("newer rules make it again", S.unusable(r["dir"], US, [[0, 0x13]], SRV, say) == {} and [x[1] for x in said] == ["@st_map_made"], said)
    open(tool, "w").write("#!/bin/sh\necho broken; exit 3\n")                # (says no rules either: its checksum counts, another one)
    said[:] = []
    check("a tool that fails: the last good mesh stays", S.unusable(r["dir"], US, [[0, 0x13]], SRV, say) == {} and said, said)
    shutil.rmtree(ML.made_root(st))
    check("without one the map is out", S.unusable(r["dir"], US, [[0, 0x13]], SRV, say) == {0x13: "no_mesh"} and not os.listdir(ML.made_root(st) + "/smgo"), said)
    open(tool, "w").write((good % 3).replace("echo m >", "sleep 2; echo m >"))
    S.BUILD_S, was, said[:] = 1, S.BUILD_S, []
    check("a mesh that takes longer than a start may wait: the map is out", S.unusable(r["dir"], US, [[0, 0x13], [0, 1]], SRV, say) == {0x13: "no_mesh"}
          and [x[1] for x in said] == ["@w_map_nomesh", "@w_map_out"], said)
    said[:] = []
    S.later(SRV, US, ["n16"], say).join(20)
    check("... made behind the room, in for the next start", [x[1] for x in said] == ["@st_map_made"]
          and S.unusable(r["dir"], US, [[0, 0x13]], SRV, say) == {}, said)
    shutil.rmtree(ML.made_root(st))
    said[:] = []
    check("nothing else to play: the start waits for the first one", S.unusable(r["dir"], US, [[0, 0x13]], SRV, say) == {}
          and [x[1] for x in said] == ["@st_map_made"], said)
    side.maps["n003a"] = a_map("n003a", "unknown too")
    ago(checked=S.DAY + 5)
    r = fetch(["n16", "n003a"])
    shutil.rmtree(ML.made_root(st))
    S.BUILD_S, t0 = 3, time.monotonic()
    left = S.unusable(r["dir"], US, [[0, 0x13], [0, 0x20], [0, 1]], SRV, say)
    check("two of them: 3 s for both together, not for each", len(left) == 1 and list(left.values()) == ["no_mesh"] and time.monotonic() - t0 < 5, (left, time.monotonic() - t0))
    S.BUILD_S = was
    side.maps["n16"] = a_map("n16", "old")


def t_agent():
    fresh()
    env = dict(os.environ, UPDATE_URL="")
    os.makedirs(P.CONF, exist_ok=True)
    os.makedirs(os.path.join(P.STATE, "discs"), exist_ok=True)
    open(P.server_env(), "w").write("UPDATE_URL=%s\nDISC_DIR=%s\n" % (SRV["UPDATE_URL"], os.path.join(P.STATE, "discs")))
    A = Program(os.path.join(HOST, "mpohost-agent"))

    def call(cmd, req=None):
        rc, o, e = A.run([cmd], json.dumps(req) if req is not None else "", env)
        try:
            return json.loads(o)
        except ValueError:
            return {"rc": rc, "out": o, "err": e}
    r = call("maps")
    check("maps: SaveMGO's by default, nothing here yet", r.get("ok") and r["source"] == "savemgo" and r["sets"] == [] and len(r["names"]) == 15, r)
    check("maps-source own without maps is refused", call("maps-source", {"source": "own"}).get("code") == "maps_none")
    r = call("maps-add", {"archive": base64.b64encode(zipped({"n16": a_map("n16", "mine")}, inner=True)).decode()})
    check("maps-add: a pack", r.get("ok") and r["added"] == ["n16"] and r["own"] == ["n16"], r)
    r = call("maps-source", {"source": "own"})
    check("maps-source own", r.get("ok") and r["source"] == "own", r)
    check("... kept in server.env", "MAPS_SOURCE=own" in open(P.server_env()).read())
    check("maps-fetch without an MPO+ disc is refused", call("maps-fetch").get("code") == "maps_disc")
    open(os.path.join(P.STATE, "discs", US + ".iso"), "w").close()
    side.asked = []
    r = call("maps-fetch")
    check("maps-fetch answers at once and works on", r.get("ok") and r["work"].get("since"), r)
    for _ in range(100):
        w = call("maps")["work"]
        if w.get("done"):
            break
        time.sleep(0.2)
    check("... every map of the list, also with own maps in play", w.get("state") in ("fresh", "same") and side.asked[:1] == ["files.txt"] and len(side.asked) == 9, (w, side.asked))
    check("... with its words for the program", any(x["code"] == "@st_maps_load" for x in w["said"]), w)


side.maps = {"n16": a_map("n16", "old"), "n003a": a_map("n003a", "old")}
try:
    for t in (t_wanted, t_fetch, t_update, t_broken, t_refused, t_time, t_slow_line, t_own, t_mesh, t_agent):
        if len(sys.argv) < 2 or t.__name__[2:] in sys.argv[1:]:
            print("-- " + t.__name__[2:])
            t()
finally:
    shutil.rmtree(TMP, ignore_errors=True)
print("%d failed" % len(FAILS) if FAILS else "all good")
sys.exit(1 if FAILS else 0)
