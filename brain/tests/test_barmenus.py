# SPDX-License-Identifier: GPL-2.0-or-later
"""The member change (brain/squadbar.py) and TEAM SELECT (brain/teammenu.py) on toy menus that answer the pad as RE read
them: the rows, the order and the state come from memory, the result from what the game then holds."""
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
from brain import squadbar as SB               # noqa: E402
from brain import teammenu as TM               # noqa: E402
import test_play as T                          # noqa: E402


class Mem(T.Ctx):
    """Memory as words: {address: u32}."""

    def __init__(self):
        super().__init__()
        self.w = {}

    def put(self, a, *v):
        for i, x in enumerate(v):
            self.w[a + 4 * i] = x & 0xFFFFFFFF

    def actor(self, at, a):
        """`at` holds the handle pair of the actor at `a`."""
        h = (a >> 4 | 0x70000000, 7)
        self.put(at, *h)
        self.put(a + 0x18, *h)

    def read(self, a, n):
        return b''.join(struct.pack('<I', self.w.get(a + i, 0)) for i in range(0, (n + 3) // 4 * 4, 4))[:n]


GV, BAR, FN, POP, PW, PL, PD, PR = (0x09300000 + 0x10000 * i for i in range(8))


class Bar:
    """The command bar with a squad of 4, `cur` in play."""

    def __init__(self, b, ctx, me, flags=(0x100,) * 4, readable=True, opens=True, swaps=True, popup=True,
                 grey=(), start=0, stays=False):
        self.stays = stays
        self.b, self.ctx, self.me, self.flags = b, ctx, me, list(flags)
        self.state, self.row, self.cur, self.swap_t, self.t = 0, 0, 0, None, 0
        self.prev, self.opens, self.swaps, self.asked = set(), opens, swaps, 0xFF
        self.readable, self.popup, self.grey, self.open_t, self.start = readable, popup, grey, 0, start
        self.show()

    def at(self):
        """The list's row the bar is on: the members' rows only (greyed ones are skipped)."""
        m = self.members()
        return m[self.row % len(m)] if m else 0

    def members(self):
        return [i for i, f in enumerate(self.flags) if f & 0x100 and i != self.cur]

    def show(self):
        c = self.ctx
        c.put(self.b.layout.a['gv'], GV)
        for i, f in enumerate(self.flags):
            c.put(GV + 0x7E4 + 0x20 * i + 8, f)
        c.put(SB._num(self.b.squadbar.requested_at), self.asked)
        if self.readable:
            # ring 10: a stranger first, then the bar
            head = self.b.layout.a['rings'] + 0x90 * 10
            c.put(head, GV + 0x4000)
            c.put(GV + 0x4000, BAR, FN + 0x100)
            c.put(BAR, head, FN)
            c.put(FN, 0x27BDFFC0, 0xAFB10024, 0xAFB00020, 0x3C08, 0xAFBF0030, 0x00808821)
            c.put(FN + 0x100, 0x27BDFFC0, 0xAFB10024, 0xAFB00020, 0x3C08, 0xAFBF0034, 0x00808821)
            m = self.members()
            if self.state == 4 and self.popup:
                c.actor(BAR + 0xDB8, POP)
                c.actor(POP + 0x100, PW)
                c.put(PW + 0x68, 1, PL)
                c.put(PL + 4, 3 if self.t >= self.open_t + 6 else 0x5C00003)
                c.put(PL + 0x10, self.at())
                c.put(PL + 0x38, PD)
                # one row per squad entry; a free one's id is its place among the members (ml1)
                c.put(PD + 0x10, 4, PR)
                for i in range(4):
                    ok = i in m
                    c.put(PR + 0x18 * i + 0x10, m.index(i) if ok else 99 if i == self.cur else i,
                          0x18 if not ok or i in self.grey else 1)
            c.put(BAR + 0x44, self.state)
            c.put(BAR + 0xDC4, len(m), *(m + [0] * 4)[:4])

    def tick(self, held):
        self.t += 1
        new = set(held) - self.prev
        self.prev = set(held)
        if self.state == 0 and 'select' in held and self.opens:
            self.state = 1
        elif self.state == 1:
            if 'triangle' in new and 'select' in held and self.members():
                self.state, self.row, self.open_t = 4, self.start, self.t
            elif 'select' not in held:
                self.state = 0
        elif self.state == 4 and self.t >= self.open_t + 6:
            n = len(self.members())
            if 'down' in new:
                self.row = (self.row + 1) % n
            if 'circle' in new:
                self.asked, self.state = self.members()[self.row], 0
                self.me['act'], self.swap_t = 0x3, self.t + 40
        if self.swap_t is not None and self.t >= self.swap_t:
            self.swap_t, self.me['act'] = None, 0x3 if self.stays else 0x29
            if self.swaps:
                self.cur = self.asked
        self.show()


def change(entry=2, row=1, ticks=200, before=None, **k):
    w = T.World(enemy=(9000, 0, 0), wall=True)
    b = T._toy_brain(w)
    ctx = Mem()
    w.me['act'] = b.layout.t.act_stand
    bar = Bar(b, ctx, w.me, **k)
    evs = []

    def snap():
        s = w.snap()
        s.me.act, s.me.member = w.me['act'], bar.cur
        return s
    s = snap()
    b._start_member_change(ctx, s, s.me, 'test', row=row, entry=entry)
    for t in range(ticks):
        b.ticks += 1
        s = snap()
        if before:
            before(t, w, bar)
            s = snap()
        pad = b._member_change_step(ctx, s, s.me)
        bar.tick(pad[0])
        if b.mchange is None:
            break
    evs = [e for e in b.pending_events if e['kind'].startswith('member_change_') and e['kind'] != 'member_change_start']
    assert len(evs) == 1, evs
    return b, bar, evs[0]


def test_the_wanted_member_comes_in():
    for entry, row in ((1, 0), (2, 1), (3, 2)):
        b, bar, e = change(entry, row)
        assert e['kind'] == 'member_change_done' and bar.cur == entry == b.squad_cur, e
        assert e['requested'] == entry and e['members'] == [1, 2, 3] and e['bar_read']


def test_the_row_comes_from_the_list_not_from_memory():
    b, bar, e = change(entry=3, row=0)             # the doll's idea of the row is wrong
    assert bar.cur == 3 and e['row'] == 3
    b, bar, e = change(entry=2, row=0, flags=(0x100, 0x0, 0x100, 0x100))       # entry 2 is the first that may come in
    assert bar.cur == 2 and e['members'] == [2, 3]
    b, bar, e = change(entry=2, row=1, flags=(0x100, 0x100, 0x0, 0x100))       # not in the list any more: its first one
    assert bar.cur == 1 == b.squad_cur and e['asked'] == 1 and e['kind'] == 'member_change_done'


def test_a_new_soldier_who_stays_crouched_is_a_change_too():
    b, bar, e = change(entry=2, row=1, stays=True)          # m31, doll 1: told as failed, 224 / 224 LIFE in play
    assert e['kind'] == 'member_change_done' and bar.cur == 2 and e['ticks'] < 90, e


def test_no_change_is_told_when_none_was_seen():
    _, bar, e = change(opens=False)
    assert e['kind'] == 'member_change_failed' and e['verdict'] == 'the command bar does not open'
    _, bar, e = change(swaps=False)
    assert e['kind'] == 'member_change_failed' and e['verdict'] == 'no swap seen' and bar.cur == 0
    # m18_d1: shot dead in the middle, the next soldier spawns by himself: no member change

    def dies(t, w, bar):
        if t == 30:
            w.me['life'], w.me['act'] = 0, 0x44
    b, bar, e = change(before=dies)
    assert e['kind'] == 'member_change_failed' and e['verdict'] == 'died meanwhile'


def test_the_list_is_read_row_by_row():
    for start in (0, 1, 2):                        # wherever its bar stands
        b, bar, e = change(entry=2, row=0, start=start)
        assert bar.cur == 2 and e['verdict'] == 'done' and e['row'] == 2 and e['requested'] == 2, e
    b, bar, e = change(entry=2, row=1, grey=(2,))   # greyed: the first one that can come in
    assert bar.cur == 1 and e['asked'] == 1
    b, bar, e = change(entry=2, row=1, grey=(1, 2, 3))
    assert bar.asked == 0xFF and e['kind'] == 'member_change_failed'


def test_a_popup_that_cannot_be_read_is_counted():
    b, bar, e = change(entry=3, row=0, popup=False)
    assert bar.cur == 3 and e['verdict'] == 'done' and e['bar_read'], e


def test_an_unreadable_bar_keeps_the_measured_times():
    b, bar, e = change(entry=2, row=1, readable=False)
    assert e['kind'] == 'member_change_done' and bar.cur == 2 and not e['bar_read'], e


P, G_, W_, L_, D_, R_ = (0x09400000 + 0x10000 * i for i in range(6))


class Menu:
    """TEAM SELECT: opens after `wait` ticks on `start`, takes a team at CIRCLE; `full`: the row that is greyed."""

    def __init__(self, b, ctx, start=0, wait=10, readable=True, full=None):
        self.ids = [TM.AUTO, TM.RED, TM.BLUE, TM.SPECTATOR]
        self.b, self.ctx, self.row, self.wait, self.readable, self.full = b, ctx, start, wait, readable, full
        self.t, self.prev, self.team, self.pressed = 0, set(), 0xFF, []
        self.show()

    def show(self):
        c = self.ctx
        if not self.readable:
            return
        c.actor(self.b.pausemenu._screen(c), P)
        c.actor(P + 0x50, G_)
        c.put(G_ + 0x40, 0 if self.team != 0xFF else 2 if self.t >= self.wait else 1)
        c.actor(G_ + 0x48, W_)
        c.put(W_ + 0x68, 1, L_)
        c.put(L_ + 0x4, 3 if self.t >= self.wait + 5 else 0x5C00003)
        c.put(L_ + 0x10, self.row)
        c.put(L_ + 0x38, D_)
        c.put(D_ + 0x10, 4, R_)
        for i, x in enumerate(self.ids):
            c.put(R_ + 0x18 * i + 0x10, x, 0x10 if x == self.full else 1)

    def tick(self, held):
        self.t += 1
        new = set(held) - self.prev
        self.prev = set(held)
        if self.t >= self.wait + 5 and self.team == 0xFF:
            if 'down' in new:
                self.row = (self.row + 1) % 4
            if 'circle' in new:
                i = self.ids[self.row]
                self.pressed.append(i)
                self.team = 1 if i == TM.AUTO else i
        self.show()


def pick(pref, order_at=None, ticks=200, **k):
    w = T.World(enemy=(9000, 0, 0), wall=True)
    b = T._toy_brain(w)
    ctx = Mem()
    b.team_pref = pref
    m = Menu(b, ctx, **k)
    for t in range(ticks):
        b.ticks += 1
        if order_at and t == order_at[0]:
            b._order('team', order_at[1]) if hasattr(b, '_order') else None
            b.team_pref = order_at[1]
        s = w.snap()
        s.rule = 1
        s.psets[0].team = m.team
        b.teammenu.step(ctx, s)
        m.tick(b.taps.apply(set()))
    return m, [e for e in b.pending_events if e['kind'] in ('team_menu', 'team_got')]


@pytest.mark.parametrize('start', [0, 1, 2, 3])
def test_the_team_row_is_chosen_by_its_id(start):
    for pref, want in (('auto', TM.AUTO), ('red', TM.RED), ('blue', TM.BLUE)):
        m, ev = pick(pref, start=start)
        assert m.pressed == [want], (start, pref, m.pressed)
        assert ev[-1]['kind'] == 'team_got' and ev[-1]['as_wanted'] and ev[-1]['read'], ev


def test_a_full_team_leaves_the_choice_to_the_game():
    m, ev = pick('red', full=TM.RED)
    assert m.pressed == [TM.AUTO] and ev[-1]['team'] == 1 and not ev[-1]['as_wanted']


def test_another_team_ordered_while_the_menu_opens():
    m, ev = pick('red', wait=30, order_at=(20, 'blue'))
    assert m.pressed == [TM.BLUE], (m.pressed, ev)


def test_an_unreadable_team_menu_is_counted_from_auto():
    m, ev = pick('blue', wait=0, readable=False, ticks=300)
    assert m.pressed == [TM.BLUE] and not ev[-1]['read'], ev
    b_ev = [e for e in ev if e['kind'] == 'team_got']
    assert b_ev and b_ev[0]['as_wanted']


class Over(Menu):
    """TEAM SELECT over a soldier in play (after SUICIDE in a team rule): AUTO greyed, closes when a team is taken."""

    def __init__(self, b, ctx, own, **k):
        super().__init__(b, ctx, wait=0, full=TM.AUTO, **k)
        self.team, self.own, self.up = own, own, False
        self.show()

    def show(self):
        super().show()
        self.ctx.put(G_ + 0x40, 2 if getattr(self, 'up', False) else 0)

    def tick(self, held):
        self.t += 1
        new = set(held) - self.prev
        self.prev = set(held)
        if self.up and self.t >= 6:
            if 'down' in new:
                self.row = (self.row + 1) % 4
            if 'circle' in new and self.ids[self.row] != TM.AUTO:
                self.pressed.append(self.ids[self.row])
                self.team, self.up = self.ids[self.row], False
        self.show()


@pytest.mark.parametrize('own,pref,want', [(TM.BLUE, 'auto', TM.BLUE), (TM.RED, 'auto', TM.RED), (TM.RED, 'blue', TM.BLUE)])
def test_team_select_over_a_soldier_is_answered(own, pref, want):
    w = T.World(enemy=(90000, 0, 90000))
    b = T._toy_brain(w)
    ctx = Mem()
    b.team_pref = pref
    m = Over(b, ctx, own)

    def snap(mem, read):
        s = w.snap()
        s.rule = 3
        s.psets[0].team = m.team
        return s
    b.layout.decode = snap
    b.nav = None
    for t in range(300):
        w.secs -= t % 20 == 0
        if t == 40:
            m.up = True
            m.show()
        b._on_tick(ctx, {})
        m.tick(ctx.pad.held)
    kinds = [e['kind'] for e in b.events]
    assert m.pressed == [want] and not m.up, (m.pressed, kinds)
    assert 'team_menu_in_play' in kinds and 'team_menu_left' in kinds and b.mode != 'team'
