# SPDX-License-Identifier: GPL-2.0-or-later
"""Out of a low space, lying (tunnels, the space under n01kai's floor, HELIPORT's roof).

A lying man moves along his own length only: 0.9 m a second forward (action 0xD), 0.5 backward (0xE), and turns slowly.
 A standing man's way of walking fails there: every noise gives a new goal, each new way begins in another direction, and where
the mesh calls the place a standing one he stops and presses CROSS under the ceiling. TEST and MAPS, 22/12: 57 s under n01kai's floor, 56 and
47 s on s01a's roof; over all rooms he went along his way in 20 % (n01kai) and 52 % (s01a) of the lying seconds, away from it in 26 and 21 %.

So: no room over him to stand up (a line up from the floor, not the mesh's word) and he lies: one way out is chosen and kept, whatever the goals do
meanwhile, until there is room over him. Fights go before it as ever."""
import math

from . import nav as N
from .geometry import wrap

ROOM = 1440.0                           # a standing man's height with the climbing ball's (nav/mpo_nav.h ClimbRule)
NEXT = 250.0                            # a point of the way is passed this near
PAST = 700.0                            # so far on from the first place with room over him
CLEAR = 500.0                           # so far past the ceiling's edge he gets up
WIDE = 300.0                            # room over a place and this far round it: a man who stands is 800 across
RISE = 60                               # ticks for getting up (CROSS: lying, crouched, standing)
UP_ACTS = (5, 6, 7, 0x11)               # he runs, creeps standing; from 0x60 on he climbs: his hips are low for a moment (mb_R7, HELIPORT's roofs)
STALL_TICKS, STALL = 80, 300.0          # less than this in that time: blocked
GIVE_UP = 900                           # ticks in one space on one way
BEND = math.radians(45.0)               # the stick at most this far off his length: to the side nothing moves between two walls


def d2(a, b):
    return math.hypot(a[0] - b[0], a[2] - b[2])


class Burrow:
    def __init__(self, brain):
        self.b = brain
        self.way, self.i, self.t0, self.at0 = None, 0, 0, None
        self.mark = (0, None)           # (tick, place) of the last look at his progress
        self.shut = []                  # ways out that were blocked: [(place, until)]
        self.rest = -1                  # until then the old rules move him
        self.asked = -99                # the last tick step() was asked: after a pause (death, a round's end, a fight) the way begins anew
        self.look = (-99, None, False)
        self.back = False               # feet first
        self.free, self.rise = None, None       # (tick, place) of the first look with room over him; getting up since this tick

    def room(self, p):
        """Is there room to stand over a floor point?"""
        try:
            return bool(self.b.nav.clear((p[0], p[1] + 150.0, p[2]), (p[0], p[1] + ROOM, p[2]), N.LINE_WALK))
        except Exception:  # noqa: BLE001 (no mesh, or a toy without line tests)
            return True

    def stand(self, p):
        """Room for a standing man's whole width."""
        return self.room(p) and all(self.room((p[0] + dx, p[1], p[2] + dz)) for dx, dz in ((WIDE, 0.0), (-WIDE, 0.0), (0.0, WIDE), (0.0, -WIDE)))

    def under(self, me):
        """He lies or crouches and cannot stand up here."""
        if me is None or me.stance == 'stand' or me.act in UP_ACTS or me.act >= 0x60 or not getattr(self.b.nav, 'dir', None):
            return False
        t, at, u = self.look
        if at is None or self.b.ticks - t >= 6 or d2(at, me.feet) > 120:
            u = not self.room(me.feet)
            self.look = (self.b.ticks, me.feet, u)
        return u

    def _out(self, w, wide=True):
        """The way's part up to where he can stand, and PAST further along it while there is room (a point just at the edge comes to lie beside him, and
        he circles it: bc_gestc, n02): [(x, y, z)], or None when it leads to no such place."""
        out, free = [w[0].p], None                          # free: mm gone since the first place with room
        for a, c in zip(w, w[1:]):
            if a.link and a.area in (N.AREA_CLIMB, N.AREA_VAULT, N.AREA_LADDER):
                break                                       # (needs a standing man)
            n = max(1, int(d2(a.p, c.p) // 300.0))
            for i in range(1, n + 1):
                q = tuple(a.p[k] + (c.p[k] - a.p[k]) * i / n for k in range(3))
                if (self.stand if wide and free is None else self.room)(q):
                    free = 0.0 if free is None else free + d2(a.p, c.p) / n
                    last = q
                    if free >= PAST:
                        return out + [q]
                elif free is not None:
                    return out + [last]
            if free is None:
                out.append(c.p)
            elif d2(c.p, last) < 1.0:                       # a corner of the way in the open
                out.append(c.p)
        return None if free is None else out if out[-1] == last else out + [last]

    def _plan(self, snap, me):
        b, t = self.b, self.b.ticks
        self.shut = [s for s in self.shut if s[1] > t]
        best = None
        goals = [b.goal] if b.goal is not None else []
        goals += [b.nav.random_goal(snap.rule, b.rng, far_from=me.pos) for _ in range(5)]
        ways = [b.nav.path(me.feet, g)[0] if g is not None else None for g in goals]
        for k, w, wide in [(k, w, True) for k, w in enumerate(ways)] + [(k, w, False) for k, w in enumerate(ways)]:
            if best is not None and not wide:
                break                                       # (narrow places only when no way leads to a wide one)
            o = self._out(w, wide) if w and len(w) > 1 else None
            if not o or any(d2(o[-1], s[0]) < 800.0 for s in self.shut):
                continue
            n = sum(d2(p, q) for p, q in zip(o, o[1:]))
            if k == 0 and b.goal is not None:
                best = (n, o)
                break                                       # his goal's own way out
            if best is None or n < best[0]:
                best = (n, o)
        self.way, self.i, self.mark = best[1] if best else None, 1, (t, me.feet)
        if best:
            b.event('burrow', at=[int(v) for v in me.pos], out=[int(v) for v in best[1][-1]], way=int(best[0]), points=len(best[1]))
        return self.way

    def _rise(self, me):
        """Out of the low space: up first, only then anything else. Left lying, the next way led him straight back in: 314 s in one place, 60 times out
        and in, on HELIPORT (mb_S1)."""
        b, t = self.b, self.b.ticks
        up = me.stance == 'stand'
        if up or t - self.rise > RISE:
            b.event('burrow_out', at=[int(v) for v in me.pos], secs=round((t - self.t0) / 20.0, 1), moved=int(d2(self.at0, me.feet)), up=up)
            self.way = self.rise = self.free = None
            self.rest = t + (0 if up else 40)
            b.path = []
            return None
        b.mode = 'burrow'
        return ({'cross'} if (t - self.rise) % 10 < 2 else set()), (0.0, 0.0)

    def step(self, snap, me):
        """(buttons, stick) while he lies under a ceiling, else None."""
        b, t = self.b, self.b.ticks
        if t - self.asked > 60:
            self.way = self.rise = self.free = None
        self.asked = t
        if self.rise is not None:
            return self._rise(me)
        low = self.under(me)
        if self.way is None and (not low or t < self.rest):
            return None
        if low:
            self.free = None
        else:                                               # out: on along the way until his whole length is, then up
            self.free = self.free or (t, me.feet)
            if d2(self.free[1], me.feet) >= CLEAR or d2(self.way[-1], me.feet) < NEXT or t - self.free[0] > 40:
                self.rise = t
                return self._rise(me)
        if self.way is None:
            self.t0, self.at0 = t, me.feet
            if self._plan(snap, me) is None:
                self.rest = t + 60
                return None
        if t - self.t0 > GIVE_UP:
            b.event('burrow_blocked', at=[int(v) for v in me.pos], why='too long')
            self.way, self.rest = None, t + 200
            return None
        if t - self.mark[0] >= STALL_TICKS:
            if d2(self.mark[1], me.feet) < STALL:
                b.event('burrow_blocked', at=[int(v) for v in me.pos], act=me.act, out=[int(v) for v in self.way[-1]], why='no way through')
                self.shut.append((self.way[-1], t + 600))
                if self._plan(snap, me) is None:
                    self.rest = t + 100                     # the old rules: forward, back, to the sides
                    return None
            self.mark = (t, me.feet)
        while self.i < len(self.way) - 1 and d2(self.way[self.i], me.feet) < NEXT:
            self.i += 1
        if low and self.i == len(self.way) - 1 and d2(self.way[-1], me.feet) < 120.0:
            self.shut.append((self.way[-1], t + 600))       # there, and still no room over him: another way
            if self._plan(snap, me) is None:
                self.rest = t + 60
                return None
        q, fwd = self.way[self.i], snap.cam_forward()
        n = d2(q, me.feet)
        if not fwd or n < 1.0:
            return set(), (0.0, 0.0)
        b.path = []                                         # outside, a new way
        b.link_try = None
        # along his own length, head or feet first, bent towards the point
        off = wrap(math.atan2(q[0] - me.feet[0], q[2] - me.feet[2]) - me.yaw())
        self.back = abs(off) > (math.radians(70) if self.back else math.radians(110))
        y = me.yaw() + (math.pi if self.back else 0.0)
        y += max(-BEND, min(BEND, wrap(off - math.pi) if self.back else off))
        st = b.stick.stick_for((math.sin(y), math.cos(y)), fwd)
        b._remember_stick(st)
        b.mode = 'burrow'
        return set(), st
