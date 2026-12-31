# SPDX-License-Identifier: GPL-2.0-or-later
"""He keeps moving (brain/moves.py): never longer on the spot before an enemy than his level's `still` and three rounds; a move after every aim;
strafing near too; a loading in cover or on the move. And a duel against a man who plays as Snake did on 23/12: steps to the side all the time,
one aimed round at the head of whoever stands."""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

import test_play as T                          # noqa: E402
from brain import moves                        # noqa: E402
from brain.levels import skill_at              # noqa: E402

STEP = 125.0               # units a tick: his side steps, 2.5 m/s


class World(T.World):
    """With the lock a man steps at 2.5 m a second; without it he runs."""

    def step(self, pad):
        was = list(self.me['pos'])
        super().step(pad)
        if self.lock:
            self.me['pos'] = [a + (b - a) * STEP / 190.0 for a, b in zip(was, self.me['pos'])]


def play(d, level=10, ticks=600, seed=1, on=True, foe_steps=True, mag=None):
    """(brain, events, longest time on the spot in a fight in ticks, share of the fight's ticks on the move)"""
    random.seed(seed)
    w = World(enemy=(0, 0, d), rc=False)
    w.en['life'], w.en['yaw'] = 10 ** 9, math.pi
    b = T._toy_brain(w, level=level)
    b.rng, b.moves_on = random.Random(seed), on
    ctx, ev, still, worst, go, n, anchor = T.Ctx(), [], 0, 0, 0, 0, None
    side, until, rng = 1, 0, random.Random(seed + 7)
    for t in range(ticks):
        w.secs -= t % 20 == 0
        if t >= until:
            side, until = rng.choice((-1, 1)), t + rng.randint(8, 24)
        if foe_steps and abs(w.en['pos'][0] + side * STEP - w.me['pos'][0]) < 4000:
            w.en['pos'][0] += side * STEP
        s = w.snap()
        b.ticks += 1
        b.snap = s
        if mag:
            mag(b, t)
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        for c in b.perc.contacts.values() if t == 0 else ():
            c.first_seen -= 20
        was = tuple(w.me['pos'])
        w.step(ctx.pad)
        ev += [dict(e, t=t) for e in b.pending_events]
        b.pending_events = []
        if b.fight is not None:
            n += 1
            go += math.dist(was, w.me['pos']) > 40
            if anchor is None or math.dist(anchor[1], w.me['pos']) > 300:
                anchor = (t, tuple(w.me['pos']))
            worst = max(worst, t - anchor[0])
        else:
            anchor = None
    return b, ev, worst, go / max(1, n)


def test_no_stance_longer_than_a_second_and_a_half():
    for d in (2500.0, 6000.0, 12000.0):
        for seed in range(4):
            _, ev, worst, go = play(d, seed=seed)
            assert worst <= 42, (d, seed, worst, [(e['t'], e['kind'], e.get('why')) for e in ev][-12:])
            assert go >= 0.2, (d, seed, go)
            assert [e for e in ev if e['kind'] == 'shot'], (d, seed)


def test_the_levels():
    s = [skill_at(lv).still for lv in range(1, 11)]
    assert s[:3] == [0, 0, 0] and all(a > b > 0 for a, b in zip(s[3:], s[4:])), s
    assert skill_at(3.4).still == 0 and skill_at(9.6).still == 18
    _, ev, worst, _ = play(9000.0, level=2)
    assert not [e for e in ev if e['kind'] == 'moves']                      # a beginner stands
    _, ev, _, _ = play(9000.0, on=False)
    assert not [e for e in ev if e['kind'] == 'moves']


def test_three_rounds_and_off_again():
    _, ev, _, _ = play(9000.0, ticks=900)
    shots, off = [e['t'] for e in ev if e['kind'] == 'shot'], [e for e in ev if e['kind'] == 'moves' and e['why'] == 'shot']
    assert len(shots) >= 5 and len(off) >= len(shots) - 1
    for t in shots[:-1]:
        nxt = next(e['t'] for e in off if e['t'] > t)
        assert nxt - t <= (moves.MORE_ROUNDS if next(e for e in ev if e['kind'] == 'shot' and e['t'] == t)['dist'] < moves.MORE_NEAR + 1500 else moves.THREE_ROUNDS) + 2, (t, nxt)
    assert {bool(e['run']) for e in ev if e['kind'] == 'moves'} == {True, False}      # steps with the lock, and runs


def test_near_he_moves_too():
    r = [play(2000.0, ticks=300, seed=k)[2:] for k in range(4)]
    assert all(go >= 0.18 and worst <= 46 for worst, go in r), r


def test_he_does_not_load_before_the_man_s_eyes():
    def empty(b, t):
        b.weapon_tick = 10 ** 9
        b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0, 0, 0, 0), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
        b.weapon = (0x0A, 0 if 40 <= t < 90 else 30, 120)
    b, ev, worst, go = play(8000.0, ticks=120, mag=empty)
    k = [e for e in ev if e['kind'] == 'loads']
    assert k and k[0]['where'] == 'on the move', [e['kind'] for e in ev]   # (the toy has no cover)
    assert not [e for e in ev if e['kind'] == 'shot' and 41 < e['t'] < 90]
    assert worst <= 34, worst


def test_he_loads_behind_a_cover_when_there_is_one():
    at = (-3500.0, 0.0, 1500.0)

    def empty(b, t):
        b.weapon_tick = 10 ** 9
        b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0, 0, 0, 0), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
        b.weapon = (0x0A, 0 if 30 <= t < 100 else 30, 120)
        b._cover_from = lambda me, c, most: list(at) + [0.0, 1.0, 0, 'low']
    b, ev, worst, go = play(4000.0, ticks=100, mag=empty)                  # (within 5 m, where a fight that ended would begin again every tick)
    k = [e for e in ev if e['kind'] == 'loads']
    assert len(k) == 1 and k[0]['where'] == 'cover' and b.goal_why == 'cover', k
    assert math.dist(b.snap.me.feet, at) < 900, b.snap.me.feet
    assert not [e for e in ev if e['kind'] == 'shot' and 31 < e['t'] < 100]


def test_it_says_nothing_new_of_a_wall_he_cannot_pass():
    # no room on any side: he aims where he stands, without an error
    random.seed(3)
    w = World(enemy=(0, 0, 9000), rc=False)
    w.en['life'], w.en['yaw'] = 10 ** 9, math.pi
    b = T._toy_brain(w, level=10)
    b._room = lambda *a: False
    ctx, ev = T.Ctx(), []
    for t in range(300):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    assert [e for e in ev if e['kind'] == 'shot']


def snake(level, on, n=30, most=900):
    """Duels against him: he looks for 0.5 s, then presses; the round finds the head of one who has stayed within 0.45 m for the last 0.35 s, and one
    in five of the others; the next press after 0.9 s. The doll needs two rounds on the head [Virtual Range, WEAPONS.md] within 110 of where he
    is when they leave. -> the doll's wins"""
    wins = 0
    for seed in range(n):
        rng = random.Random(seed * 31 + 5)
        random.seed(seed)
        d = rng.uniform(4000, 13000)
        w = World(enemy=(0, 0, d), rc=False)
        w.en['life'], w.en['yaw'] = 10 ** 9, math.pi
        b = T._toy_brain(w, level=level)
        b.rng, b.moves_on = random.Random(seed), on
        ctx, side, until, trail, press, heads, q = T.Ctx(), 1, 0, [], rng.randint(22, 38), 0, []
        cool = 0
        for t in range(most):
            if t >= until:
                side, until = rng.choice((-1, 1)), t + rng.randint(8, 24)
            if abs(w.en['pos'][0] + side * STEP - w.me['pos'][0]) < 4000:
                w.en['pos'][0] += side * STEP
            s = w.snap()
            b.ticks += 1
            b.snap = s
            held, st = b._play(ctx, s)
            held = b.taps.apply(set(held))
            ctx.pad.release()
            ctx.pad.hold(*(held - {'square'}))
            ctx.pad.stick(*st)
            w.step(ctx.pad)
            b.pending_events = []
            trail.append(tuple(w.me['pos']))
            cool -= 1
            if 'square' in held and w.me['fpv'] and cool <= 0:
                cool = 4
                q.append(t + 3)
            if q and q[0] <= t:
                q.pop(0)
                m, e = w.me, w.en['pos']
                eye = (m['pos'][0], m['pos'][1] + 1614, m['pos'][2])
                f = (math.sin(m['yaw']) * math.cos(m['pitch']), math.sin(m['pitch']), math.cos(m['yaw']) * math.cos(m['pitch']))
                v = (e[0] - eye[0], e[1] + 1640 - eye[1], e[2] - eye[2])
                k = sum(a * c for a, c in zip(v, f))
                heads += k > 0 and math.dist(v, [k * a for a in f]) <= 110
            if heads >= 2:
                wins += 1
                break
            if t == press:
                stood = len(trail) > 7 and math.dist(trail[-1], trail[-8]) < 450
                if rng.random() < (0.85 if stood else 0.2):
                    break
                press = t + rng.randint(18, 26)
    return wins


def test_against_a_man_who_plays_like_snake():
    # (23/12: the program he played won 11 of 60 of these at level 10, 4 at 8)
    wins = [snake(lv, True, 60) for lv in (10, 8, 6)]
    assert wins[0] + wins[1] >= 22 and min(wins[:2]) > 2 * wins[2], wins
