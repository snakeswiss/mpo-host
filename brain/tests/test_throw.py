# SPDX-License-Identifier: GPL-2.0-or-later
"""The CQC throw at arm's length (level 7 up): the gun away, the grab, the gun again, the head of the lying man; and what the trigger yields."""
import math
import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G, mpo_brain as MB, status      # noqa: E402
import test_play as T                                      # noqa: E402

RECORD = 0x09500000


class Ctx(T.Ctx):
    """The toy game's own soldier: the grade of his knife class, his combat step."""

    def __init__(self, grade=3, step=3):
        super().__init__()
        self.grade, self.step = grade, step

    def read(self, a, n):
        if a == 0x09000000 + status.GRADES[False]:
            return struct.pack('<I', RECORD)
        if a == RECORD + 0x46:
            return bytes([self.grade])
        if a == 0x09000000 + status.STEP[False]:
            return bytes([self.step])
        return super().read(a, n)


class Arms(T.World):
    """RE's course of a throw: SQUARE held with empty hands within 0.6 m, he is held after 9 ticks, lies after 48, is up 3.3 s
    after the hold (m23, in a match; with nobody at the pad 6.5 s)."""

    acts = (0xBA, 0xB8, 0xB9)

    def __init__(self, d, holds=True):
        super().__init__(enemy=(0, 0, d), rc=False)
        self.en['life'], self.holds, self.gun, self.sq, self.circle, self.t0 = 10 ** 6, holds, True, 0, False, None

    def step(self, pad):
        held = set(pad.held)
        c = 'circle' in held
        if self.circle and not c:
            self.gun = not self.gun                          # Insert/Eject: a tap puts it away or takes it out
        self.circle = c
        d = math.dist(self.me['pos'], self.en['pos'])
        self.sq = self.sq + 1 if 'square' in held and not self.gun and d <= 600 else 0
        if self.sq == 9 and self.holds and self.t0 is None:
            self.t0 = self.tick
        k = None if self.t0 is None else self.tick - self.t0
        self.me['act'] = self.acts[0] if k is not None and k < 39 else 0x29
        self.en['act'] = self.acts[1] if k is not None and k < 39 else 0x3C if k is not None and k < 66 else 0x29
        pad.held = held - {'square'} if not self.gun else held
        if self.me['act'] == self.acts[0]:
            pad.stick(0.0, 0.0)
        super().step(pad)
        pad.held = held


def play(d=600.0, level=10, ticks=160, holds=True, grade=3, step=3, others=None, acts=None, caught=None):
    random.seed(2)
    w = Arms(d, holds)
    b = T._toy_brain(w, level=level)
    b.stick.hand = -1.0                                      # (the toy's right is +X; in play the first steps teach it)
    b.moves_on = False                                       # (the throw and the wall at the muzzle are the same on the move)
    if acts:
        w.acts = acts
        b._throw_acts, b._stun_acts = lambda: MB.THROW_ACTS[True], lambda: b.STUN_ACTS_CLASSIC
    ctx, ev, pads, kinds, b.knife_grade = Ctx(grade, step), [], [], [], grade
    b._weapon = lambda c, m: setattr(b, 'weapon', (0x0A, 30, 120) if w.gun else (0, 0, 0))
    for t in range(ticks):
        w.secs -= t % 20 == 0
        if caught and caught[0] <= t < caught[1]:
            w.me['act'] = w.acts[1]
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        for c in b.perc.contacts.values() if t == 0 else ():
            c.first_seen -= 20
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        pads.append(set(ctx.pad.held))
        w.step(ctx.pad)
        ev += [dict(e, t=t) for e in b.pending_events]
        b.pending_events = []
        if b.fight and (not kinds or kinds[-1] != b.fight.kind):
            kinds.append(b.fight.kind)
    return b, w, ev, pads, kinds


def names(ev):
    return [e['kind'] for e in ev]


def test_the_throw_and_the_head_of_the_lying_man():
    b, w, ev, pads, kinds = play()
    k = names(ev)
    assert 'throw_start' in k and 'throw_holds' in k and 'thrown' in k, k
    i = next(e['t'] for e in ev if e['kind'] == 'throw_holds')
    assert i <= 40, i
    assert w.gun and 'FPVAIM' in kinds[kinds.index('THROW'):], kinds
    shot = [e['t'] for e in ev if e['kind'] == 'shot']
    assert shot and shot[0] < w.t0 + 66 + 12, (shot, w.t0)   # while he lies or as he comes up
    assert next(e['dist'] for e in ev if e['kind'] == 'shot') < 1500        # he stayed
    assert not any('ltrigger' in p or 'rtrigger' in p for p in pads[i - 8:i])


def test_no_throw_without_the_grade_or_the_level():
    for kw in (dict(grade=1), dict(level=5)):
        assert 'throw_start' not in names(play(**kw)[2]), kw


def test_a_grab_that_does_not_hold_ends_with_the_gun_in_hand():
    b, w, ev, pads, kinds = play(holds=False)
    assert 'throw_off' in names(ev) and 'thrown' not in names(ev)
    assert w.gun and any('square' in p for p in pads[-20:]) and kinds[-1] in ('STRAFF', 'LOCKFIRE')


def test_the_yield_of_the_trigger_is_in_the_record():
    b, w, ev, pads, kinds = play(d=1400.0, level=10, ticks=60)
    y = b.fight.yield_
    assert y[0] > 40 and y[1] >= 0.9 * y[0], y


def test_with_a_wall_at_the_muzzle_he_steps_aside():
    b, w, ev, pads, kinds = play(d=1400.0, level=10, ticks=60, step=7)
    assert b.fight.yield_[3] > 10 and abs(w.me['pos'][0]) > 500, (b.fight.yield_, w.me['pos'])


def test_on_a_lying_man_the_trigger_stays_down_until_he_is_up():
    b, w, ev, pads, kinds = play()
    shot = next(e['t'] for e in ev if e['kind'] == 'shot')
    up = w.t0 + 66
    assert sum('square' in p for p in pads[shot:up]) >= 0.8 * (up - shot) > 5, (shot, up, ['square' in p for p in pads[shot:up + 12]])


def test_after_the_throw_he_shoots_with_the_gun_he_has():
    # m25: the stall watch ended the fight as the gun came to hand, and the lying man made him change to the SAA
    random.seed(2)
    w = Arms(600.0)
    b = T._toy_brain(w, level=10)
    b.stick.hand = -1.0
    ctx, ev, b.knife_grade = Ctx(3, 3), [], 3
    b.loadout = [(0, 0x0A, 6, 30, 120), (2, 0x05, 2, 6, 24)]
    b._weapon = lambda c, m: setattr(b, 'weapon', (0x0A, 30, 120) if w.gun else (0, 0, 0))
    for t in range(200):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        for c in b.perc.contacts.values() if t == 0 else ():
            c.first_seen -= 20
        if b.fight and b.fight.phase in ('reach', 'grab', 'throwing') and hasattr(b.fight, 'last_shot'):
            b.fight.last_shot = min(b.fight.last_shot, b.ticks - 130)       # the throw came late in a fight without a shot
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += [dict(e, t=t) for e in b.pending_events]
        b.pending_events = []
        if any(e['kind'] == 'shot' for e in ev):
            break
    k = names(ev)
    assert 'thrown' in k and 'shot' in k and 'fight_stall' not in k and 'select_weapon' not in k, k


def test_the_throw_on_mpo_classic_by_its_own_action_numbers():
    assert MB.THROW_ACTS[True] == (0xB4, 0xB2, 0xB3)
    k = names(play(acts=(0xB4, 0xB2, 0xB3))[2])
    assert 'throw_holds' in k and 'thrown' in k and 'throw_off' not in k, k


def test_who_is_grabbed_himself_presses_nothing_and_takes_the_gun_again():
    b, w, ev, pads, kinds = play(holds=False, caught=(6, 40))
    off = [e for e in ev if e['kind'] == 'throw_off']
    assert off and off[0]['why'] == 'thrown himself' and off[0]['t'] >= 40, off
    assert not any(pads[t] for t in range(9, 39)), pads[6:40]


def test_no_throw_at_a_man_who_runs_off():
    b, w, *_ = play(d=500.0, ticks=1)
    f, me = b.fight or MB.Fight('STRAFF', b.perc.contacts[1], b.ticks), w.snap().me
    f.knows, c = True, b.perc.contacts[1]
    ux, uz = (c.pos[0] - me.pos[0]) / 500.0, (c.pos[2] - me.pos[2]) / 500.0
    b.equip, c.vel = None, (0.0, 0.0, 0.0)
    assert b._throw_pays(me, f, c, 500.0)
    c.vel = (1500.0 * ux, 0.0, 1500.0 * uz)
    assert not b._throw_pays(me, f, c, 500.0)
    c.vel = (-1500.0 * ux, 0.0, -1500.0 * uz)                 # he comes nearer
    assert b._throw_pays(me, f, c, 500.0)


def test_bare_hands_strike_a_man_who_stands_there():
    # s8d_ranked_target: no gun in the unit, the man 0.76 m away and not moving; he ran round him and lost him
    from test_cqc import Blades
    for at in ((0, 0, 760), (500, 0, 560), (-600, 0, 300), (300, 0, -650)):
        random.seed(4)
        w = Blades(0, life=10 ** 6)
        w.en['pos'] = [float(v) for v in at]
        b = T._toy_brain(w, level=10)
        b.stick.hand = -1.0
        b._weapon = lambda c, m: setattr(b, 'weapon', (0, 0, 0))
        b.loadout, b.weapon, b.weapon_tick, b.knife_grade = [], (0, 0, 0), 1, 3
        ctx = Ctx(3, 3)
        for t in range(80):
            s = w.snap()
            b.ticks += 1
            b.snap = s
            held, st = b._play(ctx, s)
            for c in b.perc.contacts.values() if t == 0 else ():
                c.first_seen -= 20
            ctx.pad.release()
            ctx.pad.hold(*b.taps.apply(set(held)))
            ctx.pad.stick(*st)
            w.step(ctx.pad)
            b.pending_events = []
        assert len(w.blows) >= 3 and w.blows[0] < 60, (at, w.blows, w.me['pos'], b.fight and b.fight.kind)


def test_no_throw_with_less_than_half_of_his_life():
    b, w, *_ = play(d=500.0, ticks=1)
    me, c = w.snap().me, b.perc.contacts[1]
    f = b.fight or MB.Fight('STRAFF', c, b.ticks)
    f.knows, b.equip, c.vel = True, None, (0.0, 0.0, 0.0)
    me.life, me.life_max = 200, 250
    assert b._throw_pays(me, f, c, 500.0)
    me.life = 103
    assert not b._throw_pays(me, f, c, 500.0)
