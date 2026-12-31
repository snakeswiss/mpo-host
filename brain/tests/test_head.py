# SPDX-License-Identifier: GPL-2.0-or-later
"""The head by its hit box, the own eye by the camera, the bullet's low start (RE 21/12)."""
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G                    # noqa: E402
from brain import mpo_brain as MB              # noqa: E402
import test_play as T                          # noqa: E402

BOX, MAT = 0x09300000, 0x09310000


def raw_work(t, body=(1000.0, 800.0, 5000.0), hips=1030.0, facing=(0.0, 0.0, 1.0), act=1, box=BOX):
    b = bytearray(t.work_size)
    struct.pack_into('<3f', b, t.wf['body'], *body)
    struct.pack_into('<3f', b, t.wf['pos'], body[0], hips, body[2])
    struct.pack_into('<3f', b, t.wf['facing'], *facing)
    struct.pack_into('<H', b, t.wf['act'], act)
    struct.pack_into('<hh', b, t.wf['life'], 200, 200)
    struct.pack_into('<I', b, G.BOX_PTR, box)
    b[t.wf['id']] = 1
    return bytes(b)


class Ram:
    def __init__(self, zone=4, centre=(1010.0, 1640.0, 5098.0)):
        self.n, self.zone = 0, zone
        up = (0.0, 1.0, 0.0)
        self.m = struct.pack('<16f', 1, 0, 0, 0, *up, 0, 0, 0, 1, 0, centre[0], centre[1] - 68.0, centre[2], 1)

    def read(self, a, n):
        self.n += 1
        if a == BOX + G.BOX_MATRIX:
            b = bytearray(n)
            struct.pack_into('<I', b, 0, MAT)
            b[G.BOX_ZONE - G.BOX_MATRIX] = self.zone
            return bytes(b)
        return self.m[:n] if a == MAT else bytes(n)


def head(lay, ram, raw, mem=None):
    w = G.Work(2, 0x09000000, raw, lay.t)
    lay._head(w, mem or {}, ram.read)
    return w


def test_the_head_is_the_hit_box():
    lay, ram = G.Layout('ULUS10290'), Ram()
    w = head(lay, ram, raw_work(lay.t))
    assert w.head_read and math.dist(w.head, (1010.0, 1640.0, 5098.0)) < 0.1
    lay.works = [(2, 0x09000000)]
    assert ('h2', MAT, 64) in lay.fixed(1)                     # from now on it comes with the tick's ranges
    n = ram.n
    w = head(lay, ram, raw_work(lay.t), {'h2': ram.m})
    assert w.head_read and ram.n == n                          # nothing read again
    ram.n = 0
    assert head(lay, ram, raw_work(lay.t, box=BOX + 0x10)).head_read is False and ram.n     # another soldier: looked up anew


def test_no_head_box_means_his_posture():
    lay = G.Layout('ULUS10290')
    for ram in (Ram(zone=1), Ram(centre=(90000.0, 0.0, 0.0))):
        lay.boxes = {}
        w = head(lay, ram, raw_work(lay.t))
        assert not w.head_read and w.head == (1000.0, 1640.0, 5098.0)
    run = G.Work(2, 0, raw_work(lay.t, act=6, facing=(0.6, 0.0, 0.8)), lay.t)
    assert [round(v) for v in run.head] == [1204, 1508, 5272]
    lying = G.Work(2, 0, raw_work(lay.t, body=(0.0, 300.0, 0.0), hips=174.0), lay.t)
    assert lying.stance == 'prone' and lying.head == (0.0, 325.0, 568.0)


def test_the_eye_is_the_cameras_place_in_first_person():
    w = T.World()
    s = w.snap()
    assert round(s.fpv_eye()[1]) == 1614
    w.me['fpv'] = True
    s = w.snap()
    s.cam[12:15] = [3.0, 1625.0, 4.0]
    assert s.fpv_eye() == (3.0, 1625.0, 4.0)
    s.cam[12:15] = [3.0, 1625.0, -3000.0]                      # still the third person's: not taken
    assert round(s.fpv_eye()[1]) == 1614


def test_the_aim_lies_over_and_left_of_the_head_by_the_muzzles_place():
    b = T._toy_brain(T.World(), nav=T.FakeNav(T.World()))
    b.nav.dir = 'x'
    eye, p = (0.0, 1614.0, 0.0), (0.0, 1640.0, 10000.0)
    near = lambda a, k: all(abs(x - y * k) < 0.5 for x, y in zip(a, (80.0, 87.0, 0.0)))       # (the AK-47; looking along +z the right is -x)
    assert near(b._muzzle_off(eye, p), 1.0)                                          # open ground behind him
    b.nav.clear_many = lambda segs, kind=0: [s[1][2] < 13000 for s in segs]          # a wall between 2.5 and 4 m behind
    assert near(b._muzzle_off(eye, p), 1 - 10000 / 13250)
    b.round_t = b.ticks - 20                                                         # a second after a round: along the barrel
    assert near(b._muzzle_off(eye, p), 1.0)
    b.round_t = -999
    b.nav = None
    assert near(b._muzzle_off(eye, p), 1.0)
    b.weapon = (0x0E, 10, 20)                                                        # the SVD's own place; another gun's: the common one
    assert [round(v) for v in b._muzzle_off(eye, p)] == [104, 78, 0]
    b.weapon = (0x0D, 10, 20)
    assert [round(v) for v in b._muzzle_off(eye, p)] == [80, 85, 0]
    b.muzzle_right = 0.0
    assert [round(v) for v in b._muzzle_off(eye, p)] == [0, 85, 0]


def test_a_round_from_the_muzzle_goes_through_the_head_that_is_aimed_beside():
    """RE's record of a round in m46 (22/12): eye, view and muzzle as read, the muzzle 79 to the right and 99 below."""
    eye, look, muzzle = (42025.4, 1607.1, -9490.0), (-0.82463, 0.00556, -0.56564), (41305.4, 1508.3, -10079.3)
    b = T._toy_brain(T.World())
    b.nav = None
    head = tuple(e + 6000 * k for e, k in zip(eye, look))
    off = b._muzzle_off(eye, head)
    d = [m + 6000 * k - o for m, k, o in zip(muzzle, look, eye)]                     # the round's place (parallel to the view) from the eye
    ahead = sum(a * k for a, k in zip(d, look))
    miss = [a - ahead * k + o for a, k, o in zip(d, look, off)]                       # what is left of it with the aim moved by `off`
    assert T.math.hypot(*miss) < 25, miss