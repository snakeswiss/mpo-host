#!/usr/bin/env python3
"""mpohostlib/capacity.py: how many members a server may run, and a member's game clock against the real clock: a steady room, one
that loses 5 or 10 % all the time, a map load of 9 s, a restart, a set clock.

  python3 -B tests/hostops/test_capacity.py"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "host"))
os.environ["MPOHOST_ROOT"] = tempfile.mkdtemp(prefix="cap_")
from mpohostlib import capacity as K  # noqa: E402

FAILS = []


def check(what, cond, detail=""):
    print(("ok    " if cond else "FAIL  ") + what + ("" if cond else "  (%s)" % str(detail)[:400]), flush=True)
    if not cond:
        FAILS.append(what)


def most(cores, gb, measured=None, **srv):
    return K.budget(srv, 0, cores, gb * 1024, measured or 0)


def play(speeds, t=1000.0, g=0.0, cost=0.14, p=None, name="1 host"):
    """The pace after these seconds of play, one speed a second, looked at every 2 s."""
    p = p or K.Pace()
    c = 0.0
    for i, v in enumerate(speeds):
        t, g, c = t + 1, g + v, c + v * cost
        if i % 2:
            p.add(name, t, g, c)
    return p


def main():
    b = most(2, 4)
    check("2 cores, 4 GB: 8 members, by the cores (memory 17)", (b["members_max"], b["cpu_max"], b["mem_max"]) == (8, 8, 17), b)
    check("4 cores, 8 GB: 16", most(4, 8)["members_max"] == 16, most(4, 8))
    b = most(4, 2)
    check("4 cores, 2 GB: the memory counts, 7", b["members_max"] == 7 and "memory" in K.full_why(b), b)
    check("1 core, 1 GB: 2, a host and one doll", most(1, 1)["members_max"] == 2, most(1, 1))
    check("a server whose members cost 17.5 % of a core: still 8 on 2 cores; 20 %: 7; 30 %: 4", [most(2, 4, x)["members_max"] for x in (17.5, 20.0, 30.0)] == [8, 7, 4], most(2, 4, 20.0))
    check("... a cheap member (8 %) does not raise the plan", most(2, 4, 8.0)["members_max"] == 8)
    b = most(2, 4, MEMBERS_MAX="12")
    check("the owner's 12 on 2 cores counts, the plan stays 8", b["members_max"] == 12 and b["plan"] == 8 and "owner" in K.full_why(b), b)
    check("... never over the memory", most(2, 4, MEMBERS_MAX="40")["members_max"] == 17)
    check("nonsense in server.env: the default", most(2, 4, MEMBERS_PER_CORE="many", MEMBERS_MAX="x")["members_max"] == 8)

    r = play([1.0] * 120).ratio("1 host")
    check("a steady room: 1.0", r == 1.0, r)
    r = play([1.0] * 40).ratio("1 host")
    check("40 s seen: no word yet", r is None, r)
    r = play([1.0] * 60 + [0.0] * 9 + [1.0] * 40).ratio("1 host")
    check("a map load of 9 s is not slowness", r >= K.GOOD, r)
    r = play([0.90] * 120).ratio("1 host")
    check("10 % lost all the time: said", r is not None and abs(r - 0.90) < 0.01 and r < K.SLOW, r)
    r = play([1.0, 1.0, 0.7, 1.0, 0.9, 0.8] * 20).ratio("1 host")
    check("an uneven room of 0.90 on average: said", r < K.SLOW, r)
    r = play([1.0, 0.98, 1.0, 1.01] * 30).ratio("1 host")
    check("small unevenness: not said", r >= K.GOOD, r)
    p = play([1.0] * 100)
    p.add("1 host", 1200.0, 3.0, 0.1)          # a new game: its clock began again
    check("a restarted game begins anew", p.ratio("1 host") is None)
    p = play([1.0] * 100)
    p.add("1 host", 500.0, 101.0, 14.2)         # the server's clock set back
    check("a clock set back begins anew", p.ratio("1 host") is None)
    p = play([1.0] * 100)
    p.add("1 host", 1101.0, 101.0, 14.2, playing=False)
    check("nobody plays: no word", p.ratio("1 host") is None)

    p = play([0.8] * 700, cost=0.18)
    c = p.note(500)
    check("the cost of a game second, also in a room that is too slow", c is not None and abs(c - 18.0) < 0.3, c)
    check("... and begins anew", p.note(500) is None)
    check("dolls to take out: 8 members at 0.90: 1; at 0.80: 2; one doll there: 1; none there: 0",
          [K.take_out(8, 0.90, 5), K.take_out(8, 0.80, 5), K.take_out(8, 0.5, 1), K.take_out(8, 0.5, 0)] == [1, 2, 1, 0])
    print("test_capacity: %s" % ("PASS" if not FAILS else "%d FAIL" % len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
