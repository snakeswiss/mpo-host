# SPDX-License-Identifier: GPL-2.0-or-later
"""The claymore (brain/traps.py) on the toy world: put down once at a choke place, never walked into, never a gun.
  python3 -B -m pytest brain/tests/test_traps.py"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import traps as TR                   # noqa: E402
from brain.nav import Waypoint                  # noqa: E402
import test_play as T                           # noqa: E402

TRAP = (1, TR.CLAYMORE, 2, 5, 0)


def play(ticks, refuse=0, chokes=((0.0, 0.0, 4000.0, '1500'),), edit=None, trap=TRAP):
    random.seed(3)
    w = T.World(enemy=(90000, 0, 90000), rc=False)
    b = T._toy_brain(w, level=8)
    b.nav.chokes = [tuple(c) for c in chokes]
    b.nav.dir = 'fake'
    b.traps.next = 0
    b.loadout = [(0, 0x0A, 6, 30, 120), trap, (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    b._weapon = lambda ctx, me: None
    st = dict(left=refuse, busy=0)

    def select(slot, why):
        x = b.loadout[slot]
        b.weapon, b.weapon_tick = (x[1], x[3], x[4]), 10 ** 9
    b._select = select
    b._set_goal((0.0, 0.0, 60000.0), 'roam')
    ctx, ev, fired = T.Ctx(), [], 0
    for t in range(ticks):
        if st['busy']:
            st['busy'] -= 1
            if st['busy'] == 8:                    # the count drops at 1.6 s of 2
                s1 = b.loadout[1]
                b.loadout[1] = (1, s1[1], s1[2], s1[3] - 1, s1[4])
        w.me['act'] = 0x11 if st['busy'] else 0x29
        s = w.snap()
        b.ticks += 1
        b.snap = s
        if edit:
            edit(t, b, s)
        held, stick = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if 'square' in held and not ctx.pad.held & {'square'}:
            if b.weapon[0] == TR.CLAYMORE:
                if st['left']:
                    st['left'] -= 1                # against a wall: refused, the count stays
                elif not st['busy']:
                    st['busy'] = 40
            fired += 1
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*stick)
        if not st['busy']:
            w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    return b, ev, fired


def test_one_is_put_down_at_a_choke_and_the_gun_taken_back():
    b, ev, fired = play(300)
    placed = [e for e in ev if e['kind'] == 'claymore_placed']
    assert len(placed) == 1 and fired == 1 and b.loadout[1][3] == 4, ([e['kind'] for e in ev], fired)
    x, _y, z = placed[0]['at']
    assert abs(x) < 1500 and abs(z - 4000) < 2200
    assert b.weapon[0] == 0x0A and b.traps.proc is None


def test_on_the_hunt_after_an_old_trace_too():
    def mode(m):
        return lambda t, b, s: setattr(b, 'mode', m) if b.traps.proc is None else None
    for m, n in (('hunt', 1), ('capture', 0), ('fight', 0)):
        ev = play(300, edit=mode(m))[1]
        assert len([e for e in ev if e['kind'] == 'claymore_placed']) == n, (m, [e['kind'] for e in ev])


def test_a_refusal_turns_and_tries_again():
    b, ev, fired = play(400, refuse=2)
    placed = [e for e in ev if e['kind'] == 'claymore_placed']
    assert placed and placed[0]['turns'] == 2 and fired == 3, (placed, fired)
    b, ev, fired = play(500, refuse=99)
    assert [e['why'] for e in ev if e['kind'] == 'claymore_not_placed'] == ['refused four ways'] and fired == 4


def test_not_away_from_a_choke_nor_with_somebody_near():
    b, ev, fired = play(200, chokes=((0.0, 0.0, 50000.0),))
    assert not fired

    def noise(t, b, s):
        b.perc._heard(b.ticks, type('W', (), dict(id=1, pos=(0.0, 0.0, 9000.0)))(), 'noise', s.me)
    b, ev, fired = play(200, edit=noise)
    assert not [e for e in ev if e['kind'] == 'claymore']


def test_its_own_is_never_walked_into():
    w = T.World(enemy=(90000, 0, 90000), rc=False)
    b = T._toy_brain(w)
    me = w.snap().me
    b.traps.own = [((0.0, 0.0, 6000.0), 0)]
    assert b.traps.crossed(me, [Waypoint((0, 0, 20000), 1, False)]) is not None
    assert b.traps.crossed(me, [Waypoint((9000, 0, 0), 1, False)]) is None
    b.traps.own = [((0.0, 0.0, 1000.0), 0)]                      # next to it: walking away is allowed
    assert b.traps.crossed(me, [Waypoint((0, 0, -9000), 1, False)]) is None
    assert b.traps.crossed(me, [Waypoint((0, 0, 9000), 1, False)]) is not None


def test_traps_are_never_the_gun():
    w = T.World(rc=False)
    b = T._toy_brain(w)
    b.loadout = [(0, 0x1A, 2, 5, 0), (1, 0x1C, 2, 5, 0), (2, 0x1E, 2, 20, 0), (3, 0x08, 2, 20, 140)]
    assert b._main_gun_slot() == 3
    b.loadout[3] = (3, 0x08, 2, 0, 0)
    assert b._main_gun_slot() is None and b._out_of_ammo()
