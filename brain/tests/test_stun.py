# SPDX-License-Identifier: GPL-2.0-or-later
"""A stunned doll throws the stick from side to side to wake up sooner, at a human rate."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

import test_play as T                          # noqa: E402


def stunned(level, speed=3, wakes_in=0x29):
    """The game's rule on a toy soldier: (ticks until awake, pushes counted, the brain)."""
    w = T.World(enemy=(90000, 0, 90000))
    b = T._toy_brain(w, level=level)
    ctx, stamina, presses, last, n = T.Ctx(), 0.0, [], None, 0
    w.me['act'] = 59
    for t in range(1400):
        w.secs -= t % 20 == 0                    # the round's clock runs
        s = w.snap()
        s.set22 = bytes([3, 1, 1, 1, speed, 1]) + bytes(10)
        s.me.stamina = 0 if t < 3 else int(stamina)
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        new = abs(st[0]) > 0.5 and (last is None or st[0] * last < 0)
        if new:
            last, n = st[0], n + 1
        presses = (presses + [new])[-32:]
        stamina += (8 + sum(presses)) * 30000 * 100 * speed / 1e6
        if stamina >= 30000:
            w.me['act'] = wakes_in
            for k in range(60):
                b.ticks += 1
                w.secs -= k % 20 == 0
                s = w.snap()
                s.me.stamina = 30000
                b.snap = s
                b._play(ctx, s)
            return t, n, b
    raise AssertionError('never awake')


def test_a_doll_wakes_sooner_by_level_and_at_a_human_rate():
    ticks = {}
    for level in (1, 5, 10):
        t, n, b = stunned(level, wakes_in=1)
        ticks[level] = t
        assert n <= t / 2 + 1 and b.stun_t is None and any(e['kind'] == 'woke' for e in b.events), (level, t, n)
    assert ticks[10] < ticks[5] < ticks[1] < 417 and ticks[10] < 175, ticks        # 417: nothing pressed, 149: every 2nd update


def test_awake_in_another_posture_ends_it():
    t, n, b = stunned(7, wakes_in=0x3)
    assert b.stun_t is None and b.mode != 'down'


def test_a_seen_stunned_enemy_is_expected_up_as_one_who_presses():
    w = T.World()
    b = T._toy_brain(w)
    s = w.snap()
    s.set22 = bytes([3, 1, 1, 1, 5, 1]) + bytes(10)
    c = type('C', (), dict(id=1))()
    b.ticks, b.stun_seen = 100, {1: 60}
    assert b._stun_left(s, c) == 94 - 40
    s.set22 = b''
    assert b._stun_left(s, c) == 427 - 40                 # MPO classic
