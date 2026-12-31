# SPDX-License-Identifier: GPL-2.0-or-later
"""The RPG-7's rockets (brain/rocket.py): the combo only with one in the tube, no loading pressed while the SAA is wanted, the next one loaded between fights."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB, status      # noqa: E402
import test_play as T                          # noqa: E402
from test_status import Bits                   # noqa: E402


def doll(w, tube, left, level=10):
    b = T._toy_brain(w, level=level)
    b._weapon = lambda ctx, me: None
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x10, 2, tube, left), (2, 0x05, 2, 6, 24), (3, 0, 0, 0, 0)]
    b.weapon, b.weapon_tick = (0x0A, 30, 120), 1
    b.social.want = lambda *a, **k: None
    return b


def play(b, w, ticks, each=None):
    """The toy's wheel, and its tube: raised with L or R for 4 ticks, a new SQUARE loads it in 30 ticks."""
    ctx, ev, up, sq, busy, pads = Bits(), [], 0, False, 0, []
    for t in range(ticks):
        w.secs -= t % 20 == 0
        s = w.snap()
        b.ticks += 1
        b.snap = s
        if each:
            each(t, b, s)
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if b.equip and not b.equip['steps']:
            i = b.equip['slot']
            b.weapon, b.weapon_tick = b.loadout[i][1:2] + b.loadout[i][3:5], b.ticks + 1
        up = up + 1 if held & {'ltrigger', 'rtrigger'} else 0
        if b.weapon[0] == 0x10 and up >= 4 and 'square' in held and not sq and not b.weapon[1] and not busy:
            busy = 30
        sq = 'square' in held
        if busy:
            busy -= 1
            if not busy:
                n = b.loadout[1][4]
                b.loadout[1] = (1, 0x10, 2, 1, n - 1)
                b.weapon = (0x10, 1, n - 1)
        ctx.bits = {status.LOADING} if busy else {status.READY} if up >= 4 else set()
        b.ready_seen = True
        pads.append((b.weapon[0], frozenset(held)))
        ctx.pad.release()
        ctx.pad.hold(*(held - {'square'}))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += [dict(e, t=t) for e in b.pending_events]
        b.pending_events = []
    return ev, pads


def kinds(ev, k):
    return [e for e in ev if e['kind'] == k]


def test_an_empty_tube_is_loaded_while_nobody_is_about():
    w = T.World(enemy=(90000, 0, 90000), rc=False)
    b = doll(w, 0, 2)
    ev, _ = play(b, w, 260)
    assert len(kinds(ev, 'rocket_loaded')) == 1 and b.loadout[1][3:5] == (1, 1), [e['kind'] for e in ev]
    assert b.weapon[0] == 0x0A, b.weapon                        # the main gun again


def test_not_with_a_full_tube_nor_below_the_combos_level_nor_with_somebody_about():
    for tube, left, level, enemy in ((1, 1, 10, (90000, 0, 90000)), (0, 0, 10, (90000, 0, 90000)), (0, 2, 5, (90000, 0, 90000)), (0, 2, 10, (0, 0, 12000))):
        w = T.World(enemy=enemy, rc=False)
        w.en['life'] = 10 ** 6
        ev, _ = play(doll(w, tube, left, level), w, 120)
        assert not kinds(ev, 'rocket_load'), (tube, left, level, enemy)


def test_an_enemy_in_sight_ends_it():
    w = T.World(enemy=(90000, 0, 90000), rc=False)
    b = doll(w, 0, 2)

    def comes(t, b, s):
        if t == 30:
            w.en['pos'] = [w.me['pos'][0], 0, w.me['pos'][2] + 9000]        # (the toy's camera looks along +z)
    ev, _ = play(b, w, 90, comes)
    k = kinds(ev, 'rocket_not_loaded') + kinds(ev, 'rocket_loaded')
    assert kinds(ev, 'rocket_load') and k and k[0]['t'] < 80 and b.rocket.proc is None, [(e['t'], e['kind']) for e in ev]


def test_the_combo_only_with_a_rocket_in_the_tube_and_no_loading_after_it():
    w = T.World(enemy=(0, 0, 14000), rc=False)
    for tube, want in ((1, True), (0, False)):
        b = doll(w, tube, 2)
        b.test_rpgsaa = True                                    # (else by chance)
        ev, _ = play(b, w, 12)
        assert any(e['technique'] == 'RPGSAA' for e in kinds(ev, 'fight')) == want, (tube, kinds(ev, 'fight'))
    b = doll(w, 0, 2)
    b.weapon = (0x10, 0, 2)
    b._reload(w.snap().me)                                      # the tube just fired: L and SQUARE would hold up the wheel to the SAA
    assert not b.taps.q
    b.rocket.proc = dict(t=0, had=True)
    b._reload(w.snap().me)
    assert 'ltrigger' in b.taps.q
