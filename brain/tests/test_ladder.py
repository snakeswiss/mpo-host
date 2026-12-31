# SPDX-License-Identifier: GPL-2.0-or-later
"""brain/ladder.py against a toy ladder that does what RE measured in the game (22/12, n02kai): on with TRIANGLE facing it within 480 of its
middle and the stick at rest, two steps by itself, 500 a step with the stick, off at the top by itself, over the edge with the stick
still held, CROSS lets go.  python3 -B -m pytest -q brain/tests"""
import math
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(os.path.dirname(HERE))]
from brain import mpo_brain as MB                 # noqa: E402
from brain import nav as N                        # noqa: E402
from brain import status                          # noqa: E402
import test_play as TP                            # noqa: E402


class Ladder(TP.World):
    """The foot at the origin, the wall 445 before it (+Z), the upper floor from Z 500 on, `high` over the lower one."""

    def __init__(self, high=4000, at=(-1500.0, 0.0, -4000.0), bit=True, lag=0):
        super().__init__(enemy=(90000, 0, -90000), rc=False)
        self.high, self.on, self.bit = float(high), False, bit
        self.me['pos'], self.me['act'] = list(at), 1
        self.h, self.steps, self.act, self.left, self.then = 0.0, 0, 1, 0, None
        self.prev, self.triangles, self.falls, self.crosses_on = set(), 0, 0, 0
        self.pushes = [(set(), (0.0, 0.0))] * lag                # the pad of the last ticks: he answers it late

    def go(self, act, ticks, dh=0.0, then=None):
        self.act, self.left, self.each, self.then = act, ticks, dh / ticks, then

    def one(self, held, st):
        if self.pushes:
            self.pushes.append((set(held), st))
            held, st = self.pushes.pop(0)
        new, self.prev = held - self.prev, set(held)
        self.tick += 1
        self.secs -= self.tick % 20 == 0                         # (a clock that stands is a round not begun)
        p = self.me['pos']
        self.triangles += 'triangle' in new
        if self.on:
            if 'cross' in new:
                self.crosses_on += 1
                self.fall()
            elif self.left:
                self.left -= 1
                self.h += self.each
                if not self.left and self.then:
                    self.then()
            elif self.steps:
                self.steps -= 1
                self.go(0xA, 8, 500.0, self.rest)
            elif st[1] > 0.4:
                if self.h >= self.high - 1000:
                    self.go(0x2, 33, self.high - self.h, lambda: self.off(self.high, 1000.0))
                else:
                    self.go(0x9, 8, 500.0, self.rest)
            elif st[1] < -0.4:
                if self.h <= 1000:
                    self.go(0x4, 25, -self.h, lambda: self.off(0.0, 0.0))
                else:
                    self.go(0x7, 5, -500.0, self.rest)
            self.me['act'] = self.act if self.on else 1
            if self.on:
                p[1] = self.h
            return
        if math.hypot(*st) > 0.4:
            self.me['yaw'] = math.atan2(st[0], st[1])
            p[0] += 190 * st[0]
            p[2] += 190 * st[1]
        if p[1] < 1:
            p[2] = min(p[2], 35.0)
        elif p[2] < 500:
            self.fall()
        look = math.cos(self.me['yaw'])
        if 'triangle' in new and abs(p[0]) <= 480 and math.hypot(*st) < 0.1:
            if p[1] < 1 and p[2] > -60 and look > 0.9:
                self.on, self.h, self.steps = True, 0.0, 2
                self.rest()
            elif p[1] > 1 and abs(p[2] - 1000) < 300 and look < -0.9:
                self.on, self.h = True, self.high
                self.go(0x3, 38, -1000.0, self.rest)

    def rest(self):
        self.act = 0x5

    def off(self, y, z):
        self.on, self.me['pos'][1], self.me['pos'][2] = False, y, z

    def fall(self):
        self.falls += self.me['pos'][1] > 1
        self.on, self.left, self.steps = False, 0, 0
        self.me['pos'][1], self.me['pos'][2] = 0.0, min(self.me['pos'][2], 35.0)


class Nav(TP.LowWallNav):
    def __init__(self, w):
        super().__init__(w, -1e9)

    def path(self, a, b):
        foot, top = (0.0, 0.0, 0.0), (0.0, self.w.high, 1000.0)
        wp = N.Waypoint
        if a[1] < 2000 < b[1]:
            way = [wp(tuple(a), 1, False), wp(foot, N.AREA_LADDER, True), wp(top, 1, False), wp(tuple(b), 1, False)]
        elif b[1] < 2000 < a[1]:
            way = [wp(tuple(a), 1, False), wp(top, N.AREA_LADDER, True), wp(foot, 1, False), wp(tuple(b), 1, False)]
        else:
            way = [wp(tuple(a), 1, False), wp(tuple(b), 1, False)]
        return way, 1

    def near(self, p):
        return tuple(p), 1, 0


def play(monkeypatch, w, goal, ticks=700):
    monkeypatch.setattr(MB.status, 'read', lambda *a: status.Own(False, True, w.on and w.bit))
    b, ctx, ev = TP._toy_brain(w, nav=Nav(w)), TP.Ctx(), []
    b._maybe_member_change = lambda *a: None
    if w.pushes:
        b.stick.observe = lambda *a: None                        # (the toy's late answer would teach it a wrong map)
        b.stick.samples[1.0][2], b.stick.hand = 99, -1.0
    for _ in range(ticks):
        b.ticks += 1
        if b.goal != goal:
            b._set_goal(goal, 'capture')
        s = b.snap = w.snap()
        if w.on:
            s.me.stance = 'crawl'                                # as the hips read it: what made him press CROSS
        held, st = b._play(ctx, s)
        w.one(b.taps.apply(set(held)), st)
        if abs(w.me['pos'][1] - goal[1]) < 1 and math.hypot(w.me['pos'][0] - goal[0], w.me['pos'][2] - goal[2]) < 1500 and not w.on:
            break
    ev = [e for e in b.pending_events if e['kind'] in ('ladder_on', 'ladder_let_go', 'link_taken', 'link_failed')]
    return b, ev


@pytest.mark.parametrize('high,at', [(4000, (-1500.0, 0.0, -4000.0)), (5000, (900.0, 0.0, 35.0)), (16000, (0.0, 0.0, -2500.0))])
def test_up_a_ladder(monkeypatch, high, at):
    w = Ladder(high, at)
    b, ev = play(monkeypatch, w, (0.0, float(high), 6000.0), 1100)
    assert w.me['pos'][1] == high and w.crosses_on == 0 and w.falls == 0, (w.me, ev)
    assert [e['kind'] for e in ev] == ['ladder_on', 'link_taken'] and ev[1]['dy'] > 0.9 * high, ev


@pytest.mark.parametrize('lag,at', [(3, (-5000.0, 0.0, 0.0)), (4, (3000.0, 0.0, 30.0)), (5, (-2500.0, 0.0, -300.0)), (4, (-1500.0, 0.0, -4000.0))])
def test_he_stops_at_the_foot_though_he_answers_late(monkeypatch, lag, at):
    # mpoeu_n13n14_1222: he came along the wall, ran past the foot, turned, ran past it again, 850 to each side, 109 s long
    w = Ladder(4000, at, lag=lag)
    b, ev = play(monkeypatch, w, (0.0, 4000.0, 6000.0), 500)
    assert w.me['pos'][1] == 4000 and w.falls == 0 and w.crosses_on == 0, (w.me, ev)


def test_down_over_the_edge_where_it_costs_no_life(monkeypatch):
    w = Ladder(4000, (600.0, 4000.0, 5000.0))
    b, ev = play(monkeypatch, w, (0.0, 0.0, -5000.0))
    assert w.me['pos'][1] == 0 and w.triangles == 0 and w.falls == 1, (w.me, ev)


def test_down_a_high_ladder_step_by_step(monkeypatch):
    w = Ladder(8000, (600.0, 8000.0, 5000.0))
    b, ev = play(monkeypatch, w, (0.0, 0.0, -5000.0), 1000)
    assert w.me['pos'][1] == 0 and w.falls == 0 and w.crosses_on == 0, (w.me, ev)
    assert [e['kind'] for e in ev] == ['ladder_on', 'link_taken'] and ev[1]['dy'] < -7000, ev


def test_a_ladder_that_does_not_take_him_is_given_up(monkeypatch):
    w = Ladder(4000)
    w.one_ = w.one
    w.one = lambda held, st: w.one_(held - {'triangle'}, st)
    b, ev = play(monkeypatch, w, (0.0, 4000.0, 6000.0), 500)
    assert not w.on and [e['kind'] for e in ev] == ['link_failed'] and ev[0]['tries'] == 5, ev


def test_a_round_that_ends_while_he_hangs():
    # bc_lad1: the ride went on into the next round, 30 s later, and counted as a ladder that failed
    b = TP._toy_brain(Ladder(4000, (0.0, 0.0, 0.0)))
    b.ticks = 1000
    b.ladders.ride = dict(t0=b.ticks - 700, y0=0.0, up=True, key=(0, 0, 0), high=4000.0, hung=True, y=2000.0, yt=b.ticks - 650, turned=False,
                          seen=b.ticks - 600)
    b.own = type('Own', (), dict(ladder=False))()
    assert b.ladders.hang(type('Me', (), dict(pos=(9000.0, 0.0, 9000.0), act=1, facing=None))()) is None
    assert b.ladders.ride is None and not b.ladders.bad and not [e for e in b.pending_events if e['kind'] == 'link_failed']


def test_one_tick_unread_is_not_off(monkeypatch):
    w = Ladder(4000)
    b = TP._toy_brain(w, nav=Nav(w))
    b.ticks, b.own = 5, status.Own(False, True, True)
    s = b.snap = w.snap()
    assert b.ladders.hang(s.me) == (set(), (0.0, 0.0)) and b.ladders.ride
    b.own = None
    assert b.ladders.hang(s.me) is not None and b.ladders.ride
