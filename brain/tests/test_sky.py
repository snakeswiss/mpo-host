# SPDX-License-Identifier: GPL-2.0-or-later
"""REAL COMBAT under a roof (RE 22/12: n21, 14 deaths in the hall, 14 soldiers lost): with little LIFE left he goes out to the sky."""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

import test_play as T                          # noqa: E402


class Hall(T.LowWallNav):
    """A roof 15 m up over z < `door`, the sky beyond it."""

    def __init__(self, w, door):
        super().__init__(w, -1e9)
        self.door, self.dir, self.sniper = door, 'fake', []

    def ceiling(self, p):
        return 15400.0 if p[2] < self.door else 1e30

    def path(self, a, b):
        w, _ = super().path(a, b)
        return w, math.dist(a, b)


def play(door, rc=True, ticks=300, life=30, level=10):
    random.seed(1)
    w = T.World(enemy=(0, 0, -6000), rc=rc)
    b = T._toy_brain(w, level=level, nav=None)
    b.nav = Hall(w, door)
    b.perc = T.MB.Perception(b.nav, random.Random(1))
    ctx, ev, took = T.Ctx(), [], None
    for t in range(ticks):
        w.secs -= t % 20 == 0
        if t == 10:
            w.me['life'] = life
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if {'select', 'ltrigger'} <= held and took is None:
            took = (t, list(w.me['pos']))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    return b, w, [e['kind'] for e in ev], took


def test_he_leaves_the_hall_and_calls_the_fulton():
    b, w, ev, took = play(door=8000.0)
    assert 'to_the_sky' in ev and took is not None and took[1][2] > 8000 and took[0] < 120, (ev, took)


def test_no_sky_within_reach_he_fights_on():
    b, w, ev, took = play(door=60000.0)
    assert 'no_sky_near' in ev and took is None and b.sky is None, ev


def test_only_in_real_combat():
    b, w, ev, took = play(door=8000.0, rc=False)
    assert 'to_the_sky' not in ev and took is None


def test_a_way_that_takes_too_long_is_given_up():
    b, w, ev, took = play(door=8000.0, ticks=30)
    assert b.sky is not None
    b.ticks = b.sky['until'] + 1
    s = w.snap()
    b._maybe_extract(s, s.me, b.level.skill(None))
    assert b.sky is None and b.pending_events[-1]['kind'] == 'sky_given_up'
