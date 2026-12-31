"""The host settings table (panel/i18n/settings_table.py: every CREATE GAME row of MPO and MPO+), the rules and the maps,
as the server reads them. settings_table.py is the one table: the server package carries a copy of it
next to this file (host/make_package.sh); in the repository it is read from panel/i18n. The rules and maps are the
program's table (panel/src/rules.cpp kRules, kMaps), kept equal by tests/hostops/test_table.py."""
import importlib.util
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_CANDIDATES = [
    os.environ.get("MPOHOST_SETTINGS_TABLE", ""),
    os.path.join(_HERE, "settings_table.py"),
    os.path.join(_HERE, "..", "..", "panel", "i18n", "settings_table.py"),
]

GAMES = ("mpo", "plus")


def _load():
    for p in _CANDIDATES:
        if p and os.path.isfile(p):
            spec = importlib.util.spec_from_file_location("mpohost_settings_table", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod, os.path.abspath(p)
    raise FileNotFoundError("settings_table.py not found (MPOHOST_SETTINGS_TABLE)")


_T, TABLE_PATH = _load()


def _values(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = _T.SHARED[v]
    return [x[0] for x in v]


def _games(g):
    return {"both": ("mpo", "plus"), "mpo": ("mpo",), "plus": ("plus",)}[g]


ROWS = []
for _s in _T.SETTINGS:
    vals = _values(_s.get("values"))
    if _s["type"] in ("choice", "fixed"):
        lo, hi, step = 0, len(vals) - 1, 1
    elif _s["type"] == "number":
        lo, hi, step = _s["lo"], _s["hi"], _s.get("step", 1)
    else:   # text: default is the longest text
        lo, hi, step = 0, _s["default"], 1
    ROWS.append({
        "key": _s["key"], "section": _s["section"], "rule": _s.get("rule"), "games": list(_games(_s["games"])),
        "type": _s["type"], "lo": lo, "hi": hi, "step": step, "values": vals,
        "default": _s["default"], "decoded": bool(_s["decoded"]), "where": _s.get("where", ""),
        "zero": _s["zero"][0] if _s.get("zero") else None, "label": _s["label"][0],
        "steps": list(_s.get("steps") or []),   # the game's own options in RIGHT order (empty: lo..hi by step)
    })
del _s
ROW = {r["key"]: r for r in ROWS}
WEAPON_BITS = {"w_" + w[0]: w[1] for w in _T.WEAPONS}     # the WEAPON / ITEM LIMITS rows: their bits of +0x25C (PROHIBITED = set)
TEXT_KEYS = ("name", "comment", "password")
PRESETS = {int(k): dict(v) for k, v in _T.PRESETS.items()}
PRESET_CUSTOMIZE = 3
MPO_MAPPED = bool(getattr(_T, "MPO_MAPPED", False))


def rows_for(game):
    return [r for r in ROWS if game in r["games"]]


def value_rows(game):
    """The rows held in Settings.values for a game (every row but the three texts)."""
    return [r for r in rows_for(game) if r["key"] not in TEXT_KEYS]


# The program's rules (rules.cpp kRules): id, prefix, MPO name, MPO+ name, teams, dolls play it, games (1 MPO, 2 MPO+)
RULES = [
    {"id": 0, "prefix": "dm", "name": "DEATHMATCH", "name_plus": "DEATHMATCH", "teams": False, "dolls": True, "games": 3},
    {"id": 1, "prefix": "tdm", "name": "TEAM DEATHMATCH", "name_plus": "TEAM DEATHMATCH", "teams": True, "dolls": True, "games": 3},
    {"id": 2, "prefix": "cap", "name": "CAPTURE MISSION", "name_plus": "CAPTURE MISSION+", "teams": False, "dolls": True, "games": 3},
    {"id": 3, "prefix": "tcap", "name": "TEAM CAPTURE MISSION", "name_plus": "TEAM CAPTURE MISSION", "teams": True, "dolls": True, "games": 3},
    {"id": 4, "prefix": "range", "name": "SHOOTING RANGE", "name_plus": "SHOOTING RANGE", "teams": True, "dolls": True, "games": 2},
    {"id": 6, "prefix": "chat", "name": "CHAT ROOM", "name_plus": "CHAT ROOM", "teams": False, "dolls": False, "games": 2},
]
# The program's maps (rules.cpp kMaps): id, stage folder, name, games (1 MPO, 2 MPO+, 4 MPO EU disc only), custom
MAPS = [
    {"id": 1, "stage": "n01", "name": "COMM BASE", "games": 3, "custom": False},
    {"id": 2, "stage": "n02", "name": "SOVIET PATROL BASE", "games": 3, "custom": False},
    {"id": 3, "stage": "n03", "name": "SUPPLY DEPOT", "games": 3, "custom": False},
    {"id": 4, "stage": "n05", "name": "TOWN", "games": 3, "custom": False},
    {"id": 5, "stage": "n09", "name": "HOSPITAL", "games": 3, "custom": False},
    {"id": 7, "stage": "n12", "name": "SECURITY BASE", "games": 3, "custom": False},
    {"id": 8, "stage": "n14", "name": "HARBOR", "games": 3, "custom": False},
    {"id": 12, "stage": "n18", "name": "SILO ENTRANCE", "games": 3, "custom": False},
    {"id": 6, "stage": "n06", "name": "WESTERN WILDERNESS", "games": 2 | 4, "custom": False},
    {"id": 9, "stage": "n13", "name": "RAVINE", "games": 2 | 4, "custom": False},
    {"id": 13, "stage": "n22", "name": "PILLBOX PURGATORY", "games": 2, "custom": False},
    {"id": 14, "stage": "n23", "name": "GHOST FACTORY", "games": 2, "custom": False},
    {"id": 15, "stage": "n24", "name": "KILLHOUSE B", "games": 2, "custom": False},
    {"id": 16, "stage": "n25", "name": "KILLHOUSE C", "games": 2, "custom": False},
    {"id": 17, "stage": "n21", "name": "REX HANGAR", "games": 2, "custom": False},
    {"id": 0x12, "stage": "n15", "name": "GUEST HOUSE", "games": 2, "custom": True},
    {"id": 0x13, "stage": "n16", "name": "AIRPORT", "games": 2, "custom": True},
    {"id": 0x14, "stage": "n17", "name": "POWER SUBSTATION", "games": 2, "custom": True},
    {"id": 0x15, "stage": "n11", "name": "WARHEAD STORAGE", "games": 2, "custom": True},
    {"id": 0x16, "stage": "n25kai", "name": "KILLHOUSE C (VR)", "games": 2, "custom": True},
    {"id": 0x17, "stage": "n24kai", "name": "KILLHOUSE B (SHELL)", "games": 2, "custom": True},
    {"id": 0x18, "stage": "n18bkai", "name": "SILO ENTRANCE (NIGHT)", "games": 2, "custom": True},
    {"id": 0x19, "stage": "n011a", "name": "KILLHOUSE A", "games": 2, "custom": True},
    {"id": 0x20, "stage": "n003a", "name": "CITY UNDER SIEGE", "games": 2, "custom": True},
    {"id": 0x21, "stage": "w01s02n", "name": "BOSQUE DEL ALBA", "games": 2, "custom": True},
    {"id": 0x22, "stage": "w03s04n", "name": "RUINAS DE XOCHIQUETZAL", "games": 2, "custom": True},
    {"id": 0x23, "stage": "w00a", "name": "TANKER DECK", "games": 2, "custom": True},
    {"id": 0x24, "stage": "s01a", "name": "HELIPORT", "games": 2, "custom": True},
    {"id": 0x25, "stage": "s091a", "name": "GROZNYJ GRAD", "games": 2, "custom": True},
    {"id": 0x26, "stage": "s121a", "name": "SHAGOHOD'S HANGAR", "games": 2, "custom": True},
]
RULE = {r["id"]: r for r in RULES}
MAP = {m["id"]: m for m in MAPS}
# SaveMGO's plugin, the one its players have: version 26 (end of December 2026) has every map of the table. A map it lacks would load the
# stock map of that number on a PSP or PPSSPP, other walls than everybody else sees: put it here (and in rules.cpp PspLacks), then the host is
# told; it is not refused.
PLUGIN_VERSION, NOT_IN_PLUGIN = 26, ()


def plugin_warnings(rotation):
    """One warning for each map of a rotation that the players' plugin does not have."""
    here = {p[1] for p in rotation}
    return ["@w_map_psp|%d|%d" % (m, PLUGIN_VERSION) for m in NOT_IN_PLUGIN if m in here]


def game_bit(game):
    return 1 if game == "mpo" else 2


def rule_ids(game):
    return [r["id"] for r in RULES if r["games"] & game_bit(game)]


def map_ids(game):
    return [m["id"] for m in MAPS if m["games"] & game_bit(game)]


def rule_name(rule, game):
    r = RULE.get(rule)
    if not r:
        return "-"
    return r["name"] if game == "mpo" else r["name_plus"]


def map_name(m):
    x = MAP.get(m)
    return x["name"] if x else "-"


# Disc ids (the six discs, CONTRACT paths): game and region
DISCS = {
    "ULUS10290": ("plus", "US"), "ULES01003": ("plus", "EU"), "ULJM05261": ("plus", "JP"),
    "ULUS10202": ("mpo", "US"), "ULES00645": ("mpo", "EU"), "ULJM05193": ("mpo", "JP"),
}
