# SPDX-License-Identifier: GPL-2.0-or-later
"""The built meshes against what players did in the game (the project's notes): steps of 500 are walked up, a window sill is no way, a fall that costs
LIFE is the last resort. Needs navserve and the stages built from the discs; skipped where they are not (no game file is in this repo).
python3 -B -m pytest -q brain/tests"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
from brain import nav as N                                        # noqa: E402


@pytest.fixture
def stage():
    got = []

    def load(key):
        d = os.path.join(N.STAGES, key)
        if not os.path.isfile(N.NAVSERVE) or not os.path.isfile(os.path.join(d, 'navmesh.bin')):
            pytest.skip('no built stage %s here' % key)
        n = N.Nav(N.NAVSERVE)
        got.append(n)
        n.load(d)
        return n
    yield load
    for n in got:
        n.close()


def links(w):
    return [q.area for q in w if q.link]


def test_a_step_of_500_is_walked_up(stage):
    n = stage('mpop/n13kai')                                      # its two halves are joined by such steps alone
    w, length = n.path((37600, 13, -47562), (38500, 510, -47562))
    assert w and length < 2500 and not links(w), (length, links(w or []))
    n = stage('mpop/n15')                                         # the host ran up this box
    w, length = n.path((19911, 5000, -28106), (20900, 5500, -28439))
    assert w and length < 2500 and not links(w), (length, links(w or []))


def test_the_closed_room_of_n15_is_left_by_the_fall_only(stage):
    # its windows are closed to TRIANGLE, the fall from the terrace costs 30 % of the LIFE
    n = stage('mpop/n15')
    room, hub = (8000, 11000, -12125), (12000, 5000, -12000)
    out, _ = n.path(room, hub)
    assert out and N.AREA_LEAP in links(out)
    assert n.path(hub, room)[0] is None


def test_no_such_fall_where_there_is_another_way(stage):
    n = stage('mpop/n15')
    w, _ = n.path((12000, 11000, -21625), (12000, 5000, -12000))  # from the roof beside it
    assert w and N.AREA_LEAP not in links(w)


def test_places_to_roam_to_can_be_reached(stage):
    n = stage('mpop/n02kai')                                      # its best sniper spot lies on a roof no way leads to
    a = n.rule_points(0, 'first')[0]
    assert len(n.sniper) >= 5 and all(n.path(a, q[:3])[0] for q in n.sniper + n.chokes)


def test_a_climb_starts_where_he_can_stand(stage):
    # n01kai's space under the floor: 57 s before a climb that began where one can only lie (mesh rules 2)
    n = stage('mpop/n01kai')
    for a in ((26946, -990, 16263), (27211, -990, 19533), (32000, 10, 19000)):
        w, _ = n.path(a, (22183, 10, 15988))
        assert w, a
        for q in w:
            if q.link and q.area == N.AREA_CLIMB:
                assert n.near(q.p)[1] == N.AREA_STAND and n.clear((q.p[0], q.p[1] + 150, q.p[2]), (q.p[0], q.p[1] + 1440, q.p[2]), N.LINE_WALK), (a, q.p)
