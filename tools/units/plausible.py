# SPDX-License-Identifier: GPL-2.0-or-later
"""Per-type plausibility of MPO+ soldiers: what the disc's own recruit generator gives each type (from_disc), and what is
measured on saves the game made (build).

    build(plains_by_region, unique_keys=None) -> {"regions": {region: {type: entry}}, "sources": n}

An entry holds, over the records the game generated (records.check_plus passes, no editor
signature, the recruit generator's own rules hold): how many were seen, the perk bits seen, the
most perks on one soldier, the largest life cap, stamina cap, skill caps and grades, the equipment
seen. The generator (unitgen.generate with plausible=...) keeps each soldier of a type inside what
the game gave that type. Built at run time from the user's saves (never stored in the repository:
derived from game data and from private saves).
"""
import struct

import records as R

REC_BASE, REC_SIZE, REC_COUNT = 0x73E8, 0xE8, 260
TEMPLATE = 0xC4         # bytes of a type's recruit template
EDITOR_E0 = 0x9999      # +0xE0 value of the records a save editor's presets carry (the project's notes)


def game_made(rec, region, unique_keys=None):
    """(True, None) for a record the game itself could have made, else (False, reason)."""
    why = R.check_plus(rec, region, unique_keys)
    if why:
        return False, "refused by the game's check: " + why
    if R.u16(rec, 0xE0) == EDITOR_E0:
        return False, "editor preset signature (+0xE0 = 0x9999)"
    k = R.cap_key(rec, unique_keys)
    if k is None:
        return False, "unique character without its key"
    caps, lcap, scap = R.get_caps(rec, k)
    if lcap > 300 and max(caps) > R.PLUS_SKILL_CAP_HIGH_LIFE:
        return False, "life cap over 300 with a skill cap over S2 (the recruit generator never makes it)"
    if lcap > 300 and R.u32(rec, 0x3C) >> 20 & 1:
        return False, "life cap over 300 with perk bit 20 (cleared by the recruit generator)"
    if R.u32(rec, 0x24) >= R.SERVER_LIFE_LIMIT or R.u32(rec, 0x28) >= R.SERVER_LIFE_LIMIT:
        return False, "life >= 450 (refused online)"
    return True, None


def from_disc(data):
    """data: the recruit templates of an MPO+ disc (0xC4 bytes a type, probe_types.py) -> {type: entry}, what the game's own
    recruit generator (US 0x3A9CC, its templates US 0x39728) gives each type: life cap up to +0x00, stamina cap up to
    +0x10 with +0x18, at most +0x2C perks, any whose chance (+0x30, 21 values) is over 0, every skill cap up to S2.
    Checked by running that code offline on 1,896 recruits. A type can hold more in the story's own
    recruits (merge() with what a player's saves show)."""
    out = {}
    for t in range(len(data) // TEMPLATE):
        d = data[t * TEMPLATE:(t + 1) * TEMPLATE]
        w = struct.unpack_from("<12i", d, 0)
        bits = [b for b, c in enumerate(struct.unpack_from("<21h", d, 0x30)) if c > 0]
        if w[0] <= 0 or w[4] <= 0:
            continue
        out[str(t)] = {"seen": 0, "unique_ids": [], "perk_bits": bits, "perks_max": min(R.PLUS_TRAITS_MAX, max(0, w[11])),
                       "life_cap_max": min(R.PLUS_LIFE_MAX, w[0]), "life_max": min(R.PLUS_LIFE_MAX, w[0]),
                       "stamina_cap_max": min(R.PLUS_STAMINA_MAX, w[4] + max(0, w[6])),
                       "skill_caps_max": [R.PLUS_SKILL_CAP_HIGH_LIFE] * 11, "grades_max": [R.PLUS_SKILL_CAP_HIGH_LIFE] * 11,
                       "equipment": [], "disc": True}
    return out


def merge(table, region, types):
    """The measured table (build(), or None) with a disc's own limits (from_disc) for its region: for each type the larger of
    the two, since both are what the game gave."""
    old = ((table or {}).get("regions") or {}).get(region) or {}
    new = {}
    for t in sorted(set(old) | set(types), key=int):
        a, b = old.get(t), types.get(t)
        if not a or not b:
            new[t] = dict(a or b)
            continue
        e = dict(a, disc=True)
        for k in ("perks_max", "life_cap_max", "life_max", "stamina_cap_max"):
            e[k] = max(a[k], b[k])
        for k in ("skill_caps_max", "grades_max"):
            e[k] = [max(x, y) for x, y in zip(a[k], b[k])]
        for k in ("perk_bits", "equipment"):
            e[k] = sorted(set(a[k]) | set(b[k]))
        new[t] = e
    return {"format": "mpohost-plausible/1", "sources": (table or {}).get("sources", 0),
            "regions": dict((table or {}).get("regions") or {}, **{region: new})}


def build(plains, unique_keys=None):
    """plains: [(region, plain game data)]."""
    out, n = {}, 0
    for region, p in plains:
        reg = out.setdefault(region, {})
        for i in range(REC_COUNT):
            o = REC_BASE + i * REC_SIZE
            rec = bytes(p[o:o + 0xE4])
            if R.u32(rec, 0x38) != R.ANCHOR or not R.u32(rec, 0x0C) & 1:
                continue
            ok, _ = game_made(rec, region, unique_keys)
            if not ok:
                continue
            n += 1
            caps, lcap, scap = R.get_caps(rec, R.cap_key(rec, unique_keys))
            t = R.u32(rec, 4)
            e = reg.setdefault(str(t), {"seen": 0, "unique_ids": [], "perk_bits": [], "perks_max": 0,
                                        "life_cap_max": 0, "life_max": 0, "stamina_cap_max": 0,
                                        "skill_caps_max": [0] * 11, "grades_max": [0] * 11, "equipment": []})
            e["seen"] += 1
            cid = R.u32(rec, 0)
            if R.is_unique(cid) and cid not in e["unique_ids"]:
                e["unique_ids"].append(cid)
            bits = R.u32(rec, 0x3C) & 0x1FFFFF
            e["perk_bits"] = sorted(set(e["perk_bits"]) | {b for b in range(21) if bits >> b & 1})
            e["perks_max"] = max(e["perks_max"], bin(bits).count("1"))
            e["life_cap_max"] = max(e["life_cap_max"], lcap)
            e["life_max"] = max(e["life_max"], R.u32(rec, 0x28))
            e["stamina_cap_max"] = max(e["stamina_cap_max"], scap)
            e["skill_caps_max"] = [max(a, b) for a, b in zip(e["skill_caps_max"], caps)]
            e["grades_max"] = [max(a, b) for a, b in zip(e["grades_max"], rec[0x40:0x4B])]
            eq = {R.u16(rec, 0x4C + 2 * k) for k in range(4)} - {0}
            e["equipment"] = sorted(set(e["equipment"]) | eq)
    return {"format": "mpohost-plausible/1", "sources": n, "regions": out}
