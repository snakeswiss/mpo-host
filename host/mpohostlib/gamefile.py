"""The game file (/etc/mpohost/bot<N>.game): a host's CREATE GAME settings, every row of settings_table.py for its game
(the project's notes). Text, one `key = value` a line, `#` starts a comment line; the agent writes it, an owner may edit
it by hand. Settings (the program's JSON, panel/src/rules.cpp GameSettings::ToJson) is its in-memory form:

  {"game": "plus", "name": ..., "comment": ..., "password": ..., "rotation": [[rule, map], ...],
   "values": {key: int}}     a choice's value is its index in the table, a number its number
"""
import hashlib
import re

from . import table as T
from .util import Fail, hostnet

# what the game's Create Game takes (hostnet/roomtext.py, the one rule): it drops another name (the
# room gets the account's) and another password without a word
NAME_MIN, NAME_MAX, COMMENT_MAX, PASSWORD_MAX = 3, 15, 128, 15
FAULTS = {"name_short": "the room's name has %d characters at least" % NAME_MIN, "name_long": "the room's name has %d characters at most" % NAME_MAX,
          "password_long": "the room password has %d characters at most" % PASSWORD_MAX,
          "password_chars": "the room password holds a character that players cannot type into the game's password field"}
ROOM_COMMENT_MAX = 127                      # the room's comment as sent (0x80 bytes, rules.cpp kCommentMax)
ROTATION_MAX = 16
DEFAULT_NAME, DEFAULT_COMMENT = "MPO HOST", "BOTS (DOLLS) FILL THE EMPTY SEATS. GOOD LUCK."
DEFAULT_ROTATION = [[1, 1], [3, 2], [1, 5]]   # rules.cpp GameSettings
PRINTABLE = re.compile(r"^[\x20-\x7e]*$")


def defaults(game):
    if game not in T.GAMES:
        raise Fail("game must be mpo or plus", "wrong_game", game)
    vals = {r["key"]: int(r["default"]) for r in T.value_rows(game)}
    rot = [p for p in DEFAULT_ROTATION if p[0] in T.rule_ids(game) and p[1] in T.map_ids(game)] or [[1, 1]]
    return {"game": game, "name": DEFAULT_NAME, "comment": DEFAULT_COMMENT, "password": "",
            "rotation": [list(p) for p in rot], "values": vals}


def apply_preset(settings, preset):
    """The rows the game's preset writes (FIRST 0, MOCK 1, REAL 2; CUSTOMIZE 3 writes none); sets "preset"."""
    v = settings["values"]
    v["preset"] = preset
    for k, x in T.PRESETS.get(preset, {}).items():
        if k in v:
            v[k] = x


def ranked(settings):
    """mode 0 = REAL COMBAT (RC), ranked; 1 = VR, unranked (the default) (A11)."""
    return int(settings["values"].get("mode", 1)) == 0


def room_comment_notice(is_ranked):
    return "RANKED GAME WITH BOTS (DOLLS)." if is_ranked else "BOTS (DOLLS) FILL THE EMPTY SEATS."


def room_comment(settings):
    """rules.cpp RoomComment: the owner's comment as he typed it, nothing before it and nothing after it (his word of 23/12, A60).
    An empty one is the bot notice: the game's own CREATE GAME never sends none."""
    s = (settings.get("comment") or "").strip(" ")
    return (s or room_comment_notice(ranked(settings)))[:ROOM_COMMENT_MAX]


def check_text(key, v):
    if not isinstance(v, str) or not PRINTABLE.match(v):
        raise Fail("%s: printable ASCII only" % key, "bad_" + key)
    if key == "comment" and len(v) > COMMENT_MAX:
        raise Fail("comment: %d characters at most" % COMMENT_MAX, "bad_comment")
    if key != "comment":
        faults = hostnet("roomtext").room_text_faults(v if key == "name" else DEFAULT_NAME, v if key == "password" else "")
        if faults:
            raise Fail(FAULTS.get(faults[0], faults[0]), "bad_" + key)


def kept_text(key, v):
    """A text as it is stored: the password in capitals, the only letters the game's password field knows."""
    return v.upper() if key == "password" else v


def check_value(game, key, v):
    r = T.ROW.get(key)
    if r is None or key in T.TEXT_KEYS:
        raise Fail("no setting %s" % key, "bad_setting", key, v)
    if game not in r["games"]:
        raise Fail("%s is not a setting of %s" % (key, game), "bad_setting", key, v)
    if isinstance(v, bool) or not isinstance(v, int):
        raise Fail("%s: a whole number" % key, "bad_setting", key, v)
    if not r["lo"] <= v <= r["hi"]:
        raise Fail("%s: %d to %d" % (key, r["lo"], r["hi"]), "bad_setting", key, v)
    if r["type"] == "number" and r["step"] > 1 and (v - r["lo"]) % r["step"] and not (r["zero"] and v == 0):
        raise Fail("%s: in steps of %d from %d" % (key, r["step"], r["lo"]), "bad_setting", key, v)
    if r["type"] == "number" and r.get("steps") and v not in r["steps"]:
        raise Fail("%s: one of %s (the game's options)" % (key, ", ".join(str(x) for x in r["steps"])), "bad_setting", key, v)

def fixed(s):
    """The rows nobody chooses (HOST-ONLY) at this version's value, whatever a program or a game file of another version says: refused, they
    kept a new program from saving anything on a server one version behind [found in run whole2]."""
    for r in T.value_rows(s["game"]):
        if r["type"] == "fixed":
            s["values"][r["key"]] = r["default"]
    return s


def check_rotation(game, rot):
    if not isinstance(rot, list) or not 1 <= len(rot) <= ROTATION_MAX:
        raise Fail("the rotation holds 1 to %d rounds" % ROTATION_MAX, "bad_rotation", "-", "-")
    for p in rot:
        if not (isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in p)):
            raise Fail("a round is [rule, map]", "bad_rotation", "-", "-")
        if p[0] not in T.rule_ids(game) or p[1] not in T.map_ids(game):
            raise Fail("rule %s on map %s is not offered by %s" % (p[0], p[1], game), "bad_rotation", p[0], p[1])


def validate(s):
    """Every field of a Settings object; raises Fail on the first error."""
    game = s.get("game")
    if game not in T.GAMES:
        raise Fail("game must be mpo or plus", "wrong_game", game)
    for k in T.TEXT_KEYS:
        check_text(k, s.get(k, ""))
    check_rotation(game, s.get("rotation"))
    for r in T.value_rows(game):
        if r["key"] not in s["values"]:
            raise Fail("%s missing" % r["key"], "bad_setting", r["key"], "")
    for k, v in s["values"].items():
        check_value(game, k, v)


def merge(current, incoming):
    """The program's settings-set: `incoming` (Settings JSON) over `current`. A text absent keeps its value (the password
    is never sent back by settings-get), a value key absent keeps its value; a key of the other game is refused."""
    if not isinstance(incoming, dict):
        raise Fail("settings: a JSON object", "bad_json")
    game = current["game"]
    if incoming.get("game", game) != game:
        raise Fail("this host plays %s" % game, "wrong_game", incoming.get("game"))
    out = {"game": game, "name": current["name"], "comment": current["comment"], "password": current["password"],
           "rotation": [list(p) for p in current["rotation"]], "values": dict(current["values"])}
    for k in T.TEXT_KEYS:
        if k in incoming and incoming[k] is not None:
            check_text(k, incoming[k])
            out[k] = kept_text(k, incoming[k])
        elif k == "password" and current.get("password_fault"):
            # the file's own cannot be used: saved without it, the room would be open
            raise Fail(current["password_fault"], "bad_password")
    if "rotation" in incoming and incoming["rotation"] is not None:
        rot = [list(p) if isinstance(p, (list, tuple)) else p for p in incoming["rotation"]]
        check_rotation(game, rot)
        out["rotation"] = rot
    vals = incoming.get("values") or {}
    if not isinstance(vals, dict):
        raise Fail("values: a JSON object", "bad_json")
    for k, v in vals.items():
        check_value(game, k, v)
        out["values"][k] = v
    validate(fixed(out))
    return out


def to_json(s, with_password=False):
    """The Settings object as settings-get gives it (the program's GameSettings::ToJson)."""
    j = {"game": s["game"], "name": s["name"], "comment": s["comment"], "room_comment": room_comment(s),
         "host_only": True, "rotation": [list(p) for p in s["rotation"]], "values": dict(s["values"])}
    if with_password:
        j["password"] = s["password"]
    return j


# ---- the text form ---------------------------------------------------------------------------------------------------

def _word(r, v):
    if r["type"] in ("choice", "fixed"):
        return r["values"][v]
    if r["zero"] and v == 0:
        return r["zero"]
    return str(v)


def format_file(s, host=None):
    """The game file's text: a comment over each row with its values, then `key = value` (choices as their index)."""
    game = s["game"]
    out = ["# MPO Host game file%s: the room's CREATE GAME settings (the project's notes)." % (
        " (host %d)" % host if host else ""),
        "# One `key = value` a line; a line starting with # is a comment. A choice is its number (or its word),",
        "# a number is a number. mpohost-agent settings-set writes this file; a hand edit takes effect at the next room",
        "# (mpohostctl -h N restart).",
        "",
        "game = %s" % game,
        "",
        "# BASIC INFO: name %d to %d, comment up to 127 (empty: BOTS (DOLLS) FILL THE EMPTY SEATS.), password" % (
            NAME_MIN, NAME_MAX),
        "# lock up to %d, in capitals (empty: none)" % PASSWORD_MAX,
        "name = %s" % s["name"],
        "comment = %s" % s["comment"],
        "password = %s" % s["password"],
        "",
        "# the rounds, rule:map, 1 to 16, played in this order",
        "#   rules: " + ", ".join("%d %s" % (r, T.rule_name(r, game)) for r in T.rule_ids(game)),
        "#   maps:  " + ", ".join("%d %s" % (m, T.map_name(m)) for m in T.map_ids(game)),
        "rotation = " + ", ".join("%d:%d" % (a, b) for a, b in s["rotation"]),
    ]
    section = None
    for r in T.value_rows(game):
        if r["section"] != section:
            section = r["section"]
            out += ["", "# ---- %s" % {"detailed": "DETAILED SETTINGS", "common": "HOST INFO", "rule": "HOST INFO, a block a rule",
                                       "weapons": "WEAPON / ITEM LIMITS"}.get(section, section.upper())]
        if r["type"] in ("choice", "fixed"):
            what = "; ".join("%d %s" % (i, w) for i, w in enumerate(r["values"]))
            if r["type"] == "fixed":
                what += " (fixed)"
        else:
            what = ", ".join(str(x) for x in r["steps"]) if r.get("steps") else \
                "%d to %d%s" % (r["lo"], r["hi"], (" by %d" % r["step"]) if r["step"] > 1 else "")
            if r["zero"]:
                what += ", 0 %s" % r["zero"]
        rule = (" [%s]" % T.rule_name(r["rule"], game)) if r["section"] == "rule" else ""
        dec = "" if r["decoded"] else " (NOT DECODED: kept as the game has it)"
        out.append("# %s%s: %s%s" % (r["label"], rule, what, dec))
        out.append("%s = %d" % (r["key"], s["values"][r["key"]]))
    return "\n".join(out) + "\n"


def parse_file(text, game_default=None):
    """The game file's text -> (Settings, warnings). Keys left out take the game's defaults; an unknown key or a bad value
    is a warning and keeps the default (a hand edit never stops a host); `version` is the text's own."""
    kv, warns = {}, []
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip().lstrip("﻿")
        if not s or s.startswith("#"):
            continue
        if "=" not in s:
            warns.append("line %d: no '='" % n)
            continue
        k, v = s.split("=", 1)
        kv[k.strip().lower()] = v.strip().replace("\r", "")
    game = kv.pop("game", game_default) or "plus"
    if game not in T.GAMES:
        warns.append("game %r: plus" % game)
        game = "plus"
    s = defaults(game)
    for k in T.TEXT_KEYS:
        if k in kv:
            v = kv.pop(k)
            if k == "name" and len(v) > NAME_MAX:
                warns.append("name: %s; cut" % FAULTS["name_long"])
                v = v[:NAME_MAX].rstrip()
            try:
                check_text(k, v)
                s[k] = kept_text(k, v)
            except Fail as e:
                warns.append("%s: %s" % (k, e))
                if k == "password":
                    s["password_fault"] = str(e)          # no room is made from this file (mpohost-run)
    if "rotation" in kv:
        raw = kv.pop("rotation")
        pairs = [[int(a), int(b)] for a, b in re.findall(r"(\d+)\s*:\s*(\d+)", raw)]
        ok = [p for p in pairs if p[0] in T.rule_ids(game) and p[1] in T.map_ids(game)][:ROTATION_MAX]
        if len(ok) != len(pairs):
            warns.append("rotation: %d of %d rounds are not offered by %s and are left out" % (len(pairs) - len(ok), len(pairs), game))
        if ok:
            s["rotation"] = ok
    for k, v in kv.items():
        r = T.ROW.get(k)
        if r is None or k in T.TEXT_KEYS or game not in r["games"]:
            warns.append("%s: not a setting of %s" % (k, game))
            continue
        x = None
        if re.match(r"^-?\d+$", v):
            x = int(v)
        elif r["type"] in ("choice", "fixed"):
            for i, w in enumerate(r["values"]):
                if w.upper() == v.upper():
                    x = i
        elif r["zero"] and v.upper() == r["zero"].upper():
            x = 0
        try:
            if x is None:
                raise Fail("not a value", "bad_setting", k, v)
            check_value(game, k, x)
            s["values"][k] = x
        except Fail:
            warns.append("%s = %s: not a value of this row, %s kept" % (k, v, _word(r, s["values"][k])))
    return fixed(s), warns


def version(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def differ(a, b):
    """The keys whose values differ between two Settings (texts, rotation and values)."""
    keys = [k for k in T.TEXT_KEYS if a.get(k) != b.get(k)]
    if [list(p) for p in a.get("rotation", [])] != [list(p) for p in b.get("rotation", [])]:
        keys.append("rotation")
    for k in sorted(set(a.get("values", {})) | set(b.get("values", {}))):
        if a["values"].get(k) != b["values"].get(k):
            keys.append(k)
    return keys


SERVER_FLAG_BITS = {"tk_eject": 0x0001, "member_change": 0x0020, "damage_rev": 0x0080, "unique": 0x0100, "ff": 0x1000,
                    "auto_balance": 0x4000, "idle_eject": 0x8000}
SERVER_FLAGS_KEPT = 0x0002      # the game's settings bit 0x20000, set by every preset, no row (settings_table.py)
WEAPON_BITS = (("handguns", 0x1), ("smg", 0x2), ("rifles", 0x4), ("shotguns", 0x8), ("snipers", 0x10), ("heavy", 0x20),
               ("knives", 0x40), ("throwing", 0x80), ("traps", 0x100), ("equipment", 0x600), ("stealth", 0x800))


def server_flags(s):
    """The room's common flags as the lobby takes them (FRIENDLY FIRE 0x1000, EJECT FOR
    KILLING TEAMMATE 0x0001, MEMBER CHANGE 0x0020, DAMAGE REVISION 0x0080, UNIQUE CHARACTER 0x0100, EJECT FOR BEING
    INACTIVE 0x8000, TEAM AUTO-BALANCE 0x4000, REAL COMBAT 0x0004 + 0x0008), with 0x0002 as every preset has it. MOCK
    BATTLE gives 0xD1A2, FIRST BATTLE 0x41A2 and REAL BATTLE 0xD02E."""
    v = s["values"]
    f = SERVER_FLAGS_KEPT
    for k, b in SERVER_FLAG_BITS.items():
        if int(v.get(k, 0)) == 1:
            f |= b
    if ranked(s):
        f |= 0x0004 | 0x0008
    return f


def weapon_flags(s):
    v = s["values"]
    w = 0
    for k, b in WEAPON_BITS:
        if int(v.get("w_" + k, 0)) == 1:
            w |= b
    if s["game"] == "plus" and int(v.get("surround", 1)) == 0:
        w |= 0x1000
    return w


def game_text(t):
    """The name and comment as the game takes them from the lobby: uppercase ASCII. Lowercase letters are drawn as other
    glyphs, and CREATE GAME stopped on a blank screen with a lowercase comment put in."""
    return "".join(ch for ch in (t or "").upper() if " " <= ch <= "~")


def proxy_settings(s, dedicated=True):
    """The room's settings in the form the lobby stores them (name, password, comment, common
    {dedicated, maxPlayers, flags, weaponFlags}, ruleSettings {dm, tdm, cap, tcap, range: {tickets, roundTime, winCount,
    keepTime}}, games [[rule, map] x 16], plus {fulton, whiteFlag, memberRestrict, recoveryTime, unk1}), for the lobby
    proxy's --host-settings : it puts them into the lobby's
    answer, so the game's CREATE GAME screens open on them. The comment is the room's (the bot notice first); name and
    comment in uppercase (game_text). "rows": the proxy puts MAX NUMBER OF PLAYERS and VS RATING LIMIT in as
    well. CHAT ROOM's round time has no field: the host's way sets it (scenario.presses)."""
    v = s["values"]

    def rule(prefix):
        return {"tickets": int(v.get(prefix + "_tickets", 0)), "roundTime": int(v.get(prefix + "_time", 0)),
                "winCount": int(v.get(prefix + "_win", 0)), "keepTime": int(v.get(prefix + "_keep", 0))}
    games = [[int(a), int(b)] for a, b in s["rotation"]][:ROTATION_MAX]
    out = {"name": game_text(s["name"]), "password": s["password"], "comment": game_text(room_comment(s)),
           "common": {"dedicated": bool(dedicated), "maxPlayers": int(v.get("max_players", 6)) + (1 if dedicated else 0),       # (as the HOST-ONLY row does)
                      "flags": server_flags(s), "weaponFlags": weapon_flags(s)},
           "ruleSettings": {k: rule(k) for k in ("dm", "tdm", "cap", "tcap", "range")},
           "games": games + [[0, 0]] * (ROTATION_MAX - len(games)),
           "rows": True, "vsRating": T.ROW["vs_rating"]["values"][int(v.get("vs_rating", 0))]}
    if s["game"] == "plus":
        out["plus"] = {"fulton": int(v.get("fulton", 1)), "whiteFlag": int(v.get("white_flag", 1)),
                       "memberRestrict": int(v.get("member_restrict", 0)) + 1, "recoveryTime": int(v.get("recovery", 3)),
                       "unk1": int(v.get("kick_type", 1))}
    return out
