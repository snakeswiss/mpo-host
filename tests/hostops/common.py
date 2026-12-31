"""Shared helpers of the hostops tests: a scratch server root (MPOHOST_ROOT), the record-only systemctl stand-in, the
agent called as the program calls it, MGO1-style checks (one line each, a count of failures)."""
import ast
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
HOST = os.path.join(REPO, "host")
AGENT = os.path.join(HOST, "mpohost-agent")
MANAGER = os.path.join(HOST, "mpodoll-manager")
FAKE_SYSTEMCTL = os.path.join(HERE, "fake_systemctl")
FAILS = []
sys.path.insert(0, REPO)
from hostnet.names import default_name as bot  # noqa: E402,F401  bot(n): the default name of doll n


def check(what, cond, detail=""):
    print(("ok    " if cond else "FAIL  ") + what + (("  (" + str(detail)[:500] + ")") if detail and not cond else ""))
    if not cond:
        FAILS.append(what)
    return cond


def stand_in():
    """fake_systemctl's answers without a process for each: a replacement of mpohostlib.svc.systemctl, for the record-only mode
    (its state folder from the environment as it is now)."""
    mod = {"__name__": "fake_systemctl", "__file__": FAKE_SYSTEMCTL}
    exec(_fake_code(), mod)

    def systemctl(*args, timeout=60):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = mod["main"](list(args))
        return rc, o.getvalue().strip(), e.getvalue().strip()
    return systemctl


def _fake_code(kept=[]):  # noqa: B006 - compiled once
    if not kept:
        with open(FAKE_SYSTEMCTL) as f:
            kept.append(compile(f.read(), FAKE_SYSTEMCTL, "exec"))
    return kept[0]


class Program:
    """A program of the server run as `python3 PROGRAM args`, in a copy of this process instead of a new Python: 150 calls a test,
    and a new one costs several times more (on a machine full of matches a call then took 2 to 5 seconds). Its own modules
    (mpohostlib) are loaded anew in the copy, since they read their folders from the environment."""

    def __init__(self, path):
        self.path, src = path, open(path).read()
        self.code = compile(src, path, "exec")
        _fake_code()
        for n in ast.walk(ast.parse(src)):
            for m in ([a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) else []):
                if m and m.split(".")[0] in sys.stdlib_module_names and m != "__future__":
                    __import__(m)

    def run(self, args, stdin, env, timeout=60):
        """(exit code, stdout, stderr)."""
        with tempfile.TemporaryFile() as i, tempfile.TemporaryFile() as o, tempfile.TemporaryFile() as e:
            i.write(stdin.encode())
            i.seek(0)
            sys.stdout.flush()
            sys.stderr.flush()
            pid = os.fork()
            if pid == 0:
                code = 1
                try:
                    signal.alarm(timeout)
                    for k, f in enumerate((i, o, e)):
                        os.dup2(f.fileno(), k)
                    os.environ.clear()
                    os.environ.update(env)
                    for m in [m for m in sys.modules if m.split(".")[0] in ("mpohostlib", "settings_table")]:
                        del sys.modules[m]
                    sys.argv = [self.path] + args
                    sys.path.insert(0, os.path.dirname(self.path))
                    if env.get("MPOHOST_SYSTEMCTL") == FAKE_SYSTEMCTL and env.get("FAKE_SYSTEMD_RUN", "0") != "1":
                        import mpohostlib.svc as svc
                        svc.systemctl = stand_in()
                    sys.stdin, sys.stdout, sys.stderr = open(0, closefd=False), open(1, "w", closefd=False), open(2, "w", closefd=False)
                    exec(self.code, {"__name__": "__main__", "__file__": self.path})
                    code = 0
                except SystemExit as x:
                    code = x.code if isinstance(x.code, int) else 0 if x.code is None else 1
                except BaseException:  # noqa: BLE001 - as Python itself ends: the traceback, exit code 1
                    traceback.print_exc()
                finally:
                    for f in (sys.stdout, sys.stderr):
                        try:
                            f.flush()
                        except OSError:
                            pass
                    os._exit(code)
            st = os.waitpid(pid, 0)[1]
            o.seek(0)
            e.seek(0)
            return os.waitstatus_to_exitcode(st), o.read().decode("utf-8", "replace"), e.read().decode("utf-8", "replace")


class Root:
    """A server under a scratch folder: /etc/mpohost, /var/lib/mpohost ... and the systemctl stand-in's state."""

    program = None

    def __init__(self, prefix="hostops_"):
        self.dir = tempfile.mkdtemp(prefix=prefix)
        self.env = dict(os.environ, MPOHOST_ROOT=self.dir, MPOHOST_SYSTEMCTL=FAKE_SYSTEMCTL,
                        FAKE_SYSTEMD_STATE=os.path.join(self.dir, "systemd"), MPOHOST_SYSTEMD_DIR=os.path.join(self.dir, "units"))
        self.env.pop("MPOHOST_CONF_DIR", None)
        os.makedirs(os.path.join(self.dir, "var", "lib", "mpohost", "discs"))
        for d in ("ULUS10290", "ULUS10202"):
            open(os.path.join(self.dir, "var", "lib", "mpohost", "discs", d + ".iso"), "w").close()

    def path(self, *p):
        return os.path.join(self.dir, *p)

    def agent(self, *args, stdin=None, host=None):
        Root.program = Root.program or Program(AGENT)
        _, o, e = Root.program.run((["--host", str(host)] if host else []) + [str(a) for a in args],
                                   json.dumps(stdin) if isinstance(stdin, (dict, list)) else (stdin or ""), self.env)
        try:
            return json.loads(o.strip().splitlines()[-1]) if o.strip() else {"ok": False, "raw": e}
        except ValueError:
            return {"ok": False, "raw": o + e}

    def systemctl(self, *args):
        return subprocess.run([FAKE_SYSTEMCTL] + list(args), capture_output=True, text=True, env=self.env).returncode

    def read(self, *p):
        with open(self.path(*p)) as f:
            return f.read()

    def write_json(self, obj, *p):
        os.makedirs(os.path.dirname(self.path(*p)), exist_ok=True)
        with open(self.path(*p), "w") as f:
            json.dump(obj, f)

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def done(name):
    print("%s: %s" % (name, "PASS" if not FAILS else "%d FAIL: %s" % (len(FAILS), ", ".join(FAILS[:20]))))
    return 1 if FAILS else 0
