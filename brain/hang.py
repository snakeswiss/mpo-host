# SPDX-License-Identifier: GPL-2.0-or-later
"""Hanging at an edge: up again, and never let go over a drop that kills.

He who runs over an edge where the map has placed a catch is held and hangs; at any other edge he falls. His low hips read as a crawl, so until 22/12
the dolls pressed CROSS to stand up, and CROSS lets go: in 101 of 108 hangs in the rooms it was pressed, 31 hangs ended in a death, 28 of them on
n13.

The game: status bit 0x5F while he is being caught (18 to 20 ticks, nothing
counts then), 0x5C while he hangs, 0x60 while he pulls himself up (38 ticks), 0x61 once he has let go. A NEW press of TRIANGLE while he hangs pulls him
up, one held from before does not; the stick only moves him along the edge, by the camera. Bit 0x5D: a place where he cannot come up. He does
not tire of it. Proven on MPO EU n13: 29 hangs, 17 pulled up (about 3 s each), 12 let go over a floor, nobody dead."""
import math

ACTS = (0x8D, 0x96)                     # hanging, being caught: only where the bits cannot be read for a moment
FIRST = 4                               # ticks before the first press
LONG, ENDLESS = 64, 240                 # after so many: down, where he survives it; down anyway
SAFE = 6000.0                           # a fall that costs no LIFE (the project's notes)
AFTER = 20                              # ticks of the climb itself, nothing pressed
ALONG = 16                              # ticks to one side where he cannot come up, then to the other
OFF = 6                                 # ticks of walking off the edge once he is up: 12 ticks later one ran over it again


class Hanging:
    def __init__(self, brain):
        self.b = brain
        self.at = None                  # {t0, seen, y, floor, way, face}
        self.off = None                 # up: (the way off the edge, until when)
        self.last = None                # (place, tick) of the last hang

    def _below(self, me):
        """How far down the mesh is under him, or None."""
        nav = self.b.nav
        if not nav or not getattr(nav, 'dir', None):
            return None
        y = me.pos[1]
        for h in range(1500, 13500, 1500):
            q = nav.near((me.pos[0], y - h, me.pos[2]))[0]
            if q is not None and math.hypot(q[0] - me.pos[0], q[2] - me.pos[2]) < 900.0 and y - q[1] > 1300.0:
                return y - q[1]
        return None

    def _state(self, me):
        """'hangs', 'busy' (being caught, pulling himself up), 'stuck' (no way up here), or None."""
        o = self.b.own
        if me.dead or o is not None and o.ladder:
            return None
        bits = getattr(o, 'edge', None)
        if bits is None:
            return 'hangs' if me.act in ACTS else None
        hangs, no_way, caught, up, gone = bits
        return None if gone else 'busy' if caught or up else 'stuck' if hangs and no_way else 'hangs' if hangs else None

    def _down_there(self, me):
        """His way leads down over this edge: a goal, or one of the next points of the path, far below."""
        b = self.b
        return b.goal is not None and b.goal[1] < me.pos[1] - 2500.0 or any(q.p[1] < me.pos[1] - 1500.0 for q in b.path[b.wp:b.wp + 3])

    def step(self, snap, me):
        """(buttons, stick) while he hangs or pulls himself up, else None."""
        b, a = self.b, self.at
        t, st = b.ticks, self._state(me)
        if st is None:
            if a is None:
                if self.off is not None and t < self.off[1] and not me.dead:
                    return b._move_dir(snap, me, self.off[0], set())
                self.off = None
                return None
            up, fell = me.pos[1] > a['y'] + 300.0, me.pos[1] < a['y'] - 700.0
            if me.dead or t - a['seen'] >= AFTER or fell or up and me.stance == 'stand' and me.act in (0x1, 0x3, 0x5, 0x6):
                b.event('hang_over', how='up' if up else 'dead' if me.dead else 'down' if fell else 'level', way=a['way'], ticks=a['seen'] - a['t0'],
                        dy=int(me.pos[1] - a['y']))
                self.at = None
                if up:
                    self.off, b.path = (a['face'], t + OFF), []
                    if self.last is not None and t - self.last[1] < 300 and math.dist(self.last[0], me.pos) < 3000.0:
                        b.goal = None                    # the second time here: another way
                    self.last = (me.pos, t)
                return None
            return set(), (0.0, 0.0)
        if a is None:
            a = self.at = dict(t0=t, seen=t, y=me.pos[1], floor=self._below(me), way=None, stuck=0, hung=False, face=(me.facing[0], me.facing[2]))
            for k in list(b.taps.q):
                b.taps.q.pop(k)                  # a CROSS still under way would let go
            b.fight = None
            b.event('hang', at=[int(v) for v in me.pos], act=me.act, state=st, floor=int(a['floor']) if a['floor'] else None, goal=b.goal_why)
        a['seen'] = t
        n = t - a['t0']
        if st == 'busy':
            return set(), (0.0, 0.0)
        if not a['hung']:                        # (he sinks 1.9 m while he is caught: height and floor count from here)
            a['hung'], a['y'], a['floor'] = True, me.pos[1], self._below(me)
        safe = a['floor'] is not None and a['floor'] < SAFE
        deep = self._down_there(me)
        if n >= ENDLESS or safe and (n >= LONG or n >= FIRST and (deep or st == 'stuck')):
            a['way'] = 'let go'
            if not b.taps.busy('cross'):
                b.taps.tap('cross', 2, 10)
            return set(), (0.0, 0.0)
        if n < FIRST:
            return set(), (0.0, 0.0)
        if st == 'stuck':
            a['way'], a['stuck'] = 'along', a['stuck'] + 1
            fwd, d = snap.cam_forward(), math.hypot(me.facing[0], me.facing[2]) or 1.0
            side = 1.0 if a['stuck'] // ALONG % 4 in (0, 3) else -1.0             # (a stretch to one side, two back, one again)
            return set(), b.stick.stick_for((-me.facing[2] / d * side, me.facing[0] / d * side), fwd) if fwd else (0.0, 0.0)
        a['way'] = 'triangle'
        if not b.taps.busy('triangle'):
            b.taps.tap('triangle', 2, 4)
        return set(), (0.0, 0.0)
