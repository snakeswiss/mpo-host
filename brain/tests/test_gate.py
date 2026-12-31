# SPDX-License-Identifier: GPL-2.0-or-later
"""The menu script's gate with a slow lobby (HOSTOPS priv1, 22/12): wait for the menu, press again, end with a reason."""
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from harness.brain import ScriptBrain          # noqa: E402


class Lobby:
    """CREATE GAME is the third row of a list that comes `late` seconds after CIRCLE; `deaf`: this many presses are not taken."""

    def __init__(self, late=0.0, deaf=0):
        self.late, self.deaf, self.t, self.list, self.at, self.down, self.log = late, deaf, 0.0, ('L1', 0), None, set(), []
        self.pressed = []

    def play(self, held, dt=0.05):
        self.t += dt
        for b in held - self.down:
            self.pressed.append((round(self.t, 1), b, self.list))
            if self.deaf > 0 and b == 'down':
                self.deaf -= 1
            elif b == 'circle':
                self.list, self.at = None, self.t + self.late + 0.5
            elif b == 'down' and self.list:
                self.list = (self.list[0], self.list[1] + 1)
        self.down = set(held)
        if self.at is not None and self.t >= self.at:
            self.list, self.at = ('L2', 0), None

    def state(self):
        return b'ntmenu2', (self.list,) if self.list else ()


def run(tmp_path, steps, seconds=200, **k):
    p = tmp_path / 's.json'
    p.write_text(json.dumps(dict(gate_mode='ram', gated_from=0, gated=steps)))
    b, w = ScriptBrain(scenario=str(p)), Lobby(**k)
    b._menu_state = lambda ctx: w.state()
    pad = types.SimpleNamespace(held=set(), stick=lambda *a: None)
    pad.release = lambda: pad.held.clear()
    pad.hold = lambda *n: pad.held.update(n)
    ctx = types.SimpleNamespace(us=0, pad=pad, log=w.log.append)
    while w.t < seconds and not b.done(ctx) and not (b.gate_state and b.gate_state['i'] >= len(steps)):
        ctx.us = int(w.t * 1e6)
        b.on_tick(ctx, {})
        w.play(set(pad.held))
    return b, w


CIRCLE = dict(press='CIRCLE', note='lobby', min=1, timeout=6, still=1.0, wait=0.5, dur=0.2)
DOWN = dict(press='DOWN', note='CREATE GAME', min=0.5, timeout=2, still=1.0, wait=0.5, dur=0.2)


def test_as_it_was_the_steps_run_on(tmp_path):
    b, w = run(tmp_path, [CIRCLE, DOWN, DOWN], late=12.0)
    assert [x[2] for x in w.pressed[1:]] == [None, None] and b.failed is None          # pressed on nothing


def test_the_press_waits_for_the_menu(tmp_path):
    need = dict(DOWN, need='list', must=True)
    b, w = run(tmp_path, [CIRCLE, need, need], late=12.0)
    assert w.list == ('L2', 2) and b.failed is None and len(w.pressed) == 3, (w.list, w.pressed)
    assert [m for m in w.log if 'waited' in m]
    b, w = run(tmp_path, [CIRCLE, need, need])                                         # a quick lobby: nothing changes
    assert w.list == ('L2', 2) and w.t < 12 and not [m for m in w.log if 'waited' in m], (w.t, w.log)


def test_a_lost_press_is_pressed_again(tmp_path):
    need = dict(DOWN, need='list', must=True)
    b, w = run(tmp_path, [CIRCLE, need, need], deaf=2)
    assert w.list == ('L2', 2) and b.failed is None and len(w.pressed) == 5, w.pressed


def test_it_ends_with_the_reason_and_presses_nothing_more(tmp_path):
    need = dict(DOWN, need='list', must=True)
    b, w = run(tmp_path, [CIRCLE, need, need], late=500.0)
    assert 'step 2 of 3' in b.failed and 'no menu for 6' in b.failed and len(w.pressed) == 1 and w.t < 80, (b.failed, w.t)
    assert b.status()['failed'] == b.failed
    b, w = run(tmp_path, [CIRCLE, need, need], deaf=99)
    assert 'pressed 3 times' in b.failed and len(w.pressed) == 4, (b.failed, w.pressed)
