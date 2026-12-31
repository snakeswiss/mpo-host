# SPDX-License-Identifier: GPL-2.0-or-later
"""Perception: what the doll may know of other players, at every level.

The game layer reads every player's work; nothing of an enemy reaches a decision except through this filter:
- SEEN: in its camera's view (third person: the camera frustum's horizontal field from the camera eye; first person:
  the look direction's field), within its level's sight distance, with a clear line from its eye to his head or his
  chest in the stage collision (NAV line test, every face: no sight through walls, the project's notes). Nobody outside the
  screen is seen, however close.
- HEARD (the radar's noise arcs, when the host leaves the SURROUND INDICATOR on), by RE's reading of the code and the
  stage scripts of the six discs (21/12): a step's strength is 80 % up to 5 m, then falls in a straight line
  to nothing at 70 m, whatever is in between; two random sectors flicker, so a step stands out up to about 60 m (RE's
  arithmetic). What the arc tells: the direction by 9 degree sectors (+-4.5), the distance by 5 m rings up to 20 m and
  only "further" beyond, never the height. Heard are a runner's steps (level 11; action 0x6, 3.9 m/s in the median); a
  walker's (action 0x5, 1.6 m/s, 2.4 at most) are level 1 and silent.

- HIT: the game has no display of a hit's direction: what shows it is the same radar, by the
  NOISE of the shot at the shooter's place (level 76, a silenced one 10), as roughly as any other noise and up to 70 m.
  With the SURROUND INDICATOR off, or a shooter farther away, the doll only knows that it lost life. The noise comes
  within 0.3 s before to 0.45 s after the life drop, and now and then not at all (3 of 29). Where the noise
  list cannot be read (below), an enemy within 70 m who looks its way with a clear line stands in for that noise.
- Allies: where they are (team radar and name tags), always.
Never: an enemy behind a wall, an unseen enemy's life, his unit; the enemy's life is not read at all (the brain sees
only his posture: standing, down, dead, as on the screen).
"""
import math
import random
import struct

from .geometry import dist, dist2d, wrap, yaw_of
from . import game as G
from . import nav as N
from .smoke import across

FOV_HALF_DEG = 27.75          # stock horizontal field of the PSP screen, 55.5 deg (the project's notes)
NOISE_RANGE = 60000.0         # a step's arc stands out of the radar's flicker up to here (RE 21/12, from values)
NOISE_SECTOR = 9.0            # degrees: 40 sectors
NOISE_RING = 5000.0           # the arc's ring = distance / 5 m, 0 to 4; the outer one = 20 m or more
NOISE_FAR = 25000.0           # where the doll looks for a noise of the outer ring (a choice: it knows only "beyond 20 m")
NOISE_SPEED = 2800.0          # units/s: a runner's steps are heard, a walker's not; only used without the list
HIT_BEFORE, HIT_AFTER = 6, 9   # ticks around a life drop in which a shot's noise belongs to it
SHOT_LEVELS = (76, 10)        # a shot, a silenced shot
IMPACT_LEVEL = 51             # a bullet's impact, where it strikes: tells less than the shot in the same list
SHOT_RANGE = 70000.0
SHOT_AIM_DEG = 20.0           # stand-in only (noise list not read): the shooter looks at the doll
FORGET_TICKS = 300            # 15 s
# a seen man's speed is taken over this many ticks
SPEED_TICKS = 4
ACT_THROWN = 0x3C             # he lies after a CQC throw


# The game's own noise list, which its radar reads every tick (RE 21/12):
# u32 at the disc's address -> 12 entries of 0x20: +0 level, +4 flags (0 empty, 0x10 not for the radar, 0x8 own noise),
# +8 the owner (NOT used: the radar does not show who it was), +0x10 the place; rebuilt every tick.
NOISE_LIST = {'ULUS10290': 0x089D9954, 'ULES01003': 0x089E03D4, 'ULJM05261': 0x089DA014,
              'ULUS10202': 0x08A5CC34, 'ULES00645': 0x08A51B44, 'ULJM05193': 0x08A5CCF4}
NOISE_80 = {10, 11, 25, 27, 28, 29, 30, 31, 32, 33, 34, 35, 37, 50, 51}       # a heard step is 11, a silenced shot 10
FLICKER = 31.0 / 256.0        # two random sectors flicker up to this: a weaker arc tells nothing


def read_noises(ctx, disc):
    """[(level, place)] of this tick's noises the radar draws as arcs, or None when the list cannot be read."""
    at = NOISE_LIST.get(disc)
    if not at:
        return None
    try:
        p = struct.unpack('<I', ctx.read(at, 4))[0]
        if not 0x08800000 <= p < 0x10000000:
            return None
        b = ctx.read(p, 12 * 0x20)
        out = []
        for i in range(12):
            level, flags = struct.unpack_from('<II', b, i * 0x20)
            if flags and not flags & 0x18 and level < 256:
                out.append((level, struct.unpack_from('<3f', b, i * 0x20 + 0x10)))
        return out
    except Exception:  # noqa: BLE001 (a read across a stage change)
        return None


def arc_strength(level, d, plus=True):
    """How strong a noise's arc is at the horizontal distance d (0..1): levels 0 to 7 (and 26 on MPO+) silent, 80 % or
    100 % by the level, whole up to 5 m, nothing at 70 m."""
    if level <= 7 or (level == 26 and plus):
        return 0.0
    base = 0.8 if level in NOISE_80 or level == 26 else 1.0
    return base * max(0.0, min(1.0, 1.0 - (d - 5000.0) / 65000.0))


class Contact:
    __slots__ = ('id', 'pos', 'head', 'chest', 'vel', 'tick', 'seen', 'source', 'first_seen', 'seen_ticks', 'stance',
                 'down', 'dead', 'name', 'facing', 'head_clear', 'chest_clear', 'seen_head', 'seen_chest', 'seen_tick', 'way', 'last_seen')

    def __init__(self, pid):
        self.id = pid
        self.pos = None
        self.head = None
        self.chest = None
        self.vel = (0.0, 0.0, 0.0)
        self.tick = -1
        self.seen = False
        self.source = ''
        self.first_seen = -1
        self.seen_ticks = 0
        self.stance = 'stand'
        self.down = False
        self.dead = False
        self.name = ''
        self.facing = None
        self.head_clear = False
        self.chest_clear = False
        self.seen_head = None       # where he was last SEEN (aim points never come from a sound)
        self.seen_chest = None
        self.seen_tick = -1
        self.last_seen = -999       # when he had been in sight before this look at him
        self.way = []               # (tick, place) of the last SPEED_TICKS in sight


class Perception:
    def __init__(self, nav, rng=None):
        self.nav = nav
        self.rng = rng or random.Random()
        self.contacts = {}           # enemy id -> Contact (what the doll knows)
        self.allies = {}             # ally id -> position
        self.last_life = None
        self.firsts = []             # (tick, id, reason, distance): every fight's first sight (audit)
        self.prev_pos = {}           # id -> (tick, pos), for speeds of seen / heard players
        self.checks = 0
        self.shots = []              # (tick, level, place) of the shots heard in the last HIT_BEFORE ticks
        self.drop_tick = -999

    def eye(self, me):
        return G.ahead(me.feet, me.facing, G.EYES.get(me.stance, G.EYE_LYING))

    def in_view(self, snap, me, p, field_deg):
        """In the screen's field: first person from the look; third person from the camera eye."""
        if me.fpv:
            fx, fz = me.facing[0], me.facing[2]
            o = me.pos
        else:
            f = snap.cam_forward()
            if f is None:
                fx, fz = me.facing[0], me.facing[2]
                o = me.pos
            else:
                fx, fz = f
                o = snap.cam_eye()
        a = yaw_of(fx, fz)
        b = yaw_of(p[0] - o[0], p[2] - o[2])
        return abs(math.degrees(wrap(b - a))) <= field_deg

    def update(self, tick, snap, skill, noises=None, clouds=(), limit=None):
        """noises: read_noises() of this tick; None = not read, then steps are guessed from the enemies' speed.
        clouds: the smoke in the air (brain/smoke.py), through which nobody is seen.
        limit: how far a player still makes somebody out through the white of a stun grenade (brain/flash.py); None = no white."""
        me = snap.me
        if me is None:
            return
        my_eye = self.eye(me)
        life_drop = self.last_life is not None and me.life < self.last_life and not me.dead
        self.last_life = me.life
        field = min(skill.field, FOV_HALF_DEG + 3.0) if not me.fpv else FOV_HALF_DEG
        seen_ids = set()
        cand = []
        self.allies = {}
        for w in snap.works:
            if w.slot == 0 or w.id == 0xFF:
                continue
            # speed of this player from his last two positions (used only for what he shows: noise, motion seen)
            pt = self.prev_pos.get(w.id)
            spd = 0.0
            if pt and tick > pt[0]:
                spd = dist2d(w.pos, pt[1]) / ((tick - pt[0]) * 0.05)
            self.prev_pos[w.id] = (tick, w.pos)
            if not snap.is_enemy(w.id):
                if snap.rule in (1, 3, 4) and snap.team_of(w.id) == snap.team_of(snap.my_id):
                    self.allies[w.id] = w.pos
                continue
            d = dist(my_eye, w.chest())
            if me.dead:
                continue
            inv = self.in_view(snap, me, w.chest(), field)
            look = d <= skill.sees and (limit is None or d < limit) and inv and not self._hidden(me, w, spd, tick)
            noisy = bool(noises is None and snap.room and snap.room.surround_indicator and d <= NOISE_RANGE and spd >= NOISE_SPEED)
            hit = bool(noises is None and life_drop and snap.room and snap.room.surround_indicator and d <= SHOT_RANGE
                       and abs(math.degrees(wrap(yaw_of(w.facing[0], w.facing[2])
                                                 - yaw_of(my_eye[0] - w.pos[0], my_eye[2] - w.pos[2])))) <= SHOT_AIM_DEG)
            if look or hit:
                cand.append((w, d, spd, 'view' if look else 'hit', noisy, hit))
            elif noisy:
                self._heard(tick, w, 'noise', me)
        if noises is not None and snap.room and snap.room.surround_indicator and not me.dead:
            shots = [x for x in noises if x[0] in SHOT_LEVELS]
            for level, place in noises:
                if not (shots and level == IMPACT_LEVEL):
                    self._arc(tick, level, place, me)
            # who shot is not told: every shot around the life drop may be it
            self.shots = [x for x in self.shots if tick - x[0] <= HIT_BEFORE] + [(tick, lv, p) for lv, p in shots]
            if life_drop:
                self.drop_tick = tick
            if tick - self.drop_tick <= HIT_AFTER:
                for _, level, place in self.shots if life_drop else [x for x in self.shots if x[0] == tick]:
                    self._arc(tick, level, place, me, 'hit')
        else:
            self.shots = []
        # line tests for every candidate in one query: eye -> head, eye -> chest
        segs = []
        for w, d, spd, why, noisy, hit in cand:
            segs.append((my_eye, w.head))
            segs.append((my_eye, w.chest()))
        res = self.nav.clear_many(segs, N.SIGHT) if segs and self.nav else [True] * len(segs)
        self.checks += len(segs)
        for i, (w, d, spd, why, noisy, hit) in enumerate(cand):
            clear_head, clear_chest = res[2 * i], res[2 * i + 1]
            if clouds and why != 'hit':
                clear_head = clear_head and not across(clouds, my_eye, w.head)
                clear_chest = clear_chest and not across(clouds, my_eye, w.chest())
            if not (clear_head or clear_chest) or why == 'hit':
                # not seen: what the radar tells (the stand-in for a shot's noise needs a clear line from the shooter)
                if hit and (clear_head or clear_chest):
                    self._heard(tick, w, 'hit', me)
                elif noisy:
                    self._heard(tick, w, 'noise', me)
                continue
            c = self.contacts.get(w.id) or Contact(w.id)
            if not c.seen or tick - c.tick > 20:
                c.last_seen = c.seen_tick if c.seen_tick >= 0 else -999
                c.first_seen = tick
                c.seen_ticks = 0
                self.firsts.append((tick, w.id, why, int(d), 'head' if clear_head else 'chest',
                                    tuple(int(v) for v in my_eye), tuple(int(v) for v in (w.head if clear_head else w.chest()))))
            c.way = [q for q in c.way if tick - q[0] <= SPEED_TICKS and c.seen] + [(tick, w.pos)]
            t0, p0 = c.way[0]
            if tick - t0 >= 2:
                k = 1.0 / ((tick - t0) * 0.05)
                c.vel = tuple((w.pos[i] - p0[i]) * k for i in range(3))
            elif len(c.way) == 1:
                c.vel = (0.0, 0.0, 0.0)
            c.pos, c.head, c.chest, c.facing = w.pos, w.head, w.chest(), w.facing
            c.seen_head, c.seen_chest, c.seen_tick = w.head, w.chest(), tick
            c.stance, c.down, c.dead = w.stance, w.down or getattr(w, 'act', None) == ACT_THROWN, w.dead
            c.tick, c.seen, c.source = tick, True, why
            c.seen_ticks += 1
            c.name = snap.psets[w.id].name if w.id in snap.psets else ''
            c.head_clear, c.chest_clear = clear_head, clear_chest
            self.contacts[w.id] = c
            seen_ids.add(w.id)
        for pid, c in list(self.contacts.items()):
            if pid not in seen_ids:
                c.seen = False
                if tick - c.tick > FORGET_TICKS:
                    del self.contacts[pid]
        # players gone from the match
        present = {w.id for w in snap.works}
        for pid in list(self.contacts):
            if pid not in present and pid >= 0:
                del self.contacts[pid]

    def _hidden(self, me, w, spd, tick):
        """What a player's screen would not show him as a player (COVERAGE H6, H7): stealth camouflage on, unless he looks
        through thermal goggles; a cardboard box standing still, unless he has not taken his eyes off him since before.
        The stealth bit and the box's action are measured on the wearer's own work; whether another
        player's copy carries them is to be measured: until then a doll may still see somebody hidden like that."""
        if getattr(w, 'stealth', False) and getattr(me, 'item', None) != 7:
            return True
        if getattr(w, 'act', None) == 0x5B and spd < 100:
            c = self.contacts.get(w.id)
            return not (c is not None and c.seen and tick - c.tick <= 5)
        return False

    def _arc(self, tick, level, place, me, source='noise'):
        """One noise of the game's list as its arc shows it: a sector and a ring, nobody's name. An arc toward an enemy in
        sight or a teammate tells nothing new; another one is a contact of its own (a negative id), moved along while the
        arcs keep coming from about the same side."""
        dx, dz = place[0] - me.pos[0], place[2] - me.pos[2]
        d = math.hypot(dx, dz)
        if arc_strength(level, d) <= FLICKER:
            return
        a = math.atan2(dx, dz)

        def beside(pos, deg):
            return abs(math.degrees(wrap(math.atan2(pos[0] - me.pos[0], pos[2] - me.pos[2]) - a))) <= deg
        if any(c.seen and beside(c.pos, NOISE_SECTOR) for c in self.contacts.values()) \
                or any(beside(p, NOISE_SECTOR) for p in self.allies.values()):
            return
        c = next((c for i, c in self.contacts.items() if i < 0 and tick - c.tick <= 40 and beside(c.pos, 2 * NOISE_SECTOR)),
                 None)
        if c is None:
            self.noise_n = getattr(self, 'noise_n', 0) + 1
            c = Contact(-self.noise_n)
        c.pos = self._rough(d, a, me)
        if source == 'noise' and c.source == 'hit' and tick - c.tick <= 40:
            source = 'hit'                       # the same side goes on shooting
        c.tick, c.seen, c.source = tick, False, source
        self.contacts[c.id] = c

    def _rough(self, d, a, me):
        """The middle of the arc's ring, somewhere in its sector, at the doll's own height."""
        half = math.radians(NOISE_SECTOR / 2)
        a += self.rng.uniform(-half, half)
        ring = int(d // NOISE_RING)
        r = (ring + 0.5) * NOISE_RING if ring < 4 else NOISE_FAR
        return me.pos[0] + r * math.sin(a), me.pos[1], me.pos[2] + r * math.cos(a)

    def _heard(self, tick, w, source, me):
        """A rough place only: the radar's sector and ring, at the doll's own height (no display tells the height)."""
        c = self.contacts.get(w.id)
        if c and c.seen and tick - c.tick < 5:
            return
        c = c or Contact(w.id)
        dx, dz = w.pos[0] - me.pos[0], w.pos[2] - me.pos[2]
        c.pos = self._rough(math.hypot(dx, dz), math.atan2(dx, dz), me)
        c.head = c.chest = None
        c.tick, c.seen, c.source = tick, False, source
        self.contacts[w.id] = c

    # ---- what the decisions ask
    def visible(self):
        return [c for c in self.contacts.values() if c.seen and not c.dead]

    def known(self, tick, max_age=FORGET_TICKS):
        return [c for c in self.contacts.values() if not c.dead and tick - c.tick <= max_age]

    def reacted(self, c, tick, react):
        return c.seen and tick - c.first_seen >= react
