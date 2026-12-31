# SPDX-License-Identifier: GPL-2.0-or-later
"""The salute and the pose at a round's end (brain/gestures.py) against a toy soldier who follows the game's rules: the bar opens a moment after
SELECT and only for a standing man, R counts as a salute only when it is pressed anew with the bar open (else it is the first person), after
the round's end the bar stays shut and SQUARE plays a motion that the game draws.   python3 -B -m pytest brain/tests/test_gestures.py"""
import math
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import gestures as GE               # noqa: E402
from brain import social as S                  # noqa: E402
from test_social import MemCtx, brain          # noqa: E402

BAR = 0x09100000


class Soldier:
    def __init__(self, b, s, ctx, draws=(), lose_r=0, slow=3, lag=0):
        self.b, self.s, self.ctx, self.draws, self.lose_r, self.slow = b, s, ctx, list(draws), lose_r, slow
        self.prev, self.open_n, self.n, self.down = frozenset(), 0, 0, []
        self.late = [(set(), (0.0, 0.0))] * lag                          # he answers the pad so many ticks late
        gv = 0x08A00000
        ctx.put(b.layout.a['gv'], struct.pack('<I', gv))
        ctx.put(gv + 0x2AF4, struct.pack('<I', 0x1F))
        b.squadbar._find = lambda c: BAR
        ctx.put(BAR + 0xDE0, struct.pack('<17I', *([0] * 17)))
        s.me.act, s.me.stance = 1, 'stand'
        self.show(0)

    def show(self, state):
        self.ctx.put(BAR + 0x44, struct.pack('<I', state))
        self.state = state

    def tick(self, r):
        held, st = r if r else (set(), (0.0, 0.0))
        if self.late:
            self.late.append((held, st))
            held, st = self.late.pop(0)
        held, me = frozenset(held), self.s.me
        new, self.prev = held - self.prev, held
        self.down += sorted(new)
        self.n = max(0, self.n - 1)
        over = self.s.room.phase in (3, 4)
        if math.hypot(*st) > 0.4 and me.act in (1, 6):
            me.act, me.facing = 6, (-st[0], 0.0, st[1])                 # (the toy camera looks along +z, right is -x)
            return
        if me.act == 6:
            me.act = 1
        self.open_n = self.open_n + 1 if 'select' in held and me.act in (1,) + GE.SALUTING and not over else 0
        self.show(1 if self.open_n >= self.slow else 0)
        if 'rtrigger' in new and me.act == 1:
            if self.state == 1 and not self.lose_r:
                me.act, self.n = GE.SALUTE_UP, 7
            else:
                self.lose_r, me.view = max(0, self.lose_r - 1), me.t.view_fpv
        if 'rtrigger' not in held:
            me.view = 0
        if me.act in GE.SALUTING and not {'select', 'rtrigger'} <= held:
            me.act, self.n = GE.SALUTE_DOWN, 14
        elif me.act == GE.SALUTE_UP and not self.n:
            me.act = GE.SALUTE_HELD
        elif me.act == GE.SALUTE_DOWN and not self.n:
            me.act = 1
        if over and 'square' in new and me.act == 1 and self.draws:
            me.act, self.n = self.b.social._motion_act(self.draws.pop(0)), 60
        elif self.b.social._motion_of(me.act) is not None and not self.n:
            me.act = 1


def team(level=9, him=(4000.0, 1030.0, 0.0), **kw):
    b, w, s = brain(level=level, rule=1, team_of={0: 0, 1: 0})
    b.stick.samples[1.0][2] = 99
    b.hit_tick, b.fight = -10 ** 6, None
    ctx = MemCtx()
    b.snap = s
    ally = s.works[1]
    ally.pos, ally.act = him, 1
    b.social.gest.sees = lambda snap, me, x: True
    b._is_real = lambda n: False
    return b, s, ctx, ally, Soldier(b, s, ctx, **kw)


def play(b, s, ctx, man, ticks, each=None):
    for t in range(ticks):
        b.ticks += 1
        if each:
            each(t)
        b.social.tick(ctx, s)
        r = b.social.step(ctx, s, s.me) if b.social.proc else b.social.want(ctx, s, s.me)
        man.tick(r)
    ev, b.pending_events = b.pending_events, []
    return ev


def kinds(ev, k):
    return [e for e in ev if e['kind'] == k]


@pytest.mark.parametrize('level,lag', ((1, 0), (5, 3), (10, 5), (1, 5)))
def test_a_salute_is_answered_facing_him_as_long_as_his(level, lag):
    b, s, ctx, ally, man = team(level, lag=lag)
    s.me.facing = (-1.0, 0.0, 0.2)                                      # he stands behind the doll
    ev = play(b, s, ctx, man, 300, lambda t: setattr(ally, 'act', GE.SALUTE_HELD if 20 <= t < 140 else 1))
    d = kinds(ev, 'social_salute_done')
    assert len(d) == 1 and d[0]['mirror'] and d[0]['after_s'] <= 2.4 and d[0]['rise_s'] <= 2.0 and d[0]['off_deg'] <= 20, ev
    assert 0.2 <= 6.0 - d[0]['held_s'] - d[0]['after_s'] + 1.0 <= 1.2, d      # his 6 s: down half a second after his
    assert not kinds(ev, 'social_not_now')


def test_r_counts_only_with_the_bar_open():
    # c1a_d2: R pressed before the bar was open was the first person, and held on it stayed that for 2.5 s
    for lose, slow in ((0, 9), (1, 3), (2, 3)):
        b, s, ctx, ally, man = team(lose_r=lose, slow=slow)
        ev = play(b, s, ctx, man, 200, lambda t: setattr(ally, 'act', GE.SALUTE_HELD if t < 150 else 1))
        d = kinds(ev, 'social_salute_done')
        assert d and d[0]['tries'] == lose + 1 and man.down.count('rtrigger') == lose + 1, (lose, slow, ev)


def test_a_crouched_man_stands_up_first():
    # bc_gest1: he had crawled, crouched when the answer began, and no bar opened for a crouched man
    b, s, ctx, ally, man = team()
    s.me.act = S.CROUCHED

    def each(t):
        ally.act = GE.SALUTE_HELD if t < 100 else 1
        if s.me.act == S.CROUCHED and 'cross' in man.down:
            s.me.act = 1
    ev = play(b, s, ctx, man, 160, each)
    assert kinds(ev, 'social_salute_done') and man.down.count('cross') == 1, (man.down, ev)


def test_no_answer_in_danger_and_one_line_about_it():
    for why, make in (('an enemy near', lambda b, s: b.perc.contacts.update({7: type('C', (), dict(
                          id=7, dead=False, pos=(9000.0, 1030.0, 0.0), tick=10 ** 9, seen=True, down=False))()})),
                      ('under fire', lambda b, s: setattr(b, 'hit_tick', b.ticks)),
                      ('badly hurt', lambda b, s: setattr(s.me, 'life', 10)),
                      ('carrying the Kerotan', lambda b, s: setattr(b, 'cap_state', 'carry'))):
        b, s, ctx, ally, man = team()

        def each(t):
            make(b, s)
            ally.act = GE.SALUTE_HELD if t < 80 else 1
        ev = play(b, s, ctx, man, 100, each)
        n = kinds(ev, 'social_not_now')
        assert len(n) == 1 and n[0]['why'] == why and not kinds(ev, 'social_salute') and 'rtrigger' not in man.down, (why, ev)


def test_the_teammates_own_steps_are_no_danger():
    # bc_gestc: the noise of the man who saluted counted as an enemy near, four times
    b, s, ctx, ally, man = team()

    def each(t):
        ally.act = GE.SALUTE_HELD if t < 100 else 1
        b.perc.contacts[-3] = type('C', (), dict(id=-3, dead=False, pos=(5500.0, 1030.0, 900.0), tick=b.ticks, seen=False, down=False))()
    ev = play(b, s, ctx, man, 160, each)
    assert kinds(ev, 'social_salute_done') and not kinds(ev, 'social_not_now'), ev


def test_an_enemy_ends_the_answer():
    b, s, ctx, ally, man = team()

    def each(t):
        ally.act = GE.SALUTE_HELD
        if t == 80:
            b.perc.contacts[7] = type('C', (), dict(id=7, dead=False, pos=(9000.0, 1030.0, 0.0), tick=b.ticks, seen=True, down=False))()
    ev = play(b, s, ctx, man, 110, each)
    d = kinds(ev, 'social_salute_done')
    assert d and d[0]['why'] == 'an enemy near' and b.social.proc is None, ev


def test_the_greeting_that_is_not_made_leaves_the_answer_free():
    # cap4_A_h: the dice said no greeting, and his salute found the ear closed for 20 s
    b, s, ctx, ally, man = team()
    b._is_real = lambda n: True
    b.rng.random = lambda: 0.9
    ev = play(b, s, ctx, man, 160, lambda t: setattr(ally, 'act', GE.SALUTE_HELD if 30 <= t < 100 else 1))
    assert len(kinds(ev, 'social_salute_done')) == 1, ev


def test_two_dolls_do_not_answer_each_other_for_ever():
    b, s, ctx, ally, man = team()
    b.social._schedule('salute', 0, life=100, who=1, why='greet')
    # he answers 1 s after the doll's and holds it 1 s longer
    up = {}

    def each(t):
        if s.me.act == GE.SALUTE_HELD:
            up.setdefault('t', t)
        ally.act = GE.SALUTE_HELD if up and up['t'] + 20 < t < up['t'] + 70 else 1
    ev = play(b, s, ctx, man, 300, each)
    assert len(kinds(ev, 'social_salute')) == 1, ev


def over(draws, won=True, **kw):
    b, s, ctx, ally, man = team(draws=draws, **kw)
    s.room.phase = 4
    b._round_won = lambda snap: won
    b.rng.random = lambda: 0.0
    b.social.chat.pool = lambda k: {'win': (S.M_VICTORY,), 'lose': (S.M_DEFEAT,)}[k]
    b.social.end_of_round()
    b.social.queue = [q for q in b.social.queue if q['kind'] == 'pose']
    return b, s, ctx, man


def test_the_pose_is_drawn_and_pressed_again_until_it_fits():
    for won, draws, got in ((True, [S.M_VICTORY, 0], [S.M_VICTORY]), (False, [0, S.M_DEFEAT, 1], [0, S.M_DEFEAT]), (True, [0, 1, 2, 3], [0, 1, 2])):
        b, s, ctx, man = over(draws, won)
        ev = play(b, s, ctx, man, 400)
        d = kinds(ev, 'social_emote_done')
        assert len(d) == 1 and d[0]['got'] == got and d[0]['fits'] == (got[-1] in (S.M_VICTORY, S.M_DEFEAT)), ev
        assert man.down.count('square') == len(got) and 'select' not in man.down and 'rtrigger' not in man.down, man.down


def test_no_pose_from_the_game_is_told():
    b, s, ctx, man = over([])
    ev = play(b, s, ctx, man, 300)
    f = kinds(ev, 'social_emote_failed')
    assert f and f[0]['why'] == 'the game took no button' and man.down.count('square') == 4 and b.social.proc is None, ev


def test_the_next_round_ends_it():
    b, s, ctx, man = over([0, 1])
    play(b, s, ctx, man, 40)
    s.room.phase = 2
    ev = play(b, s, ctx, man, 3)
    assert kinds(ev, 'social_emote_done')[0]['why'] == 'the next round' and b.social.proc is None


def test_the_stand_in_salutes_the_teammate_who_faces_him():
    b, s, ctx, ally, man = team()
    b.social.gest.mate_name = 'P0'
    ally.facing, s.me.facing = (-1.0, 0.0, 0.0), (1.0, 0.0, 0.0)
    ev = play(b, s, ctx, man, 700)
    d = kinds(ev, 'social_salute_done')
    assert b.roam_only and 2 <= len(d) <= 4 and all(4.0 <= e['held_s'] <= 4.2 and not e['mirror'] for e in d), ev


def test_the_lying_test_ends():
    b, s, ctx, ally, man = team()
    b.social.lie.name, b.social.lie.done, b.play_ticks = 'P0', False, 100
    ev = play(b, s, ctx, man, 800)
    rows = [r for e in kinds(ev, 'lie') for r in e['rows']]
    assert b.social.lie.done and len({r[1] for r in rows}) == 16 and len(rows) == 16 * 42 and kinds(ev, 'lie_end'), len(rows)
