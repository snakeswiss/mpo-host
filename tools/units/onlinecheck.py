# SPDX-License-Identifier: GPL-2.0-or-later
"""MPO (classic): the check the European game makes on every soldier in an online match, its own and the other players'.
 A recruit that fails it plays with LIFE 1, stamina 1, every grade C and no skill (s_884c);
 a unique character that fails it gets the game's own values back. The US and JP games
run the same check (ULUS10202 n02 s_7fb0, ULJM05193 n02 s_7fe8) and ignore its answer, but a European player may be in any
room, so every MPO unit obeys it. the project's notes

The rule for a recruit:
  LIFE at most 250, stamina 55000, +0x34 100, grades up to S, at most 4 skills;
  not every grade S, except the scientists (0x1E..0x23) and the high official (0x2A);
  per type (LIMITS): LIFE maximum <= life + 70, stamina maximum <= (stamina + 20) x 100 + 10000, +0x34 <= the third value;
  LIFE maximum <= the certified base + 60, stamina maximum <= its base + 10000; a character's own type is refused.
For a unique character: his type, flags, name, skills, grades, bases and +0x34 are the game's own, LIFE and stamina
maxima at most the base + 60 and + 10000.
"""
import records as R

LIFE_MAX, STAMINA_MAX, V34_MAX = 250, 55000, 100
ALL_S_TYPES = (0x1E, 0x1F, 0x20, 0x21, 0x22, 0x23, 0x2A)
LIFE_OVER_BASE, STAMINA_OVER_BASE = 60, 10000
_GROUPS = ((0x14, 0x17, 200, 316, 60), (0x18, 0x1A, 200, 432, 60), (0x1B, 0x1D, 200, 355, 60), (0x1E, 0x20, 184, 201, 60),
           (0x21, 0x23, 172, 278, 80), (0x24, 0x24, 200, 340, 60), (0x25, 0x26, 200, 278, 60), (0x27, 0x27, 200, 340, 60),
           (0x28, 0x29, 200, 278, 60), (0x2A, 0x2A, 190, 240, 60), (0x2B, 0x2D, 120, 220, 50), (0x2E, 0x39, 130, 260, 50))
LIMITS = {t: g[2:] for g in _GROUPS for t in range(g[0], g[1] + 1)}


def limits(t):
    """(LIFE, stamina, +0x34) at most for a recruit of type t, or None: a type the check has no line for."""
    if t not in LIMITS:
        return None
    life, stamina, v34 = LIMITS[t]
    return min(LIFE_MAX, life + 70), min(STAMINA_MAX, (stamina + 20) * 100 + 10000), v34


def refused(rec, own=None):
    """Why the European game would refuse this MPO record (0x88 bytes) online, or None. own: the game's record of the
    unique character (characters.py), for one of those."""
    u = lambda o: R.u32(rec, o)
    grades = [rec[0x40 + i] for i in range(11)]
    if u(0x24) > LIFE_MAX or not 1 <= u(0x28) <= LIFE_MAX or u(0x2C) > STAMINA_MAX or not 1 <= u(0x30) <= STAMINA_MAX:
        return "life or stamina out of range"
    if u(0x34) > V34_MAX or any(g > 3 for g in grades):
        return "+0x34 or a grade out of range"
    cid, t = u(0), u(4)
    if cid in (0x11, 0x13) or t in (0x10, 0x12):
        return "a character MPO does not have online"
    if t not in ALL_S_TYPES and all(g == 3 for g in grades):
        return "every grade S on a type that cannot have it"
    if bin(u(0x3C) & 0x7FFFF).count("1") > 4:
        return "more than 4 skills"
    if u(0x08) & 1 and 1 <= cid <= 29:
        if own is None:
            return "a unique character without the game's record to compare"
        same = (u(4) == R.u32(own, 4) and (u(8) ^ R.u32(own, 8)) & 5 == 0 and rec[0x10:0x20] == own[0x10:0x20]
                and all(u(o) == R.u32(own, o) for o in (0x34, 0x3C, 0x74, 0x78)) and rec[0x40:0x4B] == own[0x40:0x4B])
        if not same:
            return "a unique character with other values than the game's"
    elif t < 0x14:
        return "a character's type on a recruit"
    elif t in LIMITS:
        life, stamina, v34 = limits(t)
        if u(0x28) > life or u(0x30) > stamina or u(0x34) > v34:
            return "over the type's limits (LIFE %d, stamina %d, +0x34 %d)" % (life, stamina, v34)
    if u(0x28) > u(0x74) + LIFE_OVER_BASE or u(0x30) > u(0x78) + STAMINA_OVER_BASE:
        return "life or stamina too far over the certified base"
    return None
