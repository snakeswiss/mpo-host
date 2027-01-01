# SPDX-License-Identifier: GPL-2.0-or-later
"""Puts a unit (unitgen.py) into a copy of a save, rewriting soldier records the game made.

Only what is proven is written (the project's notes): the soldiers replace game-made recruit records
in place (never a unique character such as Snake, never a free slot), so every field the game set
and nobody decoded yet (face, voice, unit lists) stays the game's own.
  MPO+  targets: the recruits of one team of the sneaking unit (+0x56 = 1, +0x54 = team 0..7 =
        ALPHA..HOTEL, +0x58 = 4 x team + position), ALPHA first, in position order.
        Written per soldier: type, name, life, stamina, grades, perks (+0x3C), equipment, experience,
        certified bases, a new certificate (same console, time and serial, new keys), the caps,
        the record hash; then the squad (file 0x16848) set to that team, the
        type records (seen bit, counter), the second copy and every integrity field.
  MPO   targets: recruit records (id >= 0x400) of one team of the sneaking unit (+0x56 = 1, +0x54 =
        team 0..3), in roster order. Written: type, name, life, stamina, grades, perks, equipment; the
        EU program's record hashes and block CRCs. The team membership is the game's.
A unit's unique character (characters.py) is written as the game adds one: the game's own record of him, taken from the
disc's table, in the recruit's place (plus_character, mpo_character). When the save holds him already, the recruit goes to
that record's place, so nobody is in the save twice.
Templates (make_template): a copy of a game save with the online accounts emptied, the player name
set and (MPO+) team ALPHA filled with 4 recruits: from the barracks first, then, when the save holds
fewer (a save made early in the game), new recruits made as the game adds one (plus_add_recruit: a
copy of a game-made recruit in a free record, the game's id, unit and order bookkeeping), each
rewritten as a generated soldier so no two read alike.
The source folder is never written; the result goes to a new folder.
"""
import os
import random
import shutil
import struct

import characters as CH
import loadout as L
import onlinecheck as OC
import records as R
import typemap as TM
import unitgen as U

PLUS_REGIONS = {"ULUS10290": "US", "ULES01003": "EU", "ULJM05261": "JP"}
MPO_REGIONS = {"ULUS10202": "US", "ULES00645": "EU", "ULJM05193": "JP"}
PLUS_PLAYER_NAME, MPO_PLAYER_NAME = 0x140, 0xF8
PLUS_SLOT, MPO_SLOT = 0x130, 0xE8      # u32 slot number (folder NNN), u32 slot index (NNN - 1)
# MPO+ units (file offsets, US 0x32060 / 0x32144 / 0x31cf0): soldiers per unit 0..5 (u32 each; unit 0 =
# barracks, 1 = sneaking unit), the sneaking unit's member list (32 x {s32 record index or -1, u32}),
# the 8 team descriptors (0x14 bytes: s16 key, u8 count, u8, 4 x s32 member by position % 4).
PLUS_UNIT_COUNT, PLUS_UNIT1_LIST, PLUS_TEAMS = 0x8D4, 0x8F4, 0x1DB4
# MPO keeps the same tables in block A (after its recruit counter): 7 counts, the sneaking unit's list of 16, 4 teams.
MPO_UNIT_COUNT, MPO_UNIT1_LIST, MPO_TEAMS = 0x71AC, 0x71CC, 0x7C0C


class _Tables:
    """Where a game's save keeps its unit tables: counts, units, list, entries, teams, number of teams."""
    def __init__(self, counts, units, members, entries, teams, n):
        self.counts, self.units, self.members, self.entries, self.teams, self.n = counts, units, members, entries, teams, n


PLUS_TABLES = _Tables(PLUS_UNIT_COUNT, 6, PLUS_UNIT1_LIST, 32, PLUS_TEAMS, 8)
MPO_TABLES = _Tables(MPO_UNIT_COUNT, 7, MPO_UNIT1_LIST, 16, MPO_TEAMS, 4)


def _tables(cv):
    return getattr(cv, "tables", PLUS_TABLES)
# The recruit counter (a new recruit's id is 0x400 + counter, then counter + 1 with bits 30, 31 clear: US 0x3B480,
# 0x391B0) and the count of used records (a record added to the barracks takes +0x5A = that count and +0x58 = the
# barracks count, then both go up: US 0x32704).
PLUS_RECRUIT_COUNTER, PLUS_USED = 0x8D0, 0x8F0
# The roster: records 0..199. The 60 after them are the game's waiting list for recruits who did not fit; before them stand the recruits
# of the last mission (US GV + 0x2B1C: u32 count, u32, 80 records). When either waits and is over 200 together with the roster, the base
# menu opens with "You cannot recruit any more comrades" and a list to discharge from, and a bot never gets past it.
PLUS_ROSTER, PLUS_WAITING, PLUS_WAITING_SIZE = 200, 0x2B60, 0x4888
# MPO+ control options (the project's notes): in the save's state at plain 0x44 + the GV offset. name: (GV offset, bit
# of the u32 or None = an s8, {value: stored}); the first value is the game's default.
PLUS_GV = 0x44
PLUS_OPTIONS = {
    "caption": (0xC, 0x8, {"on": 0, "off": 1}),
    "camera_up_down": (0xC, 0x01000000, {"normal": 0, "reverse": 1}),
    "camera_left_right": (0xC, 0x02000000, {"normal": 0, "reverse": 1}),
    "camera_speed": (0x2470, None, {"5": 4, **{str(k): k - 1 for k in range(1, 11)}}),
    "fpv_up_down": (0xC, 0x40, {"normal": 0, "reverse": 1}),
    "fpv_left_right": (0xC, 0x80, {"normal": 0, "reverse": 1}),
    "fpv_speed": (0x2471, None, {"5": 4, **{str(k): k - 1 for k in range(1, 11)}}),
    "switch_direction": (0xC, 0x40000, {"player": 0, "camera": 1}),
    "invert_with_camera": (0xC, 0x80000, {"on": 0, "off": 1}),
    "crawling": (0xC, 0x10000, {"toggle": 0, "hold": 1}),
    "stalking": (0xC, 0x20000, {"hold": 0, "toggle": 1}),
    "quick_change": (0xC, 0x400, {"insert_eject": 0, "loop": 1})}
SAVE_FILES = ("00000000.000", "PARAM.SFO", "ICON0.PNG", "ICON1.PMF", "ICON1.PNG", "PIC1.PNG", "SND0.AT3")


class Refused(Exception):
    pass


def _name16(s):
    b = s.encode("ascii")
    if not 1 <= len(b) <= 15:
        raise Refused("name of 1 to 15 characters")
    return b + bytes(16 - len(b))


def _keys(rng):
    return tuple(rng.randrange(1, 1 << 32) for _ in range(3))


# ---------------------------------------------------------------- MPO+

def plus_teams(plain, cv):
    """{team 0..7: [record indices]} of the sneaking unit (+0x56 = 1, +0x54 = team ALPHA..HOTEL),
    recruits only (id >= 0x400), in position order (+0x58 = 4 x team + position)."""
    teams = {}
    for i in range(cv.REC_COUNT):
        if cv.record_state(plain, i) != "used":
            continue
        r = cv.rec_off(i)
        if R.u16(plain, r + 0x56) == 1 and R.u32(plain, r) >= R.GENERIC_ID:
            teams.setdefault(R.u16(plain, r + 0x54), []).append((R.u16(plain, r + 0x58), i))
    return {k: [i for _, i in sorted(v)] for k, v in sorted(teams.items())}


def plus_targets(plain, cv, n, team=None):
    """(team, records): the first team (ALPHA first) holding n recruits, or the given team."""
    teams = plus_teams(plain, cv)
    if team is None:
        team = next((k for k, v in teams.items() if len(v) >= n), None)
        if team is None:
            raise Refused("no team of the template's sneaking unit holds %d recruits (teams: %s)"
                          % (n, {k: len(v) for k, v in teams.items()}))
    if len(teams.get(team, [])) < n:
        raise Refused("team %d of the template's sneaking unit holds %d recruits, the unit %d soldiers"
                      % (team, len(teams.get(team, [])), n))
    return team, teams[team][:n]


def plus_assign(plain, cv, i, team):
    """Moves the barracks recruit i into a team of the sneaking unit, as the game's MANAGE screen
    does (US 0x32144 with 0x32060): the barracks positions after it close up, the barracks count
    goes down and the sneaking unit's up, the record takes +0x54 = team, +0x56 = 1, +0x58 = the
    next position of the team (4 x team + n), its index goes into the first free entry of the
    sneaking unit's list and into the team descriptor. First copy only (the caller mirrors it)."""
    r = cv.rec_off(i)
    if cv.record_state(plain, i) != "used" or R.u32(plain, r) < R.GENERIC_ID or R.u16(plain, r + 0x56) != 0:
        raise Refused("record %d is not a recruit in the barracks" % i)
    T = _tables(cv)
    d = T.teams + 0x14 * team
    if struct.unpack_from("<h", plain, d)[0] != team or plain[d + 2] >= 4:
        raise Refused("team %d descriptor unknown or full" % team)
    old = R.u16(plain, r + 0x58)
    for q in range(cv.REC_COUNT):
        o = cv.rec_off(q)
        if q != i and cv.record_state(plain, q) == "used" and R.u16(plain, o + 0x56) == 0 \
                and R.u16(plain, o + 0x58) >= old:
            struct.pack_into("<H", plain, o + 0x58, R.u16(plain, o + 0x58) - 1)
    pos, free = 4 * team, None
    for j in range(T.entries):
        q = struct.unpack_from("<i", plain, T.members + 8 * j)[0]
        if q == -1:
            free = j if free is None else free
        elif R.u16(plain, cv.rec_off(q) + 0x54) == team:
            pos = max(pos, R.u16(plain, cv.rec_off(q) + 0x58) + 1)
    if free is None or pos >= 4 * team + 4:
        raise Refused("no free position in team %d" % team)
    struct.pack_into("<II", plain, T.counts, R.u32(plain, T.counts) - 1, R.u32(plain, T.counts + 4) + 1)
    struct.pack_into("<HHH", plain, r + 0x54, team, 1, pos)
    struct.pack_into("<i", plain, T.members + 8 * free, i)
    plain[d + 2] += 1
    struct.pack_into("<i", plain, d + 4 + 4 * (pos % 4), i)


def plus_units_check(plain, cv):
    """What in the unit bookkeeping disagrees with the records (first copy): the soldier count of
    each unit, the sneaking unit's list, the team descriptors, the barracks and team positions.
    [] when all agree (every game-made save seen so far)."""
    bad, members, T = [], {}, _tables(cv)
    for i in range(cv.REC_COUNT):
        if cv.record_state(plain, i) == "used":
            r = cv.rec_off(i)
            members.setdefault(R.u16(plain, r + 0x56), []).append((R.u16(plain, r + 0x54), R.u16(plain, r + 0x58), i))
    for u in range(T.units):
        c = R.u32(plain, T.counts + 4 * u)
        if c != len(members.get(u, [])):
            bad.append("unit %d count %d, %d records" % (u, c, len(members.get(u, []))))
    lst = [struct.unpack_from("<i", plain, T.members + 8 * j)[0] for j in range(T.entries)]
    lst = sorted(x for x in lst if x != -1)
    if lst != sorted(i for _, _, i in members.get(1, [])):
        bad.append("sneaking unit list %d entries, %d records" % (len(lst), len(members.get(1, []))))
    for t in range(T.n):
        d = T.teams + 0x14 * t
        want = [-1] * 4
        for k, pos, i in members.get(1, []):
            if k == t:
                if pos // 4 != t or want[pos % 4] != -1:
                    bad.append("team %d position %d of record %d" % (t, pos, i))
                else:
                    want[pos % 4] = i
        got = struct.unpack_from("<hB", plain, d) + (list(struct.unpack_from("<4i", plain, d + 4)),)
        if got != (t, 4 - want.count(-1), want):
            bad.append("team %d descriptor" % t)
    pos = sorted(p_ for _, p_, _ in members.get(0, []))
    if pos != list(range(len(pos))):
        bad.append("barracks positions")
    return bad


def plus_add_recruit(plain, cv, src, rng):
    """A new recruit in the barracks, as the game adds one (US 0x32704 with 0x3B444): a copy of the
    game-made recruit record `src` (every field nobody decoded stays a game's own) in the first free
    record, +0x72 its index, the id 0x400 + the recruit counter (the counter goes up), +0x54 / +0x56 0
    (barracks), +0x58 the barracks count, +0x5A the used-record count (both go up), +0x7C a new value
    (one per record), +0xE0 0, the record hash. Returns its index. First copy only (the caller
    mirrors it); the caller rewrites the soldier (plus_soldier) so it does not read as its source."""
    r0 = cv.rec_off(src)
    if cv.record_state(plain, src) != "used" or R.u32(plain, r0) < R.GENERIC_ID:
        raise Refused("record %d is not a recruit to copy" % src)
    used = R.u32(plain, PLUS_USED)
    free = next((i for i in range(PLUS_ROSTER) if cv.record_state(plain, i) == "free"), None)
    if free is None:
        raise Refused("the save is full: %d soldiers" % PLUS_ROSTER)
    counter = R.u32(plain, PLUS_RECRUIT_COUNTER)
    ids = {R.u32(plain, cv.rec_off(i)) for i in range(cv.REC_COUNT) if cv.record_state(plain, i) == "used"}
    if R.GENERIC_ID + counter in ids:
        raise Refused("the save's recruit counter (%d) points at an id in use" % counter)
    rec = bytearray(plain[r0:r0 + 0xE4])
    struct.pack_into("<I", rec, 0x00, R.GENERIC_ID + counter)
    struct.pack_into("<HHHH", rec, 0x54, 0, 0, R.u32(plain, PLUS_UNIT_COUNT), used)
    struct.pack_into("<H", rec, 0x72, free)
    vals = {R.u32(plain, cv.rec_off(i) + 0x7C) for i in range(cv.REC_COUNT) if cv.record_state(plain, i) == "used"}
    v = rng.randrange(1, 1 << 32)
    while v in vals:
        v = rng.randrange(1, 1 << 32)
    struct.pack_into("<I", rec, 0x7C, v)
    struct.pack_into("<H", rec, 0xE0, 0)
    R.set_hash(rec)
    r = cv.rec_off(free)
    plain[r:r + 0xE4] = rec
    struct.pack_into("<I", plain, PLUS_RECRUIT_COUNTER, (counter + 1) & 0x3FFFFFFF)
    struct.pack_into("<I", plain, PLUS_UNIT_COUNT, R.u32(plain, PLUS_UNIT_COUNT) + 1)
    struct.pack_into("<I", plain, PLUS_USED, used + 1)
    t = R.u32(rec, 0x04)
    c = struct.unpack_from("<h", plain, cv.COUNTERS + 2 * t)[0]
    struct.pack_into("<h", plain, cv.COUNTERS + 2 * t, min(c + 1, 30000))
    if cv.record_state(plain, free) != "used":
        raise Refused("the new record is not in the game's used state")
    return free


def _plus_roster(plain, cv):
    """(soldiers in the roster, soldiers on the waiting list, recruits of the last mission)."""
    used = [i for i in range(cv.REC_COUNT) if cv.record_state(plain, i) == "used"]
    return sum(i < PLUS_ROSTER for i in used), sum(i >= PLUS_ROSTER for i in used), R.u32(plain, PLUS_WAITING)


def plus_too_many(plain, cv):
    """Whether the game asks at its base menu whom to discharge (PLUS_ROSTER)."""
    a, b, c = _plus_roster(plain, cv)
    return bool((c and a + c > PLUS_ROSTER) or (b and a + b > PLUS_ROSTER))


def plus_drop_over(plain, cv):
    """Nobody waits to be taken in where only bots play: the last mission's recruits are cleared as the game clears them (US 0x307CC:
    the whole block to 0), and soldiers leave the waiting list while the game would ask whom to discharge (a template made
    before 22/12 of a full save has one there). Returns how many of both. First copy only."""
    n = R.u32(plain, PLUS_WAITING)
    plain[PLUS_WAITING:PLUS_WAITING + PLUS_WAITING_SIZE] = bytes(PLUS_WAITING_SIZE)
    for i in range(cv.REC_COUNT - 1, PLUS_ROSTER - 1, -1):
        a, b, _ = _plus_roster(plain, cv)
        if cv.record_state(plain, i) != "used" or a + b <= PLUS_ROSTER:
            continue
        r = cv.rec_off(i)
        unit, team, pos, order = (R.u16(plain, r + o) for o in (0x56, 0x54, 0x58, 0x5A))
        blank = next((k for k in range(cv.REC_COUNT) if cv.record_state(plain, k) == "free"), None)
        if unit > 1 or blank is None:
            raise Refused("the save holds %d soldiers, over the game's %d: load it once in the game, discharge some and save" % (a + b, PLUS_ROSTER))
        if unit == 1:
            d = PLUS_TEAMS + 0x14 * team
            struct.pack_into("<i", plain, d + 4 + 4 * (pos % 4), -1)
            plain[d + 2] -= 1
            for j in range(32):
                if struct.unpack_from("<i", plain, PLUS_UNIT1_LIST + 8 * j)[0] == i:
                    struct.pack_into("<i", plain, PLUS_UNIT1_LIST + 8 * j, -1)
        b = cv.rec_off(blank)
        plain[r:r + 0xE4] = plain[b:b + 0xE4]
        struct.pack_into("<H", plain, r + 0x72, i)
        for k in range(cv.REC_COUNT):
            q = cv.rec_off(k)
            if cv.record_state(plain, k) == "used":
                if R.u16(plain, q + 0x5A) > order:
                    struct.pack_into("<H", plain, q + 0x5A, R.u16(plain, q + 0x5A) - 1)
                if unit == 0 and R.u16(plain, q + 0x56) == 0 and R.u16(plain, q + 0x58) > pos:
                    struct.pack_into("<H", plain, q + 0x58, R.u16(plain, q + 0x58) - 1)
        for o in (PLUS_UNIT_COUNT + 4 * unit, PLUS_USED):
            struct.pack_into("<I", plain, o, R.u32(plain, o) - 1)
        n += 1
    return n


def _plus_soldiers(plain, cv):
    """[(unit, team, position, record, named)] of every soldier."""
    out = []
    for i in range(cv.REC_COUNT):
        if cv.record_state(plain, i) == "used":
            r = cv.rec_off(i)
            out.append((R.u16(plain, r + 0x56), R.u16(plain, r + 0x54), R.u16(plain, r + 0x58), i, R.u32(plain, r) < R.GENERIC_ID))
    return out


def plus_exchange_team(plain, cv, region=None, n=4):
    """A team of n recruits out of a full save, where nobody can be added: the team with the most soldiers is kept, each named
    character in it changes places with a recruit from outside it (barracks, the other units, the other teams), and the barracks
    fill what is missing (a character there first changes places with a recruit too). Two soldiers change places by
    exchanging their whole records but for what belongs to the place, so counts and lists stay. Returns (team, [[character's
    id, recruit's id]], records moved from the barracks). First copy only."""
    work, done, moved = bytearray(plain), [], []
    size = {t: [0, 0] for t in range(8)}
    for u, t, _, _, named in _plus_soldiers(work, cv):
        if u == 1:
            size[t][0] += 1
            size[t][1] += named
    team = min(size, key=lambda t: (-min(n, size[t][0]), size[t][1], t))

    def give(i):
        """A recruit from outside the team into the place of the character i: the barracks only when i is not there."""
        here = next(u for u, _, _, k, _ in _plus_soldiers(work, cv) if k == i)
        pool = sorted(((0, 2, 1)[u] if u < 3 else 1, u, p, k) for u, t, p, k, named in _plus_soldiers(work, cv)
                      if not named and not (u == 1 and t == team) and not (u == 0 and here == 0)
                      and (region is None or not R.check_plus(work[cv.rec_off(k):cv.rec_off(k) + 0xE4], region)))
        if not pool:
            return False
        a, b = cv.rec_off(i), cv.rec_off(pool[0][3])
        x, y = bytes(work[a:a + 0xE4]), bytes(work[b:b + 0xE4])
        done.append([R.u32(x, 0), R.u32(y, 0)])
        work[a:a + 0xE4], work[b:b + 0xE4] = _take_place(y, x, 0xE4), _take_place(x, y, 0xE4)
        return True
    for u, t, _, i, named in _plus_soldiers(work, cv):
        if u == 1 and t == team and named and not give(i):
            break
    while len(plus_teams(work, cv).get(team, [])) < n:
        barracks = sorted((named, p, i) for u, _, p, i, named in _plus_soldiers(work, cv) if u == 0)
        if not barracks or (barracks[0][0] and not give(barracks[0][2])) or work[PLUS_TEAMS + 0x14 * team + 2] >= 4:
            break
        plus_assign(work, cv, barracks[0][2], team)
        moved.append(barracks[0][2])
    if len(plus_teams(work, cv).get(team, [])) < n or plus_units_check(work, cv):
        raise Refused("the save is full (%d soldiers) and no team of %d recruits can be made of it: in the game, put %d recruits into "
                      "one team of the sneaking unit, or discharge some soldiers" % (PLUS_ROSTER, n, n))
    plain[:] = work
    return team, done, moved


def plus_fill_team(plain, cv, team, n=4, add=False, rng=None, region=None):
    """Fills the team up to n recruits from the barracks (records the game made first, then the
    lowest barracks positions; the writer rewrites them whole anyway) and, with add, new recruits
    (plus_add_recruit) when the barracks holds too few. Returns (records moved, records added)."""
    have = len(plus_teams(plain, cv).get(team, []))
    d = _tables(cv).teams + 0x14 * team
    if have + (4 - plain[d + 2]) < n:
        raise Refused("team %d has other soldiers in the positions the bots need" % team)
    barracks = sorted((R.u16(plain, cv.rec_off(i) + 0xE0) == 0x9999,      # game-made first
                       R.u16(plain, cv.rec_off(i) + 0x58), i) for i in range(cv.REC_COUNT)
                      if cv.record_state(plain, i) == "used" and R.u16(plain, cv.rec_off(i) + 0x56) == 0
                      and R.u32(plain, cv.rec_off(i)) >= R.GENERIC_ID)
    bad = plus_units_check(plain, cv)
    if bad:
        raise Refused("the save's unit bookkeeping disagrees with its records: %s" % "; ".join(bad))
    work, moved, added = bytearray(plain), [], []
    for _, _, i in barracks[:max(0, n - have)]:
        plus_assign(work, cv, i, team)
        moved.append(i)
    if add and len(plus_teams(work, cv).get(team, [])) < n:
        models = [i for i in range(cv.REC_COUNT) if cv.record_state(work, i) == "used"
                  and R.u32(work, cv.rec_off(i)) >= R.GENERIC_ID and R.u16(work, cv.rec_off(i) + 0xE0) != 0x9999
                  and (region is None or not R.check_plus(work[cv.rec_off(i):cv.rec_off(i) + 0xE4], region))]
        if not models:
            raise Refused("no game-made recruit in the save to model a new one on")
        rng = rng or random.Random(0)
        while len(plus_teams(work, cv).get(team, [])) < n:
            i = plus_add_recruit(work, cv, models[len(added) % len(models)], rng)
            plus_assign(work, cv, i, team)
            added.append(i)
    if len(plus_teams(work, cv).get(team, [])) < n or plus_units_check(work, cv):
        raise Refused("not enough recruits in the barracks to fill team %d" % team)
    plain[:] = work
    return moved, added


DAY = 86400 * 10 ** 6              # the certificate's time: microseconds


def _own_identity(rec, pay, rng):
    """What makes a recruit himself, new for each soldier written (records.plus_same_soldier: MPO+ ends the online match of a
    player whose squad holds one soldier twice): the source value +0x68..+0x6F, +0x7C, and in the certificate the time of his
    recruitment (up to 60 days before the template recruit's) and the serial byte. The console stays the save's own."""
    rec[0x68:0x70] = bytes(rng.randrange(256) for _ in range(8))
    struct.pack_into("<I", rec, 0x7C, rng.randrange(1, 1 << 32))
    t = struct.unpack_from("<Q", pay, 0x10)[0]
    back = rng.randrange(1, 60 * DAY)
    struct.pack_into("<Q", pay, 0x10, t - back if t > 61 * DAY else t + back)
    pay[0x19] = rng.randrange(256)


def _new_ids(counter, used, n, seed, rng):
    """(n new recruit ids, the counter after them): from the save's recruit counter on, as the game numbers its recruits; another
    part of the numbers for each seed (the server gives a doll's number) and unit, so that no two dolls of a server
    have a soldier of one id. MPO EU ends the online match of a player whose squad holds one id twice (ULES00645 n02 s_1ad8)."""
    c = counter + 256 * ((seed or 0) % 64) + 4 * rng.randrange(64)
    out = []
    while len(out) < n:
        if R.GENERIC_ID + c not in used:
            out.append(R.GENERIC_ID + c)
        c += 1
    return out, c & 0x3FFFFFFF


def plus_soldier(rec, s, region, rng):
    """Rewrites one game-made recruit record (bytearray, 0xE4+ bytes) with soldier s, a soldier of his own."""
    if R.u32(rec, 0) < R.GENERIC_ID:
        raise Refused("not a recruit record")
    pay, ok = R.cert_open(rec)
    if not ok:
        raise Refused("the template record's certificate does not open")
    _own_identity(rec, pay, rng)
    grades = U.grade_values("mpoplus", s["grades"])
    caps = U.grade_values("mpoplus", s["grade_caps"])
    struct.pack_into("<I", rec, 0x04, s["type"])
    rec[0x10:0x20] = _name16(s["name"])
    struct.pack_into("<IIII", rec, 0x24, s["life"], s["life_max"], s["stamina"], s["stamina_max"])
    traits = 0
    for p in s.get("perks", []):
        traits |= 1 << R.TRAITS.index(p)
    struct.pack_into("<I", rec, 0x3C, traits)
    rec[0x40:0x4B] = bytes(grades)
    ab = list(s.get("equipment", [])) + [0] * (4 - len(s.get("equipment", [])))
    struct.pack_into("<4H", rec, 0x4C, *ab)
    struct.pack_into("<H", rec, 0x5C, s["experience"])
    struct.pack_into("<H", rec, 0xE0, 0)        # time counter (game-made recruits: 0)
    struct.pack_into("<II", rec, 0x74, s["life_base"], s["stamina_base"])
    struct.pack_into("<H", pay, 0x1A, (R.u16(pay, 0x1A) & ~0x3FF & ~0x800) | s["type"])
    struct.pack_into("<H", pay, 0x1C, s["life_base"])
    struct.pack_into("<I", pay, 0x20, s["stamina_base"])
    R.cert_seal(rec, pay, *_keys(rng))
    R.put_caps(rec, R.cap_key(rec), caps, s["life_cap"], s["stamina_cap"])
    R.set_hash(rec)
    why = R.check_plus(rec, region)
    if why:
        raise Refused("soldier %s would fail the game's check: %s" % (s["name"], why))


def plus_character(old, s, table, region):
    """The game's own record of a unique character in the place of the recruit record `old` (US 0x3C564: a copy of the
    game's record with +0x70 = 3): his certificate, caps, looks and origin stay the game's; the unit, team, position, order
    and index (+0x54..+0x5B, +0x72) are the recruit's; the name (the bot tag) and the equipment are the unit's."""
    c = CH.entry(table, "mpoplus", region, s["unique"])
    rec = bytearray.fromhex(c["record"])
    rec[0x54:0x5C], rec[0x72:0x74] = old[0x54:0x5C], old[0x72:0x74]
    rec[0x70] = CH.JOINED_KIND
    rec[0x10:0x20] = _name16(s["name"])
    struct.pack_into("<4H", rec, 0x4C, *(list(s["equipment"]) + [0] * (4 - len(s["equipment"]))))
    if s.get("edited"):                     # his owner's values (characters.edit); the certificate, with its bases, stays the game's
        if (s["life_base"], s["stamina_base"]) != (R.u32(rec, 0x74), R.u32(rec, 0x78)):
            raise Refused("character %s: the bases are the certificate's" % s["name"])
        struct.pack_into("<IIII", rec, 0x24, s["life"], s["life_max"], s["stamina"], s["stamina_max"])
        struct.pack_into("<I", rec, 0x3C, sum(1 << R.TRAITS.index(p) for p in s["perks"]))
        rec[0x40:0x4B] = bytes(U.grade_values("mpoplus", s["grades"]))
        struct.pack_into("<H", rec, 0x5C, s["experience"])
        R.put_caps(rec, tuple(c["keys"][:2]), U.grade_values("mpoplus", s["grade_caps"]), s["life_cap"], s["stamina_cap"])
    R.set_hash(rec)
    why = R.check_plus(rec, region, {s["unique"]: tuple(c["keys"])})
    if why:
        raise Refused("character %s would fail the game's check: %s" % (s["name"], why))
    return rec


def mpo_character(old, s, table, region):
    """MPO: the same (US 0x32F58 and its caller); the caller writes the unit's values; +0x5E..+0x63 is the
    console the save belongs to, as every character of a game save has it."""
    rec = bytearray.fromhex(CH.entry(table, "mpo", region, s["unique"])["record"])
    rec[0x54:0x5C], rec[0x5E:0x64], rec[0x72:0x74] = old[0x54:0x5C], old[0x5E:0x64], old[0x72:0x74]
    rec[0x70] = CH.JOINED_KIND
    struct.pack_into("<I", rec, 0x08, R.u32(rec, 0x08) & ~8)      # bit 3: still carries the equipment he came with
    return rec


def _take_place(old, there, size):
    """The recruit `old` as it stands in the place of the record `there` (unit, team, position, order, index)."""
    rec = bytearray(old[:size])
    rec[0x54:0x5C], rec[0x72:0x74] = there[0x54:0x5C], there[0x72:0x74]
    return rec


def write_plus_plain(plain, unit, codec, cv, player_name=None, seed=None, team=None, characters=None):
    """Writes the unit into the game data `plain` (bytearray, both copies). Returns a report."""
    region = unit["region"]
    if len(plain) != codec.MPOP_SIZE:
        raise Refused("not an MPO+ game save")
    if [r for r in codec.integrity(plain) if r[2] != r[3]] or codec.second_copy_diff(plain):
        raise Refused("the template fails its own integrity checks")
    for i in range(cv.REC_COUNT):
        st = cv.record_state(plain, i)
        if st is None:
            raise Refused("record %d in a state the writer does not know" % i)
        if st == "used":
            why = R.check_plus(plain[cv.rec_off(i):cv.rec_off(i) + 0xE4], region)
            if why:
                raise Refused("template record %d fails the game's check (%s): wrong region?" % (i, why))
    bad = plus_units_check(plain, cv)
    if bad:
        raise Refused("the template's unit bookkeeping disagrees with its records: %s" % "; ".join(bad))
    sol = unit["soldiers"]
    team, targets = plus_targets(plain, cv, len(sol), team)
    rng = random.Random("%s/%s" % (unit.get("digest"), seed))
    seen = cv.seen_get(plain)
    if seen is None:
        raise Refused("the template's type records disagree")
    ids, after = _new_ids(R.u32(plain, PLUS_RECRUIT_COUNTER), {R.u32(plain, cv.rec_off(k)) for k in range(cv.REC_COUNT)
                                                               if cv.record_state(plain, k) == "used"}, len(sol), seed, rng)
    struct.pack_into("<I", plain, PLUS_RECRUIT_COUNTER, after)
    for s, i, new in zip(sol, targets, ids):
        r = cv.rec_off(i)
        rec = bytearray(plain[r:r + 0xE4])
        if "unique" in s:
            for k in range(cv.REC_COUNT):
                q = cv.rec_off(k)
                if k != i and cv.record_state(plain, k) == "used" and R.u32(plain, q) == s["unique"]:
                    moved = _take_place(rec, plain[q:q + 0xE4], 0xE4)
                    R.set_hash(moved)
                    plain[q:q + 0xE4] = moved
            rec = plus_character(rec, s, characters, region)
        else:
            struct.pack_into("<I", rec, 0, new)
            plus_soldier(rec, s, region, rng)
        plain[r:r + 0xE4] = rec
        seen.add(s["type"])
        c = struct.unpack_from("<h", plain, cv.COUNTERS + 2 * s["type"])[0]
        struct.pack_into("<h", plain, cv.COUNTERS + 2 * s["type"], min(c + 1, 30000))
    cv.seen_put(plain, seen)
    keep = targets
    recs = [bytes(plain[cv.rec_off(i):cv.rec_off(i) + 0xE4]) for i in keep]
    twice = [(a, b) for a in range(len(recs)) for b in range(a) if R.plus_same_soldier(recs[a], recs[b])]
    if twice:
        raise Refused("the game would take soldiers %d and %d for the same one" % (twice[0][1] + 1, twice[0][0] + 1))
    new_squad = list(keep)
    struct.pack_into("<4h", plain, cv.SQUAD, *(new_squad + [-1] * (4 - len(new_squad))))
    if player_name:
        plain[PLUS_PLAYER_NAME:PLUS_PLAYER_NAME + 16] = _name16(player_name)
    cv._second_copy_from_first(plain)
    codec.fix_integrity(plain)
    if [r for r in codec.integrity(plain) if r[2] != r[3]] or codec.second_copy_diff(plain):
        raise Refused("integrity not consistent after writing")
    for i in keep:
        why = R.check_plus(plain[cv.rec_off(i):cv.rec_off(i) + 0xE4], region)
        if why:
            raise Refused("record %d fails after writing: %s" % (i, why))
    return {"records": keep, "team": team, "squad": new_squad}


# ---------------------------------------------------------------- MPO

MPO_FORMAT = {"US": 0x4531E19C, "JP": 0x4531E19C, "EU": 0x455D45CD}
MPO_A_LEN = {"US": 0x8A0C, "JP": 0x8A0C, "EU": 0x8A34}
MPO_EU_CRC_A, MPO_EU_CRC_B = 0x8A14, 0x8A18
MPO_EU_PORT, GAME_PORT = 0x8A0C, 5730      # only the European block A has the field: its tail begins where the others end
MPO_ROSTER, MPO_REC = 0x778, 0x88


def mpo_split(plain, region):
    """(block A, block B). Checks the format word and size, and on EU the two CRCs (the first 8
    bytes of the EU tail hold data in game-made saves: not checked, kept)."""
    if len(plain) != 4 + MPO_A_LEN[region] + 0x1C00 or R.u32(plain, 0) != MPO_FORMAT[region]:
        raise Refused("not an MPO %s save layout" % region)
    a = bytearray(plain[4:4 + MPO_A_LEN[region]])
    b = bytes(plain[4 + MPO_A_LEN[region]:])
    if region == "EU":
        z = bytearray(a)
        z[MPO_EU_CRC_A:MPO_EU_CRC_A + 8] = bytes(8)
        if R.u32(a, MPO_EU_CRC_A) != R.crc32(z) or R.u32(a, MPO_EU_CRC_B) != R.crc32(b):
            raise Refused("the save fails the European program's CRCs")
    return a, b


def mpo_join(a, b, region):
    a = bytearray(a)
    if region == "EU":
        struct.pack_into("<I", a, MPO_EU_CRC_B, R.crc32(b))
        struct.pack_into("<II", a, MPO_EU_CRC_A, 0, 0)
        struct.pack_into("<I", a, MPO_EU_CRC_A, R.crc32(a))
        struct.pack_into("<I", a, MPO_EU_CRC_B, R.crc32(b))
    return struct.pack("<I", MPO_FORMAT[region]) + bytes(a) + b


def mpo_used(a):
    return [MPO_ROSTER + i * MPO_REC for i in range(100) if R.u32(a, MPO_ROSTER + i * MPO_REC + 0x0C) & 1]


def mpo_targets(a, team=0):
    """Recruits (id >= 0x400) of team `team` of the sneaking unit (+0x56 = 1, +0x54 = team 0..3),
    in roster order. that a team of unit 1 is the online team (the project's notes)."""
    return [r for r in mpo_used(a) if R.u16(a, r + 0x56) == 1 and R.u16(a, r + 0x54) == team
            and R.u32(a, r) >= R.GENERIC_ID]


def _mpo_values(rec, s, region):
    """Writes a unit's soldier s into an MPO record: type, name, values, skills, grades, equipment, bases, +0x34 within what
    the type may have online, the European hash."""
    struct.pack_into("<I", rec, 0x04, s["type"])
    rec[0x10:0x20] = _name16(s["name"])
    struct.pack_into("<IIII", rec, 0x24, s["life"], s["life_max"], s["stamina"], s["stamina_max"])
    traits = 0
    for p in s.get("perks", []):
        traits |= 1 << R.TRAITS.index(p)
    struct.pack_into("<I", rec, 0x3C, traits)
    rec[0x40:0x4B] = bytes(U.grade_values("mpo", s["grades"]))
    ab = list(s.get("equipment", [])) + [0] * (4 - len(s.get("equipment", [])))
    struct.pack_into("<4H", rec, 0x4C, *ab)
    struct.pack_into("<II", rec, 0x74, s["life_base"], s["stamina_base"])
    lim = OC.limits(s["type"]) if "unique" not in s else None
    if lim:                                 # +0x34: the template recruit's, at most what the type may have online
        struct.pack_into("<I", rec, 0x34, min(R.u32(rec, 0x34), lim[2]))
    if region == "EU":
        struct.pack_into("<I", rec, 0x80, R.mpo_eu_hash(rec))


MPO_RECRUIT_COUNTER = 0x71A8           # block A: the next recruit's number (US 0x33088 reads it)


def write_mpo_plain(plain, unit, classic=None, player_name=None, team=0, characters=None, seed=None):
    region = unit["region"]
    a, b = mpo_split(bytes(plain), region)
    rng = random.Random("%s/%s" % (unit.get("digest"), seed))
    targets = mpo_targets(a, team)
    sol = unit["soldiers"]
    if len(targets) < len(sol):
        raise Refused("team %d of the template's sneaking unit holds %d recruits, the unit %d soldiers "
                      "(recruit and assign them in game)" % (team, len(targets), len(sol)))
    ids, after = _new_ids(R.u32(a, MPO_RECRUIT_COUNTER), {R.u32(a, q) for q in mpo_used(a)}, len(sol), seed, rng)
    struct.pack_into("<I", a, MPO_RECRUIT_COUNTER, after)
    for s, r, new in zip(sol, targets, ids):
        rec = bytearray(a[r:r + MPO_REC])
        if "unique" not in s:
            struct.pack_into("<I", rec, 0, new)
        else:
            for q in mpo_used(a):
                if q != r and R.u32(a, q) == s["unique"]:
                    moved = _take_place(rec, a[q:q + MPO_REC], MPO_REC)
                    if region == "EU":
                        struct.pack_into("<I", moved, 0x80, R.mpo_eu_hash(moved))
                    a[q:q + MPO_REC] = moved
            rec = mpo_character(rec, s, characters, region)
        _mpo_values(rec, s, region)
        own = bytes.fromhex(CH.entry(characters, "mpo", region, s["unique"])["record"]) if "unique" in s else None
        why = R.check_mpo(rec, region) or OC.refused(rec, own)
        if why:
            raise Refused("soldier %s would fail the game's check: %s" % (s["name"], why))
        a[r:r + MPO_REC] = rec
    if player_name:
        a[MPO_PLAYER_NAME - 4:MPO_PLAYER_NAME - 4 + 16] = _name16(player_name)
    out = mpo_join(a, b, region)
    mpo_split(out, region)
    plain[:] = out
    return {"records": [(r - MPO_ROSTER) // MPO_REC for r in targets[:len(sol)]], "team": team}


# ---------------------------------------------------------------- templates

def plus_get_options(plain):
    """{option: value} of a save (first copy)."""
    out = {}
    for k, (o, bit, vals) in PLUS_OPTIONS.items():
        a = PLUS_GV + o
        v = (1 if R.u32(plain, a) & bit else 0) if bit else struct.unpack_from("<b", plain, a)[0]
        out[k] = next((n for n, x in vals.items() if x == v), None)
    return out


def plus_set_options(plain, options=None):
    """The control options, first copy only (the caller mirrors it): the game's defaults but for the given {option: value}.
    The brain plays with the defaults it was measured with, whatever the owner chose for himself."""
    options = options or {}
    bad = [k for k, v in options.items() if k not in PLUS_OPTIONS or v not in PLUS_OPTIONS[k][2]]
    if bad:
        raise Refused("option %s: one of %s" % (bad[0], ", ".join(PLUS_OPTIONS.get(bad[0], (0, 0, PLUS_OPTIONS))[2])))
    for k, (o, bit, vals) in PLUS_OPTIONS.items():
        v = vals[options.get(k, next(iter(vals)))]
        a = PLUS_GV + o
        if bit:
            struct.pack_into("<I", plain, a, R.u32(plain, a) & ~bit | (bit if v else 0))
        else:
            struct.pack_into("<b", plain, a, v)


def plus_swap_teams(plain, cv, a, b):
    """Exchanges two teams of the sneaking unit (first copy only): the members' +0x54 and +0x58 (4 x team + place) and the
    two descriptors, places kept. Records, counts and the unit's list stay."""
    if a == b:
        return
    for i in range(cv.REC_COUNT):
        if cv.record_state(plain, i) == "used":
            r = cv.rec_off(i)
            t = R.u16(plain, r + 0x54)
            if R.u16(plain, r + 0x56) == 1 and t in (a, b):
                n = b if t == a else a
                struct.pack_into("<H", plain, r + 0x54, n)
                struct.pack_into("<H", plain, r + 0x58, 4 * n + R.u16(plain, r + 0x58) % 4)
    da, db = _tables(cv).teams + 0x14 * a, _tables(cv).teams + 0x14 * b
    x, y = bytes(plain[da + 2:da + 0x14]), bytes(plain[db + 2:db + 0x14])          # the s16 key stays the place's
    plain[da + 2:da + 0x14], plain[db + 2:db + 0x14] = y, x


def plus_bot_team(plain, cv):
    """The team of the sneaking unit the bots take over: ALPHA when it holds 4 recruits, else the first team that does,
    else the one with the most recruits and no named character (ALPHA first among equals)."""
    teams, named = plus_teams(plain, cv), set()
    for i in range(cv.REC_COUNT):
        r = cv.rec_off(i)
        if cv.record_state(plain, i) == "used" and R.u16(plain, r + 0x56) == 1 and R.u32(plain, r) < R.GENERIC_ID:
            named.add(R.u16(plain, r + 0x54))
    full = [t for t in range(8) if len(teams.get(t, [])) >= 4]
    if full:
        return full[0]
    free = [t for t in range(8) if t not in named]
    if not free:
        raise Refused("every team of the sneaking unit holds a named character: make a team of recruits in the game")
    return max(free, key=lambda t: (len(teams.get(t, [])), -t))


def plus_rewrite(plain, cv, region, records, members, plausible, rng):
    """Rewrites these records of a team as generated soldiers of types the rest of the team does not have, types
    every region's game knows and shows alike (first copy only)."""
    if not records:
        return
    have = {R.u32(plain, cv.rec_off(i) + 4) for i in members if i not in records}
    pool = [t for t in TM.common_types("mpoplus", region)
            if not TM.is_character("mpoplus", region, t) and t not in have]
    extra = U.generate("mpoplus", region, "max", rng.randrange(1 << 31), count=len(records), types=pool,
                       plausible=plausible, loadout={"level": 5})        # the host bot plays the template: a gun each
    if len(extra["soldiers"]) < len(records):
        raise Refused("not enough soldier types for the new recruits")
    seen = cv.seen_get(plain)
    if seen is None:
        raise Refused("the save's type records disagree")
    for sol, i in zip(extra["soldiers"], records):
        r = cv.rec_off(i)
        rec = bytearray(plain[r:r + 0xE4])
        plus_soldier(rec, sol, region, rng)
        plain[r:r + 0xE4] = rec
        seen.add(sol["type"])
        c = struct.unpack_from("<h", plain, cv.COUNTERS + 2 * sol["type"])[0]
        struct.pack_into("<h", plain, cv.COUNTERS + 2 * sol["type"], min(c + 1, 30000))
    cv.seen_put(plain, seen)


def _arm(plain, offsets, game, rng):
    """The host bot plays the template's team ALPHA: a recruit there who carries no weapon gets a loadout of level 5 (soldiers of a
    barracks mostly carry none). A weapon that belongs to him stays: the game stops for good at a soldier without his own.
    Returns how many."""
    n, last = 0, R.MPO_WEAPON_IDS if game == "mpo" else R.PLUS_WEAPON_IDS
    scale = R.GRADES_MPO if game == "mpo" else R.GRADES_PLUS
    for r in offsets:
        old = struct.unpack_from("<4H", plain, r + 0x4C)
        if any(0 < w < last and w not in R.RESERVED for w in old):
            continue
        have = {"grades": {k: scale[min(g, len(scale) - 1)] for k, g in zip(R.SKILLS, plain[r + 0x40:r + 0x4B])}}
        own = [w for w in old if w in R.RESERVED]
        new = (own + L.draw(have, 5, game, rng) + [w for w in old if w & R.EMPTY_FLAG])[:4]    # his items stay
        struct.pack_into("<4H", plain, r + 0x4C, *(new + [0] * (4 - len(new))))
        if game == "mpoplus":
            rec = bytearray(plain[r:r + 0xE4])
            R.set_hash(rec)
            plain[r:r + 0xE4] = rec
        n += 1
    return n


def _own_weapons(plain, cv, region):
    """Gives his own weapon back to a soldier who must carry it (a host's save made before 01/01/2027 may lack one). Returns how many."""
    n = 0
    for i in range(cv.REC_COUNT):
        r = cv.rec_off(i)
        need = R.own_weapon(plain[r:r + 0xE4], region) if cv.record_state(plain, i) == "used" else None
        eq = list(struct.unpack_from("<4H", plain, r + 0x4C))
        if need is None or need in eq:
            continue
        struct.pack_into("<4H", plain, r + 0x4C, *([need] + [w for w in eq if w] + [0] * 4)[:4])
        rec = bytearray(plain[r:r + 0xE4])
        R.set_hash(rec)
        plain[r:r + 0xE4] = rec
        n += 1
    return n


def _barracks_places(plain, cv):
    """A soldier of the barracks whom the game has given no place yet (-1) gets the next free one. First copy only."""
    rows = [cv.rec_off(i) for i in range(cv.REC_COUNT) if cv.record_state(plain, i) == "used" and R.u16(plain, cv.rec_off(i) + 0x56) == 0]
    taken = {R.u16(plain, r + 0x58) for r in rows} - {0xFFFF}
    free = (k for k in range(0xFFFF) if k not in taken)
    for r in sorted((r for r in rows if R.u16(plain, r + 0x58) == 0xFFFF), key=lambda r: R.u16(plain, r + 0x5A)):
        struct.pack_into("<H", plain, r + 0x58, next(free))


def _sound(plain, cv, region):
    """{soldier's id: why the game would refuse his record, or None}"""
    return {R.u32(plain, cv.rec_off(i)): R.check_plus(plain[cv.rec_off(i):cv.rec_off(i) + 0xE4], region)
            for i in range(cv.REC_COUNT) if cv.record_state(plain, i) == "used"}


def _no_bonus(plain, offsets):
    """The host bot plays the template's team ALPHA: a recruit there with S3 in the skill of a weapon goes down to S2 (unitgen.BONUS_LEVEL; the
    host's level is not known here and may change later). Returns how many recruits."""
    n = 0
    for r in offsets:
        low = [k for k in range(len(U.BONUS_SKILLS)) if plain[r + 0x40 + k] >= U.BONUS_GRADE]
        if low:
            rec = bytearray(plain[r:r + 0xE4])
            for k in low:
                rec[0x40 + k] = U.BONUS_GRADE - 1
            R.set_hash(rec)
            plain[r:r + 0xE4] = rec
            n += 1
    return n


def template_plus_plain(plain, codec, cv, player_name="BOT HOST", fill_team=0, region=None, plausible=None,
                        add=True, seed=0, options=None):
    """A bot template from a game save: online accounts emptied (both copies), the player name
    set, and team fill_team (ALPHA: the first row of the online Team Select, the one the bots' menus
    take) made a team of 4 recruits: a team that is one already changes places with ALPHA
    ("from_team"), so an owner's ALPHA of named characters is never what a bot plays; when no team holds 4
    recruits, one without a named character is filled from the barracks as the game does, then (add, with the region) with new recruits when the barracks holds too few, each
    rewritten as a generated soldier of a type the team does not have yet (unitgen, the plausibility
    table when given); a full save (200 soldiers) gets nobody new: its own soldiers change places (plus_exchange_team). Reports the recruits of each team of the sneaking unit (the writer takes one
    team) and the records moved and added. A recruit of a team whose type crashes the game of another
    region (typemap.py: the host bot plays this save, any region may join) is rewritten the same way
    (records "replaced"). The control options go to the game's defaults, but for `options` (plus_set_options); reported as
    {option: [owner's, bot's]}."""
    if len(plain) != codec.MPOP_SIZE:
        raise Refused("not an MPO+ game save")
    _barracks_places(plain, cv)
    bad = plus_units_check(plain, cv)
    if bad:
        raise Refused("the save's unit bookkeeping disagrees with its records (an edited save?): %s"
                      % "; ".join(bad))
    moved, added, was, exchanged = [], [], None, []
    before = _sound(plain, cv, region) if region is not None else {}
    dropped = plus_drop_over(plain, cv)
    if region is not None:
        _own_weapons(plain, cv, region)
    rng = random.Random("template/%s" % seed)
    if fill_team is not None:
        try:
            was = plus_bot_team(plain, cv)
            if len(plus_teams(plain, cv).get(was, [])) < 4:
                moved, added = plus_fill_team(plain, cv, was, add=add and region is not None, rng=rng, region=region)
        except Refused:
            if _plus_roster(plain, cv)[0] < PLUS_ROSTER:
                raise
            was, exchanged, moved = plus_exchange_team(plain, cv, region)
        plus_swap_teams(plain, cv, was, fill_team)
        if plus_units_check(plain, cv):
            raise Refused("the teams disagree after the exchange")
    if plus_too_many(plain, cv):
        raise Refused("the game would open this save with \"You cannot recruit any more comrades\": load it once in the game, answer it and save")
    replaced = []
    if region is not None:
        for team, members in plus_teams(plain, cv).items():
            unsafe = [i for i in members if i not in added and TM.crashes("mpoplus", R.u32(plain, cv.rec_off(i) + 4))]
            plus_rewrite(plain, cv, region, [i for i in members if i in added or i in unsafe], members, plausible,
                         rng)
            replaced += unsafe
    armed = _arm(plain, [cv.rec_off(i) for i in plus_teams(plain, cv).get(0, [])], "mpoplus", rng)
    lowered = _no_bonus(plain, [cv.rec_off(i) for i in plus_teams(plain, cv).get(0, [])])
    # no soldier whom the game took before may be one that it stops at now
    spoilt = {k: why for k, why in (_sound(plain, cv, region) if region is not None else {}).items() if why and not before.get(k)}
    if spoilt:
        raise Refused("a soldier would fail the game's check: %s" % ", ".join("0x%X %s" % x for x in sorted(spoilt.items())[:3]))
    for base in (0, codec.MIRROR):
        seg = bytearray(plain[base:base + 0x188F8])
        cv.wipe_accounts(seg)
        plain[base:base + 0x188F8] = seg
    plain[PLUS_PLAYER_NAME:PLUS_PLAYER_NAME + 16] = _name16(player_name)
    had = plus_get_options(plain)
    plus_set_options(plain, options)
    cv._second_copy_from_first(plain)
    codec.fix_integrity(plain)
    if [r for r in codec.integrity(plain) if r[2] != r[3]] or codec.second_copy_diff(plain):
        raise Refused("integrity not consistent")
    now = plus_get_options(plain)
    return {"teams": {k: len(v) for k, v in plus_teams(plain, cv).items()}, "moved": moved, "added": added, "exchanged": exchanged, "dropped": dropped,
            "replaced": replaced, "from_team": was, "armed": armed, "lowered": lowered, "uniques": named_in_teams(plain, cv), "options": {k: [had[k], v] for k, v in now.items() if had[k] != v}}


class _MpoSave:
    """Block A of an MPO save, for the team functions above (they read a save through its converter)."""
    REC_COUNT, tables = 100, MPO_TABLES

    @staticmethod
    def rec_off(i):
        return MPO_ROSTER + i * MPO_REC

    @classmethod
    def record_state(cls, a, i):
        return "used" if R.u32(a, cls.rec_off(i) + 0x0C) & 1 else "free"


def named_in_teams(plain, cv):
    """{team of the sneaking unit: how many of the game's named characters it holds}: a room without UNIQUE CHARACTER ADD
    refuses a player whose team holds one, the host too."""
    out = {t: 0 for t in range(_tables(cv).n)}
    for i in range(cv.REC_COUNT):
        r = cv.rec_off(i)
        if cv.record_state(plain, i) == "used" and R.u16(plain, r + 0x56) == 1 and R.u32(plain, r) < R.GENERIC_ID:
            t = R.u16(plain, r + 0x54)
            out[t] = out.get(t, 0) + 1
    return out


def _mpo_exchange(a, i, j):
    """Two soldiers change places (records i and j of block A): the whole records are exchanged but for what belongs to the place
    (unit, team, position, order), so every table still agrees. A weapon that is not a character's own stays with the place."""
    r, q = _MpoSave.rec_off(i), _MpoSave.rec_off(j)
    x, y = bytes(a[r:r + MPO_REC]), bytes(a[q:q + MPO_REC])
    new = [_take_place(y, x, MPO_REC), _take_place(x, y, MPO_REC)]
    ex, ey = struct.unpack_from("<4H", x, 0x4C), struct.unpack_from("<4H", y, 0x4C)
    own = [w for w in ex if w in R.RESERVED]
    give = [w for w in ex if w and w not in R.RESERVED]
    if give:
        struct.pack_into("<4H", new[0], 0x4C, *(give + [0] * (4 - len(give))))
        back = (own + [w for w in ey if w and w not in own])[:4]
        struct.pack_into("<4H", new[1], 0x4C, *(back + [0] * (4 - len(back))))
    a[r:r + MPO_REC], a[q:q + MPO_REC] = new


def mpo_bot_team(a, region):
    """MPO: makes team ALPHA, the first of the menus, a team of recruits, as template_plus_plain does: a team of 4
    recruits that is there changes places with it; else each named character in ALPHA changes places with a recruit (the
    barracks' first, then the other teams') and ALPHA is filled from the barracks. The characters stay in the save. With no
    recruit left the team stays as it is. Returns {"from_team", "exchanged": [[character's id, recruit's id]], "moved"}."""
    S = _MpoSave
    bad = plus_units_check(a, S)
    if bad:
        raise Refused("the save's unit bookkeeping disagrees with its records (an edited save?): %s" % "; ".join(bad))
    rep = {"from_team": 0, "exchanged": [], "moved": []}
    full = [t for t, m in plus_teams(a, S).items() if len(m) >= 4]
    if full:
        rep["from_team"] = full[0]
        plus_swap_teams(a, S, full[0], 0)
    else:
        def recruits(unit, teams):
            """[(would be cut online or fails here, unit order, record)]"""
            out = []
            for i in range(S.REC_COUNT):
                r = S.rec_off(i)
                if S.record_state(a, i) != "used" or R.u32(a, r) < R.GENERIC_ID or R.u16(a, r + 0x56) != unit or \
                        (teams and R.u16(a, r + 0x54) == 0):
                    continue
                rec = a[r:r + MPO_REC]
                out.append((bool(R.check_mpo(rec, region) or OC.refused(rec)), R.u16(a, r + 0x58), i))
            return [i for _, _, i in sorted(out)]
        named = [i for i in range(S.REC_COUNT) if S.record_state(a, i) == "used" and R.u16(a, S.rec_off(i) + 0x56) == 1
                 and R.u16(a, S.rec_off(i) + 0x54) == 0 and R.u32(a, S.rec_off(i)) < R.GENERIC_ID]
        for i in named:
            pool = recruits(0, False) or recruits(1, True)
            if not pool:
                break
            rep["exchanged"].append([R.u32(a, S.rec_off(i)), R.u32(a, S.rec_off(pool[0]))])
            _mpo_exchange(a, i, pool[0])
        while a[MPO_TEAMS + 2] < 4 and recruits(0, False):
            i = recruits(0, False)[0]
            plus_assign(a, S, i, 0)
            rep["moved"].append(i)
    if plus_units_check(a, S):
        raise Refused("the teams disagree after the exchange")
    return rep


def mpo_replace_unsafe(a, region):
    """MPO: a recruit of the sneaking unit's teams whose type crashes another region's game (EU types from 0x36), and any
    recruit whose type is past this disc's own table (a save converted from EU keeps them, and the game's record check
    refuses them), gets a recruit type every region has; the rest of the record stays. Returns how many."""
    teams = {r: t for t in range(4) for r in mpo_targets(a, t)}
    n = 0
    for r in mpo_used(a):
        t = R.u32(a, r + 4)
        if R.u32(a, r) < R.GENERIC_ID or not TM.crashes("mpo", t, None if r in teams else [region]):
            continue
        have = {R.u32(a, q + 4) for q, k in teams.items() if k == teams.get(r)}
        pool = [t for t in TM.common_types("mpo", region) if not TM.is_character("mpo", region, t) and t not in have]
        legal = [t for t in pool if not OC.refused(a[r:r + 4] + struct.pack("<I", t) + a[r + 8:r + MPO_REC])]
        pool = legal or pool                    # a type that may have his LIFE, stamina and grades online
        struct.pack_into("<I", a, r + 4, pool[(n * 5) % len(pool)])
        if region == "EU":
            struct.pack_into("<I", a, r + 0x80, R.mpo_eu_hash(a[r:r + MPO_REC]))
        why = R.check_mpo(a[r:r + MPO_REC], region)
        if why:
            raise Refused("a recruit would fail the game's check: %s" % why)
        n += 1
    return n


def mpo_make_legal(a, region, seed=0):
    """MPO: a recruit of the sneaking unit's teams that the European game would cut to LIFE 1 online (onlinecheck.py; an
    owner's clone of SNAKE did, mpoeu5) becomes a bot soldier, his weapons kept: the host bot plays these teams. Returns the
    record numbers."""
    done, names = [], set()
    rng = random.Random("template/mpo/%s" % seed)
    for t in range(4):
        for r in mpo_targets(a, t):
            rec = bytearray(a[r:r + MPO_REC])
            if not OC.refused(rec):
                continue
            s = U.generate("mpo", region, "max", rng.randrange(1 << 31), count=1)["soldiers"][0]
            while s["name"] in names and len(names) < len(U.CALLSIGNS):
                s = U.generate("mpo", region, "max", rng.randrange(1 << 31), count=1)["soldiers"][0]
            names.add(s["name"])
            s["equipment"] = [R.u16(rec, 0x4C + 2 * k) for k in range(4)]
            if any(w in R.RESERVED for w in s["equipment"]):
                s["equipment"] = [0 if w in R.RESERVED else w for w in s["equipment"]]
            _mpo_values(rec, s, region)
            why = R.check_mpo(rec, region) or OC.refused(rec)
            if why:
                raise Refused("a recruit made legal would fail the game's check: %s" % why)
            a[r:r + MPO_REC] = rec
            done.append((r - MPO_ROSTER) // MPO_REC)
    return done


def make_template(src, dst, player_name="BOT HOST", mpo_src=None, ppsspp=None, plausible=None, add=True, seed=0, options=None):
    """Copies the save folder src (never written) to the new folder dst as a bot template: team ALPHA made 4 recruits (MPO+:
    with new ones when the save holds too few and add is true). The report's "uniques" is {team: the game's named
    characters left in it}."""
    import savecodec
    codec, cv, classic = savecodec.load(mpo_src, ppsspp)
    src, dst = src.rstrip("/"), dst.rstrip("/")
    if os.path.exists(dst):
        raise Refused("target folder exists (never overwritten)")
    s = codec.Save(src)
    if os.path.basename(dst)[:9] != s.disc:
        raise Refused("target folder name must start with the source's disc id %s" % s.disc)
    if s.mode and not s.data_hash_ok():
        raise Refused("the source data file does not match its PARAM.SFO hash")
    if s.game == "MPO+":
        rep = template_plus_plain(s.plain, codec, cv, player_name, 0, PLUS_REGIONS[s.disc], plausible, add, seed, options)
    else:
        region = codec.TITLES[s.disc][1]
        a, b = mpo_split(bytes(s.plain), region)
        a[MPO_PLAYER_NAME - 4:MPO_PLAYER_NAME - 4 + 16] = _name16(player_name)
        if region == "EU":      # this disc takes its UDP port from the save (65535 in most), the other five take 5730
            struct.pack_into("<H", a, MPO_EU_PORT, GAME_PORT)
        rep = mpo_bot_team(a, region)
        rep.update(replaced=mpo_replace_unsafe(a, region), rewritten=mpo_make_legal(a, region, seed),
                   armed=_arm(a, mpo_targets(a, 0), "mpo", random.Random("template/mpo/arms/%s" % seed)),
                   teams={t: len(mpo_targets(a, t)) for t in range(4)}, uniques=named_in_teams(a, _MpoSave))
        s.plain[:] = mpo_join(a, b, region)
    cv.sfo_set_str(s.sfo, "SAVEDATA_DIRECTORY", os.path.basename(dst))
    cv.sfo_set_str(s.sfo, "SAVEDATA_TITLE", player_name)
    _set_slot(codec, cv, s, dst)
    _write(codec, s, dst)
    rep["folder"] = dst
    return rep


def _set_slot(codec, cv, s, folder):
    """The save's own slot number (shown as "Player ID", used by the game's autosave and SAVE GAME)
    must equal the folder's NNN, or the game's next save fails ("Save data does not exist.")."""
    import re
    n = int(os.path.basename(folder)[9:12])
    if not 1 <= n <= 999:
        raise Refused("folder number 001..999")
    if s.game == "MPO+":
        for base in (0, codec.MIRROR):
            struct.pack_into("<II", s.plain, base + PLUS_SLOT, n, n - 1)
        cv._second_copy_from_first(s.plain)
        codec.fix_integrity(s.plain)
    else:
        region = codec.TITLES[s.disc][1]
        a, b = mpo_split(bytes(s.plain), region)
        struct.pack_into("<II", a, MPO_SLOT - 4, n, n - 1)
        s.plain[:] = mpo_join(a, b, region)
    if "SAVEDATA_DETAIL" not in codec.sfo_entries(s.sfo):
        return
    detail = codec.sfo_get(s.sfo, "SAVEDATA_DETAIL")
    new = re.sub(r"(\D*?)(\d+)", lambda m: m.group(1) + "%02d" % n, detail, count=1)
    cv.sfo_set_str(s.sfo, "SAVEDATA_DETAIL", new)


def _write(codec, s, dst):
    tmp = dst + ".tmp"
    if os.path.exists(tmp):
        shutil.rmtree(tmp)
    s.write(tmp)
    for n in os.listdir(tmp):
        if n not in SAVE_FILES:
            os.remove(os.path.join(tmp, n))
    chk = codec.Save(tmp)
    if (s.mode and not chk.data_hash_ok()) or bytes(chk.plain) != bytes(s.plain):
        shutil.rmtree(tmp)
        raise Refused("re-read of the written save differs")
    os.rename(tmp, dst)


# ---------------------------------------------------------------- folders

def write_folder(src, dst, unit, mpo_src=None, ppsspp=None, player_name=None, seed=None, team=None, characters=None):
    """Reads the save folder src (never written), writes the unit into a new folder dst of the
    same disc. characters: the disc's table (characters.py), needed when the unit holds one. Returns the report."""
    import savecodec
    codec, cv, classic = savecodec.load(mpo_src, ppsspp)
    src, dst = src.rstrip("/"), dst.rstrip("/")
    if os.path.exists(dst):
        raise Refused("target folder exists (never overwritten)")
    if os.path.abspath(os.path.dirname(dst)) == os.path.abspath(os.path.dirname(src)) and \
            os.path.basename(dst) == os.path.basename(src):
        raise Refused("target is the source")
    s = codec.Save(src)
    if os.path.basename(dst)[:9] != s.disc:
        raise Refused("target folder name must start with the source's disc id %s" % s.disc)
    if s.disc != unit["disc"]:
        raise Refused("the unit is for %s, the save is %s" % (unit["disc"], s.disc))
    errs = U.validate(unit, characters=characters)
    if not errs and characters is None and any("unique" in x for x in unit["soldiers"]):
        errs = ["the unit holds a unique character and no character table was given"]
    if errs:
        raise Refused("unit invalid: " + "; ".join(errs))
    if s.mode and not s.data_hash_ok():
        raise Refused("the source data file does not match its PARAM.SFO hash")
    if s.game == "MPO+":
        rep = write_plus_plain(s.plain, unit, codec, cv, player_name, seed, team, characters)
    else:
        rep = write_mpo_plain(s.plain, unit, classic, player_name, team or 0, characters, seed)
    cv.sfo_set_str(s.sfo, "SAVEDATA_DIRECTORY", os.path.basename(dst))
    if player_name:
        cv.sfo_set_str(s.sfo, "SAVEDATA_TITLE", player_name)
    _set_slot(codec, cv, s, dst)
    _write(codec, s, dst)
    rep["folder"] = dst
    return rep
