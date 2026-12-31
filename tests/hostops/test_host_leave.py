#!/usr/bin/env python3
"""The host bot's own leave off line (mpohost-run host_leaves): a host stopped with real players in its room is told to
leave (END BATTLE), its game stopped once the room is gone, or at the limit (a forced leave); at once with no real player,
no room, or a limit of 0. The lobby proxy's status is written by the test, the game is a stand-in process.
    python3 tests/hostops/test_host_leave.py
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import HOST, Root, check, done  # noqa: E402

R = Root("hostleave_")
os.environ.update(R.env)
sys.path.insert(0, HOST)
from mpohostlib import paths as P  # noqa: E402

loader = importlib.machinery.SourceFileLoader("mpohost_run", os.path.join(HOST, "mpohost-run"))
spec = importlib.util.spec_from_loader("mpohost_run", loader)
MR = importlib.util.module_from_spec(spec)
loader.exec_module(MR)


class Say:
    def __init__(self):
        self.lines = []

    def say(self, text, level="I"):
        self.lines.append((level, text))


def proxy(created, real):
    R.write_json({"created": created, "real_players": {str(100 + i): {"team": 0} for i in range(real)}},
                 "var", "lib", "mpohost", "bot1", "run", "proxy", "status.json")


def order():
    p = os.path.join(P.host_inst(1), "command")
    return open(p).read() if os.path.exists(p) else ""


def leave(limit, created=True, real=1, room_gone_after=None, game_ends_after=None):
    os.makedirs(P.host_inst(1), exist_ok=True)
    if os.path.exists(os.path.join(P.host_inst(1), "command")):
        os.unlink(os.path.join(P.host_inst(1), "command"))
    proxy(created, real)
    game = subprocess.Popen(["sleep", str(game_ends_after or 30)])
    if room_gone_after is not None:
        threading.Timer(room_gone_after, lambda: proxy(False, 0)).start()
    say, t0 = Say(), time.monotonic()
    r = MR.host_leaves(say, 1, game, limit)
    took = time.monotonic() - t0
    game.kill()
    game.wait()
    return r, took, order(), say.lines


def main():
    try:
        r, took, cmd, said = leave(10, room_gone_after=1.0)
        check("real player in the room: told to leave; done as soon as the room is gone", r == "left" and cmd == "leave\n" and
              0.9 <= took < 3, (r, took, cmd, said))
        r, took, cmd, said = leave(10, game_ends_after=1)
        check("its game ended by itself: done", r == "left" and took < 3, (r, took))
        r, took, cmd, said = leave(2)
        check("still in the room at the limit: a forced leave, said as a warning", r == "forced" and 1.9 <= took < 4 and
              said[-1][0] == "W" and "forced leave" in said[-1][1], (r, took, said))
        for what, kw in (("no real player", dict(limit=10, real=0)), ("no room", dict(limit=10, created=False)), ("limit 0", dict(limit=0))):
            r, took, cmd, said = leave(**kw)
            check("%s: nothing waits, no order" % what, r == "" and took < 0.5 and cmd == "", (r, took, cmd))
        evs = [json.loads(x) for f in os.listdir(P.bot_events(1)) for x in open(os.path.join(P.bot_events(1), f))]
        check("the Game Report: host_leave left, left, forced", [e["a"] for e in evs if e["type"] == "host_leave"] ==
              ["left", "left", "forced"], evs)
        unit = open(os.path.join(HOST, "mpohost@.service")).read()
        check("mpohost@.service: the stop goes to mpohost.sh alone (KillMode=mixed), with time for the limit",
              "KillMode=mixed" in unit and "TimeoutStopSec=60" in unit)
    finally:
        R.close()
    return done("test_host_leave")


if __name__ == "__main__":
    sys.exit(main())
