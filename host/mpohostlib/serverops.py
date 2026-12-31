"""The server itself, for MPO Host's program (the project's notes): its updates and its restart, MGO1 Host beside MPO Host (mgo1.sh), and
MPO Host taken off the server. The owner does all of it from the program, never in a terminal. Root only."""
import glob
import os
import pwd
import re
import shutil
import subprocess
import time

from . import firewall as FW
from . import paths as P
from . import svc
from .util import Fail, read_env, read_json, read_text, write_json

ROOT = os.environ.get("MPOHOST_ROOT", "").rstrip("/")
KEEP = ("saves", "accounts", "logs", "discs")


def _run(*cmd, timeout=60):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=svc.ENGLISH, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


# ---- updates and restarts ----------------------------------------------------------------------------------------------

def boot_id():
    """Another one after every restart of the server."""
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:       # (a short read: this file refuses a large one)
            return f.read(64).strip()[:8]
    except OSError:
        return ""


def updates():
    """{waiting, security}: the packages of the system that have a newer version by its own lists; None where it has no apt-get. Worked out
    again only when the lists or the installed packages changed (apt-get -s takes a second or two)."""
    if not shutil.which("apt-get") or not os.path.exists(ROOT + "/var/lib/dpkg/status"):
        return None
    sign = [int(os.path.getmtime(p)) if os.path.exists(p) else 0 for p in (ROOT + "/var/lib/dpkg/status", ROOT + "/var/lib/apt/lists")]
    path = os.path.join(P.STATE, "updates.json")
    kept = read_json(path, {}) or {}
    if kept.get("sign") != sign:
        rc, text = _run("apt-get", "-s", "-q", "-o", "Debug::NoLocking=true", "upgrade", timeout=25)
        if rc != 0:
            return None
        new = [ln for ln in text.splitlines() if ln.startswith("Inst ")]
        kept = {"sign": sign, "waiting": len(new), "security": sum(1 for ln in new if re.search(r"[Ss]ecurity", ln.split("(", 1)[-1]))}
        try:
            write_json(path, kept, 0o644)
        except OSError:
            pass
    return {"waiting": kept["waiting"], "security": kept["security"]}


def auto_updates():
    """{on: the system installs security updates by itself, reboot: it restarts the server when one needs it, at: when, "HH:MM" of the
    server's clock or "now"}. Ubuntu's own setting is on without the restart; a provider's image can have it."""
    text = _run("apt-config", "dump", timeout=20)[1]
    v = dict(re.findall(r'^([\w:./-]+) "([^"]*)";$', text, re.M))
    on = v.get("APT::Periodic::Unattended-Upgrade", "0") not in ("", "0") and bool(shutil.which("unattended-upgrade"))
    reboots = v.get("Unattended-Upgrade::Automatic-Reboot", "false").lower() in ("true", "1", "yes")
    return {"on": on, "reboot": on and reboots, "at": v.get("Unattended-Upgrade::Automatic-Reboot-Time", "now") if on and reboots else ""}


def state():
    return {"updates": updates(), "reboot_required": os.path.exists(ROOT + "/run/reboot-required"), "auto_updates": auto_updates()}


def _own_systemctl():
    """A test root without a stand-in for systemctl would stop and restart the machine it is on: never."""
    if ROOT and P.SYSTEMCTL == "systemctl":
        raise Fail("a test root (MPOHOST_ROOT) needs MPOHOST_SYSTEMCTL for this", "usage", "MPOHOST_SYSTEMCTL")


def reboot(hosts):
    """The rooms ended as a stop ends them (each host bot by END BATTLE), what is switched on stays switched on, then the server restarts."""
    _own_systemctl()
    svc.systemctl("stop", "mpodoll-manager.service", timeout=60)
    units = [svc.host_unit(h) for h in hosts] + [svc.doll_unit(P.doll_number(h, s)) for h in hosts for s in range(1, P.SLOTS + 1)]
    if units:
        svc.systemctl("stop", *units, timeout=120)
    svc.systemctl("reboot")


# ---- MGO1 Host ---------------------------------------------------------------------------------------------------------

def mgo1(what):
    """mgo1.sh look, stop or start: its line as a dict; what it refuses is a Fail with its own code."""
    script = os.path.join(P.HOME, "mgo1.sh")
    if not os.path.exists(script):
        raise Fail("mgo1.sh is missing: install MPO Host again", "internal", "mgo1.sh is missing")
    try:
        p = subprocess.run(["bash", script, what], capture_output=True, text=True, timeout=300, env=dict(svc.ENGLISH, MPOHOST_MARKS="1"),
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise Fail("MGO1 Host's services did not answer in time", "mgo1_still", "-")
    w = (p.stdout.strip().splitlines() or [""])[-1].lstrip("@").split("|")
    if p.returncode or not w[0].startswith("mgo1"):
        raise Fail({"mgo1_busy": "hosts of MPO Host run: stop them first", "mgo1_nothing": "MGO1 Host was not stopped by MPO Host",
                    "mgo1_still": "a service of MGO1 Host could not be stopped"}.get(w[0], "mgo1.sh failed"), w[0] or "internal", *w[1:])
    if what == "look":
        num = lambda x: int(x) if x.isdigit() else 0  # noqa: E731
        return {"state": w[1], "hosts": num(w[2]), "dolls": num(w[3]), "boot": num(w[4]), "ports": [int(x) for x in w[5].split(",") if x],
                "mb": num(w[6]), "version": w[7]}
    return {"services": int(w[1])}


# ---- MPO Host taken off the server ---------------------------------------------------------------------------------------

def _mb(path):
    try:
        return int(_run("du", "-sm", path, timeout=120)[1].split()[0])
    except (IndexError, ValueError):
        return 0


def _rm(path, keep=()):
    """A file or link, or a folder without the paths of `keep` in it; whether all of the rest is gone."""
    if path in keep:
        return True
    if os.path.islink(path) or os.path.isfile(path):
        os.unlink(path)
    elif os.path.isdir(path):
        if any(k.startswith(path + "/") for k in keep):
            return all([_rm(os.path.join(path, n), keep) for n in sorted(os.listdir(path))])
        shutil.rmtree(path, ignore_errors=True)
        return not os.path.exists(path)
    return True


def uninstall(keep):
    """Services, programs, settings, data, the firewall rules MPO Host opened and its user, without what the owner keeps (`keep`, of KEEP;
    accounts: the hosts' accounts, settings, lists and edited dolls). What is kept stays where it is, for root alone: a later installation
    takes it up again. {kept: [{what, path, mb}], left: [what could not go, and "packages": the system's packages stay]}."""
    _own_systemctl()
    left, ports = [], set()
    for e in glob.glob(os.path.join(P.CONF, "bot*.env")):
        n = os.path.basename(e)[3:-4]
        if n.isdigit():
            ports.add(int(read_env(e).get("UDP_PORT") or P.PORT_BASE + int(n) - 1))
    units = ["mpodoll-manager.service", "mpohost-daily.timer"] + [svc.host_unit(h) for h in range(1, P.MAX_HOSTS + 1)]
    for u in units:
        svc.disable(u)
    svc.systemctl("stop", *units[:2], timeout=60)
    svc.systemctl("stop", *units[2:], *[svc.doll_unit(n) for n in range(1, P.MAX_HOSTS * P.SLOTS + 1)], timeout=180)
    left += ["service " + u for u in units if svc.is_active(u)]
    left += ["firewall %d/%s" % r for r in FW.close_opened(ports)]
    for f in ("mpohost@.service", "mpodoll@.service", "mpodoll-manager.service", "mpohost.slice", "mpodoll.slice", "mpohost-daily.timer", "mpohost-daily.service"):
        _rm(os.path.join(P.SYSTEMD, f))
    svc.daemon_reload()
    svc.systemctl("reset-failed")
    for f in ("mpohost-agent", "mpohostctl", "mpodoll-manager", "mpolog"):
        _rm(os.path.join(ROOT + "/usr/local/bin", f))
    _rm(ROOT + "/etc/needrestart/conf.d/mpohost.conf")
    kept = [(what, path) for what, path in (("accounts", P.CONF), ("saves", os.path.join(P.STATE, "saves")), ("discs", os.path.join(P.STATE, "discs")),
                                            ("logs", P.LOGS)) if what in keep and os.path.isdir(path)]
    stay = [p for _, p in kept] + (glob.glob(os.path.join(P.STATE, "doll*", "profile.json")) if "accounts" in keep else [])
    left += [d for d in (P.CONF, P.STATE, P.LOGS, P.HOME) if not _rm(d, stay)]
    homes = {ROOT + "/root"}
    try:
        homes.add(ROOT + pwd.getpwnam(os.environ.get("SUDO_USER") or "root").pw_dir)
    except KeyError:
        pass
    for h in homes:                      # what the program sent for the installation
        if os.path.isfile(os.path.join(h, "mpohost-install", "server", "install.sh")):
            shutil.rmtree(os.path.join(h, "mpohost-install"), ignore_errors=True)
    if not ROOT:
        left += _system_part(stay)
    return {"kept": [{"what": w, "path": p, "mb": _mb(p)} for w, p in kept], "left": left + ["packages"]}


def _system_part(stay):
    """What a test root does not have: lock files in /dev/shm, install.sh's line in /etc/hosts, the owner of what is kept, the user."""
    for f in glob.glob("/dev/shm/mpo-host-*"):
        _rm(f)
    t = read_text("/etc/hosts", "") or ""
    if "0.0.0.0 report.ppsspp.org\n" in t:
        with open("/etc/hosts", "w") as fh:
            fh.write(t.replace("0.0.0.0 report.ppsspp.org\n", ""))
    for p in stay:
        _run("chown", "-R", "root:root", p, timeout=120)
        if os.path.isdir(p):
            os.chmod(p, 0o700)
    for _ in range(6):
        try:
            pwd.getpwnam("mpohost")
        except KeyError:
            return []
        if _run("userdel", "mpohost")[0] != 0:
            time.sleep(1)
    return ["user mpohost"]
