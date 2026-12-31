# SPDX-License-Identifier: GPL-2.0-or-later
"""brain/hang.py on a toy edge that follows RE's reading of the game: a new press of TRIANGLE while he hangs brings him up, CROSS lets go (31 dolls
died after a hang, TEST 22/12)."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import hang as H, status            # noqa: E402
import test_play as T                          # noqa: E402


class Edge(T.World):
    """He is caught (6 ticks) and hangs. `blocked`: he must move 500 along the edge first; bits: the game's status bits can be read."""

    def __init__(self, blocked=False, floor=None, dead_end=False):
        super().__init__(enemy=(90000, 0, 90000), rc=False)
        self.blocked, self.floor, self.dead_end = blocked, floor, dead_end
        self.how, self.climb, self.caught, self.before, self.up_for, self.after = None, 0, 6, set(), 0, None
        self.me['pos'], self.me['act'] = [0.0, 0.0, 0.0], 0x96                  # (he sinks 1,860 while he is caught)

    def bits(self):
        if self.how:
            return set()
        no = {0x5D} if self.blocked and abs(self.me['pos'][0]) < 500 or self.dead_end else set()
        return {0x5F} if self.caught else {0x60} if self.climb else {0x5C} | no

    def step(self, pad):
        self.tick += 1
        self.secs -= self.tick % 20 == 0
        m, new, self.before = self.me, pad.held - self.before, set(pad.held)
        if self.how:
            if self.how == 'up':                           # (he and the camera look along +z, away from the drop)
                k = T.math.hypot(*pad.st)
                m['pos'][0], m['pos'][2] = m['pos'][0] + 190 * pad.st[0] / max(k, 1), m['pos'][2] + 190 * pad.st[1] / max(k, 1)
                self.up_for += 1
                self.after = tuple(m['pos']) if self.up_for == 6 else self.after
            return
        if self.caught:
            self.caught -= 1
            m['pos'][1] -= 1860.0 / 6
        elif self.climb:                                   # by itself, 12 ticks
            self.climb -= 1
            m['pos'][1] += 1860.0 / 12
            if not self.climb:
                m['pos'][1], m['act'], self.how = 0.0, 0x1, 'up'
        elif 'cross' in pad.held:
            self.how, m['pos'][1], m['act'] = 'fell', -(self.floor or 11000.0), 0x1
            m['life'] = m['life'] if self.floor else 0
        elif 'triangle' in new and 0x5D not in self.bits():
            self.climb, m['act'] = 12, 0x78
        elif abs(pad.st[0]) > 0.7:
            m['pos'][0] += 60.0 * (1 if pad.st[0] > 0 else -1)


class Bits(T.Ctx):
    def __init__(self, w):
        super().__init__()
        self.w = w

    def read(self, a, n):
        if a == status._addr('ULUS10290') + 0x1C and n == 48:
            f = [0] * 12
            for i in self.w.bits():
                f[i >> 5] |= 1 << (i & 31)
            return struct.pack('<12I', *f)
        return super().read(a, n)


def hang(w, ticks=320, goal=None):
    T.random.seed(7)                                       # (the toy's random goals)
    b = T._toy_brain(w, level=7)
    b.nav.w, b.nav.dir = w, 'x'
    fl = w.floor
    b.nav.near = lambda p: ((p[0], -float(fl), p[2]), 1, 0) if fl and abs(p[1] + fl) < 1500 else (None, 0, -1)
    if goal:
        b._set_goal(goal, 'roam')
    ctx, ev, n = Bits(w), [], None
    b.taps.tap('cross', 2, 2)                              # pressed just before he caught the edge
    for t in range(ticks):
        s = w.snap()
        s.me.stance = 'crawl' if w.how is None else 'stand'
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
        if w.how and n is None:
            n = t
        if n is not None and t > n + 25:
            break
    return n, [e for e in ev if e['kind'] in ('hang', 'hang_over')]


def test_he_comes_up_and_never_presses_cross():
    w = Edge()
    n, ev = hang(w)
    assert w.how == 'up' and n < 40 and [e['kind'] for e in ev] == ['hang', 'hang_over'], (w.how, n, ev)
    assert ev[1]['how'] == 'up' and ev[1]['way'] == 'triangle', ev
    assert w.after[2] > 400 and abs(w.after[0]) < 0.4 * w.after[2], w.after          # and then off the edge, the way he faced: not over it again


def test_where_the_bits_cannot_be_read_the_action_tells():
    b = T._toy_brain(Edge(), level=7)
    me = type('M', (), dict(dead=False, act=0x8D))()
    own = lambda *e: status.Own(False, False, False, False, e or None)
    for b.own, act, want in ((None, 0x8D, 'hangs'), (None, 0x95, None), (own(False, False, False, False, False), 0x8D, None),
                             (own(True, False, False, False, False), 0x8D, 'hangs'), (own(True, True, False, False, False), 0x8D, 'stuck'),
                             (own(False, False, True, False, False), 0x96, 'busy'), (own(False, False, False, True, False), 0x99, 'busy'),
                             (own(False, False, False, False, True), 0x91, None), (status.Own(False, False, True), 0x8D, None)):
        me.act = act
        assert b.hanging._state(me) == want, (act, want)


def test_where_he_cannot_come_up_he_moves_along_the_edge_first():
    w = Edge(blocked=True)
    n, ev = hang(w)
    assert w.how == 'up' and abs(w.me['pos'][0]) >= 500, (w.how, n, w.me['pos'], ev)


def test_over_a_deadly_drop_he_holds_on_as_long_as_he_can():
    w = Edge(dead_end=True)
    n, ev = hang(w)
    assert w.how == 'fell' and n >= H.ENDLESS and ev[0]['floor'] is None, (n, ev)


def test_where_he_survives_the_fall_and_has_no_way_up_he_lets_go():
    w = Edge(dead_end=True, floor=5000)
    n, ev = hang(w)
    assert w.how == 'fell' and n < 20 and w.me['life'] > 0 and ev[1]['way'] == 'let go' and ev[1]['how'] == 'down', (n, ev)
    w = Edge(floor=5000)
    n, ev = hang(w, goal=(0.0, -5000.0, 9000.0))           # his way goes down there: at once
    assert w.how == 'fell' and n < 20, (n, ev)
