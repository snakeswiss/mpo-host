# SPDX-License-Identifier: GPL-2.0-or-later
"""Close combat without a gun, by RE's two-player run of 22/12 (brain/knives.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
import test_play as T                          # noqa: E402


class Blades(T.World):
    """RE's knives: with L held (survival knife) or without (SP knife) a short press is a thrust, 56 LIFE by the grade, one of 7 ticks the strong stab,
    128 LIFE; the SP knife with L is thrown; else a blow, no LIFE, the third in a row knocks him down for 70 ticks. Nothing hits a man who lies or is
    not faced, and L does not turn anybody. He runs away at `run` a tick."""

    def __init__(self, weapon, d=4000.0, run=0.0, life=230, grade=2):
        super().__init__(enemy=(0, 0, d), rc=False)
        self.weapon, self.run, self.sq, self.free, self.hits, self.blows, self.thrown, self.l_n = weapon, run, 0, 0, [], [], [], 0
        self.en['life'], self.grade, self.row, self.lies, self.wasted, self.knives, self.act = life, grade, 0, 0, [], 10, 0x29

    def _press_l(self, pad):
        self.lock = False

    def hit(self, reach):
        m, e = self.me, self.en['pos']
        a = T.math.atan2(e[0] - m['pos'][0], e[2] - m['pos'][2])
        off = abs((a - m['yaw'] + T.math.pi) % (2 * T.math.pi) - T.math.pi)
        ok = T.math.dist(m['pos'], e) <= reach and off < T.math.radians(30) and self.tick >= self.lies and self.en['life'] > 0
        if not ok:
            self.wasted.append((self.tick, round(T.math.dist(m['pos'], e)), round(T.math.degrees(off)), self.tick < self.lies))
        return ok

    def step(self, pad):
        held = set(pad.held)
        self.l_n = self.l_n + 1 if 'ltrigger' in held else 0
        n, self.sq = self.sq, self.sq + 1 if 'square' in held else 0
        tap, strong, with_l = bool(n and not self.sq and n < 6), self.sq == 7, self.l_n >= 2
        if (tap or strong) and self.tick >= self.free and self.en['life'] > 0:
            speed = (0.5, 0.6, 0.8, 1.0, 1.2, 1.2)[self.grade]
            self.row = self.row + 1 if tap and self.tick - self.free <= 6 else 1
            if self.weapon == 0x02 and with_l:
                self.free, self.knives = self.tick + 24, self.knives - 1
                self.thrown.append(self.tick)
                self.en['life'] -= 56 * self.hit(6000)
            elif self.weapon in (0x01, 0x02) and with_l == (self.weapon == 0x01):
                self.free = self.tick + (round(21.6 / speed) - 1 if strong else 3)
                if self.hit(1390 if strong else 1220):
                    self.hits.append(self.tick)
                    self.en['life'] -= 128 if strong else int(56 * (0.3, 0.6, 1, 1.5, 1.6, 1.7)[self.grade] * (1.5 if self.row >= 3 else 1))
            else:
                self.free = self.tick + 3
                if self.hit(1190):
                    self.blows.append(self.tick)
            if self.row >= 3 and tap:
                self.lies, self.row = self.tick + 70, 0
        self.en['act'] = T.G.ACT_DEAD if self.en['life'] <= 0 else 0x3C if self.tick < self.lies else self.act
        self.en['pos'][2] += self.run
        pad.held = held - {'square'}
        super().step(pad)
        pad.held = held


def fight(w, loadout, ticks, level=6):
    b, ctx, ev = T._toy_brain(w, level=level), T.Ctx(), []
    b.stick.hand, b.knife_grade = -1.0, w.grade
    b.loadout, b.weapon, b.weapon_tick = loadout, (w.weapon, 1, 1), 10 ** 9
    log = b.event
    b.event = lambda *a, **kw: (ev.append((w.tick, a[0], kw)), log(*a, **kw))
    b._weapon = lambda c, m: setattr(b, 'weapon', (w.weapon, 1, w.knives))
    for _ in range(ticks):
        b.weapon = (w.weapon, 1, w.knives)
        s = w.snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
    return b, ev


def test_the_knives_kill_a_man_who_stands_and_one_who_walks_away():
    for weapon in (0x01, 0x02):
        for grade in range(6):
            for run in (0.0, 60.0):                                                  # (he looks away in both)
                w = Blades(weapon, run=run, grade=grade)
                fight(w, [(0, weapon, 0, 1, 10), (1, 0, 0, 0, 0), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)], 240)
                assert w.hits and not w.blows and len(w.wasted) <= 1, (weapon, grade, run, w.blows, w.wasted)      # in reach, faced, never at a man who lies
                if grade >= 3 or not run:                                            # thrusts, or the strong stab: within a second or two and a half
                    assert w.en['life'] <= 0 and w.hits[-1] - w.hits[0] <= (22 if grade >= 3 else 60), (weapon, grade, run, w.en, w.hits)
                elif grade == 2:                                                     # 56, 56, 84 and down, up again and the rest
                    assert w.en['life'] <= 0, (weapon, grade, w.hits)


def test_the_sp_knife_is_thrown_at_one_who_stands_4_m_off_and_three_are_kept():
    w = Blades(0x02, d=6000.0, grade=2)
    b, ev = fight(w, [(0, 0x02, 0, 1, 10)], 200)
    assert w.thrown and w.thrown[0] < w.hits[0] and [e for e in ev if e[1] == 'knife_throw'], (w.thrown, w.hits)
    w = Blades(0x02, d=6000.0, grade=2)
    w.knives = 3
    fight(w, [(0, 0x02, 0, 1, 3)], 200)
    assert not w.thrown and w.en['life'] <= 0


def test_the_strong_stab_only_at_one_who_stands_and_looks_elsewhere():
    from brain import knives
    me = type('M', (), dict(pos=(0.0, 1030.0, 0.0)))()
    for classic in (False, True):
        b = type('B', (), dict(weapon=(0x01, 1, 1), layout=type('L', (), dict(t=type('T', (), dict(classic=classic)))), _looks_away=staticmethod(MB.MpoBrain._looks_away)))()
        for away, speed, want in ((True, 0.0, 'stab'), (False, 0.0, 'thrust'), (True, 2000.0, 'thrust')):
            c = type('C', (), dict(pos=(0.0, 1030.0, 1000.0), facing=(0.0, 0.0, 1.0 if away else -1.0), vel=(speed, 0.0, 0.0)))()
            got = []
            for b.knife_grade in range(6):
                got.append(knives.way(b, me, c))
            assert got == [want] * 3 + ['thrust' if not classic else want] * 3, (classic, away, speed, got)


def test_bare_hands_and_the_stun_knife_three_blows_then_he_waits_till_the_man_is_up():
    for weapon in (0, 0x26):
        w = Blades(weapon, life=10 ** 6)
        fight(w, [(0, weapon, 0, 1, 1)], 200)
        t = w.blows
        assert len(t) >= 6 and t[2] - t[0] <= 10 and not w.hits, (weapon, t)
        assert t[3] - t[2] >= 70 and not [x for x in w.wasted if x[3]], (weapon, t, w.wasted)     # nothing at a man who lies


def test_who_cannot_take_life_leaves_a_man_on_the_ground():
    for weapon, row, stays in ((0x26, (0, 0x26, 0, 1, 1), False), (0x03, (0, 0x03, 0, 7, 28), False), (0x01, (0, 0x01, 0, 1, 1), True)):
        w = Blades(weapon, d=3000.0, life=10 ** 6)
        w.act = w.en['act'] = MB.MpoBrain.STUN_ACTS[0]
        b, ev = fight(w, [row], 60)
        left = [e for e in ev if e[1] == 'left_lying']
        assert bool(left) != stays and (b.fight is not None) == stays, (weapon, left, b.fight and b.fight.kind)
        w.act = 0x29
        w.en['act'], w.me['pos'], w.me['yaw'] = 0x29, [0.0, 0.0, 0.0], 0.0        # up again, in sight: a fight again
        ctx = T.Ctx()
        for _ in range(40):
            b.ticks += 1
            b._play(ctx, w.snap())
            w.tick += 1
        assert b.fight is not None, weapon


def test_a_knife_comes_to_hand_when_no_gun_has_a_round_and_the_gun_when_it_has():
    w = Blades(0x0A)
    b = T._toy_brain(w, level=5)
    sel = []
    b._select = lambda slot, why: sel.append(slot)
    b.loadout, b.weapon, b.weapon_tick = [(0, 0x0A, 0, 0, 0), (1, 0x26, 0, 1, 1), (2, 0x01, 0, 1, 1), (3, 0, 0, 0, 0)], (0x0A, 0, 0), 1
    b._equip(w.snap(), w.snap().me)
    assert sel == [2], sel                                         # the knife that kills before the stun knife
    b.loadout[0], b.weapon, b.equip_tries = (0, 0x0A, 0, 30, 60), (0x01, 1, 1), 0
    b._equip(w.snap(), w.snap().me)
    assert sel == [2, 0], sel
