# SPDX-License-Identifier: GPL-2.0-or-later
"""The claymore (COVERAGE 4.2 item 8): put down at a narrow place, facing back the way the doll came, nobody near.

Measured: SQUARE with it in hand places it (action states 0xF,
0x10, 0x11, 2 s; its count drops at 1.6 s); against a wall or a ledge it is refused and the count stays; it goes off on
its owner too when he walks into its front, leaving sideways did not set it off. Not measured: how far and how wide it
reaches, teammates. Hence the brain's own margins: it keeps 2.5 m away from its own ones on every side as long as the stage
lasts, and puts none within 5 m of a teammate. Traps of others that it has seen (trapview.py) are kept off the same way
when it roams or hunts; toward an objective or on an order it goes on.
Not used yet: TNT (needs somebody watching it), magazine, GA-KO, chaff, smoke (their effect on an enemy not measured)."""
import math

from .geometry import dist2d
from .trapview import TrapView

CLAYMORE = 0x1C
PLACING = (0xF, 0x10, 0x11)
KEEP_OFF = 2500.0
MAX_OWN = 3


class Traps:
    def __init__(self, brain):
        self.b = brain
        self.own = []                        # [(place, tick)] on this stage
        self.proc = None
        self.next = 400
        self.view = TrapView(brain)

    def reset(self):
        self.own, self.proc = [], None
        self.view.reset()

    def look(self, ctx, snap, me):
        """The traps the screen shows (trapview.py); a new one on the way: the path is made anew."""
        b = self.b
        for name, at in self.view.look(ctx, snap, me, self.own):
            b.event('trap_seen', trap=name, at=[int(v) for v in at], dist=int(dist2d(at, me.pos)))
            b._shot_now = True
            if b.path and self.crossed(me, b.path[b.wp:], b.goal_why) is not None:
                b.path = []

    def crossed(self, me, path, why=''):
        """The first own claymore, or trap it has seen, that this path comes too near to, or None (walking away from one is
        allowed). why: the goal's reason; the traps of others do not keep it from an objective or an order."""
        pts = [me.pos] + [w.p for w in path]
        known = [(at, KEEP_OFF) for at, _t in self.own]
        if not why or why.startswith(('roam', 'hunt', 'sniper', 'cover')):
            known += self.view.keep_off()
        for at, off in known:
            here = dist2d(me.pos, at)
            for a, c in zip(pts, pts[1:]):
                vx, vz = c[0] - a[0], c[2] - a[2]
                n = vx * vx + vz * vz
                k = 0.0 if n == 0 else max(0.0, min(1.0, ((at[0] - a[0]) * vx + (at[2] - a[2]) * vz) / n))
                near = math.hypot(a[0] + k * vx - at[0], a[2] + k * vz - at[2])
                if near < off and near < here - 200:
                    return at
        return None

    def _slot(self):
        return next((x[0] for x in self.b.loadout if x[1] == CLAYMORE and x[3] > 0), None)

    def _count(self):
        return next((x[3] for x in self.b.loadout if x[1] == CLAYMORE), 0)

    def maybe(self, snap, me):
        """Starts putting one down: roaming or on the hunt after an old trace, level 5 up, at a choke place of the stage, nobody seen or heard for
        5 s. (Roaming alone gave no chance at all: 5 to 14 s of it in a room of three, against more than 500 s of hunting.)"""
        b = self.b
        slot = self._slot()
        if self.proc is not None or slot is None or b.ticks < self.next or b.mode not in ('roam', 'hunt') or len(self.own) >= MAX_OWN \
                or b.level.now(None) < 4.5 or b.equip is not None or me.dead or me.fpv or me.stance != 'stand' \
                or not b.nav or len(b.moves) < 10 or (b.hit_tick > 0 and b.ticks - b.hit_tick < 200):
            return False
        if any(b.ticks - c.tick < 100 for c in b.perc.contacts.values()) \
                or any(dist2d(p, me.pos) < 5000 for p in b.perc.allies.values()) \
                or any(dist2d(at, me.pos) < 8000 for at, _t in self.own):
            return False
        if not any(dist2d(c, me.pos) < 1000 and abs(c[1] - me.feet[1]) < 600 for c in getattr(b.nav, 'chokes', ())):
            return False
        p0 = b.moves[-10][1]
        vx, vz = me.pos[0] - p0[0], me.pos[2] - p0[2]
        n = math.hypot(vx, vz)
        if n < 600:
            return False
        self.next = b.ticks + 600
        self.proc = dict(ph='select', t=b.ticks, dir=(vx / n, vz / n), turns=0, count=self._count())
        b.event('claymore', at=[int(v) for v in me.pos], count=self._count())
        b._select(slot, 'claymore')
        return True

    def _end(self, why, placed=None):
        b = self.b
        b.event('claymore_placed' if placed else 'claymore_not_placed', why=why, count=self._count(),
                at=[int(v) for v in placed] if placed else None, turns=self.proc['turns'])
        b._shot_now = True
        if placed:
            self.own.append((placed, b.ticks))
        self.proc = None
        s = b._main_gun_slot()
        if s is not None:
            b._select(s, 'after the claymore')
        return set(), (0.0, 0.0)

    def step(self, snap, me, vis):
        """The next tick of it: (held, stick), or None when it is not at work (the wheel runs in _equip)."""
        b, p = self.b, self.proc
        if p is None:
            return None
        age = b.ticks - p['t']
        if me.dead:
            self.proc = None
            return None
        if vis and p['ph'] != 'place':
            return self._end('an enemy in sight')
        if p['ph'] == 'select':
            if b.weapon[0] == CLAYMORE:
                p.update(ph='turn', t=b.ticks)
            elif age > 60:
                return self._end('not taken in hand')
            return set(), (0.0, 0.0)
        if p['ph'] == 'turn':
            # facing back the way it came (a quarter more after each refusal): three ticks of stick, then still
            if age < 3:
                a = p['turns'] * math.pi / 2
                x, z = -p['dir'][0], -p['dir'][1]
                return b._move_dir(snap, me, (x * math.cos(a) - z * math.sin(a), x * math.sin(a) + z * math.cos(a)), set())
            if age >= 8:
                p.update(ph='place', t=b.ticks, seen=False, front=(me.facing[0], me.facing[2]))
                b.taps.tap('square', 2, 4)
            return set(), (0.0, 0.0)
        # place: the states of placing, then the count one down
        if me.act in PLACING:
            p['seen'] = True
        if age % 8 == 4:
            b.weapon_tick = -999             # the count read again
        if self._count() < p['count'] and me.act not in PLACING:
            fx, fz = p['front']
            return self._end('done', (me.pos[0] + 500 * fx, me.pos[1], me.pos[2] + 500 * fz))
        if age > 14 and not p['seen'] or age > 60:
            if p['turns'] >= 3:
                return self._end('refused four ways')
            p.update(ph='turn', t=b.ticks, turns=p['turns'] + 1)
        return set(), (0.0, 0.0)
