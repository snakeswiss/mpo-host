# SPDX-License-Identifier: GPL-2.0-or-later
"""The rule card's OK: pressed 1 s after the card is read as up, by the clock where it cannot be read, never without one."""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

import test_play as T                          # noqa: E402


def presses(busy, ticks=200, classic=False):
    """busy(tick): the pause screen's word, None = not readable. The ticks at which CIRCLE goes down."""
    w = T.World()
    b = T._toy_brain(w)
    b.script, b._script_done = object(), lambda: True
    if classic:
        b.layout.t = types.SimpleNamespace(classic=True)
    b.pausemenu.read = lambda ctx: None if busy(b.ticks) is None else {'busy': busy(b.ticks)}
    out = []
    for _ in range(ticks):
        b.ticks += 1
        s = w.snap()
        s.works, s.me = [], None
        n = len(b.taps.q)
        b._menu_idle(None, s)
        if len(b.taps.q) > n:
            out.append(b.ticks)
        b.taps.apply(set())
    return out


def test_the_card_is_answered_after_a_second():
    p = presses(lambda t: 0x821 if t >= 30 else 0x1)
    assert p[0] == 50 and p[1] == 70


def test_no_card_no_press():
    assert presses(lambda t: 0x1, ticks=600) == []


def test_unreadable_goes_by_the_clock():
    assert presses(lambda t: None)[0] == 160 and presses(lambda t: 0x1, classic=True)[0] == 160
