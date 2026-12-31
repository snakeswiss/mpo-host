# SPDX-License-Identifier: GPL-2.0-or-later
"""MPO classic's command bar and message slots (brain/squadbar.py, barlists.py, social.py) as RE read them in the code (21/12): the bar's
function is found by its own first words, a radio call goes by the bar's state, and the sent call is seen in the slots."""
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G                    # noqa: E402
from brain import mpo_brain as MB              # noqa: E402
from brain import social as S                  # noqa: E402
from brain import squadbar as SB               # noqa: E402
from test_barmenus import Mem                  # noqa: E402

BAR, FN, OTHER, MSG = 0x09100000, 0x0914FAF4, 0x09200000, 0x09300000
CLASSIC = ('ULUS10202', 'ULES00645', 'ULJM05193')


class ClassicBar:
    """The bar's actor in ring 10 of the disc; SELECT held opens it, the d-pad picks the category, then the phrase, which posts the call.
    deaf: ticks after it has opened in which it takes no button (cl2: a press on its first tick opened nothing, 15 of 15)."""

    def __init__(self, b, ctx, words=None, deaf=4):
        self.deaf, self.since = deaf, 0
        self.b, self.ctx, self.state, self.cat, self.prev, self.sent = b, ctx, 0, 0, set(), []
        head = b.layout.a['rings'] + 0x90 * SB.BAR_RING
        ctx.put(head, OTHER)
        ctx.put(OTHER, BAR, 0x09210000)                                 # another actor first
        ctx.put(BAR, head, FN)
        ctx.put(0x09210000, 0x27BDFFF0, 0xAFBF0000, 0, 0, 0, 0)
        ctx.put(FN, *(words or [w or 0x3C030000 for w in SB.CLASSIC_CODE]))
        h = MSG >> 4
        ctx.put(b.layout.t.msg['handle'], h)
        ctx.put(MSG + 0x18, h)
        self.show()

    def show(self):
        self.ctx.put(BAR + 0x44, self.state)

    def tick(self, held):
        new, self.prev = held - self.prev, set(held)
        if 'select' not in held:
            self.state = 0
        elif self.state == 0:
            self.state, self.since = 1, 0
        elif self.state == 1 and self.since < self.deaf:
            self.since += 1
        else:
            for k in new & set(S.DPAD):
                if self.state == 1:
                    self.state, self.cat = 2, S.DPAD.index(k) + 1
                elif self.state == 2:
                    self.state = 3
                    self.sent.append(4 * self.cat + S.DPAD.index(k))
                    slot = MSG + 0x40 + 0x1290 * 2
                    self.ctx.put(slot, *struct.unpack('<2I', bytes([0xE, 0, 0, 100, 0, 0, 0, self.sent[-1]])))
        self.show()


def brain(disc):
    b = MB.MpoBrain(level=9, seed=1, disc=disc)
    return b


@pytest.mark.parametrize('disc', CLASSIC)
def test_the_discs_have_the_radio_and_the_slots(disc):
    t = G.Layout(disc).t if hasattr(G, 'Layout') else brain(disc).layout.t
    assert t.radio and t.motions is None and t.msg['stride'] == 0x1290 and t.msg['handle'] == t.CLASSIC_MSG[disc]


@pytest.mark.parametrize('disc', CLASSIC)
def test_a_call_goes_out_by_the_bars_state(disc):
    b = brain(disc)
    ctx = Mem()
    bar = ClassicBar(b, ctx)
    board = S.Board(b.layout.t.msg)
    assert board.new(ctx) == []
    p, why = dict(cat='down', ph='right'), None
    for _ in range(80):
        b.ticks += 1
        held, why = b.social.bar.radio(ctx, p)
        bar.tick(set(held))
        if why:
            break
    assert why == 'sent' and bar.sent == [4 * 3 + 1]
    assert [(r['type'], r['list'], r['code']) for r in board.new(ctx)] == [(0xE, 0, 13)]


def test_a_lost_press_is_pressed_again():
    b = brain('ULES00645')
    ctx = Mem()
    bar = ClassicBar(b, ctx, deaf=16)                                    # the first press goes nowhere
    p, why = dict(cat='left', ph='left'), None
    for _ in range(80):
        b.ticks += 1
        held, why = b.social.bar.radio(ctx, p)
        bar.tick(set(held))
        if why:
            break
    assert why == 'sent' and bar.sent == [4 * 4 + 3] and p['again'] == 1


def test_a_bar_that_is_not_found_sends_nothing():
    b = brain('ULES00645')
    ctx = Mem()
    bar = ClassicBar(b, ctx, words=SB.BAR_CODE[:2] + (1, 2) + SB.BAR_CODE[4:])      # MPO+'s bar: not on this disc
    p, why, held = dict(cat='up', ph='up'), None, set()
    for _ in range(80):
        b.ticks += 1
        held, why = b.social.bar.radio(ctx, p)
        bar.tick(set(held))
        if why:
            break
    assert why == 'the command bar cannot be read' and bar.sent == []


def test_the_first_word_patched_by_the_jit():
    b = brain('ULES00645')
    ctx = Mem()
    ClassicBar(b, ctx, words=[0x68000001] + [w or 0x3C030000 for w in SB.CLASSIC_CODE[1:]])
    assert b.squadbar._find(ctx) == BAR
