"""systemd units: mpohost@<host>, mpodoll@<doll>, mpodoll-manager. MPOHOST_SYSTEMCTL names another program with the
same arguments (the tests' stand-in, tests/hostops/fake_systemctl)."""
import os
import subprocess

from .paths import SYSTEMCTL

ENGLISH = dict(os.environ, LC_ALL="C")        # for every command whose words are read, whatever the server speaks


def systemctl(*args, timeout=60):
    try:
        p = subprocess.run([SYSTEMCTL] + list(args), capture_output=True, text=True, timeout=timeout, env=ENGLISH)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def is_active(unit):
    return systemctl("is-active", "--quiet", unit)[0] == 0


def state(unit):
    """active, activating, inactive, failed, deactivating, unknown."""
    rc, out, _ = systemctl("is-active", unit)
    return out.splitlines()[0] if out else ("active" if rc == 0 else "inactive")


def states(units):
    """{unit: state} of many units, asked in one call (the manager asks at every pass)."""
    if not units:
        return {}
    out = systemctl("is-active", *units)[1].splitlines()
    return dict(zip(units, out)) if len(out) == len(units) else {u: state(u) for u in units}


def is_enabled(unit):
    return systemctl("is-enabled", "--quiet", unit)[0] == 0


def start(unit):
    return systemctl("start", "--no-block", unit)[0] == 0


def stop(unit, block=False):
    args = ["stop"] + ([] if block else ["--no-block"]) + [unit]
    return systemctl(*args)[0] == 0


def restart(unit):
    return systemctl("restart", "--no-block", unit)[0] == 0


def enable(unit, now=False):
    return systemctl("enable", *(["--now", "--no-block"] if now else []), unit)[0] == 0


def disable(unit, now=False):
    return systemctl("disable", *(["--now", "--no-block"] if now else []), unit)[0] == 0


def daemon_reload():
    return systemctl("daemon-reload")[0] == 0


CLK = float(os.sysconf("SC_CLK_TCK"))


def proc_ticks(pid):
    """(utime + stime in clock ticks,) of a process, None when it is gone."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            v = f.read().rsplit(")", 1)[1].split()
        return (int(v[11]) + int(v[12]),)
    except (OSError, IndexError, ValueError):
        return None


def host_unit(h):
    return "mpohost@%d.service" % h


def doll_unit(n):
    return "mpodoll@%d.service" % n
