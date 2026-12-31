# SPDX-License-Identifier: GPL-2.0-or-later
"""The first person look against the game's own numbers (brain/control.py VIEW)."""
import math
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import control as C                 # noqa: E402
from brain import mpo_brain as MB              # noqa: E402
import test_play as T                          # noqa: E402
from toylook import GameLook                   # noqa: E402


def ticks_to(yaw, pitch, d):
    look, g = C.View(), GameLook(yaw, pitch)
    tol = max(25.0, math.degrees(math.atan2(110.0, max(500.0, d))) / 360 * C.TURN * 0.6)
    for k in range(60):
        y, p = g.a
        if abs(y) * C.TURN / 360 <= tol and abs(p) * C.TURN / 360 <= tol:
            return k, g
        sx, sy, ey, ep = look.step(g.facing(), 0.0, 0.0, fine=max(12.0, 0.4 * tol))
        g.play(sx, sy)
    return 60, g


@pytest.mark.parametrize('d,yaw,pitch,within', [(1200, 8, 45, 17), (4000, 15, 15, 12), (10000, 8, 6, 9), (25000, 10, 3, 10)])
def test_on_the_head_soon_from_every_distance(d, yaw, pitch, within):
    rng = random.Random(4)
    r = sorted(ticks_to(rng.uniform(-yaw, yaw), rng.uniform(-pitch, pitch), d)[0] for _ in range(60))
    assert r[len(r) * 9 // 10] <= within and r[-1] < 30, r[-8:]


def test_the_view_as_the_game_turned_it():
    # what a probe --speeds read on MPO+ US on 23/12: the push, then degrees a tick
    for pushes, want in (([1.0] * 5, [1.34, 1.68, 2.03, 2.37, 2.72]), ([0.5] * 4, [0.19, 0.29, 0.39, 0.49]), ([0.8] * 4, [0.77, 1.02, 1.26, 1.51]),
                         ([1.0] * 5 + [0.6] * 3, [1.34, 1.68, 2.03, 2.37, 2.72, 2.07, 2.22, 2.37]), ([0.6] * 5 + [1.0] * 2, [0.34, 0.49, 0.64, 0.79, 0.93, 2.08, 2.42]),
                         ([1.0, 1.0, -1.0, -1.0], [1.34, 1.68, -1.34, -1.68]), ([1.0, 0.0, 1.0], [1.34, 0.0, 1.34])):
        g = GameLook()
        g.base, g.step, g.first = 1.0, 1.0, False                      # the tutorial stage, first person on for a while
        got = [-g.play(x, 0.0)[0] for x in pushes + [0.0]][1:]
        assert all(abs(a - b) < 0.03 for a, b in zip(got, want)), (pushes, got)
    g = GameLook()
    g.base, g.step, g.first = 1.0, 1.0, False
    assert [round(v, 2) for v in [g.play(1.0, 1.0) for _ in range(3)][-1]] == [-0.76, 0.76] or g.a[1] > 1.2      # both axes: 0.71 each, no more loss


def test_the_view_stays_on_one_who_crosses():
    for w, most in ((0.3, 0.3), (0.6, 0.45), (0.9, 0.7), (1.3, 0.9)):
        g, v, e = GameLook(), C.View(), []
        for n in range(300):
            sx, sy, _, _ = v.step(g.facing(), math.radians(w * (n + 2)), 0.0, fine=15.0)
            g.play(sx, sy)
            e.append(abs(g.a[0] - w * (n + 1)))
        e = sorted(e[12:])
        assert e[len(e) * 9 // 10] <= most, (w, e[len(e) // 2], e[len(e) * 9 // 10])


def test_another_sensitivity_is_learned():
    for k in (0.6, 1.5):
        g, v = GameLook(), C.View()
        g.base, g.step = k, 0.77 * k
        for n in range(200):
            t = math.radians(20.0 * math.sin(n / 15.0))
            sx, sy, _, _ = v.step(g.facing(), t, 0.0, fine=15.0)
            g.play(sx, sy)
        assert abs(v.gain[0] - k) < 0.1 and abs(v.gain[1] - 0.77 * k) < 0.1, (k, v.gain)


def test_l_is_up_while_the_view_goes_to_the_head():
    w = T.World(enemy=(0, 0, 9000), rc=False)
    b = T._toy_brain(w, level=10)
    ctx, aims = T.Ctx(), []
    for t in range(200):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if b.fight and b.fight.kind == 'QHS' and b.fight.phase in ('aim', 'fire') and s.me.fpv:
            aims.append(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        if w.en['life'] <= 0:
            break
    # (the tick on which 'fpv' turns into 'aim' still has both)
    assert aims and sum('ltrigger' in h for h in aims) <= len(aims) / 3 and all('rtrigger' in h for h in aims), aims[:6]
    assert w.en['life'] <= 0 or any('square' in h for h in aims)
