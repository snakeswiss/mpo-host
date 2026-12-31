# SPDX-License-Identifier: GPL-2.0-or-later
"""Soldier types (the record's +0x04, the "skin") across the regions: which ids a disc knows, which character each id
is there, and which ids crash another region's game (REQUIREMENTS A22 addenda 2 and 3). Data and rules only: no game
data, no save access, nothing of records.py.

Sources (the project's notes):
  - the discs' own type tables, read from the running game on the six discs (tools/units/probe_types.py): the number of
    entries (= the bound every accessor of the main program checks: MPO+ US 0x2B8B0, 0x2BA48, 0xF0FAC ...), the empty
    entry 0x12 of MPO+, and each entry's portrait key (+0x0C, the hash of its texture in solface.txp: PANEL.md), which is the
    same number on every disc for the same character: SAME_ROWS below is what those keys give, and it equals the project's save converter (its TYPE_ROWS);
  - the main programs' "is a character" test (MPO+ US 0x30CA8, EU 0x3173C, JP 0x30CB4): types under 0x14 and the three
    of RAIDEN, JOHNNY and OLD SNAKE;
  - the owner's sheet "MPO+ SOLDIER LIST HEXA" (136 rows, 21/12/2026): the names, and "CRASH (nothing else)" for US from
    0x7A, EU from 0x53, JP from 0x87 and 0x12 everywhere: exactly the tables' ends. Every row agrees with the keys.
An id travels as it is: a console that does not know it reads past its table or gets no entry (the crash of the sheet);
one that has another character under it shows that character.

`python3 -I tools/units/typemap.py` prints the project's notes, the whole list per disc.
"""

REGIONS = ("US", "EU", "JP")
BOUNDS = {"mpoplus": {"US": 0x7A, "EU": 0x53, "JP": 0x87}, "mpo": {"US": 0x36, "EU": 0x3A, "JP": 0x36}}
# Each disc's table of the types: link address of entry 0 in the running game (RAM: + 0x08804000), bytes an entry
MODEL_TABLES = {("mpoplus", "US"): (0x197814, 0x70), ("mpoplus", "EU"): (0x19F194, 0x70), ("mpoplus", "JP"): (0x197914, 0x70),
                ("mpo", "US"): (0x20E258, 0x64), ("mpo", "EU"): (0x217F78, 0x64), ("mpo", "JP"): (0x20E318, 0x64)}
EMPTY = {"mpoplus": (0x12,), "mpo": ()}           # no entry on any disc ("formerly Big Boss, naked torso" [SHEET])
COMMON_LAST = 0x2D                                # 0x00..0x2D: the same character under the same id on all six discs
CHARACTER_FIRST_GENERIC = 0x14                    # types under it belong to characters (0x13 = GA-KO)
PLUS_CHARACTERS = {"US": 0x3B, "EU": 0x47, "JP": 0x43}     # + 0..2: RAIDEN, JOHNNY, OLD SNAKE

# MPO+: the same character under another id, (US, EU, JP), from the entries' portrait keys
SAME_ROWS = tuple((0x2E + k, 0x3A + k, 0x36 + k) for k in range(23)) + ((0x45, 0x51, 0x83), (0x46, 0x52, 0x84))

_COMMON_NAMES = (
    "Naked Snake|Null|EVA|Para-Medic|Ocelot|Major Zero|Raikov|Gene|Python|Ursula|Elisa|Teliko|Venus|Cunningham|Sigint|"
    "Sokolov|Roy Campbell|Jonathan|-|GA-KO soldier|USSR male soldier A|USSR male soldier B|USSR male soldier C|"
    "USSR male soldier D|FOX Unit soldier A|FOX Unit soldier B|FOX Unit soldier C|Female officer A|Female officer B|"
    "Female officer C|Male scientist A|Male scientist B|Male scientist C|Female scientist A|Female scientist B|"
    "Female scientist C|Maintenance crew A|Maintenance crew B|Maintenance crew C|High-rank officer A|"
    "High-rank officer B|High-rank officer C|High official|Ocelot Unit male soldier|KGB soldier|GRU soldier").split("|")
_ROW_NAMES = (
    "Gurlukovich soldier|High-Tech soldier|Tengu soldier|SEAL|USSR female soldier A|USSR female soldier B|"
    "USSR female soldier C|USSR female soldier D|USSR female soldier E|USSR female soldier F|"
    "Ocelot Unit female soldier A|Ocelot Unit female soldier B|Ocelot Unit female soldier C|Raiden|Johnny|Old Snake|"
    "Genome Soldier (white)|Genome Soldier (red)|Genome Soldier (blue)|Genome Soldier (green)|Genome Soldier (yellow)|"
    "Genome Soldier (black)|Genome Soldier (pink)|Two-Han Princess soldier|Hidechan soldier").split("|")
_US_STATES = (
    "Washington D.C.|Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|"
    "Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|"
    "Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|"
    "Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|"
    "Washington|West Virginia|Wisconsin|Wyoming").split("|")
_EU_NATIONS = ("United Kingdom|France|Germany|Spain|Italy|Shetland|Norway|Finland|Denmark|Portugal|Netherlands|"
               "Greece").split("|")
_JP_SHOPS = ("Bic Camera|Yodobashi Camera|Sakuraya|Furuhon Ichiba|WonderGOO|Sofmap|Joshin Denki|"
             "TV Panic / Wanpaku / COMG!").split("|")
_JP_PREFECTURES = (
    "Hokkaido|Aomori|Iwate|Miyagi|Akita|Yamagata|Fukushima|Ibaraki|Tochigi|Gunma|Saitama|Chiba|Tokyo|Kanagawa|Niigata|"
    "Toyama|Ishikawa|Fukui|Yamanashi|Nagano|Gifu|Shizuoka|Aichi|Mie|Shiga|Kyoto|Osaka|Hyogo|Nara|Wakayama|Tottori|"
    "Shimane|Okayama|Hiroshima|Yamaguchi|Tokushima|Kagawa|Ehime|Kochi|Fukuoka|Saga|Nagasaki|Kumamoto|Oita|Miyazaki|"
    "Kagoshima|Okinawa").split("|")
_JP_PRESS = "GEO|Famitsu|Dengeki PlayStation|Arms Magazine|NTT East|Quiz Magic Academy|Mahjong Fight Club".split("|")


def _names():
    plus = {r: dict(enumerate(_COMMON_NAMES)) for r in REGIONS}
    for row, name in zip(SAME_ROWS, _ROW_NAMES):
        for r, t in zip(REGIONS, row):
            plus[r][t] = name
    plus["US"].update({0x47 + k: n + " soldier" for k, n in enumerate(_US_STATES)})
    plus["EU"].update({0x2E + k: n + " soldier" for k, n in enumerate(_EU_NATIONS)})
    plus["JP"].update({0x2E + k: n + " soldier" for k, n in enumerate(_JP_SHOPS)})
    plus["JP"].update({0x4D + k: n + " soldier" for k, n in enumerate(_JP_PREFECTURES)})
    plus["JP"].update({0x7C + k: n + " soldier" for k, n in enumerate(_JP_PRESS)})
    plus["JP"].update({0x85: "Championship soldier", 0x86: "NTT West soldier"})
    # MPO (classic): 0x2E and up are the EU nations on EU; on JP and US the same portrait keys as the JP shops
    mpo = {r: dict(enumerate(_COMMON_NAMES)) for r in REGIONS}
    mpo["EU"].update({t: plus["EU"][t] for t in range(0x2E, 0x3A)})
    mpo["JP"].update({t: plus["JP"][t] for t in range(0x2E, 0x36)})
    mpo["US"].update({t: plus["JP"][t] for t in range(0x2E, 0x36)})
    for d in plus.values():
        d.pop(0x12)
    mpo_12 = "Big Boss (naked torso)"
    for d in mpo.values():
        d[0x12] = mpo_12
    return {"mpoplus": plus, "mpo": mpo}


NAMES = _names()


def region_set(regions=None):
    """The regions that can be in a room: None = any region may join (a public room)."""
    if regions is None:
        return REGIONS
    out = tuple(r for r in REGIONS if r in regions)
    if not out or len(out) != len(set(regions)):
        raise ValueError("regions: one or more of US, EU, JP")
    return out


def exists(game, region, t):
    """The disc has an entry for this type."""
    return 0 <= t < BOUNDS[game][region] and t not in EMPTY[game]


def crashes(game, t, regions=None):
    """The regions of the room whose game has no entry for this type (it crashes there)."""
    return [r for r in region_set(regions) if not exists(game, r, t)]


def is_character(game, region, t):
    """A character's own type (Naked Snake .. GA-KO; MPO+ Raiden, Johnny, Old Snake), not a recruit's."""
    if t < CHARACTER_FIRST_GENERIC:
        return True
    return game == "mpoplus" and 0 <= t - PLUS_CHARACTERS[region] < 3


def counterpart(game, src, t, dst):
    """The id of the same character on another region's disc, or None when it has none."""
    if not exists(game, src, t):
        return None
    if t <= COMMON_LAST or src == dst:
        return t
    if game == "mpo":
        return t if {src, dst} == {"US", "JP"} else None
    a, b = REGIONS.index(src), REGIONS.index(dst)
    return next((row[b] for row in SAME_ROWS if row[a] == t), None)


def seen_in(game, src, t):
    """What players of the other regions get for a soldier of type t from a disc of region src:
    {region: {"state": "same" | "other" | "crash", "name": the character shown there or None}}."""
    out = {}
    for r in REGIONS:
        if r == src:
            continue
        if not exists(game, r, t):
            out[r] = {"state": "crash", "name": None}
        else:
            out[r] = {"state": "same" if counterpart(game, src, t, r) == t else "other",
                      "name": NAMES[game][r].get(t)}
    return out


def safe_types(game, region, regions=None):
    """The ids the disc knows that crash no region of the room."""
    return [t for t in range(BOUNDS[game][region]) if exists(game, region, t) and not crashes(game, t, regions)]


def common_types(game, region, regions=None):
    """The safe ids that also show the same character in every region of the room."""
    rs = region_set(regions)
    return [t for t in safe_types(game, region, regions) if all(counterpart(game, region, t, r) == t for r in rs)]


def name(game, region, t):
    return NAMES[game][region].get(t)


def _ranges(ids):
    out = []
    for t in sorted(ids):
        if out and out[-1][1] == t - 1:
            out[-1][1] = t
        else:
            out.append([t, t])
    return ", ".join("0x%02X" % a if a == b else "0x%02X-0x%02X" % (a, b) for a, b in out) or "none"


def state(game, t):
    """What one id is across the three discs: "shared" (one character on all three), "differs" (each disc that knows it may show
    another one), "missing" (at least one disc has no entry: its game crashes), "none" (no disc has it)."""
    have = [r for r in REGIONS if exists(game, r, t)]
    if not have:
        return "none"
    if len(have) < len(REGIONS):
        return "missing"
    return "shared" if all(counterpart(game, REGIONS[0], t, r) == t for r in REGIONS) else "differs"


def document():
    """the project's notes: names and addresses only, no data of a disc."""
    o = ["# Soldier types per disc", "",
         "Written by `python3 -I tools/units/typemap.py > the project's notes` (tests/test_typemap.py compares the two): the one",
         "list behind the bots' units, the server's checks and the doll editor's catalogue. Sources and proofs: UNITS.md 2.7.", "",
         "A soldier travels with his type id as it is on his own disc. So for one id there are three cases:", "",
         "- **shared**: every disc shows the same character;",
         "- **differs**: every disc has an entry, but not for the same character: other players see another soldier;",
         "- **missing**: a disc has no entry. Rule: never in a room that disc can join; its game crashes (the owner's sheet; seen here once,",
         "  UNITS.md 2.7).", "",
         "| Game | Shared | Differs | Missing on US | Missing on EU | Missing on JP |", "|---|---|---|---|---|---|"]
    games = (("mpoplus", "MPO+"), ("mpo", "MPO"))
    top = {g: max(BOUNDS[g].values()) for g, _ in games}
    for g, n in games:
        ids = range(top[g])
        o.append("| %s | %s | %s | %s |" % (n, _ranges(t for t in ids if state(g, t) == "shared"),
                 _ranges(t for t in ids if state(g, t) == "differs"),
                 " | ".join(_ranges(t for t in ids if not exists(g, r, t)) for r in REGIONS)))
    o += ["", "The highest id any disc knows is 0x%02X on MPO+ and 0x%02X on MPO; nothing above exists. On MPO the US and JP discs show the same" % (
          top["mpoplus"] - 1, top["mpo"] - 1), "character for every id they have: only EU differs.", "",
          "## The tables", "",
          "Entry of a type = table + size x type, in the running game (link address; in RAM + 0x08804000). The disc's script fills them.", "",
          "| Game | Disc | Table | Bytes an entry | Entries |", "|---|---|---|---|---|"]
    for g, n in games:
        for r in REGIONS:
            a, size = MODEL_TABLES[g, r]
            o.append("| %s | %s | 0x%06X | 0x%02X | 0x%02X |" % (n, r, a, size, BOUNDS[g][r]))
    o += ["", "## MPO+: one character under different ids", "",
          "The same soldier exists on the three discs, but his id does not travel: sent from one disc, the id shows another character on the next.",
          "", "| Character | US | EU | JP |", "|---|---|---|---|"]
    for row, n in zip(SAME_ROWS, _ROW_NAMES):
        o.append("| %s | %s |" % (n, " | ".join("0x%02X" % t for t in row)))
    for g, n in games:
        o += ["", "## %s, id by id" % n, "", "Name and address of the entry on each disc; \"crash\" = no entry. (c) = a character's own type, never a recruit's.", "",
              "| Id | Case | US | EU | JP |", "|---|---|---|---|---|"]
        for t in range(top[g]):
            cells = []
            for r in REGIONS:
                a, size = MODEL_TABLES[g, r]
                cells.append("%s%s, 0x%06X" % (name(g, r, t), " (c)" if is_character(g, r, t) else "", a + size * t)
                             if exists(g, r, t) else "crash")
            o.append("| 0x%02X | %s | %s |" % (t, state(g, t), " | ".join(cells)))
    return "\n".join(o) + "\n"


if __name__ == "__main__":
    print(document(), end="")
