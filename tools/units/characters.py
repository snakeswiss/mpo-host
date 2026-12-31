# SPDX-License-Identifier: GPL-2.0-or-later
"""The games' unique characters in a bot unit (REQUIREMENTS A20, COVERAGE D6; the project's notes).

Which soldier is a unique character for a room: the record's +0x08 bit 0 is set and its id (+0x00) is
1..32 (MPO+ US 0x2CC90) or 1..29 (MPO US 0x3018C). Neither the type nor the weapon counts, so a recruit of a rare type
(Tengu, the Genome colours) is an ordinary soldier. A room with UNIQUE CHARACTER DON'T ADD refuses the whole team (MPO+ US
lobby s_35250, MPO US s_1c304: settings bit 0x100); REAL BATTLE never has that bit.

The table (format "mpohost-characters/1"): the record the game itself holds of each character and copies when the story
gives him (MPO+ US 0x3C564 from the table 0x1D6DB8, MPO US 0x32F58 from 0x26F4B8): his LIFE, stamina, grades, skills and
his weapon are the game's own, never typed in here. It is game data: tools/units/probe_types.py --characters makes it on
the server from the owner's own disc, and it never goes in the repository or a package.

The own weapon (records.CHARACTER_CODES): Gene, Null, Python and Cunningham, and Raiden on MPO+, must carry theirs, nobody
else may (MPO+ record check US 0x3013C; the lobby and the stage stop the game on a unit that breaks it, or that holds one
of them twice: s_803c, n02kai s_16da0). MPO's random equipment never gives them to a recruit either (US 0x35964). The
other places are free: Raiden with a handgun, a rifle and a box in the owner's EU save.

A bot's character:
  MPO+  the game's own values as they are (LIFE 100 to 200, the skills and grades of the character), at any level; the doll
        editor may give him others ("edited": true): the game compares none of them (MPO+ carries MPO EU's online check and never
        calls it, the project's notes), only its record check counts, with the caps under the character's own key;
  MPO   the game's own name, grades and skills, LIFE and stamina grown as far as the European game's online check allows
        (onlinecheck.py: base + 60 and + 10000; anything else and it gives him his first values back).
"""
import json
import struct

import loadout as L
import onlinecheck as OC
import records as R
import typemap as TM

FORMAT = "mpohost-characters/1"
# id -> type, the same on every disc: 19 (Big Boss, naked torso: refused by MPO+'s record check) and 21..29 (the
# game's own stand-ins for ad hoc play: SOL FOX, PLAYER 1..4 ...) are not offered.
_TYPES = {1: 0x00, 2: 0x02, 3: 0x03, 4: 0x04, 5: 0x05, 6: 0x06, 7: 0x07, 8: 0x01, 9: 0x08, 10: 0x09, 11: 0x0A, 12: 0x0B,
          13: 0x0C, 14: 0x0D, 15: 0x0E, 16: 0x0F, 17: 0x10, 18: 0x11, 20: 0x13}
_MPO_MISSING = (17,)                        # MPO holds no record of Roy Campbell (the three discs)
_PLUS_ONLY = {30: 0, 31: 1, 32: 2}          # Raiden, Johnny, Old Snake: another type id on each disc (typemap)
# The soldier's name after the bot tag (15 characters with it).
SHORT_NAMES = {1: "NAKED SNAKE", 2: "EVA", 3: "PARA-MEDIC", 4: "OCELOT", 5: "ZERO", 6: "RAIKOV", 7: "GENE", 8: "NULL",
               9: "PYTHON", 10: "URSULA", 11: "ELISA", 12: "TELIKO", 13: "VENUS", 14: "CUNNINGHAM", 15: "SIGINT",
               16: "SOKOLOV", 17: "CAMPBELL", 18: "JONATHAN", 20: "GA-KO", 30: "RAIDEN", 31: "JOHNNY", 32: "OLD SNAKE"}
MPO_NAMES = {**SHORT_NAMES, 1: "SNAKE", 3: "PARAMEDIC", 20: "GAKO"}      # as MPO's own records have them: not to be changed
UNIT_SHARE = 0.25                           # in a room that admits them, one bot unit in four holds a character
JOINED_KIND = 3                             # +0x70 of a character the story gave (US 0x3C800)


class CharacterError(ValueError):
    pass


def ids(game):
    if game == "mpoplus":
        return tuple(sorted(_TYPES) + sorted(_PLUS_ONLY))
    return tuple(c for c in sorted(_TYPES) if c not in _MPO_MISSING)


def type_of(game, region, cid):
    """The character's type on a disc, or None when the game has no such character."""
    if cid not in ids(game):
        return None
    if cid in _TYPES:
        return _TYPES[cid]
    return TM.PLUS_CHARACTERS[region] + _PLUS_ONLY[cid]


def own_weapon(cid):
    return R.CHARACTER_CODES.get(cid)


def is_unique(rec, game):
    """The games' own test (above) on a soldier record."""
    return bool(R.u32(rec, 0x08) & 1) and 1 <= R.u32(rec, 0) <= (32 if game == "mpoplus" else 29)


def from_memory(data, game, region, disc, keys=None):
    """The table from the game's array of character records (probe_types.py). keys: MPO+ {id: (k0, k1)} of the main
    program. Every record must pass the game's own check."""
    size, stride = (0xE4, 0xE8) if game == "mpoplus" else (0x88, 0x88)
    out = {}
    for o in range(0, len(data) - stride + 1, stride):
        rec = data[o:o + size]
        cid = R.u32(rec, 0)
        if cid not in ids(game):
            continue
        why = R.check_plus(rec, region, keys) if game == "mpoplus" else R.check_mpo(rec, region)
        if why:
            raise CharacterError("character %d fails the game's check: %s" % (cid, why))
        if R.u32(rec, 4) != type_of(game, region, cid) or not is_unique(rec, game):
            raise CharacterError("character %d is not where this table expects him" % cid)
        grades = R.GRADES_PLUS if game == "mpoplus" else R.GRADES_MPO
        bits = R.u32(rec, 0x3C)
        c = {"type": R.u32(rec, 4), "life": R.u32(rec, 0x28), "stamina": R.u32(rec, 0x30),
             "grades": {k: grades[rec[0x40 + i]] for i, k in enumerate(R.SKILLS)},
             "perks": [p for i, p in enumerate(R.TRAITS) if bits >> i & 1], "record": bytes(rec).hex()}
        if game == "mpoplus":
            if keys is None or cid not in keys:
                raise CharacterError("no cap key for character %d" % cid)
            sk, life, stamina = R.get_caps(rec, keys[cid])
            c.update({"grade_caps": {k: grades[v] for k, v in zip(R.SKILLS, sk)}, "life_cap": life,
                      "stamina_cap": stamina, "keys": list(keys[cid])})
        out[str(cid)] = c
    if len(out) != len(ids(game)):
        raise CharacterError("only %d of %d characters found" % (len(out), len(ids(game))))
    return {"format": FORMAT, "game": game, "region": region, "disc": disc, "characters": out}


def keys_from_memory(data):
    """The main program's cap keys, 3 words an id from id 0 (records.UNIQUE_KEY_TABLE)."""
    return {c: struct.unpack_from("<II", data, 12 * c) for c in range(1, 33)}


def entry(table, game, region, cid):
    """The table's entry of a character; CharacterError when the table is not this disc's or lacks him."""
    if not isinstance(table, dict) or table.get("format") != FORMAT or (table.get("game"), table.get("region")) != (game, region):
        raise CharacterError("no table of the unique characters for this disc (probe_types.py --characters)")
    c = table["characters"].get(str(cid))
    if c is None:
        raise CharacterError("character %r is not in the table" % (cid,))
    return c


def allowed(game, region, regions=None, limits=0):
    """The characters a unit may hold in a room: known to every region that can be in it under the same id, and whose own
    weapon the room does not prohibit."""
    out = []
    for cid in ids(game):
        t = type_of(game, region, cid)
        if any(TM.counterpart(game, region, t, r) != t for r in TM.region_set(regions)):
            continue
        w = own_weapon(cid)
        if not w or not L.limit_mask(w) & limits:
            out.append(cid)
    return out


def soldier_name(game, cid, tag="BOT"):
    """His name in a unit: MPO the game's own, MPO+ the bot tag and his name."""
    return MPO_NAMES[cid] if game == "mpo" else "%s %s" % (tag, SHORT_NAMES[cid])


def soldier(table, game, region, cid, name=None):
    """The unit's soldier for a character (unitgen's fields and "unique": his id), his own weapon first."""
    name = name or soldier_name(game, cid)
    c = entry(table, game, region, cid)
    w = own_weapon(cid)
    eq = [w] if w else []
    if game == "mpo":
        life, st = min(OC.LIFE_MAX, c["life"] + OC.LIFE_OVER_BASE), min(OC.STAMINA_MAX, c["stamina"] + OC.STAMINA_OVER_BASE)
        return {"name": soldier_name(game, cid), "type": c["type"], "unique": cid,
                "life": life, "life_max": life, "life_base": c["life"],
                "stamina": st, "stamina_max": st, "stamina_base": c["stamina"],
                "grades": dict(c["grades"]), "perks": list(c["perks"]), "equipment": eq}
    return {"name": name, "type": c["type"], "unique": cid,
            "life": c["life"], "life_max": c["life"], "life_base": c["life"], "life_cap": c["life_cap"],
            "stamina": c["stamina"], "stamina_max": c["stamina"], "stamina_base": c["stamina"],
            "stamina_cap": c["stamina_cap"], "grades": dict(c["grades"]), "grade_caps": dict(c["grade_caps"]),
            "perks": list(c["perks"]), "equipment": eq, "experience": 0}


def edit(x, life, stamina, grades, perks, experience=1000):
    """The character's soldier (soldier(), MPO+) with other values: maxima and caps = the values; his certificate stays the
    game's, so what goes over its base needs experience (the record check)."""
    over = life > x["life_base"] or stamina > x["stamina_base"]
    return dict(x, edited=True, life=life, life_max=life, life_cap=life, stamina=stamina, stamina_max=stamina,
                stamina_cap=-(-stamina // 10) * 10, grades=dict(grades), grade_caps=dict(grades),
                perks=sorted(perks, key=R.TRAITS.index), experience=experience if over else 0)


def carry(cid, drawn):
    """A drawn loadout for the character: his own weapon first, then the draw, 4 places."""
    w = own_weapon(cid)
    return ([w] + [x for x in drawn if x != w] if w else list(drawn))[:4]


def problems(game, region, s, table=None):
    """The rules a unit's soldier marked "unique" breaks ([] = none); the general ones are unitgen's."""
    cid = s.get("unique")
    e = []
    if isinstance(cid, bool) or not isinstance(cid, int) or cid not in ids(game):
        return ["unique: not a character of this game"]
    if s.get("type") != type_of(game, region, cid):
        e.append("character %d has another type" % cid)
    w = own_weapon(cid)
    eq = s.get("equipment") or []
    if w and w not in eq:
        e.append("character %d without his own weapon" % cid)
    if any(x in R.RESERVED and x != w for x in eq):
        e.append("equipment: another character's own weapon")
    if game == "mpo" and s.get("name") != soldier_name(game, cid):
        e.append("character %d: MPO keeps the game's own name" % cid)
    if table is not None and game == "mpo":
        try:
            x = soldier(table, game, region, cid)
            if any(s.get(k) != v for k, v in x.items() if k not in ("name", "equipment")):
                e.append("character %d: not the values the game allows him" % cid)
        except CharacterError as err:
            e.append(str(err))
    if table is not None and game == "mpoplus" and not s.get("edited"):          # (edited: its owner's values, A57)
        try:
            c = entry(table, game, region, cid)
            if any(s.get(k) != c[v] for k, v in (("life", "life"), ("life_max", "life"), ("life_base", "life"),
                                                 ("life_cap", "life_cap"), ("stamina", "stamina"),
                                                 ("stamina_max", "stamina"), ("stamina_base", "stamina"),
                                                 ("stamina_cap", "stamina_cap"), ("grades", "grades"),
                                                 ("grade_caps", "grade_caps"), ("perks", "perks"))):
                e.append("character %d: not the values the game gives him" % cid)
        except CharacterError as x:
            e.append(str(x))
    return e


def load(path):
    with open(path) as f:
        return json.load(f)
