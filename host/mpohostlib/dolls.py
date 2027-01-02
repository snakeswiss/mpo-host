"""A host's dolls (/etc/mpohost/bot<N>.dolls.json): count, names, levels, teams, units per slot, and the rules the agent
and the manager share: names (A8), levels and AUTO with the ranked floor, seats (D10)."""
import copy
import re

from .paths import SLOTS
from .util import hostnet, Fail

LEVEL_NAMES = ["TRAINING", "EASY", "NORMAL", "HARD", "EXPERT", "ELITE", "VETERAN", "MASTER", "EXTREME", "TERMINATOR"]
RANKED_FLOOR_MIN, RANKED_FLOOR_DEFAULT = 3, 5
NAME_MAX = 16
TEAMS = {0: "auto", 1: "red", 2: "blue"}


def _names():
    """hostnet/names.py: the doll gate's and the lobby proxy's rule for a doll's name, and its default (one place)."""
    return hostnet("names")


def default_name(slot):
    return _names().default_name(slot)


def name_prefix():
    """What every default name starts with, without its last underscore (the brain's --doll-names)."""
    return _names().DEFAULT_PREFIX.rstrip("_")


def defaults():
    # (A58, 23/12: strong from the start, up to 10 against somebody stronger, down against somebody weaker, never under 6, where QHS begins)
    return {"count": 4, "level": 9, "team": 0, "auto": True, "auto_min": 6, "auto_max": 10,
            "ranked_floor": RANKED_FLOOR_DEFAULT, "seat_for_player": True, "host_notices": True,
            "slots": [{"slot": s, "name": default_name(s), "level": None, "auto": None, "auto_min": None,
                       "auto_max": None, "team": None, "unit": None} for s in range(1, SLOTS + 1)]}


def normalize(cfg):
    """A config read from disk, completed with the defaults (an older or hand-edited file)."""
    d = defaults()
    if not isinstance(cfg, dict):
        return d
    for k in ("count", "level", "team", "auto_min", "auto_max", "ranked_floor"):
        if isinstance(cfg.get(k), int) and not isinstance(cfg.get(k), bool):
            d[k] = cfg[k]
    # seat_for_player stays true: with dolls in every seat each further player reads P1059, and SaveMGO still shows free seats
    for k in ("auto", "host_notices"):
        if isinstance(cfg.get(k), bool):
            d[k] = cfg[k]
    slots = cfg.get("slots") if isinstance(cfg.get("slots"), list) else []
    for i, sl in enumerate(slots[:SLOTS]):
        if isinstance(sl, dict):
            for k in ("name", "level", "auto", "auto_min", "auto_max", "team", "unit"):
                if k in sl:
                    d["slots"][i][k] = sl[k]
    d["count"] = max(0, min(SLOTS, d["count"]))
    d["level"] = max(1, min(10, d["level"]))
    d["team"] = d["team"] if d["team"] in TEAMS else 0
    d["auto_min"], d["auto_max"] = sorted((max(1, min(10, d["auto_min"])), max(1, min(10, d["auto_max"]))))
    d["ranked_floor"] = max(RANKED_FLOOR_MIN, min(10, d["ranked_floor"]))
    for sl in d["slots"]:
        # no usable name, or this slot's default in the spelling of an older version
        if not name_ok(sl.get("name") or "") or _names().default_number(sl["name"]) == sl["slot"]:
            sl["name"] = default_name(sl["slot"])
    return d


def name_ok(n):
    """The program's DollNameOk (panel/src/rules.cpp): 1 to 16 printable ASCII bytes, not only spaces."""
    if not isinstance(n, str) or not 1 <= len(n.encode("utf-8", "replace")) <= NAME_MAX:
        return False
    if not re.match(r"^[\x20-\x7e]+$", n):
        return False
    return bool(n.strip())


def says_bot(n):
    return "bot" in n.lower()


def check_names(names, real_names=()):
    """All of a host's doll names at once (all or nothing): the first bad one raises doll_name|<name>; returns the
    warnings (a name without BOT is allowed: the room's comment always says the room has bots); the names as they are
    kept are written back into the list. The rule is the doll gate's (hostnet/names.py check: 1 to 16 printable ASCII bytes,
    no space at either end, a slot's default name for that slot only, not another doll's, not a real player's in the
    room) and the program's DollNameOk."""
    for i, n in enumerate(names):
        ok, clean, _ = _names().check(n, i + 1, [x for j, x in enumerate(names) if j != i], real_names)
        if not ok or not n.strip():
            raise Fail("doll %d's name: %s" % (i + 1, clean if not ok else "empty"), "doll_name", n or "-")
        names[i] = clean                   # a default name is kept in its one spelling, whatever the case typed
    seen = set()
    real = {r.lower() for r in real_names if r}
    warns = []
    for n in names:
        if not name_ok(n):
            raise Fail("a doll's name is 1 to 16 printable ASCII characters, not only spaces", "doll_name", n or "-")
        if n.lower() in seen:
            raise Fail("two dolls cannot share a name", "doll_name", n)
        if n.lower() in real:
            raise Fail("a real player in the room has that name", "doll_name", n)
        seen.add(n.lower())
        if not says_bot(n):
            warns.append("@w_doll_name_no_bot|" + n)
    return warns


def _int(v, lo, hi, code, what):
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise Fail("%s: %d to %d" % (what, lo, hi), code, v)
    return v


def apply_host_fields(cfg, req, most):
    """dolls-set's host-wide fields onto a config copy (checked); `most`: the dolls the room can hold."""
    c = copy.deepcopy(cfg)
    if "count" in req:
        c["count"] = _int(req["count"], 0, min(SLOTS, max(0, most)), "doll_count", "dolls")
    if "level" in req:
        c["level"] = _int(req["level"], 1, 10, "doll_level", "level")
    if "team" in req:
        c["team"] = _int(req["team"], 0, 2, "doll_team", "team")
    if "auto" in req:
        if not isinstance(req["auto"], bool):
            raise Fail("auto: true or false", "bad_json")
        c["auto"] = req["auto"]
    for k in ("auto_min", "auto_max"):
        if k in req:
            c[k] = _int(req[k], 1, 10, "doll_level", k)
    c["auto_min"], c["auto_max"] = sorted((c["auto_min"], c["auto_max"]))
    if "ranked_floor" in req:
        c["ranked_floor"] = _int(req["ranked_floor"], RANKED_FLOOR_MIN, 10, "ranked_floor", "ranked floor")
    if "seat_for_player" in req:
        if not isinstance(req["seat_for_player"], bool):
            raise Fail("seat_for_player: true or false", "bad_json")
        c["seat_for_player"] = True              # an older program may still send false
    if "host_notices" in req:
        if not isinstance(req["host_notices"], bool):
            raise Fail("host_notices: true or false", "bad_json")
        c["host_notices"] = req["host_notices"]
    return c


def apply_slot_fields(cfg, s, req):
    """A slot's own fields (doll-set, dolls-set's slots[]): level / auto / bounds / team, null = the host's."""
    if not isinstance(s, int) or isinstance(s, bool) or not 1 <= s <= SLOTS:
        raise Fail("slot: 1 to %d" % SLOTS, "doll_slot", s)
    sl = cfg["slots"][s - 1]
    if "level" in req:
        sl["level"] = None if req["level"] is None else _int(req["level"], 1, 10, "doll_level", "level")
    if "auto" in req:
        if req["auto"] is not None and not isinstance(req["auto"], bool):
            raise Fail("auto: true, false or null", "bad_json")
        sl["auto"] = req["auto"]
    for k in ("auto_min", "auto_max"):
        if k in req:
            sl[k] = None if req[k] is None else _int(req[k], 1, 10, "doll_level", k)
    if "team" in req:
        sl["team"] = None if req["team"] is None else _int(req["team"], 0, 2, "doll_team", "team")
    if "enabled" in req:
        if not isinstance(req["enabled"], bool):
            raise Fail("enabled: true or false", "bad_json")
    return cfg


def effective(cfg, s, is_ranked):
    """What slot s plays with: {level, auto, lo, hi, team, team_name, said}. In a ranked room AUTO is forced and its lower
    bound is at least the ranked floor (a doll is never a free kill)."""
    sl = cfg["slots"][s - 1]
    level = sl["level"] if sl.get("level") is not None else cfg["level"]
    auto = sl["auto"] if sl.get("auto") is not None else cfg["auto"]
    lo = sl["auto_min"] if sl.get("auto_min") is not None else cfg["auto_min"]
    hi = sl["auto_max"] if sl.get("auto_max") is not None else cfg["auto_max"]
    lo, hi = sorted((lo, hi))
    team = sl["team"] if sl.get("team") is not None else cfg["team"]
    if is_ranked:
        auto = True
        floor = max(RANKED_FLOOR_MIN, cfg.get("ranked_floor", RANKED_FLOOR_DEFAULT))
        lo = max(lo, floor)
        hi = max(hi, lo)
        level = max(level, lo)
    level = min(max(level, lo), hi) if auto else level
    said = ("AUTO %d-%d from %d" % (lo, hi, level)) if auto else ("%d %s" % (level, LEVEL_NAMES[level - 1]))
    return {"level": level, "auto": auto, "lo": lo, "hi": hi, "team": team, "team_name": TEAMS[team], "said": said}


def remove_slot(cfg, s):
    """doll-remove: the slot leaves; the slots after it move down one (names, levels, units with them); count - 1. The
    default names stay each slot's own (SAVEMGO_BOT_<k> only for slot k, check_names), and the freed slot is fresh: the
    removed doll's name may be given to another."""
    if not 1 <= s <= cfg["count"]:
        raise Fail("no doll in slot %s" % s, "doll_slot", s)
    slots = cfg["slots"]
    moved = slots[:s - 1] + slots[s:cfg["count"]] + [slots[s - 1]] + slots[cfg["count"]:]
    fresh = defaults()["slots"]
    moved[cfg["count"] - 1] = fresh[cfg["count"] - 1]
    theirs = {f["name"] for f in fresh}
    for i, sl in enumerate(moved):
        sl["slot"] = i + 1
        if sl["name"] in theirs:
            sl["name"] = default_name(i + 1)
    cfg["slots"] = moved
    cfg["count"] -= 1
    return cfg


# ---- seats -------------------------------------------------------------------------------------------

def seats_plan(max_players, host_takes_seat, real, dolls_set, dolls_running, keep_seat=True, play_alone=False, wait=False):
    """How many dolls should be in the room now.

    seats: the room's maximum less the host when it takes a seat (E12). One seat is always kept free for a real
    player (keep_seat); dolls never play a round alone: with no real player in the room none is wanted (play_alone:
    tests only), or, when they wait there for one (wait), as many as when he is in, so that none has to go when he comes. Returns {seats, free_for_dolls, want, leave (dolls to stop now, newest first), why}."""
    seats = max(0, int(max_players) - (1 if host_takes_seat else 0))
    kept = 1 if keep_seat else 0
    free = max(0, seats - (real if play_alone else max(real, 1)) - kept)
    want = min(dolls_set, free)
    why = ""
    if real <= 0 and not play_alone and not wait:
        want, why = 0, "no real player in the room (dolls never play a round alone)"
    elif want < dolls_set:
        why = "%d seat(s), %d real player(s), %d kept free: room for %d of %d dolls" % (seats, real, kept, free, dolls_set)
    leave = max(0, dolls_running - want)
    return {"seats": seats, "kept": kept, "free_for_dolls": free, "want": want, "leave": leave, "why": why}
