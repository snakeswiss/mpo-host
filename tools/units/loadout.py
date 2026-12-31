# SPDX-License-Identifier: GPL-2.0-or-later
"""Loadouts: what each soldier of a bot unit carries (the record's 4 equipment slots, +0x4C), drawn per brain level and
within the room's WEAPON / ITEM LIMITS (no game data, no save access).

The room's limits are the host settings' bits +0x25C (the project's notes: rows 30-40 on MPO+, 19-28 on MPO):
HANDGUNS 0x1, SUBMACHINE GUNS 0x2, ASSAULT RIFLES 0x4, SHOTGUNS 0x8, SNIPER RIFLES 0x10, HEAVY WEAPONS 0x20, KNIVES 0x40,
THROWING WEAPONS 0x80, TRAPS 0x100, EQUIPMENT 0x600 (0x200 and 0x400), STEALTH 0x800 (MPO+ only); a set bit = PROHIBITED.
Which ids a bit prohibits is the game's own list (RE session 13, native MPO+ US M_a0c14, the same function on the six discs).
 What the game does with a prohibited weapon a soldier carries is still open (RE's slot run, decision D9): draw()
never gives one, so a unit drawn for a room fits it either way.

The draw (decision D7 a, "where a good player would"):
  - the main gun from the class the soldier is best at (his grade in it), among assault rifles, submachine guns,
    shotguns and sniper rifles that the room allows; at the lowest levels a handgun or submachine gun;
  - a handgun beside it (the SAA first: the brain's RPG-7 -> SAA technique) from level 4;
  - the RPG-7 from level 7 when heavy weapons are allowed, else a grenade when throwing weapons are;
  - from level 9 one more: a grenade or a claymore, whichever the room allows;
  - items are not drawn yet: the brain uses none (COVERAGE F1-F7); the slots stay free. A profile may hold those of ITEMS;
    the ones the game takes out of the slots online (REMOVED_ITEMS) are never accepted.
Each soldier of a unit gets his own draw (seeded per unit and soldier), and draw_room() keeps the dolls of one room on
different loadouts.
"""
import random

import records as R

LIMIT_BITS = {
    "handguns": 0x1, "smg": 0x2, "assault_rifles": 0x4, "shotguns": 0x8, "sniper_rifles": 0x10, "heavy": 0x20,
    "knives": 0x40, "throwing": 0x80, "traps": 0x100, "equipment": 0x600, "stealth": 0x800}
# What each class prohibits: weapon ids, the character weapons (records.RESERVED, never drawn) left out. Not in any class and
# without rounds: 0x14 M16 M203, 0x1B time bomb (never given). MPO has the same lists up to its last weapon 0x20.
CLASSES = {
    "handguns": (0x03, 0x04, 0x05, 0x29),
    "smg": (0x06, 0x07, 0x11, 0x25),
    "assault_rifles": (0x08, 0x09, 0x0A, 0x21, 0x22, 0x23, 0x24),
    "shotguns": (0x0B, 0x0C),
    "sniper_rifles": (0x0E, 0x0F),
    "heavy": (0x0D, 0x10),
    "knives": (0x01, 0x02, 0x26),
    "throwing": (0x15, 0x16, 0x17, 0x18),
    "traps": (0x1A, 0x1C, 0x1D, 0x1F),
    "equipment": (0x1E,),
}
# The items that reach a soldier's slots online and do something;
#  the names are the game's pictures. 21-26 are selectable but have no use and no picture.
ITEMS = {6: "Binoculars", 7: "Thermal goggles", 8: "Night-vision goggles", 9: "Mine detector", 10: "Body armour",
         11: "Cardboard box", 20: "Stealth camouflage"}
# The items the game takes out of the slots online (attribute bit 0x00080000): medical kits, rations, pentazemin (1-5), keys and
# documents (12-19), ammunition and books (27 up).
REMOVED_ITEMS = {"mpoplus": frozenset(range(1, 6)) | frozenset(range(12, 20)) | frozenset(range(27, 59)),
                 "mpo": frozenset(range(1, 6)) | frozenset(range(12, 20)) | frozenset(range(27, 42))}
STEALTH_ITEM = 20
# The class of the characters' own weapons (the same lists): what a room's limits say about a unit that holds one of the
# unique characters (characters.py); never drawn for a recruit.
OWN_CLASSES = {0x12: "heavy", 0x13: "knives", 0x19: "throwing", 0x20: "knives", 0x27: "knives", 0x28: "knives"}
# English names (the project's notes), a fallback for the program, which has its own languages.
WEAPON_NAMES = {
    0x01: "Knife", 0x02: "SP Knife", 0x03: "MK22", 0x04: "M1911A1", 0x05: "SAA", 0x06: "Skorpion", 0x07: "Uzi",
    0x08: "M16A1", 0x09: "XM177E2", 0x0A: "AK-47", 0x0B: "M37", 0x0C: "M870", 0x0D: "M63", 0x0E: "SVD",
    0x0F: "Mosin-Nagant", 0x10: "RPG-7", 0x11: "MAC-10", 0x12: "Laser rifle", 0x13: "Machete", 0x14: "M16 M203",
    0x15: "Grenade", 0x16: "Stun grenade", 0x17: "Chaff grenade", 0x18: "Smoke grenade", 0x19: "Grenade (Python)",
    0x1A: "TNT", 0x1B: "Time bomb", 0x1C: "Claymore", 0x1D: "Book", 0x1E: "Shield", 0x1F: "GA-KO",
    0x20: "Knife (Gene)", 0x21: "FAMAS", 0x22: "M4A1", 0x23: "AKS-74U", 0x24: "M4 SOPMOD", 0x25: "P90",
    0x26: "Stun knife", 0x27: "High-frequency blade", 0x28: "N-blade", 0x29: "Mk 23"}
# The skill (grade) that goes with each gun class: the soldier's grade picks his main gun.
CLASS_SKILL = {"handguns": "handgun", "smg": "smg", "assault_rifles": "assault_rifle", "shotguns": "shotgun",
               "sniper_rifles": "sniper_rifle", "heavy": "firearm"}
MAIN_CLASSES = ("assault_rifles", "smg", "shotguns", "sniper_rifles")
LOW_CLASSES = ("handguns", "smg")
# Preferred ids inside a class (the ones the brain's weapon table knows best first).
PREFERRED = {"handguns": (0x05, 0x04, 0x29), "smg": (0x06, 0x07, 0x11, 0x25),
             "assault_rifles": (0x0A, 0x08, 0x22, 0x21, 0x23, 0x24, 0x09), "shotguns": (0x0C, 0x0B),
             "sniper_rifles": (0x0E,), "heavy": (0x10,), "throwing": (0x15, 0x16), "traps": (0x1C, 0x1A)}
LEVELS = range(1, 11)
MPO_LAST_WEAPON = R.MPO_WEAPON_IDS - 1        # MPO: weapon ids 1..32


class LoadoutError(ValueError):
    pass


def class_of(wid):
    """The limit class of a weapon id or an item 0x4000 | id, or None."""
    if wid & R.EMPTY_FLAG:
        k = wid & ~R.EMPTY_FLAG
        return ("stealth" if k == STEALTH_ITEM else "equipment") if k in ITEMS else None
    return next((c for c, ids in CLASSES.items() if wid in ids), None)


def limit_mask(wid):
    """The room's limit bits that prohibit this weapon or item (one is enough)."""
    k = wid & ~R.EMPTY_FLAG
    if wid & R.EMPTY_FLAG:
        if k == STEALTH_ITEM:                  # MPO+: 0x800, and 0x200 instead in one state of the game; MPO: 0x200
            return 0xA00
        return 0x200 if k in ITEMS else 0
    c = class_of(wid) or OWN_CLASSES.get(wid)
    return 0x200 if c == "equipment" else LIMIT_BITS.get(c, 0)


def removed_online(wid, game):
    """An item (0x4000 | id) the game takes out of a soldier's slot online."""
    return bool(wid & R.EMPTY_FLAG) and wid & ~R.EMPTY_FLAG in REMOVED_ITEMS[game]


def limit_hit(wid, bits):
    """The limit class that prohibits this weapon or item in a room with these bits, or None."""
    return (class_of(wid) or OWN_CLASSES.get(wid)) if limit_mask(wid) & bits else None


def banned_classes(bits):
    return {c for c, b in LIMIT_BITS.items() if bits & b}


def allowed(wid, game, bits=0):
    """A weapon id a bot may carry in this game under the room's limit bits."""
    if wid in R.RESERVED or wid & R.EMPTY_FLAG or class_of(wid) is None:
        return False
    if game == "mpo" and not 1 <= wid <= MPO_LAST_WEAPON:
        return False
    return not limit_mask(wid) & bits


def _pick(cls, game, bits, rng, avoid=()):
    ids = [i for i in PREFERRED.get(cls, CLASSES[cls]) if allowed(i, game, bits) and i not in avoid]
    if not ids:
        ids = [i for i in CLASSES[cls] if allowed(i, game, bits) and i not in avoid]
    if not ids:
        return None
    # the first preferred ids twice as likely: a good player's usual choice, with some variety
    weights = [2 if k < 2 else 1 for k in range(len(ids))]
    return rng.choices(ids, weights)[0]


def _grade(soldier, skill):
    g = (soldier.get("grades") or {}).get(skill)
    scale = R.GRADES_PLUS if g in R.GRADES_PLUS else R.GRADES_MPO
    return scale.index(g) if g in scale else 0


def draw(soldier, level, game="mpoplus", rng=None, bits=0):
    """The equipment list (at most 4 weapon ids) of one soldier at brain level 1..10 under the room's limit bits."""
    if level not in LEVELS:
        raise LoadoutError("level 1 to 10")
    rng = rng or random.Random(0)
    out = []
    classes = MAIN_CLASSES if level >= 4 else LOW_CLASSES
    usable = [c for c in classes if any(allowed(i, game, bits) for i in CLASSES[c])]
    if usable:
        weights = [1 + 2 * _grade(soldier, CLASS_SKILL[c]) for c in usable]
        main = rng.choices(usable, weights)[0]
        w = _pick(main, game, bits, rng)
        if w:
            out.append(w)
    if level >= 4 and "handguns" not in [class_of(x) for x in out]:
        w = _pick("handguns", game, bits, rng, out)
        if w:
            out.append(w)
    if level >= 7:
        w = _pick("heavy", game, bits, rng, out) if allowed(0x10, game, bits) else _pick("throwing", game, bits, rng, out)
        if w:
            out.append(w)
    if level >= 9 and len(out) < 4:
        extra = [c for c in ("throwing", "traps") if any(allowed(i, game, bits) and i not in out for i in CLASSES[c])]
        if extra:
            w = _pick(rng.choice(extra), game, bits, rng, out)
            if w:
                out.append(w)
    if not out:                                    # every gun prohibited: a knife if allowed (CQC otherwise)
        w = _pick("knives", game, bits, rng)
        if w:
            out.append(w)
    return out[:4]


def draw_unit(unit, level, seed=0, bits=0):
    """Draws every soldier's equipment of a unit in place (the caller recomputes the digest). Returns the loadouts."""
    game = unit["game"]
    rng = random.Random("loadout/%s/%s/%d/%d/%d" % (game, unit.get("digest", ""), level, seed, bits))
    outs = []
    for s in unit["soldiers"]:
        s["equipment"] = draw(s, level, game, rng, bits)
        outs.append(tuple(s["equipment"]))
    return outs


def draw_room(units, levels, seed=0, bits=0, tries=20):
    """Each unit's loadouts for one room, every doll on a different set where the limits leave room for it. units and
    levels are lists of the same length; returns the list of loadouts (one tuple of tuples per unit)."""
    if len(units) != len(levels):
        raise LoadoutError("one level per unit")
    seen, out = set(), []
    for k, (u, lv) in enumerate(zip(units, levels)):
        for t in range(tries):
            sig = tuple(draw_unit(u, lv, seed * 1000 + k * 37 + t, bits))
            if sig not in seen:
                break
        seen.add(sig)
        out.append(sig)
    return out
