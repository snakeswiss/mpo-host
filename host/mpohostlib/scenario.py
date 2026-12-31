"""The way of a host and of a doll from their game's start into the room, for the brain (the project's notes), on every disc:

  boot        fixed presses at fixed seconds for the title and LOAD GAME (BOOT, by disc)
  from there  brain/lobbyway.py walks by the screens the game shows: nothing is counted and nothing is pressed on a time-out.
              A host makes its room, a doll joins its host's room from the list (the doll gate lists that room alone).

A room's settings reach the game through the lobby (the project's notes "Host settings"): the lobby proxy
puts the game file (gamefile.proxy_settings) into the lobby's answer, and CREATE
GAME opens on it: Basic Info shows the name and the comment, Rules and Map List the rotation, and CUSTOMIZE the Host Info
rows, MAX NUMBER OF PLAYERS and VS RATING LIMIT among them ("rows": true).
One row is set by presses, since the settings have no field for it: CHAT ROOM's round time
(MPO+; row 29 = DOWN presses from MODE, values wrap with LEFT / RIGHT).

A value the game's menu does not offer is shown as the menu's default instead;
 `plan` lists such values under `not_menu`."""
import json

from . import gamefile as G
from . import table as T

PRESET_NAMES = {0: "FIRST BATTLE", 1: "MOCK BATTLE", 2: "REAL BATTLE", 3: "CUSTOMIZE"}

CHAT_TIME_ROW = 29              # Host Info, DOWN presses from MODE; MPO+ only
# Round times the menus cycle through (RIGHT = next): 3, 5, 10, ... 90, eight values;
#  20 and 30.
ROUND_CYCLE = [3, 5, 10, 15, 20, 30, 60, 90]
CHAT_TIME_START = 10            # CHAT ROOM's round time under CUSTOMIZE (no field in the settings)
ROUND_KEYS = ("dm_time", "tdm_time", "cap_time", "tcap_time", "range_time", "chat_time")


def _at(t, press, note=""):
    return dict({"t": t, "press": press}, **({"note": note} if note else {}))


# The title and LOAD GAME, seconds of game time: the presses of the test part's rooms (tools/test/scenario.py).
# From the base menu on the brain goes by what it sees, whatever pages an owner's save brings; `gated_from` is
# only the latest moment for it to begin.
_PLUS = [_at(35.0, "START", "title"), _at(39.0, "DOWN"), _at(40.0, "CIRCLE", "LOAD GAME"), _at(44.0, "CIRCLE"), _at(47.0, "CROSS", "load completed")]
_MPO = [_at(40.0, "START", "title"), _at(46.2, "CIRCLE", "load game"), _at(49.4, "CIRCLE"), _at(55.6, "CROSS", "load completed")]
BOOT = {"ULUS10290": (_PLUS, 110), "ULES01003": (_PLUS, 110), "ULJM05261": (_PLUS, 110),
        "ULES00645": (_MPO, 121), "ULUS10202": (_MPO, 121), "ULJM05193": (_MPO, 121)}


def _cycle_presses(cycle, start, want):
    """(button, count) the shortest way from start to want on a wrapping list, or None when want is not on it."""
    if want not in cycle or start not in cycle:
        return None
    n = len(cycle)
    right = (cycle.index(want) - cycle.index(start)) % n
    return ("RIGHT", right) if right <= n - right else ("LEFT", n - right)


def presses(settings):
    """[(row, key, button, count)] for the Host Info row the way sets by presses; plus `unset` [keys]."""
    v = settings["values"]
    if settings["game"] != "plus" or "chat_time" not in v:
        return [], []
    p = _cycle_presses(ROUND_CYCLE, CHAT_TIME_START, int(v["chat_time"]))
    if p is None:
        return [], ["chat_time"]
    return [(CHAT_TIME_ROW, "chat_time", p[0], p[1])] if p[1] else [], []


def plan(settings):
    """What the way sets: {path, rule, map, preset, ranked, applied, not_applied, not_menu, presses}."""
    v = settings["values"]
    pr, unset = presses(settings)
    return {"path": "lobby", "rule": settings["rotation"][0][0], "map": settings["rotation"][0][1], "preset": 3,
            "preset_name": PRESET_NAMES[3], "ranked": G.ranked(settings),
            "applied": ["name", "comment", "password", "rotation"] + sorted(k for k in v if k not in unset and k != "preset"),
            "not_applied": unset,
            "not_menu": sorted(k for k in ROUND_KEYS if k in v and k != "chat_time" and int(v[k]) not in ROUND_CYCLE),
            "presses": [{"row": r, "key": k, "press": b, "count": n} for r, k, b, n in pr]}


# One step that presses nothing: the brain takes its menus for finished when all the steps of this list are done, and the way ends by
# counting them as done. With an empty list it never began to play: in the runs of 22/12 from 03:18 to 05:16 hosts and dolls stood
# on the map as if still in the menus.
STEPS = [{"press": "", "note": "from the lobby on by the screens (way)", "min": 0, "timeout": 1}]


def _way(disc, what, way, **kw):
    inputs, t = BOOT[disc]
    return dict({"disc": disc, "description": "MPO Host: %s (made by mpohost-run)" % what, "pace": [[0, 0], [100, 1.0]],
                 "inputs": inputs, "gated_from": t, "gated": STEPS, "way": way}, **kw)


def host_scenario(settings, disc):
    """(the brain's scenario of a host that makes the game file's room, its plan)."""
    p = plan(settings)
    return _way(disc, "CREATE GAME on the lobby's settings (the game file), CUSTOMIZE; %d row(s) by presses" % len(p["presses"]),
                {"goal": "host"}, mpohost_plan=p), p


def doll_scenario(disc, room_file):
    """The brain's scenario of a doll that joins its host's room; room_file: it waits at JOIN GAME until this file is there (its door, or
    the doll gate's mirror: the room)."""
    return _way(disc, "a doll joins its host's room", {"goal": "join", "require_file": room_file})


def write(sc, path):
    with open(path, "w") as f:
        json.dump(sc, f, indent=1)
