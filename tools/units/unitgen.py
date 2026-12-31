# SPDX-License-Identifier: GPL-2.0-or-later
"""Bot units: generation and validation (no game data, no save access).

A unit is a JSON object (format "mpohost-unit/1") of 1 to 4 soldiers for one game and region,
made from a difficulty profile and a seed (same input, same unit). validate() refuses any unit
outside the owner's caps or the game's own record rules (records.py, the project's notes):

  MPO   at most 4 soldiers; life 210; every one of the 11 grades S; 4 perks from the important
        list; any ordinary soldier (owner, 21/12: "more variety"), with the most the European game's online check
        allows his type (mpo_values, onlinecheck.py): one grade at A for all but the scientists and the high
        official, less life for a few.
  MPO+  at most 4 soldiers; the draw takes different types, but one asked for several times is fine (owner, 21/12,
        A30: every one is a soldier of his own, the writer gives each his own ids); life at most 400 (server refuses 450); grades
        at most S3 (S2 when the life cap is over 300, the game's own recruit rule), S3 in the skill of a weapon from level 9 on
        only (BONUS_LEVEL); every grade at
        most its cap, life and stamina at most their caps, caps within the game's bounds; at most 4
        perks, all from the named trait list (and, with a plausibility table, from what the game gave
        that type); equipment never one of the six character weapons; experience set when life or stamina grew past the certified base.
  Both  a soldier with "unique": id is one of the game's unique characters (characters.py): only drawn when the caller
        gives the disc's character table, which it does for a room that admits them.
"""
import hashlib
import json
import random

import characters as CH
import loadout as L
import onlinecheck as OC
import records as R
import typemap as TM

FORMAT = "mpohost-unit/1"
GAMES = ("mpo", "mpoplus")
REGIONS = ("US", "EU", "JP")
DISCS = {("mpo", "US"): "ULUS10202", ("mpo", "EU"): "ULES00645", ("mpo", "JP"): "ULJM05193",
         ("mpoplus", "US"): "ULUS10290", ("mpoplus", "EU"): "ULES01003", ("mpoplus", "JP"): "ULJM05261"}
MAX_SOLDIERS = 4
NAME_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .-"
NAME_MAX = 15                       # +0x10, 16 bytes, +0x1F must stay 0
DEFAULT_TAG = "BOT"

# Owner's caps (Snake, 14/12/2026)
MPO_LIFE = 210
MPO_GRADE = R.GRADES_MPO.index("S")
MPO_PERKS = 4
PLUS_LIFE_OWNER_MAX = 400
PLUS_LIFE_FREE = R.SERVER_LIFE_LIMIT - 1     # a unit of the doll editor (A57, 23/12): the most SaveMGO lets a player have
PLUS_GRADE_MAX = R.GRADES_PLUS.index("S3")
PLUS_GRADE_MAX_HIGH_LIFE = R.GRADES_PLUS.index("S2")
# MPO+ multiplies the damage of a hit by 1 + x / 20 when the shooter has S3 (the game's SS) in the skill of the weapon he hits with; x = his
# kills and headshots less his deaths of the round (the project's notes). So an ordinary bot soldier has it from level 9 on only.
BONUS_GRADE = R.GRADES_PLUS.index("S3")
BONUS_SKILLS = R.SKILLS[:R.SKILLS.index("equipment")]       # the nine skills of weapons; equipment and medicine are never asked for
BONUS_LEVEL = 9

# Perks = the soldier skills of the game (+0x3C bits, at most 4 set). Ids follow the main programs'
# CA_* debug names; the in-game names are the players' list (the project's notes), matched by meaning.
PERK_NAMES = {
    "firearm_engineer": "Arms Specialist [GUESS]", "doctor_of_engineering": "Elite Engineer [GUESS]",
    "engineer": "Engineer", "pharmacist": "Chemist", "doctor": "Doctor", "dietitian": "Nutritionist",
    "surveyor": "Surveyor", "agent_provocateur": "Spy", "merchant": "Arms Dealer", "politician": "Politician",
    "athlete": "Athlete", "ball_game_player": "Quarterback", "artist": "Artist", "assassin": "Scout [GUESS]",
    "rescue": "Rescuer", "gambler": "Gambler", "carrier": "Deliveryman", "decoy": "Bait", "stuntman": "Stuntman"}
# the owner's "4 important perks" for MPO: placeholder until his list; all
# four exist in MPO (bits 0..16).
IMPORTANT_PERKS = ("athlete", "artist", "ball_game_player", "assassin")
# Skills that act in a match (players' list): preferred for the elite and max MPO+ profiles.
ONLINE_PERKS = ("athlete", "artist", "ball_game_player", "assassin", "rescue", "stuntman", "politician")
MPO_TRAIT_BITS = 17                 # MPO script loader accepts bits 0..16 (Bait, Stuntman are MPO+)
PLUS_NAMED_TRAITS = len(R.TRAITS)   # bits 0..18 named; 19, 20 (Headhunter, Acupuncturist) unplaced
# Equipment (+0x4C, 4 slots = up, right, down, left of the weapon wheel, 0 = empty, anywhere): a weapon id (1..41 MPO+, 1..32 MPO) or 0x4000 | item id;
# six weapons belong to characters (records.RESERVED). Units carry none unless the operator names ids.
PLUS_PLAUSIBLE_EQUIPMENT = tuple(i for i in range(1, R.PLUS_WEAPON_IDS) if i not in R.RESERVED) + \
    tuple(R.EMPTY_FLAG | i for i in range(R.PLUS_ITEM_IDS))
MPO_PLAUSIBLE_EQUIPMENT = tuple(i for i in range(1, R.MPO_WEAPON_IDS) if i not in R.RESERVED) + tuple(R.EMPTY_FLAG | i for i in range(R.MPO_ITEM_IDS))

# Soldier types (skins). MPO: any type under the bound. MPO+ without a plausibility table (the public
# fallback): the generic recruit types 20..45, numbered the same in the three regions (the save
# converter's TYPE_ROWS keep types 0..45 equal; types under 20 belong to characters), so a unit gets 4
# different characters on every disc; with a table, the types the game was seen to generate.
PLUS_DEFAULT_TYPES = tuple(range(20, 46))
PLAUSIBLE_MIN_SEEN = 1          # a type the game was seen to generate at least once
MPO_GENERIC_FIRST = 20          # MPO: types under 20 take a character's id (MPO US 0x336B8)

CALLSIGNS = ("VIPER", "COBRA", "RAVEN", "WOLF", "FOX", "HAWK", "LYNX", "BISON", "JACKAL", "MAMBA",
             "OTTER", "BADGER", "CONDOR", "HYENA", "PUMA", "ORCA", "IBEX", "GECKO", "KITE", "MOOSE")

# MPO+ profiles: (life range, grade range, perks range, stamina range)
PLUS_PROFILES = {
    "rookie": ((100, 160), (0, 2), (0, 1), (15000, 30000)),
    "regular": ((150, 220), (1, 3), (1, 2), (25000, 45000)),
    "veteran": ((220, 300), (2, 5), (1, 3), (40000, 65000)),
    "elite": ((301, 380), (3, 4), (2, 4), (55000, 85000)),
    "max": ((400, 400), (4, 4), (4, 4), (90000, 90000)),
}
PROFILES = tuple(PLUS_PROFILES)
MPO_STAMINA = 50000                 # at most, and what the type may have online (mpo_values)
MPO_SPARE_SKILL = "medicine"        # the one grade at A for a type that may not have every grade S


class UnitError(ValueError):
    pass


def disc_of(game, region):
    return DISCS[(game, region)]


def type_bound(game, region):
    return (R.MPO_TYPE_BOUND if game == "mpo" else R.PLUS_TYPE_BOUND)[region]


def type_ok(game, region, t):
    if not 0 <= t < type_bound(game, region):
        return False
    if game == "mpoplus" and (t == 0x12 or t == R.PLUS_SPECIAL_TYPE[region]):
        return False   # type 0x12 refused by the check; the special type needs its own weapon
    return True


def mpo_values(t):
    """LIFE, stamina and grades of an MPO bot soldier of type t: the owner's fixed caps (210, every grade S), or the nearest
    values the European game's online check allows that type (onlinecheck.py)."""
    lim = OC.limits(t)
    life, stamina = (min(MPO_LIFE, lim[0]), min(MPO_STAMINA, lim[1])) if lim else (MPO_LIFE, MPO_STAMINA)
    return life, stamina, {k: "A" if k == MPO_SPARE_SKILL and t not in OC.ALL_S_TYPES else "S" for k in R.SKILLS}


def _name(rng, tag, used):
    for _ in range(100):
        n = ("%s %s" % (tag, rng.choice(CALLSIGNS)))[:NAME_MAX].rstrip()
        if n not in used:
            return n
    return ("%s %d" % (tag, len(used) + 1))[:NAME_MAX]


def _grades(rng, lo, hi):
    return [rng.randint(lo, hi) for _ in R.SKILLS]


def generate(game, region, profile="max", seed=0, count=MAX_SOLDIERS, tag=DEFAULT_TAG, types=None,
             equipment=None, plausible=None, need=None, loadout=None, regions=None, characters=None):
    """A unit (dict). types: allowed soldier types (default: the game's pool, or the plausibility
    table's generic types); equipment: weapon / item ids for each soldier (default none);
    plausible: plausible.build() output, MPO+ only; need: the soldiers the room asks (MPO+ MEMBER
    RESTRICTION 1..4): refused before anything is made when the unit could hold fewer; loadout: {"level": 1..10,
    "limits": the room's WEAPON / ITEM LIMITS bits} draws each soldier's own equipment (loadout.py) instead of
    `equipment`; regions: the regions that can be in the room (default all three: a public room). No soldier
    ever gets a type that crashes the game of one of them (typemap.py), and the draw keeps to types that show
    the same character in all of them when there are enough; asked types that crash one are refused;
    characters: the disc's table of unique characters (characters.py), given only for a room that admits them
    (UNIQUE CHARACTER ADD, never REAL BATTLE): one unit in four then holds one, never one whose own weapon the
    loadout's limits prohibit; the other soldiers are the same as without it."""
    if game not in GAMES or region not in REGIONS or profile not in PROFILES:
        raise UnitError("game mpo|mpoplus, region US|EU|JP, profile " + "|".join(PROFILES))
    if not 1 <= count <= MAX_SOLDIERS:
        raise UnitError("1 to 4 soldiers")
    if need is not None and not (isinstance(need, int) and 1 <= need <= MAX_SOLDIERS):
        raise UnitError("need: the room's soldiers per unit, 1 to 4")
    if loadout is not None:
        if equipment:
            raise UnitError("equipment or loadout, not both")
        if not isinstance(loadout, dict) or loadout.get("level") not in range(1, 11) or \
                not isinstance(loadout.get("limits", 0), int):
            raise UnitError("loadout: {level: 1..10, limits: the room's limit bits}")
    if need and count < need:
        raise UnitError("the room asks units of %d soldiers (MEMBER RESTRICTION) and the unit would hold %d"
                        % (need, count))
    if not tag or any(c not in NAME_CHARS for c in tag) or len(tag) > 6:
        raise UnitError("tag: 1 to 6 of " + NAME_CHARS)
    rng = random.Random("%s/%s/%s/%d" % (game, region, profile, seed))
    ptab = None
    if plausible and game == "mpoplus":
        ptab = plausible.get("regions", {}).get(region)
        if not ptab:
            raise UnitError("the plausibility table has no %s entry" % region)
    try:
        room = TM.region_set(regions)
    except ValueError as x:
        raise UnitError(str(x))
    if types:
        pool = list(types)
        bad = {t: TM.crashes(game, t, room) for t in pool if type_ok(game, region, t)}
        bad = {t: r for t, r in bad.items() if r}
        if bad:
            raise UnitError("a soldier type crashes another region's game: " + ", ".join(
                "type 0x%02X on %s" % (t, "/".join(r)) for t, r in sorted(bad.items())))
    elif game == "mpo":
        pool = list(range(MPO_GENERIC_FIRST, type_bound(game, region)))
    elif ptab:
        pool = sorted(int(t) for t, e in ptab.items() if not e["unique_ids"] and not TM.is_character(game, region, int(t))
                      and (e["seen"] >= PLAUSIBLE_MIN_SEEN or e.get("disc")))
    else:
        pool = list(PLUS_DEFAULT_TYPES)
    if ptab:
        pool = [t for t in pool if str(t) in ptab]
    pool = [t for t in pool if type_ok(game, region, t) and not TM.crashes(game, t, room)]
    if not types:
        same = [t for t in pool if t in TM.common_types(game, region, room)]
        if len(same) >= max(count, need or 0):
            pool = same
    if not pool or count < 1:
        raise UnitError("no usable soldier type")
    # different types while there are enough, then some again (A30)
    picks = rng.sample(pool, count) if len(pool) >= count else rng.sample(pool, len(pool)) + rng.choices(pool, k=count - len(pool))
    soldiers, names = [], set()
    for t in picks:
        name = _name(rng, tag, names)
        names.add(name)
        s = _mpo_soldier(rng, t, name, equipment) if game == "mpo" else _plus_soldier(
            rng, t, name, profile, equipment, ptab.get(str(t)) if ptab else None, bool(loadout) and loadout["level"] >= BONUS_LEVEL)
        soldiers.append(s)
    if characters is not None and not types:
        _add_character(characters, game, region, room, soldiers, names, tag, profile, seed, loadout)
    if loadout is not None:
        lrng = random.Random("%s/%s/%s/%d/loadout" % (game, region, profile, seed))
        for s in soldiers:
            drawn = L.draw(s, loadout["level"], game, lrng, loadout.get("limits", 0))
            s["equipment"] = CH.carry(s["unique"], drawn) if "unique" in s else drawn
    unit = {"format": FORMAT, "game": game, "region": region, "disc": disc_of(game, region),
            "profile": profile if game == "mpoplus" else "owner", "seed": seed, "tag": tag,
            "soldiers": soldiers}
    if loadout is not None:
        unit["loadout"] = {"level": loadout["level"], "limits": loadout.get("limits", 0)}
    if ptab:
        unit["plausible"] = table_digest(plausible)
    if room != TM.REGIONS:
        unit["regions"] = list(room)
    unit["digest"] = digest(unit)
    errs = validate(unit, plausible if ptab else None, characters=characters)
    if errs:
        raise UnitError("generated unit fails its own validation: " + "; ".join(errs))
    return unit


def _add_character(table, game, region, room, soldiers, names, tag, profile, seed, loadout):
    """Puts one unique character in the last place of one unit in four (its own random stream: the rest of the unit
    stays what the seed gives without characters)."""
    rng = random.Random("%s/%s/%s/%d/character" % (game, region, profile, seed))
    if rng.random() >= CH.UNIT_SHARE:
        return
    pool = CH.allowed(game, region, room, (loadout or {}).get("limits", 0))
    if not pool:
        return
    cid = rng.choice(pool)
    names.discard(soldiers[-1]["name"])
    try:
        soldiers[-1] = CH.soldier(table, game, region, cid, CH.soldier_name(game, cid, tag)[:NAME_MAX].rstrip())
    except CH.CharacterError as x:
        raise UnitError(str(x))


def _mpo_soldier(rng, t, name, equipment):
    perks = list(IMPORTANT_PERKS[:MPO_PERKS])
    life, stamina, grades = mpo_values(t)
    return {"name": name, "type": t,
            "life": life, "life_max": life, "life_base": life,
            "stamina": stamina, "stamina_max": stamina, "stamina_base": stamina,
            "grades": grades,
            "perks": perks, "equipment": list(equipment or [])}


def _plus_soldier(rng, t, name, profile, equipment, entry=None, bonus=False):
    """entry: the plausibility table's line for type t (what the game gave that type), or None. bonus: he may have S3 in the skill of a
    weapon (BONUS_LEVEL)."""
    (l0, l1), (g0, g1), (p0, p1), (s0, s1) = PLUS_PROFILES[profile]
    cap_lim = min(R.PLUS_LIFE_MAX, entry["life_cap_max"]) if entry else R.PLUS_LIFE_MAX
    life = min(rng.randint(l0, l1), cap_lim, PLUS_LIFE_OWNER_MAX)
    life_cap = min(cap_lim, life + rng.choice((0, 0, 10, 20, 40)))
    if life <= 300 < life_cap:
        life_cap = 300           # keep S3 possible for soldiers sold as <= 300
    top = PLUS_GRADE_MAX_HIGH_LIFE if life_cap > 300 else PLUS_GRADE_MAX
    tops = [min(top, c) for c in entry["skill_caps_max"]] if entry else [top] * 11
    if not bonus:
        tops = [min(tp, BONUS_GRADE - 1) if k in BONUS_SKILLS else tp for k, tp in zip(R.SKILLS, tops)]
    grades = [min(g, tp) for g, tp in zip(_grades(rng, g0, g1), tops)]
    caps = [min(tp, g + rng.choice((0, 0, 1))) for g, tp in zip(grades, tops)]
    st_lim = min(R.PLUS_STAMINA_MAX, entry["stamina_cap_max"]) if entry else R.PLUS_STAMINA_MAX
    stamina = min(rng.randint(s0, s1), st_lim) // 10 * 10
    stamina_cap = min(st_lim // 10 * 10, stamina + rng.choice((0, 0, 5000)))
    life_base = max(60, min(life, life - rng.randint(0, max(0, life - 100)) // 2))
    stamina_base = max(10000, stamina - rng.randint(0, stamina // 3)) // 10 * 10
    stamina_base = min(stamina_base, stamina)
    grown = life > life_base or stamina > stamina_base
    exp = rng.randint(1000, 30000) if grown else 0       # scale; the check needs 1..50000
    pool = ONLINE_PERKS if profile in ("elite", "max") else R.TRAITS
    n = rng.randint(p0, p1)
    if entry:
        allowed = [R.TRAITS[b] for b in entry["perk_bits"] if b < len(R.TRAITS)]
        pool = [p for p in pool if p in allowed] or allowed
        n = min(n, entry["perks_max"], len(pool))
    perks = sorted(rng.sample(pool, n), key=R.TRAITS.index)
    return {"name": name, "type": t,
            "life": life, "life_max": life, "life_base": life_base, "life_cap": life_cap,
            "stamina": stamina, "stamina_max": stamina, "stamina_base": stamina_base, "stamina_cap": stamina_cap,
            "grades": {k: R.GRADES_PLUS[v] for k, v in zip(R.SKILLS, grades)},
            "grade_caps": {k: R.GRADES_PLUS[v] for k, v in zip(R.SKILLS, caps)},
            "perks": perks, "equipment": list(equipment or []), "experience": exp}


def table_digest(plausible):
    return hashlib.sha256(json.dumps(plausible, sort_keys=True).encode()).hexdigest()[:16]


def digest(unit):
    body = {k: v for k, v in unit.items() if k != "digest"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def bonus_skills(grades):
    """The skills of weapons in which these 11 grade bytes give the damage bonus."""
    return [k for k, g in zip(R.SKILLS, grades) if g >= BONUS_GRADE and k in BONUS_SKILLS]


def grade_values(game, grades):
    scale = R.GRADES_MPO if game == "mpo" else R.GRADES_PLUS
    if not isinstance(grades, dict) or sorted(grades) != sorted(R.SKILLS):
        raise UnitError("grades: one letter for each of " + ", ".join(R.SKILLS))
    out = []
    for k in R.SKILLS:
        if grades[k] not in scale:
            raise UnitError("grade %r of %s is not one of %s" % (grades[k], k, "/".join(scale)))
        out.append(scale.index(grades[k]))
    return out


def validate(unit, plausible=None, regions=None, characters=None):
    """[] or the list of every rule the unit breaks (and, with plausible, every soldier outside
    what the game gave its type). regions: the regions that can be in the room (default: those the unit
    was made for, else all three); a type that crashes the game of one of them is always refused.
    characters: the disc's table, to check a unique character's values against the game's own."""
    e = []
    try:
        game, region = unit["game"], unit["region"]
        sol = unit["soldiers"]
    except (KeyError, TypeError):
        return ["not a unit (game, region, soldiers)"]
    if unit.get("format") != FORMAT:
        e.append("format is not " + FORMAT)
    if game not in GAMES or region not in REGIONS:
        return e + ["game or region unknown"]
    if unit.get("disc") != disc_of(game, region):
        e.append("disc does not match game and region")
    if not isinstance(sol, list) or not 1 <= len(sol) <= MAX_SOLDIERS:
        return e + ["a unit holds 1 to 4 soldiers"]
    tag = unit.get("tag") or ""
    names = [s.get("name", "") for s in sol]
    if len(set(names)) != len(names):
        e.append("two soldiers with one name")
    who = [s["unique"] for s in sol if "unique" in s]
    if len(set(map(str, who))) != len(who):
        e.append("the same unique character twice")
    ptab = (plausible or {}).get("regions", {}).get(region) if game == "mpoplus" else None
    if plausible and unit.get("plausible") not in (None, table_digest(plausible)):
        e.append("the unit was made with another plausibility table")
    try:
        room = TM.region_set(regions if regions is not None else unit.get("regions"))
    except (ValueError, TypeError):
        room = TM.REGIONS
        e.append("regions: one or more of US, EU, JP")
    for i, s in enumerate(sol):
        e += ["soldier %d: %s" % (i + 1, x) for x in _validate_soldier(game, region, s, tag, game == "mpoplus" and unit.get("profile") == "custom")]
        # drawn for a level (a unit of the doll editor has none: its owner's grades are his choice; a unique character has the game's)
        level = (unit.get("loadout") or {}).get("level")
        if game == "mpoplus" and level and level < BONUS_LEVEL and "unique" not in s:
            try:
                e += ["soldier %d: MPO+: S3 in the skill %s under level %d" % (i + 1, k, BONUS_LEVEL) for k in bonus_skills(grade_values(game, s.get("grades")))]
            except UnitError:
                pass                # said above
        t = s.get("type")
        crash = TM.crashes(game, t, room) if isinstance(t, int) and type_ok(game, region, t) else []
        if crash:
            e.append("soldier %d: type 0x%02X crashes the game on %s discs" % (i + 1, t, "/".join(crash)))
        if "unique" in s:
            e += ["soldier %d: %s" % (i + 1, x) for x in CH.problems(game, region, s, characters)]
        elif isinstance(t, int) and type_ok(game, region, t) and TM.is_character(game, region, t):
            e.append("soldier %d: type 0x%02X belongs to a unique character" % (i + 1, t))
        elif ptab is not None:
            e += ["soldier %d: %s" % (i + 1, x) for x in _validate_plausible(s, ptab)]
    if unit.get("digest") not in (None, digest(unit)):
        e.append("digest does not match the content")
    return e


def _int(s, k):
    v = s.get(k)
    if not isinstance(v, int) or isinstance(v, bool):
        raise UnitError("%s missing or not an integer" % k)
    return v


def _validate_soldier(game, region, s, tag, own=False):
    """own: a unit of the doll editor (MPO+): its owner's values, only what the game's record check asks (A57)."""
    e, free = [], own
    life_most = PLUS_LIFE_FREE if free else PLUS_LIFE_OWNER_MAX
    try:
        name = s.get("name", "")
        if not isinstance(name, str) or not 1 <= len(name) <= NAME_MAX or any(c not in NAME_CHARS for c in name) \
                or name != name.strip():
            e.append("name: 1 to 15 of " + NAME_CHARS)
        elif tag and not name.startswith(tag) and not (game == "mpo" and "unique" in s):
            e.append("name does not carry the bot tag %r" % tag)
        t = _int(s, "type")
        if not type_ok(game, region, t):
            e.append("type %d not usable on %s %s" % (t, game, region))
        life, lmax, lbase = _int(s, "life"), _int(s, "life_max"), _int(s, "life_base")
        st, smax, sbase = _int(s, "stamina"), _int(s, "stamina_max"), _int(s, "stamina_base")
        grades = grade_values(game, s.get("grades"))
        perks = s.get("perks") or []
        abil = s.get("equipment") or []
        own = R.RESERVED if "unique" in s else ()         # whose it is: characters.problems
        if not isinstance(perks, list) or len(set(perks)) != len(perks):
            e.append("perks: a list without repeats")
        if not isinstance(abil, list) or len(abil) > 4 or len({a for a in abil if a}) != len([a for a in abil if a]):
            e.append("equipment: at most 4, no repeats")
            abil = []
        elif any(isinstance(a, int) and L.removed_online(a, game) for a in abil):
            e.append("equipment: an item the game takes away online (loadout.REMOVED_ITEMS)")
        if game == "mpo" and "unique" in s:
            if any(a and a not in MPO_PLAUSIBLE_EQUIPMENT for a in abil if a not in own):
                e.append("MPO: equipment outside weapons 1..32 / items 0x4000+0..41")
        elif game == "mpo":
            vlife, vstamina, vgrades = mpo_values(t)
            if (life, lmax) != (vlife, vlife):
                e.append("MPO: life must be %d" % vlife)
            if lbase != lmax:
                e.append("MPO: life base equals the maximum")
            if s.get("grades") != vgrades:
                e.append("MPO: every grade must be S" + ("" if t in OC.ALL_S_TYPES else " but %s at A" % MPO_SPARE_SKILL))
            if not 0 < st <= smax <= vstamina or sbase != smax:
                e.append("MPO: stamina 1..%d, base = maximum" % vstamina)
            if len(perks) != MPO_PERKS or any(p not in IMPORTANT_PERKS for p in perks):
                e.append("MPO: exactly 4 perks from the important list %s" % (IMPORTANT_PERKS,))
            if any(R.TRAITS.index(p) >= MPO_TRAIT_BITS for p in perks if p in R.TRAITS):
                e.append("MPO: perk not in the MPO trait range")
            if any(a and a not in MPO_PLAUSIBLE_EQUIPMENT for a in abil if a not in own):
                e.append("MPO: equipment outside weapons 1..32 / items 0x4000+0..41, or a character's own weapon")
        else:
            lcap, scap, exp = _int(s, "life_cap"), _int(s, "stamina_cap"), _int(s, "experience")
            caps = grade_values(game, s.get("grade_caps"))
            if not 0 < life <= lmax <= life_most:
                e.append("MPO+: life 1..%d and at most its maximum" % life_most)
            if lmax >= R.SERVER_LIFE_LIMIT:
                e.append("life refused by the server (>= 450)")
            if not lmax <= lcap <= R.PLUS_LIFE_MAX:
                e.append("MPO+: life cap between the maximum and %d" % R.PLUS_LIFE_MAX)
            if not 0 < lbase <= 0xFFFF:
                e.append("MPO+: life base 1..65535")
            if not 0 < st <= smax <= scap <= R.PLUS_STAMINA_MAX or scap % 10:
                e.append("MPO+: stamina <= maximum <= cap <= %d, cap a multiple of 10" % R.PLUS_STAMINA_MAX)
            if not 0 < sbase:
                e.append("MPO+: stamina base > 0")
            top = PLUS_GRADE_MAX_HIGH_LIFE if lcap > 300 and not free else PLUS_GRADE_MAX
            if any(c > top for c in caps):
                e.append("MPO+: grade cap over %s (life cap %d)" % (R.GRADES_PLUS[top], lcap))
            if any(g > c for g, c in zip(grades, caps)):
                e.append("MPO+: a grade over its cap")
            if not 0 <= exp <= R.PLUS_EXP_MAX:
                e.append("MPO+: experience 0..%d" % R.PLUS_EXP_MAX)
            if exp == 0 and (lmax > lbase or smax > sbase):
                e.append("MPO+: life or stamina over its base needs experience > 0")
            if len(perks) > R.PLUS_TRAITS_MAX or any(p not in R.TRAITS for p in perks):
                e.append("MPO+: at most 4 perks, from the named traits")
            if any(a and a not in PLUS_PLAUSIBLE_EQUIPMENT for a in abil if a not in own):
                e.append("MPO+: equipment outside weapons 1..41 / items 0x4000+0..58, or a character's own weapon")
    except UnitError as x:
        e.append(str(x))
    return e


def _validate_plausible(s, ptab):
    """What the game gave the soldier's type (plausible.build)."""
    try:
        entry = ptab.get(str(s["type"]))
        if entry is None:
            return ["type %d never seen generated by the game" % s["type"]]
        e = []
        if entry["unique_ids"]:
            e.append("type %d is a unique character's" % s["type"])
        bits = [R.TRAITS.index(p) for p in s.get("perks", []) if p in R.TRAITS]
        if any(b not in entry["perk_bits"] for b in bits):
            e.append("a perk the game never gave type %d" % s["type"])
        if len(bits) > entry["perks_max"]:
            e.append("more perks than the game gave type %d (%d)" % (s["type"], entry["perks_max"]))
        if s["life_cap"] > entry["life_cap_max"] or s["stamina_cap"] > entry["stamina_cap_max"]:
            e.append("life or stamina cap over what the game gave type %d" % s["type"])
        caps = grade_values("mpoplus", s["grade_caps"])
        if any(c > m for c, m in zip(caps, entry["skill_caps_max"])):
            e.append("a skill cap over what the game gave type %d" % s["type"])
        return e
    except (KeyError, UnitError) as x:
        return [str(x)]


def load(path):
    with open(path) as f:
        return json.load(f)


def dump(unit, path=None):
    text = json.dumps(unit, indent=1, sort_keys=False) + "\n"
    if path:
        with open(path, "w") as f:
            f.write(text)
    return text
