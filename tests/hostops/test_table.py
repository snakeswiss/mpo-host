#!/usr/bin/env python3
"""The server's tables against the program's and the brain's (no drift):
  - mpohostlib/table.py RULES and MAPS equal panel/src/rules.cpp kRules and kMaps (ids, stages, names, games bits);
  - the rows the server reads are settings_table.py's (45 for MPO+, 38 for MPO, the texts and the preset included);
  - the way of hosts and dolls into the room (mpohostlib/scenario.py): the title's and LOAD GAME's presses are those of the test
    agent's rooms on every disc, the rows set by presses are right;
  - the masks: an account id masked as a word, a password anywhere, case ignored.
    python3 tests/hostops/test_table.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import HOST, REPO, check, done  # noqa: E402

sys.path.insert(0, HOST)
from mpohostlib import gamefile as G  # noqa: E402
from mpohostlib import mask as M  # noqa: E402
from mpohostlib import scenario as SC  # noqa: E402
from mpohostlib import table as T  # noqa: E402


def cpp_tables():
    src = open(os.path.join(REPO, "panel", "src", "rules.cpp")).read()
    rules = re.findall(r'\{(\d+), "(\w+)", "r_\w+", "r_\w+", (true|false), (true|false), (\d+)\}', src)
    maps = re.findall(r'\{(0x[0-9A-Fa-f]+|\d+), (0x[0-9A-Fa-f]+|\d+), "([\w]+)", "([^"]+)", ([0-9 |]+), (true|false), (true|false)\}', src)
    return ([(int(a), b, c == "true", d == "true", int(e)) for a, b, c, d, e in rules],
            [(int(a, 0), s, n, eval(g), c == "true") for a, _, s, n, g, c, _f in maps])


def main():
    rules, maps = cpp_tables()
    check("rules.cpp kRules read (6)", len(rules) == 6, rules)
    check("RULES equal rules.cpp kRules", [(r["id"], r["prefix"], r["teams"], r["dolls"], r["games"]) for r in T.RULES] == rules,
          ([(r["id"], r["prefix"], r["teams"], r["dolls"], r["games"]) for r in T.RULES], rules))
    check("rules.cpp kMaps read (30)", len(maps) == 30, len(maps))
    mine = [(m["id"], m["stage"], m["name"], m["games"], m["custom"]) for m in T.MAPS]
    check("MAPS equal rules.cpp kMaps", mine == maps, [x for x in zip(mine, maps) if x[0] != x[1]][:3])
    plus = [r["key"] for r in T.rows_for("plus")]
    mpo = [r["key"] for r in T.rows_for("mpo")]
    check("settings_table.py: 45 MPO+ rows (41 Host Info rows + 3 texts + the preset)", len(plus) == 45, len(plus))
    check("settings_table.py: 33 MPO rows (29 Host Info rows + 3 texts + the preset)", len(mpo) == 33, len(mpo))
    check("no LOCK-ON row (not in the games' text)", not any("lock" in k for k in plus + mpo))
    # the way into the room: the title's and LOAD GAME's presses are the ones the test part's rooms were made with, on every disc; the rest
    # is the brain's, by the screens (brain/lobbyway.py)
    sys.path.insert(0, os.path.join(REPO, "tools", "test"))
    try:
        import scenario as TS                    # (the rooms' own test stand: not in every copy of the repository)
    except ImportError:
        TS = None
    from types import SimpleNamespace
    from brain.mpo_brain import MpoBrain
    act = lambda inputs: [(x["t"], x.get("press"), tuple(x.get("seq", ())), x.get("gap")) for x in inputs]      # noqa: E731
    for disc, (game, region) in sorted(T.DISCS.items()) if TS else ():
        s = G.defaults("mpo" if game == "mpo" else "plus")
        want = TS.base("", disc)
        for what, sc in (("host", SC.host_scenario(s, disc)[0]), ("doll", SC.doll_scenario(disc, "/x/mirror.json"))):
            check("%s, a %s: LOAD GAME as in the rooms the test part made, then by the screens" % (disc, what), act(sc["inputs"]) == act([x for x in want["inputs"] if x["t"] < 60]) and
                  sc["gated_from"] == want["gated_from"] and sc["pace"] == want["pace"] and sc["disc"] == disc and len(sc["gated"]) == 1 and sc["gated"][0]["press"] == "" and
                  sc["way"] == ({"goal": "host"} if what == "host" else {"goal": "join", "require_file": "/x/mirror.json"}), sc)
            # and once the way is done the brain takes its menus for finished: then it plays (runs f_plus1, f_mpo2: it never did)
            state = {"i": len(sc["gated"])}
            check("%s, a %s: the brain plays once the way is done" % (disc, what), MpoBrain._script_done(
                SimpleNamespace(script=SimpleNamespace(gated=sc["gated"], gate_state=state))) is True)
    # the lobby's settings carry every row but CHAT ROOM's round time (MPO+): that one by presses
    s = G.defaults("plus")
    s["values"].update(max_players=4, vs_rating=1, dm_time=7)
    p, ps = SC.host_scenario(s, "ULUS10290")[0]["mpohost_plan"], G.proxy_settings(s, False)
    check("max players 4, VS RATING -1000: in the lobby's settings, no press; a round time of 7 reported as no menu value", p["presses"] == [] and
          ps["rows"] is True and ps["common"]["maxPlayers"] == 4 and ps["vsRating"] == "-1000" and p["not_menu"] == ["dm_time"], (p, ps))
    s["values"]["chat_time"] = 15
    p = SC.plan(s)
    check("CHAT ROOM row 29 RIGHT 1 (10 -> 15)", [(x["row"], x["press"], x["count"]) for x in p["presses"]] == [(29, "RIGHT", 1)], p)
    s = G.defaults("mpo")
    s["values"]["max_players"] = 3
    check("MPO: no press at all", SC.plan(s)["presses"] == [] and G.proxy_settings(s, False)["common"]["maxPlayers"] == 3 and G.proxy_settings(s)["common"]["maxPlayers"] == 4, SC.plan(s))
    ps = G.proxy_settings(dict(G.defaults("plus"), name="Fox room", comment="have fun"))
    check("the lobby's settings: name and comment in uppercase ASCII, the file's rotation kept",
          ps["name"] == "FOX ROOM" and ps["comment"] == "HAVE FUN" and ps["games"][:3] == [[1, 1], [3, 2], [1, 5]], ps)
    # masks
    sec = (["BTHOSTA"], ["Pa55word", "ROOMPW"])
    t = M.redact("login BTHOSTA bthosta pa55WORD xBTHOSTA BTHOSTA_2 room roompw.", sec)
    check("mask: id as a word, passwords anywhere, case ignored", t == "login *** *** *** xBTHOSTA BTHOSTA_2 room ***.", t)
    t = M.redact('lock K4, "K4" and k4, not XK4X; level 4', ([], ["K4"]))
    check("mask: a password of two signs where it stands alone", t == 'lock ***, "***" and k4, not XK4X; level 4', t)
    return done("test_table")


if __name__ == "__main__":
    sys.exit(main())
