# SPDX-License-Identifier: GPL-2.0-or-later
"""SHOOTING RANGE (rule 4, MPO+): two teams shoot the map's 32 targets; a kill gives no point, but the team that loses a soldier loses two of
its locked targets. When an enemy comes before the targets: MpoBrain._range_fight.

- A target is hit within 256 units of its locator + 1,500 up (the bonus target: 1,024).
- Its gauge, 0 to 320 for the team that holds it, gives 1 point per 80, 4 at most; a hit of a rifle is 40. So up to a
  gauge over 240 a hit pays, then only the lock at 320 is left. An enemy's locked target moves for the weapons 16, 21, 26
  and 28 only.
- What a player sees: the colour and the gauge of a target in his view, nothing of the others. The doll reads a target's
  record only while the target is on its screen with a clear line, and remembers what it saw.
- The records: the actor (a handle pair in the stage module), 32 of 0x30 at +0xA0: place (1,500 over the script's locator),
  +0x1C state (0 hidden, 1 red, 2 blue, 3 neutral), +0x24 the index, +0x28 the gauge.
   What is read there is used only when all 32 records carry
  their index and a sound state. Elsewhere: a burst of 3 s a target, and 40 s before the same one again, as before."""
import math
import struct
import types

from . import game as G
from . import nav as N
from .geometry import dist, dist2d
from .pausemenu import handle

# The handle's offset in the stage module (RE, one hit in each of the 30 MPO+ modules on hand); a map that is not
# here is looked up once by the code (find_handle).
_US = dict(n01kai=0xFECD8, n02kai=0x102908)
_JP = dict(n01kai=0xFEC48, n02kai=0x102878)
_EU = dict(n01=0xFE968, n01kai=0xFE968, n02=0x1025B8, n02kai=0x1025B8, n43=0x1025B8, n03=0xFF0E8, n03kai=0xFF0E8, n05=0xFDDA8,
           n05kai=0xFDDA8, n06=0xFFB38, n06kai=0xFFB38, n09=0xFD7F8, n09kai=0xFD7F8, n12=0xFF648, n12kai=0xFF648,
           n13=0xFDE08, n13kai=0xFDE08, n14=0xFD508, n14kai=0xFD508, n18=0xFF4F8, n18kai=0xFF4F8, n21=0xFBEA8, n22=0xFBD58,
           n23=0xFBD78, n24=0xFB738, n25=0xFC8E8)
ACTOR = {'ULUS10290': _US, 'ULJM05261': _JP, 'ULES01003': _EU}
CMD_ID = struct.pack('<I', 0x000E938C)  # the script command that makes the targets' actor
HIDDEN, RED, BLUE, NEUTRAL = 0, 1, 2, 3
AIM_Y = 1500.0
FULL, LOCKED = 241, 320                 # over 240: its 4 points; 320: locked
UNLOCKERS = (16, 21, 26, 28)
BURST = 60                              # ticks of fire when the gauge cannot be read
LONG_BURST = 160                        # the most on one target while its gauge is read
REACH = 35000.0
SAME_AGAIN = 800                        # ticks before a target is shot again when its gauge is not known
REMEMBER = 600                          # ticks a seen state is believed


def find_handle(buf, lo):
    """The handle's address from the loaded stage's code: the script command's id, the function after it, the lui / lw pair
    at + 0xC4 of that function. buf: memory from the address `lo`. None when the pair is not there (code patched at that
    place by an emulator)."""
    i = buf.find(CMD_ID)
    while i >= 0:
        if i % 4 == 0 and i + 8 <= len(buf):
            f = struct.unpack_from('<I', buf, i + 4)[0] - lo + 0xC4
            if 0 <= f <= len(buf) - 32 and f % 4 == 0:
                w = struct.unpack_from('<8I', buf, f)
                if w[0] >> 26 == 0x0F:                                      # lui r, hi
                    r = w[0] >> 16 & 31
                    for x in w[1:]:
                        if x >> 26 == 0x23 and x >> 21 & 31 == r:           # lw _, lo(r)
                            d = x & 0xFFFF
                            return ((w[0] & 0xFFFF) << 16) + (d - 0x10000 if d & 0x8000 else d)
        i = buf.find(CMD_ID, i + 1)
    return None


class ShootRange:
    def __init__(self, brain):
        self.b = brain
        self.reset()

    def reset(self):
        self.cur, self.t0, self.ph, self.err = None, 0, 'pick', (0.0, 0.0)
        self.last = {}                  # target -> tick of its last burst (or found unreachable)
        self.seen = {}                  # target -> (tick, state, gauge) as last seen on the screen
        self.idle, self.skip = {}, {}   # target -> bursts in a row that gained nothing; -> not before this tick
        self.before = None              # what was seen of the target when its burst began
        self.roam_until = 0
        self.stage = None
        self.sound = None               # the records' check on this stage
        self.at, self.sought = None, False

    def leave(self):
        """An enemy comes first: the target in hand is let go, any other may be next."""
        self.cur, self.ph = None, 'pick'

    # ---- the records -------------------------------------------------------------------------------------------------
    def records(self, ctx):
        """[(place, state, gauge)] of the 32 targets, or None."""
        if self.sound is False:
            return None
        try:
            if self.at is None:
                self.at = self._handle_at(ctx)
            a = handle(ctx, self.at) if self.at else None
            if a is None:
                return None                     # not there (yet)
            raw = ctx.read(a + 0xA0, 32 * 0x30)
        except Exception:  # noqa: BLE001 (a read across a stage change)
            return None
        out = []
        for i in range(32):
            p = struct.unpack_from('<3f', raw, 0x30 * i)
            state, _, index, gauge = struct.unpack_from('<4I', raw, 0x30 * i + 0x1C)
            if index != i or state > 3 or gauge > LOCKED or not all(abs(v) < 1e6 for v in p):
                if self.sound is None:
                    self.sound = False
                    self.b.event('range_records', sound=False, first=[i, index, state, gauge])
                return None
            out.append((p, state, gauge))
        if self.sound is None:
            self.sound = True
            self.b.event('range_records', sound=True, states=[s for _, s, _ in out])
        return out

    def _handle_at(self, ctx):
        off = ACTOR.get(self.b.disc, {}).get(self.b.stage)
        at = self.b.layout.t.a.get('stage_base')
        base = struct.unpack('<I', ctx.read(at, 4))[0] if at and off else 0
        if G.is_ram(base):
            return base + off
        if self.sought:
            return None
        self.sought = True
        got = find_handle(G.read_heap(ctx), G.RAM_LO)
        self.b.event('range_handle', stage=self.b.stage, at=hex(got) if got else None)
        return got

    def look(self, ctx, snap, me, pts, eye):
        """What the screen shows of the targets on it now, into `seen`. Returns the targets with a clear line."""
        b = self.b
        near = sorted((i for i, p in enumerate(pts) if dist(eye, p) < REACH), key=lambda i: dist(eye, pts[i]))[:16]
        clear = b.nav.clear_many([(eye, (pts[i][0], pts[i][1] + AIM_Y, pts[i][2])) for i in near], N.SIGHT) if near else []
        vis = [i for i, ok in zip(near, clear) if ok]
        on_screen = [i for i in vis if b.perc.in_view(snap, me, pts[i], 27.75)]
        recs = self.records(ctx) if on_screen else None
        if recs:
            for i in on_screen:
                r = min(recs, key=lambda r: dist2d(r[0], pts[i]))
                if dist2d(r[0], pts[i]) < 500 and abs(r[0][1] - pts[i][1] - AIM_Y) < 1000:
                    self.seen[i] = (b.ticks, r[1], r[2])
        return vis

    def worth(self, i, team):
        """Whether shots at this target pay, by what was seen of it: True / False, None = not known."""
        s = self.seen.get(i)
        if s is None or self.b.ticks - s[0] > REMEMBER:
            return None
        _, state, gauge = s
        if state == HIDDEN:
            return False
        if team in (0, 1) and state == team + 1:
            return gauge < FULL
        return gauge < LOCKED or self.b.weapon[0] in UNLOCKERS

    # ---- one tick ----------------------------------------------------------------------------------------------------
    def step(self, ctx, snap, me, sk):
        b = self.b
        if self.stage != b.stage:
            self.reset()
            self.stage = b.stage
        pts = b.nav.rule_points(4, 'objective') if b.nav and b.nav.dir else []
        if not pts:
            b.mode = 'roam'
            return b._move_to_goal(snap, me, sk, 'roam')
        eye = snap.fpv_eye()
        team = snap.team_of(snap.my_id)
        age = b.ticks - self.t0
        if self.ph == 'pick' or self.cur is None:
            vis = self.look(ctx, snap, me, pts, eye)
            again = {i for i in range(len(pts)) if b.ticks - self.last.get(i, -10 ** 6) <= SAME_AGAIN}
            again |= {i for i, t in self.skip.items() if b.ticks < t}
            pays = [i for i in vis if (self.worth(i, team) and b.ticks >= self.skip.get(i, 0))
                    or (self.worth(i, team) is None and i not in again)]
            if not pays:
                return self._walk(snap, me, sk, pts, team, again)
            i = pays[0]
            e = math.radians(sk.err)
            self.cur, self.ph, self.t0 = i, 'fpv', b.ticks
            self.err = (b.rng.gauss(0, e), b.rng.gauss(0, e * 0.6))
            b.look.reset()
            s = self.seen.get(i)
            b.event('range_target', target=i, at=[int(v) for v in pts[i]], dist=int(dist(eye, pts[i])),
                    seen=list(s[1:]) if s else None)
            return {'rtrigger'}, (0.0, 0.0)
        p = pts[self.cur]
        point = (p[0], p[1] + AIM_Y, p[2])
        b.mode = 'range'
        f = types.SimpleNamespace(err=self.err)
        if self.ph == 'fpv':
            if me.fpv or age >= 12:
                self.ph, self.t0 = 'aim', b.ticks
            return {'rtrigger'}, (0.0, 0.0)
        stick, on, err = b._aim_fpv(me, sk, f, point, dist(eye, point), age, eye)
        if b.ticks % 4 == 0:
            self.look(ctx, snap, me, pts, eye)
        pays = self.worth(self.cur, team)
        if pays is False:
            return self._next(why='nothing left to gain', age=age)
        if self.ph == 'aim':
            if on:
                self.ph, self.t0 = 'fire', b.ticks
                self.before = self.seen.get(self.cur)
                b.event('shot', target='range %d' % self.cur, kind='range burst', dist=int(dist(eye, point)),
                        aim_err_units=list(err[:2]), tol=err[2], weapon=b.weapon[0])
                b._shot_now = True
            elif age > 60:
                self.last[self.cur] = b.ticks              # could not settle: another one
                self.ph = 'pick'
            return {'rtrigger'}, stick
        if not b.weapon[1]:
            if not b.weapon[2]:
                return self._next(why='no rounds', age=age)
            self.t0 += 1                         # the brain's _reload presses SQUARE; the burst goes on after it
            return {'rtrigger'}, stick
        if b._loading():
            self.t0 += 1
            return {'rtrigger'}, stick
        if age >= (LONG_BURST if pays else BURST):
            return self._next(why='burst', age=age)
        held = {'rtrigger'}
        b._fire(held)                            # held for an automatic gun, press by press for the others: the SAA, held, never
        return held, stick                       # fired a round in 100 s

    def _next(self, why, age):
        b, s = self.b, self.seen.get(self.cur)
        b.event('range_done', target=self.cur, why=why, ticks=age, seen=list(s[1:]) if s else None)
        self.last[self.cur] = b.ticks
        if self.ph == 'fire' and why == 'burst' and s and self.before:
            # a burst that changed nothing on a target in full view: after two of them another one first, longer each time
            n = self.idle[self.cur] = self.idle.get(self.cur, 0) + 1 if s[1:] == self.before[1:] else 0
            if n >= 2:
                self.skip[self.cur] = b.ticks + 400 * (n - 1)
                b.event('range_skip', target=self.cur, bursts=n, seen=list(s[1:]))
        self.ph = 'pick'
        b._shot_now = True
        return set(), (0.0, 0.0)

    def _walk(self, snap, me, sk, pts, team, again):
        """None worth a shot in sight: toward the nearest one not shot lately (a target's locator is off the mesh, on a wall
        or a stand: the mesh point nearest to it is walked to, and one without any path is left for 800 ticks, m13's 1477
        no_path)."""
        b = self.b
        todo = sorted((i for i in range(len(pts)) if i not in again and self.worth(i, team) is not False),
                      key=lambda i: dist2d(me.pos, pts[i]))
        b.mode = 'roam'
        if not todo or b.ticks < self.roam_until:
            if b.goal_why.startswith('range target'):
                b.goal = None
            return b._move_to_goal(snap, me, sk, 'roam')
        i = todo[0]
        g = pts[i]
        if b.goal_why != 'range target %d' % i:
            alt = b._reachable_toward(me, g)
            if alt is not None and dist2d(alt[0], me.pos) < 1500:
                alt = None                       # at its nearest mesh point already and still not in sight
            if alt is None:
                self.last[i] = b.ticks
                b.event('range_unreachable', target=i, at=[int(v) for v in g])
                if len(todo) == 1:
                    self.roam_until = b.ticks + 200
                return set(), (0.0, 0.0)
            b._set_goal(alt[0], 'range target %d' % i)
            b.path, b.wp, b.path_tick = alt[1], 1 if len(alt[1]) > 1 else 0, b.ticks
        return b._move_to_goal(snap, me, sk, 'range')
