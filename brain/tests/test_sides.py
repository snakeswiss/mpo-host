# SPDX-License-Identifier: GPL-2.0-or-later
"""The program's order to change sides (brain/sides.py): SUICIDE at a quiet moment in a VIRTUAL COMBAT team rule, the ordered row in the menu after it."""
import os
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_play as T  # noqa: E402


class Room:
    """A team rule with the doll on RED; a SUICIDE procedure ends with the team menu, which gives the ordered side when `gives`."""

    def __init__(self, rc=False, rule=1, team=0, gives=True, opens=True, near=False, offered=True):
        self.w = T.World(enemy=(9000, 0, 0) if near else (90000, 0, 0), wall=not near, rc=rc)
        self.b, self.rule, self.team, self.gives, self.opens = T._toy_brain(self.w), rule, team, gives, opens
        self.offered = offered
        self.phase, self.t_menu, self.suicides = 2, None, 0
        self.b.hit_tick = -999

    def snap(self):
        s = self.w.snap()
        s.rule, s.room.phase = self.rule, self.phase
        s.psets[0].team = self.team
        s.psets[1].team = 1
        return s

    def run(self, ticks, line=None):
        b = self.b
        for _ in range(ticks):
            b.ticks += 1
            s = b.snap = self.snap()
            if line:
                b.on_command(None, line)
                line = None
            b.sides.tick(s, s.me, T.Ctx())
            if b.room_proc and b.room_proc['kind'] == 'suicide' and self.t_menu is None:
                self.t_menu, self.suicides = b.ticks + 60, self.suicides + 1
            if self.t_menu and b.ticks == self.t_menu:
                b.room_proc, self.t_menu = None, None
                if self.opens:
                    b.teammenu.last = dict(t=b.ticks, want=b.sides.want if self.offered else self.team)
                    if self.gives:
                        self.team = b.teammenu.last['want']
        return [e for e in b.pending_events if e['kind'] in ('order', 'order_refused', 'suicide_start', 'side_changed', 'side_not_changed')]


def names(ev):
    return [e['kind'] for e in ev]


def test_he_changes_sides_by_a_suicide():
    r = Room()
    ev = r.run(200, 'order team blue')
    assert names(ev) == ['order', 'suicide_start', 'side_changed'] and r.team == 1 and r.suicides == 1, ev
    assert (ev[-1]['from'], ev[-1]['to'], ev[-1]['tries']) == ('red', 'blue', 1)
    assert names(r.run(2000)) == names(ev)                     # once is enough
    said = r.b.status()['said']                                # what the program shows
    assert (said['kind'], said['to']) == ('side_changed', 'blue') and said['at'] > 1.7e9


def test_nothing_is_done_where_it_costs_a_soldier_or_needs_nothing():
    for k, line, want in ((dict(rc=True), 'order team blue', ['order_refused']), (dict(), 'order team red', ['order']),
                          (dict(), 'order team auto', ['order']), (dict(rule=0), 'order team blue', ['order']), (dict(team=0xFF), 'order team blue', ['order'])):
        r = Room(**k)
        ev = r.run(2000, line)
        assert names(ev) == want and r.suicides == 0 and r.b.team_pref == line.split()[-1], (k, line, ev)


def test_not_in_a_fight_not_with_the_kerotan_not_between_rounds():
    r = Room()
    r.b.fight = NS()
    assert names(r.run(300, 'order team blue')) == ['order']
    r.b.cap_state = 'carry'
    assert names(r.run(3000)) == ['order']
    r.b.cap_state, r.phase = 'free', 4
    assert names(r.run(100)) == ['order']
    r.phase = 2
    assert names(r.run(300)) == ['order']                      # a new round, a fight at once: 20 s for a quiet moment
    assert names(r.run(200))[1:] == ['suicide_start', 'side_changed'] and r.b.fight is None


def test_he_says_why_it_did_not_work():
    for k, why in ((dict(opens=False), 'the team menu did not open'), (dict(gives=False), 'the game kept the old side'),
                   (dict(offered=False), 'the game did not offer that side')):
        r = Room(**k)
        ev = r.run(3000, 'order team blue')
        assert names(ev) == ['order', 'suicide_start', 'side_not_changed'] and ev[-1]['why'] == why, (k, ev)


def test_not_in_the_last_seconds_of_a_round():
    r = Room()
    r.w.secs = 20
    r.w.step = None
    assert names(r.run(100, 'order team blue')) == ['order']
    r.w.secs = 300
    assert names(r.run(100))[1:] == ['suicide_start', 'side_changed']


class Combat(Room):
    """Real Combat with the test switch: a squad of `left`, the SUICIDE takes one, the white flag gives him back when `back`."""

    def __init__(self, left=4, soldier='BOT PUMA', flag=1, back=True, **k):
        super().__init__(rc=True, **k)
        self.left, self.soldier, self.allowed, self.back, self.raised = left, soldier, flag, back, []
        b = self.b
        b.sides.rc_on, b._soldiers_left, b._c37 = True, lambda ctx: self.left, lambda snap: len(self.raised)

    def snap(self):
        s = super().snap()
        s.psets[0].soldier = self.soldier
        s.set22 = bytes([3, 1, self.allowed, 1, 3, 1]) + bytes(10)
        return s

    def run(self, ticks, line=None):
        for _ in range(ticks):
            n = self.suicides
            ev = super().run(1, line)
            line = None
            self.left -= self.suicides - n
            why = self.b.sides.flag_due(self.b.snap)
            if why:
                self.raised.append((why, self.team))
                self.left += self.back
        return ev


def test_real_combat_the_white_flag_brings_the_soldier_back():
    r = Combat()
    ev = r.run(600, 'order team blue')
    assert names(ev) == ['order', 'suicide_start', 'side_changed'] and r.raised == [('after the change of side', 1)], (ev, r.raised)
    assert (ev[-1]['soldiers_before'], ev[-1]['soldiers_after'], ev[-1]['flags']) == (4, 4, 1)
    r = Combat(back=False)
    assert r.run(600, 'order team blue')[-1]['soldiers_after'] == 3
    r = Combat(opens=False)
    ev = r.run(1500, 'order team blue')
    assert r.raised == [('the change of side did not come', 0)] and ev[-1]['kind'] == 'side_not_changed' and ev[-1]['soldiers_after'] == 4


def test_real_combat_not_with_a_unique_character_nor_the_last_soldier_nor_without_the_flag():
    for k, why in ((dict(soldier='BOT NAKED SNAKE'), 'unique'), (dict(left=1), 'two soldiers'), (dict(flag=0), 'white flag')):
        r = Combat(**k)
        ev = r.run(1500, 'order team blue')
        assert names(ev) == ['order', 'order_refused'] and why in ev[-1]['why'] and r.suicides == 0, (k, ev)
    r = Combat()
    r.w.secs = 50
    assert names(r.run(300, 'order team blue')) == ['order'] and r.suicides == 0
    assert T._toy_brain(T.World()).sides.rc_on is False


def test_every_unique_character_is_known_by_name():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'tools', 'units'))
    from brain.sides import CHARACTERS
    C = pytest.importorskip('characters', reason='needs tools/units/records.py (private part)', exc_type=ImportError)
    for n in list(C.SHORT_NAMES.values()) + list(C.MPO_NAMES.values()):
        assert set(n.split()) & set(CHARACTERS), n


def test_the_round_ends_as_he_comes_back():
    # bc_gest2: he was RED's last player, the round was over the moment he stood on BLUE: said all the same
    r = Room()
    r.run(100, 'order team blue')
    r.phase = 4
    assert names(r.run(200)) == ['order', 'suicide_start', 'side_changed']


def test_one_change_a_round():
    # bc_siderc: the second SUICIDE of a round brought no menu, three times of three
    r = Room()
    assert names(r.run(400, 'order team blue'))[-1] == 'side_changed'
    ev = r.run(2000, 'order team red')
    assert names(ev)[-1] == 'order' and ev[-1]['note'] == 'changes sides in the next round' and r.suicides == 1
    r.phase = 4
    r.run(100)
    r.phase = 2
    assert names(r.run(400))[-1] == 'side_changed' and r.suicides == 2 and r.team == 0


def test_no_suicide_at_the_moment_of_the_respawn():
    r = Room()
    r.run(5, 'order team blue')
    assert r.suicides == 0
    r.b.ticks += 200                                           # dead: nobody asks
    r.run(50)
    assert r.suicides == 0
    r.run(30)
    assert r.suicides == 1


def _even(names_teams, pref='auto', rc=False, ticks=900):
    """The doll (id 0) among players [(name, team)], the first one is he."""
    r = Room(rc=rc, team=names_teams[0][1])
    r.b.team_pref = pref
    r.b._is_real = lambda n: not n.startswith('SAVEMGO')
    pl = [NS(id=i, name=n, team=t) for i, (n, t) in enumerate(names_teams)]

    def playing(snap):
        pl[0].team = r.team
        return pl
    r.b._playing = playing
    return r, [e['kind'] for e in r.run(ticks)], [e for e in r.b.pending_events if e['kind'] == 'evens_the_sides']


D1, D2, P1, P2, P3 = 'SAVEMGO_BOT_1', 'SAVEMGO_BOT_2', 'ANNA', 'BO', 'CLO'


def test_he_evens_the_sides():
    r, ev, said = _even([(D1, 0), (P1, 0), (P2, 0), (P3, 1)])            # three against one: he goes over
    assert ev == ['suicide_start', 'side_changed'] and r.team == 1 and len(said) == 1 and r.b.team_pref == 'auto'
    assert _even([(D1, 0), (P1, 0), (P2, 0), (D2, 1), (P3, 1)])[2] == []         # three against two is as even as five can be
    assert _even([(D2, 0), (P1, 1), (P2, 1), (P3, 1)])[2] == []          # the smaller side
    assert _even([(D1, 0), (P1, 0), (P2, 0), (P3, 1)], pref='red')[2] == []      # his owner set his side
    assert _even([(D1, 0), (P1, 0), (P2, 0), (P3, 1)], rc=True)[2] == []         # it costs a soldier there
    assert _even([(D1, 0), (P1, 0), (P2, 0), (P3, 1)], ticks=150)[2] == []       # somebody may be on his way


def test_one_doll_evens_the_sides_not_both():
    r = Room(team=0)
    r.b._is_real = lambda n: not n.startswith('SAVEMGO')
    r.b._playing = lambda snap: [NS(id=0, name=D2, team=0), NS(id=-1, name=D1, team=0), NS(id=2, name=P1, team=0), NS(id=3, name=P2, team=1)]
    r.run(900)
    assert not [e for e in r.b.pending_events if e['kind'] == 'evens_the_sides']         # the other doll has the lower number: he goes
