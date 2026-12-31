# SPDX-License-Identifier: GPL-2.0-or-later
"""A gun reads full at once when it is loaded and fires seconds later (all logs to 22/12: M16 1.5 s, AK-47 2.5 s, SAA 4 s and not
while he runs): no shot into that time, and the main gun instead of the empty SAA."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
import test_play as T                          # noqa: E402

AK, SAA = 0x0A, 0x05


class Mem(T.Ctx):
    """The instance of the weapon in hand."""

    def __init__(self, wid, mag, res):
        super().__init__()
        self.w = [wid, mag, res]

    def read(self, a, n):
        b = bytearray(0x2C)
        b[0x10] = self.w[0]
        b[0x1C:0x20], b[0x14:0x18] = self.w[1].to_bytes(4, 'little'), self.w[2].to_bytes(4, 'little')
        return bytes(b)[:n]


@pytest.mark.parametrize('wid,ticks', [(AK, 50), (0x08, 32), (SAA, 84)])
def test_a_filled_magazine_starts_the_loading_time(wid, ticks):
    b = T._toy_brain(T.World())
    me = T.World().snap().me
    me.weapon_ptr, me.holder = 0x08A00000, 99
    ctx = Mem(wid, 3, 60)
    for mag, res, want in ((3, 60, 0), (1, 58, 0), (0, 57, 0), (30, 27, ticks)):
        ctx.w[1:] = [mag, res]
        b.weapon_tick = -999
        b._weapon(ctx, me)
        assert b.load_left == want, (mag, b.load_left)
    ctx.w[:] = [0x23, 30, 120]                              # another gun taken in hand is ready
    b.weapon_tick = -999
    b._weapon(ctx, me)
    assert b.load_left == 0


def fight(gun, left, ticks=140, act=None, moves=False):
    """moves: from level 4 up he loads on the move or in cover (test_moves.py); off: the stance of the levels 1 to 3."""
    w = T.World(enemy=(0, 0, 9000), rc=False)
    w.en['life'] = 10 ** 6
    b = T._toy_brain(w, level=10)
    b._weapon, b.moves_on = lambda ctx, me: None, moves
    b.weapon, b.loadout = (gun, 6, 60), [(0, gun, 6, 6, 60), (1, 0, 0, 0, 0), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    b.load_left = left
    ctx, first, ev = T.Ctx(), None, []
    for t in range(ticks):
        w.secs -= t % 20 == 0
        s = w.snap()
        if act is not None:
            s.me.act = act
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
        if first is None and any(e['kind'] == 'shot' for e in ev):
            first = t
    return b, first, ev


def test_no_shot_while_it_loads_and_one_right_after():
    b, first, ev = fight(AK, 0)
    b2, later, ev2 = fight(AK, 50)
    assert first < 15 and 49 <= later <= 58, (first, later)
    assert not [e for e in ev2 if e['kind'] in ('aim_timeout', 'technique_switch', 'fight_stall')], [e['kind'] for e in ev2]


def test_on_the_move_no_shot_either_while_it_loads():
    b, later, ev = fight(AK, 50, moves=True)
    assert 49 <= later <= 75 and [e for e in ev if e['kind'] == 'loads'], later


def test_the_saa_loads_only_while_he_does_not_run():
    b, first, ev = fight(SAA, 84, ticks=100, act=6)
    assert first is None and b.load_left == 84
    b, first, ev = fight(SAA, 84, ticks=120)
    assert first is not None and 83 <= first <= 95, first


def test_outside_its_technique_the_saa_gives_way_to_the_main_gun():
    # cap4_B's player 2: a duel with the SAA at 9 to 15 m, eleven presses without a round
    b = T._toy_brain(T.World())
    sel = []
    b._select = lambda slot, why: sel.append(slot)
    b.loadout = [(0, AK, 6, 30, 120), (1, SAA, 2, 6, 18), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    b.weapon = (SAA, 6, 18)
    b.fight = MB.Fight('RPGSAA', None, 0)
    b._equip(None, None)
    assert not sel
    b.fight = None
    b._equip(None, None)
    assert sel == [0]
    sel.clear()
    b.equip_tries = 0
    b.loadout[0] = (0, 0x03, 6, 8, 40)                      # only a tranquilizer beside it: the SAA finishes sleepers
    b._equip(None, None)
    assert not sel


def test_only_a_rocket_left_is_no_gun_to_walk_on_with():
    b = T._toy_brain(T.World())
    for loadout, want in (([(0, AK, 6, 0, 0), (1, SAA, 2, 0, 0), (2, 0x10, 2, 1, 2)], True), ([(0, AK, 6, 0, 0), (1, SAA, 2, 1, 0)], False),
                          ([(0, 0x10, 2, 1, 2), (1, 0, 0, 0, 0)], False)):       # (a unit of rockets alone: nothing to swap for)
        b.loadout = loadout
        assert b._hand_guns_empty() == want, loadout
