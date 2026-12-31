# SPDX-License-Identifier: GPL-2.0-or-later
"""Noises that come from another floor: the doll looks where they seem to be, then on another floor (m41: 178 s on the upper one)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain.nav import Waypoint                 # noqa: E402
from brain.perception import Contact           # noqa: E402
import test_play as T                          # noqa: E402


class TwoFloors(T.FakeNav):
    """His own floor, and one 6 m below that a stair at x = 9000 leads to."""
    below = True
    sniper, cover, points = [], [], []

    def near(self, p):
        if abs(p[1]) <= 1500:
            return (int(p[0]), 0, int(p[2])), 1, 0
        if self.below and abs(p[1] + 6000) <= 1500:
            return (int(p[0]), -6000, int(p[2])), 1, 0
        return None, 0, -1

    def path(self, a, b):
        w = [Waypoint(tuple(a), 1, False)]
        if abs(b[1] - a[1]) > 3000:
            w.append(Waypoint((9000, 0, 0), 1, False))
        return w + [Waypoint(tuple(b), 1, False)], 12000


def play(below, ticks, seen_at=None, every=100, off=3000):
    w = T.World(enemy=(0, 0, 30000), wall=False, rc=False)
    w.wall, w.wall_half = True, 1e9
    w.en['pos'] = [30000, 0, 0]
    nav = TwoFloors(w)
    nav.below = below
    b = T._toy_brain(w, nav=nav)
    b.noise_list = False
    ctx, ev, n = T.Ctx(), [], 0
    for t in range(ticks):
        if t % every == 0:
            n += 1                                 # a new noise every 5 s, about 3 m off
        c = Contact(-n)
        x, _, z = w.me['pos']
        c.pos, c.tick, c.source = (x + (off if n % 2 else -off), 0, z), b.ticks + 1, 'noise'
        b.perc.contacts = {-n: c}
        w.secs -= t % 20 == 0
        s = w.snap()
        b.ticks += 1
        b.snap = s
        if seen_at is not None and t == seen_at:
            b.sight_t, b.noise_walks = b.ticks, 0
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += [dict(e, t=t, goal=b.goal, why=b.goal_why) for e in b.pending_events]
        b.pending_events = []
    return b, ev


def test_another_floor_after_noises_without_anybody():
    b, ev = play(True, 700)
    k = [e for e in ev if e['kind'] == 'other_floor']
    assert k and k[0]['at'][1] == -6000 and k[0]['why'] == 'other floor', [e['kind'] for e in ev]
    assert 160 <= k[0]['t'] <= 300                 # the noises stay within 5 m of him: right over or under him


def test_no_other_floor_no_change():
    b, ev = play(False, 700)
    assert not [e for e in ev if e['kind'] == 'other_floor']


def test_not_the_floor_he_has_just_been_on():
    b, ev = play(True, 1)
    nav, me = b.nav, b.snap.me
    nav.near = lambda p: ((int(p[0]), 6000 * round(p[1] / 6000), int(p[2])), 1, 0) if abs(p[1]) <= 12600 else (None, 0, -1)
    c = Contact(-9)
    c.pos, b.floor, b.goal = (3000, 0, 0), None, None
    b.ticks += 1000
    went = []
    for last in (6000.0, -6000.0):
        b.floors, b.floor, b.floor_next, b.sight_t, b.noise_walks = [(last, b.ticks - 100)], None, 0, b.ticks - 400, 2
        b._other_floor(b.snap, me, None, c)
        went.append(b.floor[0][1])
    assert went == [-6000, 6000], went


def test_new_noises_do_not_turn_him_back_on_the_way():
    b, ev = play(True, 1)
    b.floor = ((8000, -6000, 0), b.ticks + 300)
    b._set_goal((8000, -6000, 0), 'other floor')
    me, c = b.snap.me, Contact(-9)
    c.pos = (-3000, 0, 0)
    assert b._other_floor(b.snap, me, None, c) is not None and b.goal_why == 'other floor'
    b.goal_why = 'roam (no path)'                  # no way after all: the noises again
    assert b._other_floor(b.snap, me, None, c) is None and b.floor is None


def test_steps_right_overhead_do_not_turn_him_on_the_spot():
    """BRAIN 22/12, mpoeu_n13n14_1222: a noise a tick right over him; hunt, searched, roam, hunt ... for 8 s in one place."""
    b, ev = play(False, 200, every=1, off=600)
    k = [e['t'] for e in ev if e['kind'] == 'searched']
    assert len(k) <= 3, k                          # (his own way in between, 5 s each)
