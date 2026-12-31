#!/usr/bin/env python3
"""The room against the game file, and the host's port, off line (mpohost-run check_room, watch_host, port_ask, port_shut,
port_step; the agent's host states). The lobby proxy's status and the port check's answers are written by the test.
  - a room made without its password, or with another mode or maximum: closed at once, also with a real player in it, also
    before the lobby lists it; the third in a row leaves the host to its owner. Another row: closed twice while nobody is
    in, then kept. No answer about the settings: a password counts as missing. Never a value in a log or report.
  - a closed port: no game is started; the owner's own firewall opened when it is the cause.
    python3 tests/hostops/test_room_check.py
"""
import glob
import importlib.machinery
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import HOST, Root, check, done  # noqa: E402

R = Root("roomcheck_")
os.environ.update(R.env)
sys.path.insert(0, HOST)
from mpohostlib import config as C  # noqa: E402
from mpohostlib import paths as P  # noqa: E402

loader = importlib.machinery.SourceFileLoader("mpohost_run", os.path.join(HOST, "mpohost-run"))
spec = importlib.util.spec_from_loader("mpohost_run", loader)
MR = importlib.util.module_from_spec(spec)
loader.exec_module(MR)
PLAN = {"not_menu": ["tdm_time"], "not_applied": []}
SECRET = "Pw7xQ"


def status(**kw):
    R.write_json(dict({"created": True, "room_name": "ROOM", "real_players": {}, "settings_ok": True, "differ": [],
                       "not_compared": ["chat_time"]}, **kw), "var", "lib", "mpohost", "bot1", "run", "proxy", "status.json")


def look(**kw):
    status(**kw)
    MR.WHY["reason"] = ""
    return MR.check_room(RUN, 1, C.proxy_status(1), PLAN), MR.WHY["reason"]


def owner(state="activating"):
    """The state the program shows (the agent's host_state) with the host's service ended or waiting."""
    if state == "failed":
        R.systemctl("stop", "mpohost@1.service")
    return next(h for h in R.agent("hosts")["hosts"] if h["id"] == 1)


def fresh(keep_port=False):
    """Nothing left of earlier ends; keep_port: a later start, the port's last answer known but older than a minute."""
    if keep_port:
        d = json.load(open(MR.port_file(1)))
        R.write_json(dict(d, t=d["t"] - 3600), "var", "lib", "mpohost", "bot1", "port.json")
        return
    for f in ("settings_wrong.json", "last_end.json", "port.json", "login_refused.json"):
        if os.path.exists(os.path.join(P.bot_state(1), f)):
            os.unlink(os.path.join(P.bot_state(1), f))


def port(answers, code_run=None):
    """port_shut with the port check's answers given one after the other: (code, reason, what was asked)."""
    asked = []

    def run(argv, **kw):
        asked.append(argv)
        a = dict({"port": 5730, "where": None, "nat": False, "public": ["203.0.113.9", 5730], "t": int(time.time())}, **answers[min(len(asked), len(answers)) - 1])
        return subprocess.CompletedProcess(argv, 0, json.dumps(a) + "\n", "")
    real, MR.subprocess.run = MR.subprocess.run, run
    MR.WHY["reason"] = ""
    try:
        srv = C.server()
        if code_run == "root":
            MR.port_step(1)
        return MR.port_shut(RUN, 1, srv, 5730, C.network(srv)), MR.WHY["reason"], asked
    finally:
        MR.subprocess.run = real


GATE = [False]                      # whether the lobby's gate answers: never the real one


def main():
    global RUN
    MR.gate_answers = lambda net: GATE[0]
    try:
        R.agent("host-add", stdin={"game": "plus", "disc": "ULUS10290", "account": "BTHOSTA", "password": "Secret12"})
        R.agent("settings-set", host=1, stdin={"settings": {"password": SECRET}})
        RUN = MR.Run("bot1", (["BTHOSTA"], ["Secret12", SECRET]))
        RUN.said = []
        say = RUN.say
        RUN.say = lambda text, level="I": (RUN.said.append((level, text)), say(text, level))

        check("the room as asked: it stays", look() == (None, ""), RUN.said[-1:])
        got = [look(settings_ok=False, differ=["password"]) for _ in range(3)]
        check("no password: closed, closed, then the host waits for its owner", got == [
            (7, "@st_settings|password"), (7, "@st_settings|password"), (8, "@st_settings_stop|password")], got)
        check("a real player in it changes nothing", look(settings_ok=False, differ=["max_players", "ff"], real_players={"101": {}})[0] == 8)
        MR.ended(1, 8)
        R.systemctl("enable", "mpohost@1.service")
        e = owner("failed")
        check("the program shows it: offline, the rows", (e["state"], e["reason"]) == ("offline", "@st_settings_stop|max_players,ff"), e)
        R.agent("host-start", host=1)
        check("the owner's start: the count begins again", look(settings_ok=False, differ=["mode"]) == (7, "@st_settings|mode"))
        fresh()
        got = [look(settings_ok=False, differ=["dm_time"])[0] for _ in range(4)]
        check("another row: closed twice while nobody is in, then kept", got == [7, 7, None, None], got)
        fresh()
        check("another row with a real player in: kept", look(settings_ok=False, differ=["ff"], real_players={"101": {}})[0] is None)
        fresh()
        check("a value the game's menu does not offer is no fault", look(settings_ok=False, differ=["tdm_time"]) == (None, ""))
        check("no answer about the settings: the password counts as missing", look(settings_ok=None)[0] == 7)
        fresh()
        text = "".join(open(f).read() for f in glob.glob(R.path("var", "log", "mpohost", "*", "*")) + glob.glob(P.bot_events(1) + "/*"))
        check("logs, reports and events: rows, never the password", "password" in text and SECRET not in text and SECRET.upper() not in text)

        # the host's watch: closed before the lobby lists the room, and the new look at a second room
        status(created=False, settings_ok=False, differ=["password"])
        game = subprocess.Popen(["sleep", "30"])
        t0 = time.monotonic()
        code = MR.watch_host(RUN, 1, game, game, C.server(), PLAN)
        check("watch: the wrong room ends its host at once, before it is listed", code == 7 and time.monotonic() - t0 < 1, code)
        game.kill()
        game.wait()
        fresh()

        # ---- the log-in refused
        def watch(game=("sleep", "30"), **kw):
            status(**dict({"created": False, "settings_ok": None}, **kw))
            MR.WHY["reason"] = ""
            game = subprocess.Popen(list(game))
            idle = subprocess.Popen(["sleep", "30"])
            try:
                t0 = time.monotonic()
                return MR.watch_host(RUN, 1, game, idle, C.server(), PLAN), MR.WHY["reason"], time.monotonic() - t0 < 1
            finally:
                for p in (game, idle):
                    p.kill()
                    p.wait()
        got = [watch(login_refused="c0ffee01") for _ in range(3)]
        check("log-in refused: said and ended at once, twice again, then the owner's turn", got == [
            (10, "@st_login|c0ffee01", True), (10, "@st_login|c0ffee01", True), (8, "@st_login|c0ffee01", True)], got)
        R.agent("account-set", host=1, stdin={"account": "BTHOSTA", "password": "Secret13"})
        got = [watch(login_refused="c0ffee02")[0] for _ in range(2)]
        check("the account given again: counted afresh; a banned one stops at the second", got == [10, 8], got)
        fresh()
        got = [watch(("sh", "-c", "exit %d" % rc), created=True, settings_ok=True)[0] for rc in (6, 3, 5, 11)]
        check("its brain's exit 6 (no room any more) is a lost room, not a crash; its 11 (the game's P519) a closed port", got == [2, 4, 70, 9], got)
        # the custom maps a room had to leave out came while it ran: a new room, once nobody is in it
        R.write_json(9, "var", "lib", "mpohost", "bot1", "run", "maps_ready")
        was, MR.MAPS_EMPTY_S = MR.MAPS_EMPTY_S, 1.5
        got = [watch(("sleep", "5"), created=True, settings_ok=True, **kw)[0] for kw in ({}, {"real_players": {"101": {}}}, {"entering": {"101": 1}})]
        check("the maps left out are here: a new room when no player is in it", got == [5, 0, 0], got)
        MR.MAPS_EMPTY_S = was
        os.unlink(R.path("var", "lib", "mpohost", "bot1", "run", "maps_ready"))
        got = []
        for w in ({"why": "save"}, {"why": "login", "error": "P816", "server": "C0FFEE01"}, {"why": "lobby"}, {}):
            R.write_json({"brain": {"exit_why": "x", "start": dict(w, code="failed", words="no room: a test")}}, "var", "lib", "mpohost", "bot1", "run", "host1", "status.json")
            got.append(watch(("sh", "-c", "exit 6"))[:2])
        check("its brain gave up on the way: a save with a page for its owner waits for him, a refused log-in is one, the rest is tried again",
              got == [(8, "@st_save_page"), (10, "@st_login|c0ffee01"), (3, ""), (3, "")], got)
        fresh()
        os.unlink(R.path("var", "lib", "mpohost", "bot1", "run", "host1", "status.json"))

        # ---- the end of a kick, from the host brain's own log
        bd = os.path.join(P.host_inst(1), "brain")
        os.makedirs(bd, exist_ok=True)
        tale = MR.KickTale(1)
        tale.look(RUN)
        with open(os.path.join(bd, "decisions.jsonl"), "w") as f:
            f.write('{"t":1.0,"events":[{"kind":"kick_start","name":"BADONE"}]}\n{"t":2.0,"events":[{"kind":"kick_voted_down","name":"BADONE"}]}\n{"t":3.0,"eve')
        tale.look(RUN)
        with open(os.path.join(bd, "decisions.jsonl"), "a") as f:
            f.write('nts":[{"kind":"kick_done","name":"BADONE","proof":"kill feed: ejected"}]}\n')
        tale.look(RUN)
        tale.look(RUN)
        evs = [json.loads(x) for f in os.listdir(P.bot_events(1)) for x in open(os.path.join(P.bot_events(1), f))]
        got = [(e["type"], e["a"], e["b"]) for e in evs if e["type"].startswith("kick")]
        check("a kick's end in the Game Report: voted down, then done; each once, a half line waited for", got == [
            ("kick_result", "BADONE", "voted_down"), ("kick", "BADONE", "")], got)

        # ---- the port
        c, why, asked = port([{"verdict": "open"}])
        check("port open: on, asked once", (c, why) == (None, "") and len(asked) == 1 and asked[0][-1] == "%s:%d" % (
            C.network(C.server())["stun"], C.network(C.server())["stun_port"]), (c, why, asked))
        c, why, asked = port([{"verdict": "closed"}])
        check("asked again within a minute: the same answer, nothing sent", c is None and asked == [])
        kept = open(MR.port_file(1)).read()
        check("the server's public address is not kept", "203.0.113.9" not in kept, kept)
        fresh()
        c, why, _ = port([{"verdict": "closed", "where": "provider"}])
        check("closed by the provider, never open before: no game, the owner's turn", (c, why) == (8, "@st_port_provider|5730"), (c, why))
        MR.ended(1, 8)
        e = owner("failed")
        check("the program shows it", (e["state"], e["reason"]) == ("offline", "@st_port_provider|5730"), e)
        fresh()
        c, why, _ = port([{"verdict": "no_answer"}])
        check("no answer at all: tried again by itself", (c, why) == (9, "@st_port_closed_na|5730"), (c, why))
        fresh()
        R.write_json({"port": 5730, "verdict": "open", "t": 1000, "opened": 1000}, "var", "lib", "mpohost", "bot1", "port.json")
        check("closed, but open on an earlier start: tried again by itself", port([{"verdict": "closed"}])[:2] == (9, "@st_port_closed|5730"))
        fresh()
        R.write_json({"port": 5730, "verdict": "open", "t": 1000, "opened": 1000}, "var", "lib", "mpohost", "bot1", "port.json")
        check("no answer, but open on an earlier start: SaveMGO is away", port([{"verdict": "no_answer", "where": "provider"}])[:2] == (9, "@st_no_lobby"))
        # ---- the STUN server is silent to this server, the lobby is not (SaveMGO's and Snake's server, 11/11): a second one
        def stuns():
            return [(e["a"], e["b"]) for f in sorted(os.listdir(P.bot_events(1))) for x in open(os.path.join(P.bot_events(1), f)) for e in [json.loads(x)] if e["type"] == "stun"]
        first, second, third = "stun.mgo2pc.com:3478", "stun.sipgate.net:3478", "stunserver2025.stunprotocol.org:3478"
        silent, half, one, good = {"verdict": "no_answer", "server": "silent"}, {"verdict": "unknown", "server": "half"}, {"verdict": "unknown", "server": "one_address"}, {"verdict": "open", "server": "ok"}
        kept = lambda k: json.load(open(MR.port_file(1)))[k]       # noqa: E731
        fresh()
        GATE[0] = True
        c, why, asked = port([silent, good])
        check("the first STUN server silent, the gate there: the second is asked, the host goes on and says so", c is None and [a[-1] for a in asked] == [first, second] and
              kept("stun2") == "stun.sipgate.net" and stuns() == [("second", "stun.sipgate.net")], (c, asked, stuns()))
        fresh(keep_port=True)
        c, why, asked = port([silent, good])
        check("... still silent at the next start: the second again, not said again", c is None and len(asked) == 2 and len(stuns()) == 1, (c, asked, stuns()))
        fresh(keep_port=True)
        c, why, asked = port([good])
        check("... the first answers again: back to it, and said", c is None and [a[-1] for a in asked] == [first] and kept("stun2") == "" and
              stuns()[-1] == ("first", "stun.mgo2pc.com"), (c, asked, stuns()))
        fresh()
        c, why, asked = port([half, one, good])
        check("the first half there, the second an ordinary server that proves nothing: the third", c is None and [a[-1] for a in asked] == [first, second, third] and
              kept("stun2") == "stunserver2025.stunprotocol.org", (c, asked))
        fresh(keep_port=True)
        d = json.load(open(MR.port_file(1)))
        R.write_json(dict(d, no_good={k: time.time() - 60 for k in d["no_good"]}), "var", "lib", "mpohost", "bot1", "port.json")
        c, why, asked = port([half, good])
        check("... a minute later the one that was no good is left alone", c is None and [a[-1] for a in asked] == [first, third], asked)
        fresh()
        c, why, asked = port([half, {"verdict": "closed", "where": "provider", "server": "ok"}])
        check("the second says that the port is closed: the owner's turn", (c, why) == (8, "@st_port_provider|5730"), (c, why))
        fresh()
        c, why, asked = port([silent, {"verdict": "unknown", "server": "ok"}])
        check("a second server of use that cannot say (the game passes with it): goes on with it", c is None and kept("stun2") == "stun.sipgate.net", (c, why))
        fresh()
        c, why, asked = port([silent, silent, one])
        check("none of use, the lobby there: the test is not possible, not \"closed\"; tried again by itself", (c, why, len(asked)) == (9, "@st_no_stun|5730", 3) and kept("stun2") == "", (c, why, asked))
        fresh(keep_port=True)
        d = json.load(open(MR.port_file(1)))
        R.write_json(dict(d, no_good={k: time.time() - 60 for k in d["no_good"]}), "var", "lib", "mpohost", "bot1", "port.json")
        c, why, asked = port([silent])
        check("... at the next tries only SaveMGO's is asked", (c, why, len(asked)) == (9, "@st_no_stun|5730", 1), (c, why, asked))
        fresh()
        c, why, asked = port([{"verdict": "no_answer", "where": "server", "server": None}])
        check("the answer came and this server's own firewall dropped it: the second is not asked", len(asked) == 1 and c == 9, asked)
        fresh()
        c, why, asked = port([one, good])
        check("the first answers from one address (the game gets in with it), the second says open: goes on with the first", c is None and len(asked) == 2 and kept("stun2") == "", (c, asked))
        fresh()
        c, why, asked = port([one, {"verdict": "closed", "where": "provider", "server": "ok"}])
        check("... the second says closed: nobody could join such a room, none is made", (c, why) == (8, "@st_port_provider|5730"), (c, why))
        fresh()
        c, why, asked = port([one, silent, half])
        check("... nobody can say: goes on as the game does", c is None and len(asked) == 3 and kept("no_test") == "", (c, asked))
        GATE[0] = False
        fresh()
        c, why, asked = port([silent])
        check("the gate silent, too: SaveMGO is away, no other is asked", (c, why, len(asked)) == (9, "@st_no_lobby", 1), (c, why, asked))
        # a server that went down hard leaves its room's state as it was: over at the next start, before anybody looks (run whole2)
        fresh()
        R.write_json({"created": True, "host_id": 1, "real_players": {"5": {"name": "OLD GUEST"}}}, "var", "lib", "mpohost", "bot1", "run", "proxy", "status.json")
        port([good], "root")
        px = json.load(open(R.path("var", "lib", "mpohost", "bot1", "run", "proxy", "status.json")))
        check("the last room's state is over at a start, its names kept", px["created"] is False and px["real_players"]["5"]["name"] == "OLD GUEST" and owner("active")["state"] != "online", px)
        check("servers of one's own: never the built-in second one", C.network(dict(C.server(), NETWORK_CUSTOM="1"))["stun2"] == "" and
              C.network(dict(C.server(), NETWORK_CUSTOM="1", STUN2_HOST="10.0.0.9"))["stun2"] == "10.0.0.9" and C.network(dict(C.server(), STUN2_HOST=""))["stun2"] == "")
        fresh()
        opened, MR.FW.open_port = [], lambda p: (opened.append(p), ("ufw", True))[1]
        c, why, asked = port([{"verdict": "closed", "where": "server"}, {"verdict": "open"}], "root")
        check("closed by the server's own firewall: opened there, asked again, on", c is None and opened == [5730] and len(asked) == 2, (c, opened, len(asked)))
        fresh()
        MR.PORT_FREE_S = 0
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", 0))
            name = MR.FW.holder(s.getsockname()[1])
            check("the program that has a port is named", name.endswith("(process %d)" % os.getpid()) and MR.FW.holder(1) == "", name)
        c, why, _ = port([{"verdict": "in_use"}], "root")
        check("in use: no game started, tried again by itself", (c, why) == (9, "@st_port_used|5730"), (c, why))
        MR.ended(1, 9)
        e = owner("failed")
        check("the program shows it", (e["state"], e["reason"]) == ("offline", "@st_port_used|5730"), e)
        MR.PORT_FREE_S = 5
        c, why, asked = port([{"verdict": "in_use"}, {"verdict": "open"}], "root")
        check("in use while the last game closes: waited for, then on", (c, why, len(asked)) == (None, "", 2), (c, why, asked))
        fresh()
        check("unknown: on", port([{"verdict": "unknown"}])[0] is None)
        R.systemctl("start", "mpohost@1.service")
        status(created=False, settings_ok=None)
        e = owner("")
        check("the program shows a port that could not be tested, while the host starts", (e["state"], e["reason"]) == (
            "starting", "@st_port_unknown|5730"), e)
        status(created=False, settings_ok=None, login_refused="c0ffee01")
        e = owner("")
        check("a refused log-in while its game still runs: said", (e["state"], e["reason"]) == ("starting", "@st_login|c0ffee01"), e)
        status(created=False, settings_ok=None, upstream_down=False, upstream_failures=2)
        e = owner("")
        check("SaveMGO answers again: no longer said", e["reason"] == "@st_port_unknown|5730", e)
        status(created=False, settings_ok=None, upstream_down=True)
        e = owner("")
        check("SaveMGO away while the host starts: said", (e["state"], e["reason"]) == ("starting", "@st_no_lobby"), e)
        got = []
        for kw in (dict(created=True), dict(created=True, settings_ok=False, differ=["password"]), dict(created=False)):
            status(**kw)
            got.append(R.agent("status", host=1).get("locked"))
        check("status: locked while the room asks its password, not when the password was lost or no room is there", got == [True, False, False], got)
        # the players' numbers: counted by the host's brain, or -1
        R.write_json({"state": "running", "brain": {"score": {"101": [10, 3, 27], "1862270977": [2, 5, 4]}}},
                     "var", "lib", "mpohost", "bot1", "run", "host1", "status.json")
        status(created=True, host_id=99, real_players={"101": {"team": 0, "name": "BIG BOSS"}, "102": {"team": 1, "name": None}},
               dolls={"0x6F000001": {"team": 1}})
        got = [(p["kind"], p["kills"], p["deaths"], p["points"]) for p in R.agent("status", host=1)["players"]]
        check("status: each player's kills, deaths and points where they were counted, else -1", got == [
            ("host", -1, -1, -1), ("real", 10, 3, 27), ("real", -1, -1, -1), ("doll", 2, 5, 4)], got)
        unit = open(os.path.join(HOST, "mpohost@.service")).read()
        check("mpohost@.service: asked as root before the start; not started again after 8", "ExecStartPre=-+/usr/bin/env python3 "
              "/opt/mpohost/mpohost-run port %i" in unit and "RestartPreventExitStatus=8" in unit)
    finally:
        R.close()
    return done("test_room_check")


if __name__ == "__main__":
    sys.exit(main())
