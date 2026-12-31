# SPDX-License-Identifier: GPL-2.0-or-later
"""A stun grenade's white: read from the screen's own fade, nobody seen and nothing done to an enemy while it lasts."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import flash, game as G             # noqa: E402
import test_play as T                          # noqa: E402

BASE, ACTOR = 0x09000000, 0x09900000


class White(T.Ctx):
    """The toy game's fade: `op` opacity, `rgb` its colour."""

    def __init__(self):
        super().__init__()
        self.op, self.rgb, self.t = 0.0, (255.0,) * 3, G.us_table()

    def read(self, a, n):
        if a == self.t.a['stage_base']:
            return struct.pack('<I', BASE)
        if a == BASE + 0x10412C:
            return struct.pack('<I', ACTOR)
        if a == ACTOR + 0x44:
            return struct.pack('<4f', *self.rgb, self.op)
        if a == ACTOR + 0x64:
            return struct.pack('<i', int(self.op * 3.75))
        return super().read(a, n)


def test_the_pointer_is_found_by_the_function_that_uses_it():
    code = struct.pack('<8I', 0x27BDFFF0, 0xAFB00000, 0x3C1008AB, 0x8E03C12C, 0xAFBF0008, 0x10600027, 0xAFB10004, 0x00041602)
    assert flash.find_word(b'\1' * 64 + code + b'\2' * 64) == 0x08AB0000 - 0x3ED4
    assert flash.find_word(b'\1' * 4096) is None


def test_only_a_white_counts():
    c = White()
    r = lambda: flash.white(c, c.t, 'ULUS10290', 'n02kai')
    assert r() == 0.0
    c.op = 128.0
    assert r() == 128.0
    c.rgb = (0.0, 0.0, 0.0)                    # the black of a death or a start
    assert r() == 0.0
    assert flash.sees(0.0) is None and flash.sees(128.0) == 0 and flash.sees(64.0) == 0 and 25000 < flash.sees(32.0) < 35000


def play(last, ticks, start=30, level=10, cover=None, at=None):
    """He is flashed at `start` for `last` ticks with the enemy 9 m before him: (ticks of his shots and of his locks, events)."""
    T.random.seed(5)                                            # (the toy's random goals)
    w = T.World(enemy=(0, 0, 9000), rc=False)
    w.en['life'] = 10 ** 6
    b = T._toy_brain(w, level=level)
    b._weapon = lambda ctx, me: None
    if cover:                                                    # nobody in sight, a cover place near by
        w.wall, w.wall_half, w.en['pos'], b.nav.cover = True, 1e9, [9000, 0, 0], [cover]
    ctx, fire, lock, ev = White(), [], [], []
    for t in range(ticks):
        w.secs -= t % 20 == 0
        ctx.op = max(0.0, 128.0 * (1 - (t - start) / last)) if t >= start else 0.0
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        fire += [t] * ('square' in ctx.pad.held)
        lock += [t] * ('ltrigger' in ctx.pad.held)
        w.step(ctx.pad)
        ev += [dict(e, t=t) for e in b.pending_events]
        if at is not None:
            at.append(tuple(w.me['pos']))
        b.pending_events = []
    return fire, lock, ev


def test_blind_after_a_flash_in_the_face():
    fire, lock, ev = play(480, 420)
    assert [t for t in fire if t < 30]                          # they were fighting
    dark = range(34, 30 + 240)                                  # down to half the white: 12 s
    assert not [t for t in fire if t in dark] and not [t for t in lock if t in dark]
    assert [t for t in fire if t > 30 + 240]                    # shapes come back, the nearest first
    k = [e['kind'] for e in ev]
    assert 'flashed' in k and 'blind' in k


def test_a_flash_behind_him_is_over_in_two_seconds():
    fire, lock, ev = play(40, 120)
    assert not [t for t in fire if 34 <= t < 50] and [t for t in fire if 50 <= t < 80]


def test_blind_with_nobody_known_he_goes_to_cover():
    at = []                                                     # m43: 10 s on the spot in the white, then shot
    fire, lock, ev = play(480, 200, cover=(-4000.0, 0.0, 1000.0, 1.0, 0.0, 1000.0, 0), at=at)
    assert not fire and [e for e in ev if e['kind'] == 'blind' and e['then'] == 'cover']
    off = [T.math.dist(p, (-4000, 0, 1000)) for p in at]        # (he starts 4.1 m from it; there he moves about a little)
    assert min(off[:100]) < 900 and max(off[100:]) < 2600, off[::20]
