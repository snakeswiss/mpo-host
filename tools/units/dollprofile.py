# SPDX-License-Identifier: GPL-2.0-or-later
"""Doll profiles: what the host builds for each doll in the program's doll editor, saved for the next
sessions, and turned into the doll's unit (unitgen format mpohost-unit/1) for the writer. No game data, no save access.

A profile (format "mpohost-doll/1", JSON; the program keeps them and imports / exports them as files):
  {"format": "mpohost-doll/1", "game": "mpo" | "mpoplus",
   "name": the doll's name (1..16 printable ASCII), "level": 1..10 | "auto", "auto_min", "auto_max",
   "taste": {...the brain's options, not read here},
   "fit": "refuse" | "derive"   (optional: a room whose limits the unit breaks: the doll stays out, or gets a fitting
                                 unit drawn for its level; default refuse),
   "unit": {"soldiers": [1..4 (MPO: 4), each
       {"type": soldier type (the character), "name": "BOT VIPER" (A-Z 0-9 space . -, 15 at most, "BOT " first),
        "life", "stamina", "grades" {skill: letter}, "perks" [trait ids], "equipment" [4 places of the weapon wheel, up right down left: weapon id, 0x4000 | item, 0 = empty]}],
            "seed": optional integer (certificate keys)}}
No region: the host's disc gives it on the server. MPO soldiers keep the owner's fixed caps (210 LIFE, every grade S,
Athlete, Artist, Quarterback, Scout, A4; unitgen.mpo_values: a type that may not have that online gets one grade at A or
less LIFE): their life, stamina, grades and perks are ignored and only type, name and
equipment are the host's. A soldier with "unique": id is one of the game's unique characters (characters.py): his type is
the character's, his own weapon stays in one of his places, and his values are the game's own (MPO: the owner's caps), so
any life, stamina, grades and perks given are ignored, unless he is "edited": true (MPO+; A57): then they are the owner's; only a room that admits unique characters takes the unit, and the
server needs the disc's character table. The MPO+ soldiers are taken exactly as given (A57, 23/12: whatever the game's record
check accepts, LIFE up to 449, the most SaveMGO lets a player have; what the game gives a recruit of that type is only told, "usual"); the unit gets maxima = the values, caps = the
values, and the certified bases and experience derived as the generator does (to_unit).

validate(profile, region, plausible=None, room=None, max_soldiers=4) -> [{"path", "code", "args", "text"}]: every rule a
field breaks (paths like "unit.soldiers[1].grades.shotgun"), with codes from CODES for the program to translate: the
game's record rules, the types the game gives recruits (A5, with the private table), the template's largest
team, and with a room {"limits": bits, "need": soldiers per unit, "uniques": bool} the room's WEAPON / ITEM LIMITS (D9),
MEMBER RESTRICTION and unique characters (D6). A type that crashes the game of a region that can be in the room is
always refused (type_crashes_region): regions = the room's "regions" (default all three: any region may join a public
room; a private room may name fewer). notes(profile, region, regions) -> the same shape, not errors: what players on
other discs see instead of a character their disc shows differently. fit_room(profile, room) -> a fitting profile when "fit" is "derive".
catalogue(game, region, plausible) -> what the forms may offer.
"""
import copy
import random

import characters as CH
import loadout as L
import records as R
import typemap as TM
import unitgen as U

FORMAT = "mpohost-doll/1"
CATALOGUE_FORMAT = "mpohost-doll-catalogue/1"
DOLL_NAME_MAX = 16
FITS = ("refuse", "derive")
CODES = {
    "format": "not a doll profile of format %s" % FORMAT,
    "game": "game: mpo or mpoplus",
    "doll_name": "the doll's name: 1 to 16 printable ASCII characters, no space at either end",
    "level": "level: auto or 1 to 10",
    "auto_range": "auto_min and auto_max: 1 to 10, the lowest first",
    "fit": "fit: refuse or derive",
    "seed": "seed: a whole number",
    "too_many_soldiers": "at most {0} soldiers",
    "too_few_soldiers": "at least {0} soldiers",
    "soldier": "not a soldier",
    "name_chars": "1 to 15 of A-Z 0-9 space . -, no space at either end",
    "name_tag": "a bot's soldier name starts with \"{0}\"",
    "name_twice": "two soldiers with one name",
    "type_unknown": "not a soldier type of this game and disc",
    "type_reserved": "a type the game keeps for a character",
    "type_not_plausible": "a character the game does not give recruits (A5)",
    "type_crashes_region": "this character crashes the game of players on {0} discs",
    "equipment_slots": "at most 4 slots",
    "equipment_unknown": "not a weapon or item a soldier of this game can carry",
    "equipment_reserved": "a character's own weapon",
    "equipment_twice": "the same weapon twice",
    "item_banned": "an item the game takes away online",
    "life_range": "LIFE {0} to {1}",
    "life_not_plausible": "over the LIFE the game gives this character ({0})",
    "stamina_range": "stamina {0} to {1}",
    "stamina_not_plausible": "over the stamina the game gives this character ({0})",
    "grades_missing": "one grade for each of the 11 skills",
    "grade_unknown": "a grade: {0}",
    "grade_high_life": "{0} at most when LIFE is over 300 (the game's recruit rule)",
    "grade_not_plausible": "over the grade the game gives this character ({0})",
    "perks_max": "at most {0} skills",
    "perk_unknown": "not a soldier skill of this game",
    "perk_twice": "the same skill twice",
    "perk_not_allowed": "a skill the game never gives this character",
    "room_need": "the room asks units of {0} soldiers (MEMBER RESTRICTION)",
    "weapon_class_limit": "the room prohibits {0}",
    "room_unique": "the room does not admit unique characters",
    "character_unknown": "not a unique character of this game",
    "character_type": "{0} has his own soldier type",
    "character_weapon": "{0} must carry his own weapon ({1})",
    "character_name": "MPO keeps the game's own name: {0}",
    "character_twice": "the same unique character twice",
    "characters_missing": "the server has not read the unique characters from its disc",
}


NOTES = {"type_other_character": "players on {0} discs see another character: {1}",
         "item_dropped": "item {0} left out: a soldier cannot use it online",
         "mpo_grade_a": "{0} stays at A: with every grade S the European game gives this character LIFE 1 online",
         "mpo_life": "LIFE {0} at most: over it the European game gives this character LIFE 1 online"}


def _r(path, code, *args):
    return {"path": path, "code": code, "args": list(args), "text": (CODES.get(code) or NOTES[code]).format(*args)}


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _slots(s):
    """The soldier's 4 places as given: 0 up, 1 right, 2 down, 3 left on the game's weapon wheel; an empty place (0)
    stays one, only those after the last weapon are left out."""
    eq = list(s.get("equipment") or [])
    while eq and not eq[-1]:
        eq.pop()
    return eq


def _soldiers(profile):
    unit = profile.get("unit") if isinstance(profile, dict) else None
    return unit.get("soldiers") if isinstance(unit, dict) else None


def _plus_fill(s, rng):
    """A profile soldier (MPO+) -> unitgen's soldier: maxima and caps = the values; certified bases under them and
    experience, as the generator (a base under the value needs experience, the game's level-up rule)."""
    life, st = s["life"], s["stamina"]
    life_base = max(1, min(life, 100 + rng.randint(0, max(0, life - 100)) // 2))
    st_base = max(10, min(st, (st * 2 // 3) // 10 * 10))
    grown = life > life_base or st > st_base
    return {"name": s["name"], "type": s["type"],
            "life": life, "life_max": life, "life_base": life_base, "life_cap": life,
            "stamina": st, "stamina_max": st, "stamina_base": st_base, "stamina_cap": -(-st // 10) * 10,
            "grades": dict(s["grades"]), "grade_caps": dict(s["grades"]),
            "perks": sorted(s.get("perks") or [], key=R.TRAITS.index),
            "equipment": _slots(s),
            "experience": rng.randint(1000, 30000) if grown else 0}


def _mpo_fill(s):
    life, stamina, grades = U.mpo_values(s["type"])
    return {"name": s["name"], "type": s["type"],
            "life": life, "life_max": life, "life_base": life,
            "stamina": stamina, "stamina_max": stamina, "stamina_base": stamina,
            "grades": grades, "perks": list(U.IMPORTANT_PERKS),
            "equipment": _slots(s)}


def to_unit(profile, region, tag=U.DEFAULT_TAG, regions=None, characters=None):
    """The unit (mpohost-unit/1) made from a valid profile exactly (no random draw; the seed only feeds the derived
    bases, experience and, in the writer, the certificate keys). regions, characters: as validate."""
    errs = validate(profile, region, regions=regions, characters=characters)
    if errs:
        raise U.UnitError("; ".join("%s: %s" % (e["path"], e["text"]) for e in errs[:3]))
    game = profile["game"]
    seed = profile["unit"].get("seed", 0)
    rng = random.Random("profile/%s/%s/%s" % (game, region, seed))
    sol = []
    for s in profile["unit"]["soldiers"]:
        if "unique" in s:
            x = CH.soldier(characters, game, region, s["unique"], s["name"])
            if game == "mpoplus" and s.get("edited") is True:
                x = CH.edit(x, s["life"], s["stamina"], s["grades"], s.get("perks") or [])
            sol.append(dict(x, equipment=_slots(s)))
        else:
            sol.append(_mpo_fill(s) if game == "mpo" else _plus_fill(s, rng))
    unit = {"format": U.FORMAT, "game": game, "region": region, "disc": U.disc_of(game, region),
            "profile": "custom" if game == "mpoplus" else "owner", "seed": seed, "tag": tag, "soldiers": sol}
    if TM.region_set(regions) != TM.REGIONS:
        unit["regions"] = list(TM.region_set(regions))
    unit["digest"] = U.digest(unit)
    bad = U.validate(unit, characters=characters)
    if bad:
        raise U.UnitError("the unit of this profile fails: " + "; ".join(bad[:3]))
    return unit


def clean(profile):
    """(profile, dropped) for a profile from a file: a copy whose places holding an item no soldier can use online
    (anything but loadout.ITEMS) are empty, and one "item_dropped" note [item id] per place. Weapons stay as they are
    (validate says what is wrong with them)."""
    out = []
    p = copy.deepcopy(profile)
    for i, s in enumerate(_soldiers(p) or []):
        eq = s.get("equipment") if isinstance(s, dict) else None
        for k, w in enumerate(eq if isinstance(eq, list) else []):
            if _is_int(w) and w & R.EMPTY_FLAG and w & ~R.EMPTY_FLAG not in L.ITEMS:
                eq[k] = 0
                if w & ~R.EMPTY_FLAG:
                    out.append(_r("unit.soldiers[%d].equipment[%d]" % (i, k), "item_dropped", w & ~R.EMPTY_FLAG))
    return p, out


def notes(profile, region, regions=None):
    """What players on other discs see: one note per soldier and region whose disc shows another character under the
    soldier's type (not an error)."""
    out = []
    game = profile.get("game") if isinstance(profile, dict) else None
    if game not in U.GAMES or region not in U.REGIONS:
        return out
    for i, s in enumerate(_soldiers(profile) or []):
        t = s.get("type") if isinstance(s, dict) else None
        if not _is_int(t) or not TM.exists(game, region, t):
            continue
        for r, x in TM.seen_in(game, region, t).items():
            if r in TM.region_set(regions) and x["state"] == "other":
                out.append(_r("unit.soldiers[%d].type" % i, "type_other_character", r, x["name"] or "?"))
    return out


def validate(profile, region, plausible=None, room=None, max_soldiers=U.MAX_SOLDIERS, regions=None, characters=None):
    """Every rule the profile breaks, per field ([] = it can be saved and written). characters: the disc's table of
    unique characters (characters.py), needed for a unit that holds one."""
    if not isinstance(profile, dict) or profile.get("format") != FORMAT:
        return [_r("format", "format")]
    game = profile.get("game")
    if game not in U.GAMES or region not in U.REGIONS:
        return [_r("game", "game")]
    e = []
    name = profile.get("name")
    if name is not None and (not isinstance(name, str) or not 1 <= len(name) <= DOLL_NAME_MAX
                             or any(not 32 <= ord(c) < 127 for c in name) or name != name.strip()):
        e.append(_r("name", "doll_name"))
    if profile.get("level", "auto") != "auto" and profile.get("level") not in L.LEVELS:
        e.append(_r("level", "level"))
    lo, hi = profile.get("auto_min", 1), profile.get("auto_max", 10)
    if lo not in L.LEVELS or hi not in L.LEVELS or lo > hi:
        e.append(_r("auto_min", "auto_range"))
    if profile.get("fit", "refuse") not in FITS:
        e.append(_r("fit", "fit"))
    unit = profile.get("unit")
    if isinstance(unit, dict) and "seed" in unit and not _is_int(unit["seed"]):
        e.append(_r("unit.seed", "seed"))
    sol = _soldiers(profile)
    top = min(U.MAX_SOLDIERS, max_soldiers)
    if not isinstance(sol, list) or len(sol) < 1:
        return e + [_r("unit.soldiers", "too_few_soldiers", 4 if game == "mpo" else 1)]
    if len(sol) > top:
        e.append(_r("unit.soldiers", "too_many_soldiers", top))
    if game == "mpo" and len(sol) < U.MAX_SOLDIERS:
        e.append(_r("unit.soldiers", "too_few_soldiers", U.MAX_SOLDIERS))
    rs = TM.region_set(regions if regions is not None else (room or {}).get("regions"))
    ptab = (plausible or {}).get("regions", {}).get(region) if game == "mpoplus" else None
    names = [s.get("name") for s in sol if isinstance(s, dict)]
    for i, s in enumerate(sol):
        p = "unit.soldiers[%d]" % i
        if not isinstance(s, dict):
            e.append(_r(p, "soldier"))
            continue
        e += _soldier(game, region, s, p, ptab, rs)
        if isinstance(s.get("name"), str) and names.count(s.get("name")) > 1:
            e.append(_r(p + ".name", "name_twice"))
        if "unique" in s and [x.get("unique") for x in sol if isinstance(x, dict)].count(s["unique"]) > 1:
            e.append(_r(p + ".type", "character_twice"))
        if "unique" in s and characters is None:
            e.append(_r(p + ".type", "characters_missing"))
    if room:
        e += room_reasons(profile, room)
    return e


def _soldier(game, region, s, p, ptab, rs):
    e = []
    n = s.get("name")
    if not isinstance(n, str) or not 1 <= len(n) <= U.NAME_MAX or any(c not in U.NAME_CHARS for c in n) \
            or n != n.strip():
        e.append(_r(p + ".name", "name_chars"))
    elif game == "mpo" and _is_int(s.get("unique")) and s["unique"] in CH.ids(game):
        if n != CH.MPO_NAMES[s["unique"]]:
            e.append(_r(p + ".name", "character_name", CH.MPO_NAMES[s["unique"]]))
    elif not n.startswith(U.DEFAULT_TAG + " "):
        e.append(_r(p + ".name", "name_tag", U.DEFAULT_TAG + " "))
    t = s.get("type")
    who = s.get("unique")
    own = CH.own_weapon(who) if _is_int(who) and who in CH.ids(game) else None
    entry = ptab.get(str(t)) if ptab is not None and _is_int(t) and "unique" not in s else None
    if not _is_int(t) or not 0 <= t < U.type_bound(game, region):
        e.append(_r(p + ".type", "type_unknown"))
    elif "unique" in s:
        if not _is_int(who) or who not in CH.ids(game):
            e.append(_r(p + ".type", "character_unknown"))
        elif t != CH.type_of(game, region, who):
            e.append(_r(p + ".type", "character_type", TM.name(game, region, CH.type_of(game, region, who))))
        elif TM.crashes(game, t, rs):
            e.append(_r(p + ".type", "type_crashes_region", "/".join(TM.crashes(game, t, rs))))
    elif not U.type_ok(game, region, t) or TM.is_character(game, region, t):
        e.append(_r(p + ".type", "type_reserved"))
    elif TM.crashes(game, t, rs):
        e.append(_r(p + ".type", "type_crashes_region", "/".join(TM.crashes(game, t, rs))))
    elif ptab is not None and (entry is None or entry["unique_ids"]):
        e.append(_r(p + ".type", "type_not_plausible"))
    eq = s.get("equipment") or []
    if not isinstance(eq, list) or len(eq) > 4:
        e.append(_r(p + ".equipment", "equipment_slots"))
        eq = []
    allowed = U.MPO_PLAUSIBLE_EQUIPMENT if game == "mpo" else U.PLUS_PLAUSIBLE_EQUIPMENT
    used = [w for w in eq if w]
    if own and own not in used:
        e.append(_r(p + ".equipment", "character_weapon", TM.name(game, region, CH.type_of(game, region, who)),
                    L.WEAPON_NAMES[own]))
    for k, w in enumerate(eq):
        if w == 0 or (w == own and eq.index(w) == k):
            continue
        if _is_int(w) and w in R.RESERVED:
            e.append(_r("%s.equipment[%d]" % (p, k), "equipment_reserved"))
        elif not _is_int(w) or w not in allowed:
            e.append(_r("%s.equipment[%d]" % (p, k), "equipment_unknown"))
        elif L.removed_online(w, game):
            e.append(_r("%s.equipment[%d]" % (p, k), "item_banned"))
        elif L.class_of(w) is None:
            e.append(_r("%s.equipment[%d]" % (p, k), "equipment_unknown"))
        elif used.count(w) > 1 and eq.index(w) != k:
            e.append(_r("%s.equipment[%d]" % (p, k), "equipment_twice"))
    if game == "mpo" or ("unique" in s and s.get("edited") is not True):
        return e              # life, stamina, grades and perks: the owner's fixed caps (A4), or the character's own
    life, st = s.get("life"), s.get("stamina")
    if not _is_int(life) or not 1 <= life <= U.PLUS_LIFE_FREE:
        e.append(_r(p + ".life", "life_range", 1, U.PLUS_LIFE_FREE))
    if not _is_int(st) or not 1 <= st <= R.PLUS_STAMINA_MAX:
        e.append(_r(p + ".stamina", "stamina_range", 1, R.PLUS_STAMINA_MAX))
    grades = s.get("grades")
    if not isinstance(grades, dict) or sorted(grades) != sorted(R.SKILLS):
        e.append(_r(p + ".grades", "grades_missing"))
    else:
        for k in R.SKILLS:
            g, gp = grades[k], "%s.grades.%s" % (p, k)
            if g not in R.GRADES_PLUS:
                e.append(_r(gp, "grade_unknown", "/".join(R.GRADES_PLUS)))
    perks = s.get("perks") or []
    if not isinstance(perks, list):
        e.append(_r(p + ".perks", "perks_max", R.PLUS_TRAITS_MAX))
        return e
    if len(perks) > R.PLUS_TRAITS_MAX:
        e.append(_r(p + ".perks", "perks_max", R.PLUS_TRAITS_MAX))
    for k, q in enumerate(perks):
        if q not in R.TRAITS:
            e.append(_r("%s.perks[%d]" % (p, k), "perk_unknown"))
        elif perks.index(q) != k:
            e.append(_r("%s.perks[%d]" % (p, k), "perk_twice"))
    return e


def room_reasons(profile, room):
    """What keeps the profile's unit out of a room {"limits": bits, "need": soldiers per unit, "uniques": bool}."""
    e = []
    bits = room.get("limits", 0) or 0
    need = room.get("need")
    sol = _soldiers(profile) or []
    if need and profile.get("game") == "mpoplus" and len(sol) < need:
        e.append(_r("unit.soldiers", "room_need", need))
    for i, s in enumerate(sol):
        s = s if isinstance(s, dict) else {}
        for k, w in enumerate(s.get("equipment") or []):
            c = L.limit_hit(w, bits) if _is_int(w) and w else None
            if c:
                e.append(_r("unit.soldiers[%d].equipment[%d]" % (i, k), "weapon_class_limit", c))
        if s.get("unique") and not room.get("uniques"):
            e.append(_r("unit.soldiers[%d].type" % i, "room_unique"))
    return e


def fit_room(profile, room):
    """(profile, reasons): nothing to change -> (profile, []); with "fit": "derive", a copy whose soldiers carrying a
    prohibited weapon get the level's loadout draw for the room's limits instead (D9 a); with "refuse", or what a draw
    cannot mend (too few soldiers, a unique character, his own weapon), (None, reasons)."""
    reasons = room_reasons(profile, room)
    if not reasons:
        return profile, []
    bits = room.get("limits", 0) or 0
    if profile.get("fit", "refuse") != "derive" or any(r["code"] != "weapon_class_limit" for r in reasons) or any(
            "unique" in s and L.limit_hit(CH.own_weapon(s["unique"]) or 0, bits) for s in _soldiers(profile)):
        return None, reasons
    p = copy.deepcopy(profile)
    lv = p.get("level") if p.get("level") in L.LEVELS else p.get("auto_max", 7)
    rng = random.Random("fit/%s/%d" % (p["unit"].get("seed", 0), bits))
    for s in p["unit"]["soldiers"]:
        if any(L.limit_hit(w, bits) for w in s.get("equipment") or [] if w):
            grades = s.get("grades") if p["game"] == "mpoplus" else {k: "S" for k in R.SKILLS}
            drawn = L.draw({"grades": grades}, lv, p["game"], rng, bits)
            s["equipment"] = CH.carry(s["unique"], drawn) if "unique" in s else drawn
    return p, room_reasons(p, room)


def catalogue(game, region=None, plausible=None, characters=None):
    """What the doll editor's forms may offer. With a region (the doll's own disc): every recruit type of that disc, its
    name there, what players on the other regions' discs see for it ("seen": same / other + name / crash) and the
    regions it crashes ("crashes": not for a room they can join); with the private table, the types the game was seen
    to give and their A5 limits. region None: one catalogue for every disc of the game (the types that are the same
    character on all three, no per-type limits: the program can embed it). MPO: each type's fixed values (mpo_values) and
    "why" they are under the owner's caps (notes: mpo_grade_a, mpo_life). "characters": the unique characters a unit may
    hold (a soldier with "unique": id, that type, his own weapon in one of his places), with the values the game gives
    them when the disc's table is given; "characters_ok": this server can write them."""
    if game not in U.GAMES or region not in U.REGIONS + (None,):
        raise U.UnitError("game mpo|mpoplus, region US|EU|JP or none")
    ptab = (plausible or {}).get("regions", {}).get(region) if game == "mpoplus" and region else None

    def entry(t):
        d = {"type": t, "unique": False, "name": TM.name(game, region or "US", t)}
        if region:
            d["seen"] = TM.seen_in(game, region, t)
            d["crashes"] = TM.crashes(game, t)
        if game == "mpo" and not TM.is_character(game, region or "US", t):
            d["life"], d["stamina"], d["grades"] = U.mpo_values(t)
            d["why"] = ([_r("grades." + U.MPO_SPARE_SKILL, "mpo_grade_a", U.MPO_SPARE_SKILL)]
                        if d["grades"][U.MPO_SPARE_SKILL] != "S" else []) + (
                [_r("life", "mpo_life", d["life"])] if d["life"] < U.MPO_LIFE else [])
        return d

    if ptab:
        # "usual": the most the game gives a recruit of that type; no limit since 23/12 (A57), a program before that reads none either
        types = [{**entry(int(t)), "usual": {
                     "life": min(R.PLUS_LIFE_MAX, x["life_cap_max"]), "stamina": x["stamina_cap_max"],
                     "grades": {k: R.GRADES_PLUS[min(m, U.PLUS_GRADE_MAX)] for k, m in zip(R.SKILLS, x["skill_caps_max"])},
                     "perks_max": min(R.PLUS_TRAITS_MAX, x["perks_max"])}}
                 for t, x in sorted(ptab.items(), key=lambda kv: int(kv[0]))
                 if not x["unique_ids"] and U.type_ok(game, region, int(t)) and not TM.is_character(game, region, int(t))]
    elif region:
        types = [entry(t) for t in range(U.type_bound(game, region))
                 if U.type_ok(game, region, t) and not TM.is_character(game, region, t)]
    else:
        types = [entry(t) for t in TM.common_types(game, "US") if not TM.is_character(game, "US", t)]
    who = []
    for c in CH.ids(game):
        t = CH.type_of(game, region or "US", c)
        if not region and any(TM.counterpart(game, "US", t, r) != t for r in TM.REGIONS):
            continue
        w = CH.own_weapon(c)
        d = {"id": c, **entry(t), "unique": True, "soldier_name": CH.soldier_name(game, c), "name_fixed": game == "mpo",
             "weapon": w, "weapon_class": L.OWN_CLASSES.get(w)}
        if characters:
            x = CH.soldier(characters, game, region, c)
            d.update({k: x[k] for k in ("life", "stamina", "grades", "perks")})
            d["editable"] = game == "mpoplus"           # his values may be the owner's ("edited" in the profile)
        who.append(d)
    last = R.MPO_WEAPON_IDS if game == "mpo" else R.PLUS_WEAPON_IDS
    weapons = [{"id": w, "class": L.class_of(w), "reserved": w in R.RESERVED, "name": L.WEAPON_NAMES.get(w)}
               for w in range(1, last) if L.class_of(w) or w in R.RESERVED]
    items = [{"id": k, "code": R.EMPTY_FLAG | k, "class": L.class_of(R.EMPTY_FLAG | k), "name": n}
             for k, n in L.ITEMS.items()]
    out = {"format": CATALOGUE_FORMAT, "game": game, "region": region,
           "soldiers": {"min": 4 if game == "mpo" else 1, "max": U.MAX_SOLDIERS},
           "skills": list(R.SKILLS), "types": types, "characters": who, "characters_ok": bool(characters), "weapons": weapons, "items": items, "slots": 4,
           "limits": dict(L.LIMIT_BITS), "levels": {"min": 1, "max": 10}, "fit": list(FITS),
           "names": {"doll_max": DOLL_NAME_MAX, "soldier_max": U.NAME_MAX, "soldier_chars": U.NAME_CHARS,
                     "soldier_prefix": U.DEFAULT_TAG + " "},
           "codes": dict(CODES), "notes": dict(NOTES), "regions": list(TM.REGIONS), "plausible": bool(ptab)}
    if game == "mpo":
        out.update({"fixed": {"life": U.MPO_LIFE, "grade": "S", "perks": list(U.IMPORTANT_PERKS)},
                    "grades": ["S"], "perks": [], "perks_max": 0})
    else:
        out.update({"grades": list(R.GRADES_PLUS),
                    "life": {"min": 1, "max": U.PLUS_LIFE_FREE},
                    "stamina": {"min": 1, "max": R.PLUS_STAMINA_MAX, "step": 10},
                    "perks": [{"id": q, "bit": R.TRAITS.index(q)} for q in R.TRAITS], "perks_max": R.PLUS_TRAITS_MAX})
    return out
