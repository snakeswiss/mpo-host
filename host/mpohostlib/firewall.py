"""A host's UDP port on the server: its own firewall (ufw, firewalld), which one is on and the port opened in it; and the
program that has the port already. Root only."""
import glob
import os
import re
import shutil
import subprocess

from . import paths as P
from . import svc
from .util import read_text, write_atomic


def kind():
    """ufw, firewalld or "". A test root (MPOHOST_ROOT) never touches the firewall of the machine it is on, unless the test brings a stand-in."""
    if os.environ.get("MPOHOST_ROOT") and os.environ.get("MPOHOST_TEST_FIREWALL") != "1":
        return ""
    if shutil.which("ufw"):
        try:
            if "Status: active" in subprocess.run(["ufw", "status"], capture_output=True, text=True, timeout=10, env=svc.ENGLISH).stdout:
                return "ufw"
        except (OSError, subprocess.TimeoutExpired):
            pass
    if shutil.which("firewall-cmd"):
        try:
            if subprocess.run(["firewall-cmd", "--state"], capture_output=True, timeout=10).returncode == 0:
                return "firewalld"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ""


def open_port(port):
    """(which firewall, whether it took the rule). A rule that was not there before is remembered as ours (opened_file)."""
    k = kind()
    done = new = False
    try:
        if k == "ufw":
            p = subprocess.run(["ufw", "allow", "%d/udp" % port], capture_output=True, text=True, timeout=30, env=svc.ENGLISH)
            done = p.returncode == 0
            new = done and "Skipping" not in p.stdout
        elif k == "firewalld":
            new = subprocess.run(["firewall-cmd", "-q", "--permanent", "--query-port=%d/udp" % port], timeout=30).returncode != 0
            done = subprocess.run(["firewall-cmd", "-q", "--permanent", "--add-port=%d/udp" % port], timeout=30).returncode == 0
            subprocess.run(["firewall-cmd", "-q", "--reload"], timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        done = False
    if done and new:
        try:
            write_atomic(opened_file(), "".join("%d %s\n" % r for r in sorted(opened() | {(port, "udp")})), 0o644)
        except OSError:
            pass
    return k, done


def opened_file():
    """The rules MPO Host itself added, "<port> udp" (or "47100 tcp-deny", the test build's) a line; install.sh writes it, too."""
    return os.path.join(P.CONF, "ports_opened")


def opened():
    return {(int(w[0]), w[1]) for w in (ln.split() for ln in (read_text(opened_file(), "") or "").splitlines()) if len(w) == 2 and w[0].isdigit()}


def close_opened(ports=()):
    """The rules MPO Host added taken back (an installation before version 1.21 of the contract did not write them down: then those of its
    hosts' `ports`), never a port that MGO1 Host has on this server. The ones that stayed: [(port, protocol)]."""
    k = kind()
    rules = (opened() if os.path.exists(opened_file()) else {(p, "udp") for p in ports}) - {(p, "udp") for p in mgo1_ports()}
    stayed = []
    for port, proto in sorted(rules) if k else []:
        if k == "ufw":
            cmds = [["ufw", "delete", "deny", "47100:47199/tcp"] if proto == "tcp-deny" else ["ufw", "delete", "allow", "%d/udp" % port]]
        else:
            cmds = [["firewall-cmd", "-q", "--permanent", "--remove-port=%d/udp" % port], ["firewall-cmd", "-q", "--reload"]]
        try:
            if any(subprocess.run(c, capture_output=True, timeout=30).returncode for c in cmds):
                stayed.append((port, proto))
        except (OSError, subprocess.TimeoutExpired):
            stayed.append((port, proto))
    return stayed


def mgo1_ports():
    ports = set()
    for e in glob.glob(os.environ.get("MPOHOST_ROOT", "").rstrip("/") + "/etc/mgo1host/bot*.env"):
        m = re.findall(r"(?m)^UDP_PORT=(\d+)", read_text(e, "") or "")
        ports.add(int(m[-1]) if m else 5730)
    return ports


def holder(port):
    """The program that has UDP `port`: "name (process 123)", "" when it is not seen."""
    socks = set()
    for f in ("/proc/net/udp", "/proc/net/udp6"):
        try:
            with open(f) as fh:
                socks.update("socket:[%s]" % w[9] for w in (ln.split() for ln in fh.readlines()[1:]) if int(w[1].rsplit(":", 1)[1], 16) == port)
        except OSError:
            continue
    for pid in (p for p in os.listdir("/proc") if p.isdigit() and socks):
        try:
            fds = "/proc/%s/fd" % pid
            if any(os.readlink(os.path.join(fds, d)) in socks for d in os.listdir(fds)):
                with open("/proc/%s/cmdline" % pid, "rb") as fh:
                    exe = fh.read().split(b"\0")[0].decode("utf-8", "replace")
                return "%s (process %s)" % (os.path.basename(exe) or "?", pid)
        except OSError:                                                                  # it ended meanwhile
            continue
    return ""
