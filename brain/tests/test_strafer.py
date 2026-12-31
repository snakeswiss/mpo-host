# SPDX-License-Identifier: GPL-2.0-or-later
"""Sight to kill against a man who strafes, by level: the game's look (toylook.py), lock and damage values (WEAPONS.md), the round
three ticks after the press. The ladder must stay a ladder: the low levels slow, 10 a master."""
import math
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G                    # noqa: E402
import test_play as T                          # noqa: E402

AK, LIFE, HEAD_R, BODY_R, DELAY = 66.0, 250.0, 110.0, 250.0, 3


def lock_life(d):
    """LIFE a locked round takes at this distance, misses included."""
    return next((n for far, n in ((500, 4), (1000, 12), (2000, 16), (3500, 22), (5000, 16)) if d < far), 8)


class Duel(T.World):
    def __init__(self, d, seed, speed=150.0):
        super().__init__(enemy=(0, 0, d), rc=False)
        self.rng, self.en['life'], self.speed = random.Random(seed), LIFE, speed
        self.side, self.until, self.how, self.cool, self.q = 1, 0, None, 0, []

    def _miss(self, c):
        m = self.me
        eye = (m['pos'][0], m['pos'][1] + 1614, m['pos'][2])
        f = (math.sin(m['yaw']) * math.cos(m['pitch']), math.sin(m['pitch']), math.cos(m['yaw']) * math.cos(m['pitch']))
        v = [a - b for a, b in zip(c, eye)]
        t = sum(a * b for a, b in zip(v, f))
        return math.dist(v, [t * a for a in f]) if t > 0 else 1e9

    def step(self, pad):
        if self.tick >= self.until:
            self.side, self.until = self.rng.choice((-1, 1, 0, -1, 1)), self.tick + self.rng.randint(8, 30)
        life, held = self.en['life'], set(pad.held)
        pad.held = held - {'square'}               # (the toy's own gun hits always)
        super().step(pad)
        pad.held = held
        self.en['life'], e = life, self.en['pos']
        if abs(e[0] + self.side * self.speed - self.me['pos'][0]) < 4000:
            e[0] += self.side * self.speed
        self.cool -= 1
        if 'square' in held and self.cool <= 0:
            # ticks to the next round: 4 a second standing, 2.1 while the feet go; in first person 3 apart (RE's shot cycle)
            self.cool = 3 if self.me['fpv'] else 9 if math.hypot(*pad.st) > 0.1 else 5
            self.q.append(self.tick + DELAY)
        if self.q and self.q[0] <= self.tick:
            self.q.pop(0)
            if self.me['fpv']:
                if self._miss((e[0], e[1] + 1640, e[2])) <= HEAD_R:
                    self.en['life'], self.how = 0, 'head'
                elif min(self._miss((e[0], e[1] + h, e[2])) for h in (300, 700, 1100, 1400)) <= BODY_R:
                    self.en['life'] -= AK
            elif self.lock:
                self.en['life'] -= lock_life(math.dist(self.me['pos'], e))
        if self.en['life'] <= 0:
            self.en['act'], self.how = G.ACT_DEAD, self.how or 'body'


def seconds(level, d, n=14, most=400, speed=150.0):
    """(median seconds from sight to kill, share of headshots)"""
    r, heads = [], 0
    for seed in range(n):
        random.seed(seed)
        w = Duel(d, seed, speed)
        b = T._toy_brain(w, level=level)
        b.rng, b.nav.sniper, ctx = random.Random(seed), [], T.Ctx()
        for t in range(most):
            s = w.snap()
            b.ticks += 1
            b.snap = s
            held, st = b._play(ctx, s)
            ctx.pad.release()
            ctx.pad.hold(*b.taps.apply(set(held)))
            ctx.pad.stick(*st)
            w.step(ctx.pad)
            b.pending_events = []
            if w.how:
                break
        r.append((t + 1) / 20)
        heads += w.how == 'head'
    return statistics.median(r), heads / n


def test_the_ladder_against_a_strafing_man():
    s = {lv: seconds(lv, 12000.0) for lv in (1, 5, 10)}
    assert s[10][0] <= 4.0 and s[10][1] >= 0.8, s              # TERMINATOR: the head, though he turns about before the round leaves
    assert s[1][0] >= 10.0 and s[1][1] == 0.0, s               # TRAINING: never a headshot, time to answer
    assert s[1][0] > s[5][0] > s[10][0], s


def test_a_man_who_stands_gets_the_headshot():
    s = seconds(10, 12000.0, speed=0.0)
    assert 0.4 <= s[0] <= 0.8 and s[1] >= 0.9, s               # 0.25 s of it is a person's reaction


def test_the_head_again_when_there_is_room():
    # close combat with the lock; he runs off to 6 m: the headshot technique
    w = Duel(1500.0, 1, 0.0)
    b = T._toy_brain(w, level=10)
    b.nav.sniper, ctx, kinds = [], T.Ctx(), []
    for t in range(90):
        w.en['pos'][2] = 1500.0 if t < 30 else min(6000.0, 1500.0 + 190.0 * (t - 30))
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.en['life'] = 10 ** 6
        w.step(ctx.pad)
        if b.fight and (not kinds or kinds[-1][1] != b.fight.kind):
            kinds.append((t, b.fight.kind))
        w.how, w.en['act'], b.pending_events = None, 0x29, []
    assert kinds[0][1] == 'STRAFF' and [k for _, k in kinds[1:]] == ['QHS'], kinds
