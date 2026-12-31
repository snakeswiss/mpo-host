"""Small shared helpers: the agent's error, env files, atomic writes, the writers' lock, JSON files."""
import errno
import fcntl
import importlib
import json
import os
import re
import sys
import time

from . import own

class Fail(Exception):
    """An error with a code and its arguments: the program shows "@e_<code>|<args>" in its language."""

    def __init__(self, text, code="error", *args):
        super().__init__(text)
        self.code = code
        self.args_ = [str(a) for a in args]
        self.extra = {}                 # more fields of the answer (a refused profile's `errors`)

    def answer(self):
        key = "@e_" + self.code + "".join("|" + a.replace("|", " ") for a in self.args_)
        return dict({"ok": False, "code": self.code, "args": self.args_, "error": key, "text": str(self)}, **self.extra)


# what the owner set and was told is saved: on the disk before the agent answers, so that a power cut a second later loses
# nothing (everything under /etc/mpohost, and these in /var/lib/mpohost). Not the status files, written all the time
KEPT = ("profile.json", "unit.json", "template.json")


def _kept(path):
    return os.path.abspath(path).startswith(os.path.abspath(own.P.CONF) + os.sep) or os.path.basename(path) in KEPT


def write_atomic(path, text, mode=0o644, owner=None):
    """Write a file whole (a reader never sees half of it); owner: (uid, gid), or None: the service user's when root writes
    it in the services' folders (own.py). The owner's own settings are on the disk when it returns (_kept)."""
    keep = _kept(path)
    d = os.path.dirname(path) or "."
    own.make_dirs(d)
    tmp = os.path.join(d, ".%s.%d.tmp" % (os.path.basename(path), os.getpid()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            if keep:
                f.flush()
                os.fsync(f.fileno())
        os.chmod(tmp, mode)
        if owner:
            try:
                os.chown(tmp, owner[0], owner[1])
            except OSError:
                pass
        else:
            own.give(tmp)
        os.replace(tmp, path)
        if keep:
            df = os.open(d, os.O_RDONLY | os.O_DIRECTORY)          # the new name too
            try:
                os.fsync(df)
            finally:
                os.close(df)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_text(path, default=None, limit=4 << 20):
    """A file's text; `default` when it is not there. A file that is there and cannot be read (another user's, a bad
    disk) is never taken for an empty one: Fail no_access, which every service and the agent say."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return default
    except OSError as e:
        raise Fail("cannot read %s: %s (as user id %d)" % (path, e.strerror or e, os.geteuid()), "no_access", path)


def tail_text(path, default=None, limit=4 << 20):
    """A log's text: its newest `limit` bytes, in whole lines (read_text gives a file's first ones)."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - limit))
            b = f.read(limit)
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return default
    except OSError as e:
        raise Fail("cannot read %s: %s (as user id %d)" % (path, e.strerror or e, os.geteuid()), "no_access", path)
    return (b[b.find(b"\n") + 1:] if size > limit else b).decode("utf-8", "replace")


def json_lines_since(path, since, when):
    """The JSON objects of a file of one a line, oldest first, from the time `since` (ms) on; when(obj): its time. Read
    from the end, so that a look every second costs the same whatever the file has gathered."""
    size = os.path.getsize(path) if os.path.isfile(path) else 0
    for limit in (1 << 16, 1 << 20, 64 << 20):
        out, older = [], False
        for line in (tail_text(path, "", limit) or "").splitlines():
            try:
                e = json.loads(line)
                t = when(e)
            except (ValueError, TypeError, AttributeError):
                continue                    # a line cut by a full disk or a power cut
            if t >= since:
                out.append(e)
            else:
                older = True
        if older or size <= limit:
            break
    return out


def hostnet(module):
    """A module of hostnet, the parts next to the game's network: the installed one (MPOHOST_LIB or py/), or the repo's."""
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.environ.get("MPOHOST_LIB", ""), os.path.join(here, "..", "py"), os.path.join(here, "..", "..")):
        if d and os.path.isfile(os.path.join(d, "hostnet", module + ".py")):
            d = os.path.abspath(d)              # as it stands in sys.path: else one more entry a call, for as long as the manager runs
            if d not in sys.path:
                sys.path.insert(0, d)
            return importlib.import_module("hostnet." + module)
    raise Fail("hostnet/%s.py is not installed" % module, "error", "hostnet")


def read_json(path, default=None):
    t = read_text(path)
    if t is None:
        return default
    try:
        return json.loads(t)
    except ValueError as e:
        # written whole by write_atomic: a broken one is a hand edit or a full disk; said on stderr (the journal)
        sys.stderr.write("mpohost: %s is not JSON (%s): not used\n" % (path, str(e)[:80]))
        return default


def write_json(path, obj, mode=0o644, owner=None):
    write_atomic(path, json.dumps(obj, indent=1, sort_keys=False) + "\n", mode, owner)


def unquote(v):
    """A value as systemd reads it: a line's carriage return, and quotes around the whole value, taken off."""
    v = v.replace("\r", "").strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def read_env(path):
    """KEY=VALUE lines (comments and blank lines skipped) -> dict."""
    out = {}
    t = read_text(path, "")
    for line in t.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        if re.match(r"^[A-Z_][A-Z0-9_]*$", k):
            out[k] = unquote(v)
    return out


ENV_SAFE = re.compile(r"^[A-Za-z0-9 ._:/,@+=-]*$")


def set_env_keys(path, values, mode=0o600, owner=None):
    """Set keys in an env file, keeping its other lines and comments; a key not there is added at the end. Values must
    be plain (ENV_SAFE): systemd would read quotes, $ or a backslash differently."""
    for k, v in values.items():
        if v is not None and not ENV_SAFE.match(str(v)):
            raise Fail("a value for %s holds a character an env file cannot keep" % k, "bad_value", k)
    lines = (read_text(path, "") or "").splitlines()
    done = set()
    out = []
    for line in lines:
        s = line.strip()
        m = re.match(r"^([A-Z_][A-Z0-9_]*)=", s)
        if m and m.group(1) in values:
            k = m.group(1)
            if values[k] is not None:
                out.append("%s=%s" % (k, values[k]))
            done.add(k)
        else:
            out.append(line)
    for k, v in values.items():
        if k not in done and v is not None:
            out.append("%s=%s" % (k, v))
    write_atomic(path, "\n".join(out) + "\n", mode, owner)


class Lock:
    """The writers' lock (/etc/mpohost/.agent.lock): two writers (the program and a shell) take turns."""

    def __init__(self, path, wait_s=60.0):
        self.path, self.wait_s, self.fd = path, wait_s, None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        t0 = time.monotonic()
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError as e:
                if e.errno not in (errno.EAGAIN, errno.EACCES):
                    raise
                if time.monotonic() - t0 > self.wait_s:
                    os.close(self.fd)
                    self.fd = None
                    raise Fail("another change is being written; try again", "busy")
                time.sleep(0.1)

    def __exit__(self, *a):
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
            self.fd = None


def now_ms():
    return int(time.time() * 1000)


def day_utc(t=None):
    return time.strftime("%Y-%m-%d", time.gmtime(t if t is not None else time.time()))
