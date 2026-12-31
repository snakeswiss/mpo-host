# SPDX-License-Identifier: GPL-2.0-or-later
"""SHOOTING RANGE on a toy range: the targets' records as RE read them, read only for a target on the
doll's screen with a clear line."""
import math
import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
from brain import shootrange as SR             # noqa: E402
import test_play as T                          # noqa: E402

BASE, ACT = 0x09000000, 0x09500000


class Range:
    """32 targets, the first ones at `places`, the rest hidden far away."""

    def __init__(self, places, states=(), readable=True, sound=True):
        self.places = list(places)
        self.t = [[(0.0, -9e4, 9e4 + i), SR.HIDDEN, 0] for i in range(32)]
        for i, p in enumerate(places):
            self.t[i] = [(p[0], p[1] + SR.AIM_Y, p[2]), SR.NEUTRAL, 0]      # the record's place
        for i, (s, g) in enumerate(states):
            self.t[i][1:] = [s, g]
        self.readable, self.sound, self.reads = readable, sound, 0

    def mem(self, b):
        def read(a, n):
            if a == b.layout.t.a['stage_base'] and self.readable:
                return struct.pack('<I', BASE)
            if a == BASE + 0x102908:
                return struct.pack('<II', ACT >> 4 | 0x70000000, 7)[:n]
            if a == ACT + 0x18:
                return struct.pack('<II', ACT >> 4 | 0x70000000, 7)[:n]
            if a == ACT + 0xA0:
                self.reads += 1
                return b''.join(struct.pack('<3f4x3I4x4x2I4x', *p, 0, 0, 0, i if self.sound else 7, 0)[:0x1C] +
                                struct.pack('<4I', s, 0, i if self.sound else 7, g) + bytes(4)
                                for i, (p, s, g) in enumerate(self.t))[:n]
            return b'\0' * n
        return read

    def hit(self, me, eye):
        """One rifle hit on the target the doll's look meets."""
        for x in self.t:
            v = [x[0][0] - eye[0], x[0][1] - eye[1], x[0][2] - eye[2]]
            d = math.hypot(*v)
            a = [math.sin(me['yaw']) * math.cos(me['pitch']), math.sin(me['pitch']), math.cos(me['yaw']) * math.cos(me['pitch'])]
            if d < 6e4 and sum(p * q for p, q in zip(v, a)) / d > math.cos(256 / d):
                if x[1] == SR.NEUTRAL:
                    x[1:] = [SR.RED, 40]
                elif x[1] == SR.RED:
                    x[2] = min(320, x[2] + 40)
                elif x[2] < 320:
                    x[2] -= 40
                    if x[2] <= 0:
                        x[1:] = [SR.NEUTRAL, 0]
                return


class Gun:
    """As the game's: the SAA fires at a press only, an empty magazine is filled by a press only (1 s)."""

    def __init__(self, wid, mag, size, reserve):
        self.id, self.mag, self.size, self.reserve, self.down, self.full_at, self.empty = wid, mag, size, reserve, False, None, 0

    def tick(self, t, square):
        press, self.down = square and not self.down, square
        self.empty += self.mag == 0
        if self.full_at is not None:
            if t >= self.full_at:
                n = min(self.size, self.reserve)
                self.mag, self.reserve, self.full_at = n, self.reserve - n, None
            return False
        if self.mag == 0:
            if press and self.reserve:
                self.full_at = t + 20
            return False
        if press or square and self.id in MB.AUTO_WEAPONS and t % 2 == 0:
            self.mag -= 1
            return True
        return False


def shoot(rg, ticks=600, level=10, gun=None, deaf=(), enemy=(90000, 0, 90000), wall=False, hit_at=()):
    random.seed(1)
    w = T.World(enemy=enemy, wall=wall)
    w.wall_half = 1e9

    class Nav(T.FakeNav):
        def rule_points(self, rule, role=None, team=None):
            return rg.places if rule == 4 else []

        def near(self, p):
            return None, 0, -1
    b = T._toy_brain(w, level=level, nav=Nav(w))
    b.stage = 'n02kai'
    ctx = T.Ctx()
    ctx.read = rg.mem(b)
    ev, fired = [], 0
    for t in range(ticks):
        s = w.snap()
        s.rule = 4
        s.psets[0].team = 0
        if 1 in s.psets:
            s.psets[1].team = 1
        if s.me.fpv:
            s.cam[12:15] = [s.me.feet[0], s.me.feet[1] + 1620.0, s.me.feet[2]]
        b.ticks += 1
        if t in hit_at:
            b.hit_tick = b.ticks
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        if gun is not None:
            shot = gun.tick(t, 'square' in held)
            fired += shot
            b.weapon, b.weapon_tick = (gun.id, gun.mag, gun.reserve), 10 ** 9
            b.loadout = [(0, gun.id, 6, gun.mag, gun.reserve)] + [(i, 0, 0, 0, 0) for i in (1, 2, 3)]
            if shot and b.range.cur not in deaf:
                rg.hit(w.me, (s.me.feet[0], s.me.feet[1] + 1620.0, s.me.feet[2]))
        elif 'square' in held:
            fired += 1
            if t % 2 == 0:
                rg.hit(w.me, (s.me.feet[0], s.me.feet[1] + 1620.0, s.me.feet[2]))
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    return b, ev, fired


NEAR = [(0.0, 0.0, 9000.0), (2500.0, 0.0, 9500.0)]


def test_a_target_is_left_when_its_four_points_are_in():
    rg = Range(NEAR)
    b, ev, fired = shoot(rg)
    assert [x[1] for x in rg.t[:2]] == [SR.RED] * 2 and all(SR.FULL <= x[2] for x in rg.t[:2]), rg.t[:2]
    done = [e for e in ev if e['kind'] == 'range_done']
    assert done and done[0]['why'] == 'nothing left to gain' and fired < 60, (done, fired)
    assert any(e['kind'] == 'range_records' and e['sound'] for e in ev)


def test_an_own_or_locked_target_in_sight_is_not_shot():
    rg = Range(NEAR, states=[(SR.RED, 320), (SR.BLUE, 320)])
    b, ev, fired = shoot(rg, ticks=300)
    assert fired == 0 and b.range.seen[0][1:] == (SR.RED, 320), b.range.seen
    rg = Range(NEAR, states=[(SR.RED, 250), (SR.BLUE, 160)])          # the enemy's open one: taken over
    b, ev, fired = shoot(rg)
    assert [e['target'] for e in ev if e['kind'] == 'range_target'][0] == 1 and rg.t[1][1] == SR.RED


def test_nothing_is_known_of_a_target_off_the_screen():
    rg = Range([(0.0, 0.0, -9000.0)], states=[(SR.RED, 320)])         # behind the doll's back
    w = T.World(enemy=(90000, 0, 90000))
    b = T._toy_brain(w)
    b.stage = 'n02kai'
    ctx = T.Ctx()
    ctx.read = rg.mem(b)
    s = w.snap()
    vis = b.range.look(ctx, s, s.me, rg.places, s.fpv_eye())
    assert vis == [0] and b.range.seen == {} and rg.reads == 0 and b.range.worth(0, 0) is None


def test_the_handle_is_found_by_the_code_of_an_unknown_map():
    lo = 0x08800000
    buf = bytearray(0x4000)
    struct.pack_into('<II', buf, 0x100, 0x000E938C, 0x12345678)           # the id elsewhere, no function after it
    struct.pack_into('<II', buf, 0x200, 0x000E938C, lo + 0x1000)
    struct.pack_into('<3I', buf, 0x10C4, 0x3C050910, 0x00000000, 0x8CA7F900)       # lui a1,0x910; nop; lw a3,-0x700(a1)
    assert SR.find_handle(bytes(buf), lo) == 0x0910F900 - 0x10000
    struct.pack_into('<I', buf, 0x10C4, 0x68000000)                       # patched by an emulator
    assert SR.find_handle(bytes(buf), lo) is None


def test_unsound_or_unknown_records_mean_timed_bursts():
    for rg in (Range(NEAR, sound=False), Range(NEAR, readable=False)):
        b, ev, fired = shoot(rg)
        tg = [e['target'] for e in ev if e['kind'] == 'range_target']
        assert tg[:2] == [0, 1] and b.range.seen == {} and fired >= 100, (tg, fired)


def test_the_saa_is_fired_press_by_press():
    # eu_plus_1222's host: SQUARE held for 8 s a burst, not one round of the SAA left in 100 s, no hit
    rg, gun = Range(NEAR), Gun(0x05, 6, 6, 24)
    b, ev, fired = shoot(rg, ticks=900, gun=gun)
    assert fired >= 12 and [x[1] for x in rg.t[:2]] == [SR.RED] * 2, (fired, rg.t[:2])
    assert gun.reserve < 24                                          # filled again on the way


def test_an_empty_magazine_is_filled():
    # its player 2: the AK-47 at 0 of 60 for 156 s, 104 times "magazine empty"
    rg, gun = Range(NEAR), Gun(0x0A, 3, 30, 60)
    b, ev, fired = shoot(rg, ticks=600, gun=gun)
    assert any(e['kind'] == 'reload' for e in ev) and gun.empty < 60 and gun.mag > 0, (gun.empty, gun.mag)
    assert [x[1] for x in rg.t[:2]] == [SR.RED] * 2
    assert not [e for e in ev if e.get('why') == 'no rounds']


def test_a_target_that_gains_nothing_waits_for_the_others():
    rg, gun = Range(NEAR), Gun(0x0A, 30, 30, 900)
    b, ev, fired = shoot(rg, ticks=1500, gun=gun, deaf=(0,))         # no shot at the first one counts
    skip = [e for e in ev if e['kind'] == 'range_skip']
    assert skip and skip[0]['target'] == 0 and rg.t[1][1] == SR.RED and rg.t[1][2] >= SR.FULL, (skip, rg.t[:2])


def test_an_enemy_near_comes_before_the_targets():
    rg = Range(NEAR)
    b, ev, fired = shoot(rg, ticks=300, enemy=(500, 0, 7000))
    k = [e['kind'] for e in ev]
    assert 'fight' in k, k
    first = [e for e in ev if e['kind'] in ('fight', 'range_target')]
    assert first[0]['kind'] == 'fight' or first[1]['kind'] == 'fight', first[:3]


def test_nobody_near_only_the_targets():
    rg = Range(NEAR)
    b, ev, fired = shoot(rg, ticks=300, enemy=(500, 0, 31000))      # in sight, 31 m away, and he shoots at nobody
    k = [e['kind'] for e in ev]
    assert 'fight' not in k and 'range_target' in k, k
    b, ev, fired = shoot(Range(NEAR), ticks=300, enemy=(9000, 0, 0), wall=True)      # near, but behind a wall
    k = [e['kind'] for e in ev]
    assert 'fight' not in k and 'range_target' in k, k


def test_who_shoots_at_it_is_answered_from_farther_too(monkeypatch):
    monkeypatch.setattr(MB, 'RANGE_FIGHT', 5000.0)
    kinds = lambda **kw: [e['kind'] for e in shoot(Range(NEAR), ticks=300, **kw)[1] if e['kind'] in ('fight', 'range_target')]  # noqa: E731
    assert 'fight' not in kinds(enemy=(500, 0, 14000))
    k = kinds(enemy=(500, 0, 14000), hit_at=(10, 20))
    assert k[0] == 'range_target' and 'fight' in k, k
    k = kinds(enemy=(9000, 0, 0), wall=True, hit_at=(10,))              # hit by somebody it does not see: then the targets again
    assert k.count('range_target') >= 2 and 'fight' not in k, k


def test_outside_the_range_too_a_walker_fills_his_gun():
    w = T.World(enemy=(90000, 0, 90000), wall=True, rc=False)
    b, gun, ctx = T._toy_brain(w), Gun(0x0A, 0, 30, 60), T.Ctx()
    presses = 0
    for t in range(80):
        s = w.snap()
        b.ticks += 1
        b.weapon, b.weapon_tick = (gun.id, gun.mag, gun.reserve), 10 ** 9
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        presses += 'square' in held and not gun.down
        gun.tick(t, 'square' in held)
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
    assert gun.mag == 30 and presses == 1, (gun.mag, presses)        # and not a round wasted
