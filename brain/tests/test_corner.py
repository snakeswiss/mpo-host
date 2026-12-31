# SPDX-License-Identifier: GPL-2.0-or-later
"""Walls between a soldier and his path (MAPS mb_R1 on s01a, 33 s beside a tunnel): where a plan begins, when a corner is passed."""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain.nav import AREA_CLIMB, Waypoint     # noqa: E402
import test_play as T                          # noqa: E402


class Walled(T.LowWallNav):
    """A wall along x at z = 0, from x = -5000 to 1000. The mesh keeps 440 from it on this side, 300 on the other."""
    dir = 'fake'

    def __init__(self, w):
        super().__init__(w, -1e9)

    def near(self, p):
        here, there = (p[0], 0, max(p[2], 440.0)), (p[0], 0, min(p[2], -300.0))
        return min((here, there), key=lambda q: math.hypot(q[0] - p[0], q[2] - p[2])), 1, 0

    def clear(self, a, b, kind=0):
        if (a[2] > 0) == (b[2] > 0):
            return True
        t = a[2] / (a[2] - b[2])
        return not -5000 < a[0] + t * (b[0] - a[0]) < 1000


def soldier(x, z, path=(), wp=0):
    w = T.World(enemy=(90000, 0, 0), wall=True, rc=False)
    w.me['pos'] = [x, 0.0, z]
    b = T._toy_brain(w, nav=Walled(w))
    b.path, b.wp, b.path_tick = [Waypoint(p, a, l) for p, a, l in path], wp, 5
    return b, w.snap().me


def test_a_plan_begins_on_his_side_of_the_wall():
    b, me = soldier(0.0, 60.0)
    assert b.nav.near(me.feet)[0][2] == -300.0             # the nearest mesh point is behind the wall
    q = b._path_start(me)
    assert q[2] >= 440.0 and math.hypot(q[0], q[2] - 60) < 900, q
    b, me = soldier(0.0, 900.0)
    assert b._path_start(me) == me.feet                    # on the mesh: as he stands


def test_a_corner_is_passed_with_a_clear_way_on():
    # round the wall's end at x = 1000: the corner point, then back along the other side
    path = [((-3000, 0, 500), 1, False), ((1100, 0, 400), 1, False), ((-2000, 0, -500), 1, False)]
    b, me = soldier(700.0, 450.0, path, 1)
    assert not b._passed(me)                               # 400 from the corner, the wall still between
    b, me = soldier(950.0, 450.0, path, 1)
    assert b._passed(me)                                   # at the corner itself
    b, me = soldier(1380.0, 60.0, path, 1)
    assert b._passed(me)                                   # past its end, the way on is free


def test_a_point_he_runs_past_is_not_gone_back_to():
    path = [((-3000, 0, 500), 1, False), ((0, 0, 800), 1, False), ((-2500, 0, -500), 1, False)]
    b, me = soldier(-400.0, 1000.0, path, 1)
    assert not b._passed(me)
    for x, want in ((-150.0, False), (100.0, False), (300.0, True)):
        me.pos = (x, 1030.0, 1030.0)
        me.feet = (x, 0.0, 1030.0)
        assert b._passed(me) == want, x


def test_links_are_passed_as_before():
    path = [((-3000, 0, 500), 1, False), ((0, 0, 400), AREA_CLIMB, True), ((0, 1000, -400), 1, False)]
    b, me = soldier(0.0, 830.0, path, 1)
    assert b._passed(me)
