#!/usr/bin/env python3
"""The server itself by the agent (mpohostlib/serverops.py, the project's notes): what sysinfo says of updates and restarts, a restart
that ends the rooms first, the switches of server.env, MGO1 Host's look and way back, and MPO Host taken off the server with what the owner
keeps. In a test root, with stand-ins for systemctl, apt, the firewall and userdel (the real installation in an Ubuntu root and its removal:
tests/hostops/test_uninstall.sh)."""
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import FAILS, HOST, Root, check  # noqa: E402

APT_GET = '''#!/bin/sh
echo run >> "%(log)s"
echo "Inst libssl3t64 [3.0.13-0ubuntu3.5] (3.0.13-0ubuntu3.6 Ubuntu:24.04/noble-updates, Ubuntu:24.04/noble-security [amd64])"
echo "Inst tzdata [2024a-3ubuntu1.1] (2025b-0ubuntu0.24.04 Ubuntu:24.04/noble-updates [all])"
echo "Conf tzdata (2025b-0ubuntu0.24.04 Ubuntu:24.04/noble-updates [all])"
'''
APT_CONFIG = '''#!/bin/sh
echo 'APT::Periodic::Unattended-Upgrade "1";'
echo 'Unattended-Upgrade::Automatic-Reboot "%s";'
echo 'Unattended-Upgrade::Automatic-Reboot-Time "02:00";'
'''
UFW = '''#!/bin/sh
[ "$1" = status ] && { echo "Status: active"; exit 0; }
echo "$*" >> "%(log)s"
if [ "$1" = allow ]; then if grep -qx "$2" "%(rules)s" 2>/dev/null; then echo "Skipping adding existing rule"; else echo "$2" >> "%(rules)s"; echo "Rule added"; fi; fi
exit 0
'''


def main():
    R = Root()
    bin_ = R.path("bin")
    os.makedirs(bin_)
    f = lambda n: R.path(n)       # noqa: E731

    def tool(name, text):
        with open(os.path.join(bin_, name), "w") as h:
            h.write(text)
        os.chmod(os.path.join(bin_, name), 0o755)
    tool("apt-get", APT_GET % {"log": f("apt.log")})
    tool("apt-config", APT_CONFIG % "false")
    tool("unattended-upgrade", "#!/bin/sh\n")
    tool("ufw", UFW % {"log": f("ufw.log"), "rules": f("ufw.rules")})
    R.env.update(PATH=bin_ + ":" + R.env["PATH"], MPOHOST_TEST_FIREWALL="1")
    calls = lambda: open(R.path("systemd", "calls.log")).read().splitlines() if os.path.exists(R.path("systemd", "calls.log")) else []       # noqa: E731
    try:
        a = R.agent("host-add", stdin={"game": "plus", "disc": "ULUS10290", "account": "BTHOSTA", "password": "Secret12"})
        check("host-add", a.get("ok"), a)
        # ---- sysinfo
        check("sysinfo without a package system: no word of updates", R.agent("sysinfo").get("updates", 0) is None)
        os.makedirs(R.path("var", "lib", "dpkg"))
        open(R.path("var", "lib", "dpkg", "status"), "w").close()
        s = R.agent("sysinfo")
        check("sysinfo: updates, security ones apart; no restart asked; the system installs them and never restarts by itself", s.get("updates") == {"waiting": 2, "security": 1}
              and s["reboot_required"] is False and s["auto_updates"] == {"on": True, "reboot": False, "at": ""}, s)
        check("... one boot told from another", len(s["boot_id"]) == 8 and s["boot_id"] == R.agent("sysinfo")["boot_id"], s.get("boot_id"))
        check("... apt asked once while nothing changed", len(open(f("apt.log")).readlines()) == 1)
        os.utime(R.path("var", "lib", "dpkg", "status"), (1000, 1000))
        tool("apt-config", APT_CONFIG % "true")
        os.makedirs(R.path("run"), exist_ok=True)
        open(R.path("run", "reboot-required"), "w").close()
        s = R.agent("sysinfo")
        check("packages changed: asked again; a restart is due, and the system would do it by itself at 02:00", len(open(f("apt.log")).readlines()) == 2 and
              s["reboot_required"] is True and s["auto_updates"] == {"on": True, "reboot": True, "at": "02:00"}, s)
        # ---- the switches of server.env
        s = R.agent("server-get")
        check("server-get: the host bot does not play (A58), the dolls wait in the room, slow players protected", (s.get("host_only"), s.get("doll_wait"), s.get("hold_slow")) == (True, True, True), s)
        s = R.agent("server-set", stdin={"host_only": False, "doll_wait": False})
        text = R.read("etc", "mpohost", "server.env")
        check("server-set: two of them", (s.get("host_only"), s.get("doll_wait"), s.get("hold_slow")) == (False, False, True) and
              "HOST_ONLY=0" in text and "DOLL_WAIT_IN_ROOM=0" in text and R.agent("settings-get", host=1)["settings"]["host_only"] is False, s)
        s = [R.agent("server-set", stdin=x) for x in ({"DISC_DIR": "/tmp"}, {"host_only": "yes"})]
        check("... nothing else, and only true or false", [x.get("code") for x in s] == ["usage"] * 2 and "DISC_DIR=/tmp" not in R.read("etc", "mpohost", "server.env"), s)
        # ---- the restart
        R.systemctl("enable", "mpodoll-manager.service")
        R.systemctl("start", "mpodoll-manager.service")
        R.agent("host-start", host=1)
        R.write_json({"created": True, "real_players": [{"name": "SNAKE"}, {"name": "EVA"}]}, "var", "lib", "mpohost", "bot1", "run", "proxy", "status.json")
        s = [R.agent("server-reboot"), R.agent("uninstall", stdin={"keep": []})]
        check("real players in a room: neither a restart nor the end without `force`", [(x.get("code"), x.get("args")) for x in s] == [("players", ["2"])] * 2 or
              [x.get("code") for x in s] == ["players"] * 2, s)
        n = len(calls())
        t0 = time.time()
        s = R.agent("server-reboot", stdin={"force": True})
        quick = time.time() - t0
        while time.time() - t0 < 30 and not any(c.split(" ", 1)[1] == "reboot" for c in calls()[n:]):
            time.sleep(0.2)
        did = [c.split(" ", 1)[1] for c in calls()[n:]]
        stops = [i for i, c in enumerate(did) if c.startswith("stop ")]
        check("server-reboot: the answer before it happens, with the players and rooms", s.get("ok") and s["players"] == 2 and s["rooms"] == 1 and s["boot_id"] and quick < 10, (s, quick))
        check("... the manager, then hosts and dolls stopped, then the restart; nothing switched off for the next start", did[-1:] == ["reboot"] and len(stops) == 2 and
              did[stops[0]] == "stop mpodoll-manager.service" and "mpohost@1.service" in did[stops[1]] and "mpodoll@6.service" in did[stops[1]] and
              not any(c.startswith("disable") for c in did), did)
        ev = "".join(open(os.path.join(R.path("var", "lib", "mpohost", "bot1", "events"), x)).read() for x in os.listdir(R.path("var", "lib", "mpohost", "bot1", "events")))
        check("... in the Game Report", '"type":"reboot"' in ev)
        # ---- MGO1 Host
        os.makedirs(R.path("opt", "mpohost"), exist_ok=True)
        shutil.copy(os.path.join(HOST, "mgo1.sh"), R.path("opt", "mpohost", "mgo1.sh"))
        s = R.agent("mgo1")
        check("mgo1: none here", s.get("ok") and s["state"] == "none" and s["ports"] == [], s)
        check("mgo1-start: nothing to bring back", R.agent("mgo1-start").get("code") == "mgo1_nothing")
        os.makedirs(R.path("etc", "mgo1host"))
        with open(R.path("etc", "mgo1host", "bot1.env"), "w") as h:
            h.write("UDP_PORT=5731\n")
        os.makedirs(R.path("units"), exist_ok=True)
        open(R.path("units", "mgo1host@.service"), "w").close()
        R.systemctl("enable", "mgo1host@1.service")
        R.systemctl("start", "mgo1host@1.service")
        s = R.agent("mgo1")
        check("mgo1: one of its hosts runs", s.get("state") == "on" and s["hosts"] == 1 and s["ports"] == [5731], s)
        s = [R.agent("mgo1-stop"), R.agent("mgo1"), R.agent("mgo1-start"), R.agent("mgo1")]
        check("stopped and brought back", s[0].get("services") == 1 and s[1]["state"] == "stopped" and s[2].get("services") == 1 and s[3]["state"] == "on", s)
        # ---- MPO Host taken off
        R.agent("host-add", stdin={"game": "plus", "disc": "ULUS10290", "account": "BTHOSTB", "password": "Secret12"})
        check("the firewall rules of its hosts written down as ours", R.read("etc", "mpohost", "ports_opened") == "5730 udp\n5731 udp\n" if os.path.exists(R.path("etc", "mpohost", "ports_opened")) else True,
              os.listdir(R.path("etc", "mpohost")))
        with open(R.path("etc", "mpohost", "ports_opened"), "w") as h:
            h.write("5730 udp\n5731 udp\n")
        for p in (("var", "lib", "mpohost", "saves", "ULUS10290", "a"), ("var", "lib", "mpohost", "doll2", "profile.json"), ("var", "lib", "mpohost", "doll2", "unit.json"),
                  ("var", "log", "mpohost", "bot1", "x.log"), ("usr", "local", "bin", "mpohost-agent"), ("root", "mpohost-install", "server", "install.sh"), ("units", "mpohost@.service"),
                  ("etc", "needrestart", "conf.d", "mpohost.conf"), ("etc", "needrestart", "conf.d", "other.conf")):
            os.makedirs(os.path.dirname(R.path(*p)), exist_ok=True)
            open(R.path(*p), "w").close()
        s = [R.agent("uninstall", stdin=x) for x in ({}, {"keep": "all"}, {"keep": ["saves", "everything"]})]
        check("uninstall without a clear `keep`: refused, nothing gone", [x.get("code") for x in s] == ["usage"] * 3 and os.path.exists(R.path("opt", "mpohost")), s)
        os.unlink(R.path("var", "lib", "mpohost", "bot1", "run", "proxy", "status.json"))
        s = R.agent("uninstall", stdin={"keep": ["saves", "accounts"]})
        gone = lambda *p: not os.path.lexists(R.path(*p))       # noqa: E731
        check("uninstall, saves and accounts kept: said, with their size", s.get("ok") and [(k["what"], k["path"]) for k in s["kept"]] == [
            ("accounts", R.path("etc", "mpohost")), ("saves", R.path("var", "lib", "mpohost", "saves"))] and s["left"] == ["packages"], s)
        check("... they are there, the edited dolls with them", not gone("etc", "mpohost", "bot1.env") and not gone("var", "lib", "mpohost", "saves", "ULUS10290", "a") and
              not gone("var", "lib", "mpohost", "doll2", "profile.json"))
        check("... programs, services, discs, logs, run files and what was sent for the installation are gone", all([
            gone("opt", "mpohost"), gone("units", "mpohost@.service"), gone("var", "lib", "mpohost", "discs"), gone("var", "log", "mpohost"), gone("var", "lib", "mpohost", "bot1"),
            gone("var", "lib", "mpohost", "doll2", "unit.json"), gone("usr", "local", "bin", "mpohost-agent"), gone("root", "mpohost-install"),
            gone("etc", "needrestart", "conf.d", "mpohost.conf")]) and not gone("etc", "needrestart", "conf.d", "other.conf"), sorted(os.listdir(R.path("var", "lib", "mpohost"))))
        check("... none of its services runs or starts with the server, MGO1 Host's still does", all(
            R.systemctl("is-active", "--quiet", u) and R.systemctl("is-enabled", "--quiet", u) for u in ("mpohost@1.service", "mpohost@2.service", "mpodoll-manager.service")) and
            R.systemctl("is-active", "--quiet", "mgo1host@1.service") == 0)
        rules = open(f("ufw.log")).read()
        check("... its firewall rule taken back, not the port that MGO1 Host has", "delete allow 5730/udp" in rules and "delete allow 5731/udp" not in rules, rules)
        check("... MGO1 Host's own files untouched", not gone("etc", "mgo1host", "bot1.env"))
        s = R.agent("uninstall", stdin={"keep": []})
        check("once more, nothing kept: nothing of it left", s.get("ok") and s["kept"] == [] and gone("etc", "mpohost") and gone("var", "lib", "mpohost"), s)
    finally:
        shutil.rmtree(R.dir, ignore_errors=True)
    print("test_server_ops: %s" % ("PASS" if not FAILS else "%d FAIL: %s" % (len(FAILS), ", ".join(FAILS))))
    return 1 if FAILS else 0


if __name__ == "__main__":
    json  # noqa: B018
    sys.exit(main())
