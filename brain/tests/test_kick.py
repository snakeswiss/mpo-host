# SPDX-License-Identifier: GPL-2.0-or-later
"""EJECT PLAYER on a toy of the host's menus (brain/kick.py, brain/playerlist.py): the ordered player or nobody. The toy
follows RE's reading of the code (21/12,, not yet seen in a live game): the bar opens on the first row that can
be chosen, DOWN skips greyed rows and wraps, the rows are written when the list opens, the CIRCLE keeps that row's id
and YES ejects the kept id. Counted presses on it eject the wrong player as m26 did. Harsher than the game on
purpose: any start row, lost presses, a bar that reads one row off.   python3 -B -m pytest brain/tests/test_kick.py"""
import os
import struct
import types
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G                     # noqa: E402
from brain import kick as K                     # noqa: E402
from brain import mpo_brain as MB               # noqa: E402
import test_play as T                           # noqa: E402


class Menus:
    """START pause (9 rows) -> HOST-ONLY MENU (4) -> the player list -> YES / NO; one event per new press."""

    def __init__(self, rows, start=None, vote=False, lose=(), resort=None, readable=True, off=0, no_flag=False, disc=None):
        """disc: an MPO classic disc: its menu in the map's stage module, without VIEW RULE SETTINGS, no vote."""
        self.disc, self.n_rows = disc, 8 if disc else 9
        self.order = list(rows)                 # the score table's order now
        self.rows, self.start, self.vote, self.lose, self.readable = list(rows), start, vote, set(lose), readable
        self.no_flag, self.strayed = no_flag, False
        self.off, self.kept = off, None         # off: the bar reads this many rows further than it is
        self.resort = resort                    # (tick, new order)
        self.at, self.cur, self.bar, self.yes = 'closed', 0, 0, False
        self.n = self.t = 0
        self.yes_t = None                       # the tick of the YES press
        self.lines, self.ejected, self.pending, self.prev = [], [], None, set()

    def tick(self, held):
        self.t += 1
        if self.resort and self.t == self.resort[0]:
            self.order = list(self.resort[1])
        for x in sorted(held - self.prev):
            self.press(x)
        self.prev = set(held)
        if self.pending and self.t >= self.pending[0]:
            self.eject(self.pending[1])
            self.pending = None

    def eject(self, pid):
        self.ejected.append(pid)
        self.lines.append(dict(list=2, code=K.EJECTED, sender=0, target=pid))

    def press(self, x):
        if x == 'start':
            self.at, self.cur = ('pause', 0) if self.at == 'closed' else ('closed', 0)
        elif self.at in ('pause', 'host'):
            skip = {1} if self.at == 'pause' and self.no_flag else set()
            n = self.n_rows if self.at == 'pause' else 4
            if x in ('down', 'up'):
                k = 1 if x == 'down' else -1
                self.cur = (self.cur + k) % n
                while self.cur in skip:
                    self.cur = (self.cur + k) % n
            elif x == 'triangle' and self.at == 'host':
                self.at, self.cur = 'pause', 0
            elif x == 'circle' and self.at == 'pause' and self.cur == 2:
                self.at, self.cur = 'host', 0
            elif x == 'circle' and self.at == 'pause':
                self.at = 'elsewhere'            # SUICIDE, the white flag ...: never wanted
                self.strayed = True
            elif x == 'circle' and self.at == 'host' and self.cur == 3:
                self.rows = list(self.order)
                self.at, self.kept = 'list', None
                self.bar = next(i for i, p in enumerate(self.rows) if p) if self.start is None else self.start
        elif self.at == 'list':
            if x == 'down':
                self.n += 1
                if self.n not in self.lose:
                    self.bar = (self.bar + 1) % len(self.rows)
                    while self.rows[self.bar] == 0:
                        self.bar = (self.bar + 1) % len(self.rows)
            elif x == 'triangle':
                self.at, self.cur = 'host', 0
            elif x == 'circle' and self.rows[self.bar] != 0:
                self.at, self.yes, self.kept = 'dialog', False, self.rows[self.bar]
        elif self.at == 'dialog':
            if x in ('left', 'right'):
                self.yes = x == 'left'
            elif x in ('circle', 'triangle'):
                pid = self.kept
                if x == 'circle' and self.yes:
                    self.yes_t = self.t
                    if self.vote:
                        self.lines.append(dict(list=2, code=K.NOMINATED, sender=pid, target=0))
                        self.pending = (self.t + 100, pid)
                    else:
                        self.eject(pid)
                self.at, self.kept = 'list', None

    def memory(self, ej):
        """{address: words} of the game's values playerlist.py reads (its docstring)."""
        if self.disc:
            return self.classic_memory()
        P, TB, W, D = 0x09A00000, 0x09A10000, 0x09A20000, 0x09A30000

        def h(a):
            return a >> 4 | 0x70000000, 7            # the live handles carry a tag digit
        mem = {ej['header'] + 0x10: (len(self.rows),)}
        for i, p in enumerate(self.rows):
            mem[ej['rows'] + i * ej['stride'] + 0x10] = (p, 0x18 if p == 0 else 1)
        # the pause menu (brain/pausemenu.py)
        M, PW, EL, DP, DH, E, W2, L2 = (0x09B00000 + 0x10000 * i for i in range(8))
        mem.update({ej['rows'] - 0x230: h(P), P + 0x18: h(P), P + 0x40: h(M), M + 0x18: h(M),
                    M + 0x40: (0 if self.at == 'closed' else 3, 1)})
        if self.at != 'closed':
            mem.update({M + 0x228: h(PW), PW + 0x18: h(PW), PW + 0x68: (11, EL), DP + 0x10: (9, DP + 0x100),
                        DH + 0x10: (4, DH + 0x100), EL + 0x10: (self.cur if self.at == 'pause' else 2,), EL + 0x38: (DP,),
                        EL + 0x4: (3 if self.at == 'pause' else 0x1405,)})         # the focus
            for i, k in enumerate((3, 1, 2, 4, 6, 9, 5, 7, 8)):
                mem[DP + 0x100 + 0x18 * i + 0x10] = (k, 0x10 if k == 1 and self.no_flag else 1)
            for i in range(4):
                mem[DH + 0x100 + 0x18 * i + 0x10] = (i, 1)            # ids 0..3
            if self.at in ('host', 'list', 'dialog'):
                mem.update({EL + 0x58 * 10 + 0x10: (self.cur,), EL + 0x58 * 10 + 0x38: (DH,),
                            EL + 0x58 * 10 + 0x4: (3 if self.at == 'host' else 0x1405,)})
        if self.at == 'dialog':
            mem.update({M + 0x230: h(E), E + 0x18: h(E), E + 0xA8: h(W2), W2 + 0x18: h(W2), W2 + 0x6C: (L2,),
                        L2 + 0x10: (0 if self.yes else 1,)})
        if self.readable and self.at in ('list', 'dialog'):
            mem.update({P + 0x60: h(TB), TB + 0x18: h(TB),
                        TB + 0x27C: (4,), TB + 0x290: (0 if self.kept is None else 1, self.kept or 0)})
            if self.at == 'list':
                mem.update({TB + 0x338: h(W), W + 0x18: h(W), W + 0x6C: (D,),
                            D + 0x10: ((self.bar + self.off) % len(self.rows), 0, self.bar)})
        return mem


    def classic_memory(self):
        """The same on MPO classic: the screen's handle in the stage module, the rows in the list itself."""
        P, M, PW, EL, DP, DH, E, W2, L2, TB, W, L, D, R = (0x09B00000 + 0x10000 * i for i in range(14))
        a, stage = G.table(self.disc).a, 0x08CA5F00
        screen, w_at, e_at = {'ULES00645': (0x37360, 0x220, 0x228), 'ULUS10202': (0x35C40, 0x1D8, 0x1E0),
                              'ULJM05193': (0x35C80, 0x1D8, 0x1E0)}[self.disc]

        def h(x):
            return x >> 4 | 0x70000000, 7
        mem = {a['stage_base']: (stage,), a['stage_name']: struct.unpack('<I', b'n02\0'), stage + screen: h(P), P + 0x18: h(P),
               P + 0x40: h(M), M + 0x18: h(M), M + 0x40: (0 if self.at == 'closed' else 3, 1)}
        if self.at != 'closed':
            mem.update({M + w_at: h(PW), PW + 0x18: h(PW), PW + 0x68: (11, EL), EL + 0x38: (DP,), DP + 0x10: (8, DP + 0x100),
                        EL + 0x10: (self.cur if self.at == 'pause' else 2,), EL + 0x4: (3 if self.at == 'pause' else 0x1405,)})
            for i, k in enumerate((3, 1, 2, 4, 6, 5, 7, 8)):
                mem[DP + 0x100 + 0x18 * i + 0x10] = (k, 0)
            if self.at in ('host', 'list', 'dialog'):
                mem.update({EL + 0x58 * 10 + 0x10: (self.cur,), EL + 0x58 * 10 + 0x38: (DH,), DH + 0x10: (4, DH + 0x100),
                            EL + 0x58 * 10 + 0x4: (3 if self.at == 'host' else 0x1405,)})
                for i in range(4):
                    mem[DH + 0x100 + 0x18 * i + 0x10] = (i, 0)
        if self.at == 'dialog':
            mem.update({M + e_at: h(E), E + 0x18: h(E), E + 0xA8: h(W2), W2 + 0x18: h(W2), W2 + 0x6C: (L2,), L2 + 0x4: (3,),
                        L2 + 0x10: (0 if self.yes else 1,)})
        if self.readable and self.at in ('list', 'dialog'):
            mem.update({P + 0x60: h(TB), TB + 0x18: h(TB), TB + 0x354: (4,),
                        TB + 0x368: (0 if self.kept is None else 1, self.kept or 0)})
            if self.at == 'list':
                mem.update({TB + 0x3F0: h(W), W + 0x18: h(W), W + 0x6C: (L,), L + 0x38: (D,), D + 0x10: (len(self.rows), R),
                            L + 0x10: ((self.bar + self.off) % len(self.rows), 0, self.bar)})
                for i, p in enumerate(self.rows):
                    mem[R + 0x18 * i + 0x10] = (p, 0x18 if p == 0 else 0)      # the host's own row
        return mem


def play(m, order='P1', ticks=900, allow=True, leave=None, setup=None, phase=None):
    w = T.World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    if m.disc:
        b.layout.t = G.table(m.disc)
    b.stage, b.aligned = 'n02' if m.disc else 'n02kai', True
    b._is_real = lambda n: True
    b.kick.allow = allow
    b.roomtools.notices_on = False
    ej = b.layout.t.eject_list

    class Ctx(T.Ctx):
        def read(self, a, n):
            out = bytearray(n)
            for at, words in m.memory(ej).items():
                for i, v in enumerate(words):
                    o = at + 4 * i - a
                    if 0 <= o <= n - 4:
                        struct.pack_into('<I', out, o, v)
            return bytes(out)
    ctx = Ctx()
    b._menu_actors = lambda c: {0x09A57640: 0}

    class Lines:
        seen = 0

        def new(self, c):
            out, self.seen = m.lines[self.seen:], len(m.lines)
            return out
    b.kick.board = Lines()

    def snap(mem, read):
        s = w.snap()
        s.set22 = b'' if m.disc else bytes([3, 1, 1, 1, 3, 1 if m.vote else 0]) + bytes(10)      # (no set 22 on classic)
        for i in m.order:
            if i > 2:
                x = G.PSet.__new__(G.PSet)
                x.id, x.team, x.name, x.round, x.total = i, 0, 'P%d' % i, (0,) * 40, (0,) * 40
                s.psets[i] = x
        extra = G.PSet.__new__(G.PSet)
        extra.id, extra.team, extra.name, extra.round, extra.total = 2, 0, 'P2', (0,) * 40, (0,) * 40
        s.psets[2] = extra
        out = set(m.ejected) | ({leave[1]} if leave and b.ticks >= leave[0] else set())
        s.works = [x for x in s.works + [w._work(2, w.en)] if x.id not in out]
        s.room.secs_left = 600 - b.ticks // 20
        if phase:
            s.room.phase = phase(b.ticks)
            if s.room.phase != 2:
                m.at, m.cur = 'closed', 0                # between two rounds the game keeps the menu shut
        return s
    b.layout.decode = snap
    if setup:
        setup(b)
    for t in range(ticks):
        if t == 5 and order:
            b.on_command(ctx, 'kick ' + order)
        b._on_tick(ctx, {})
        m.tick(set(ctx.pad.held))
    return b, [e for e in b.events if e['kind'].startswith(('kick', 'player_list'))]


def kinds(ev):
    return [e['kind'] for e in ev]


@pytest.mark.parametrize('vote', (False, True))
@pytest.mark.parametrize('start', (None, 0, 1, 2))
@pytest.mark.parametrize('rows,who', (([0, 2, 1], 1), ([0, 2, 1], 2), ([1, 0, 2], 2), ([2, 1, 0], 1)))
def test_the_ordered_player_whatever_the_first_row(rows, who, start, vote):
    m = Menus(rows, start=start, vote=vote)
    b, ev = play(m, 'P%d' % who)
    assert m.ejected == [who] and 'kick_done' in kinds(ev), (m.ejected, ev)
    assert m.at == 'closed' and b.room_proc is None, m.at


@pytest.mark.parametrize('disc', ('ULES00645', 'ULUS10202', 'ULJM05193'))
@pytest.mark.parametrize('rows,who,start', (([0, 2, 1], 1, None), ([1, 0, 2], 2, 0), ([2, 1, 0], 1, 1)))
def test_mpo_classic_ejects_the_ordered_player_at_the_yes(rows, who, start, disc):
    m = Menus(rows, start=start, disc=disc)
    b, ev = play(m, 'P%d' % who)
    assert m.ejected == [who] and 'kick_done' in kinds(ev), (m.ejected, ev)
    assert next(e for e in ev if e['kind'] == 'player_list_yes')['kept_id'] == who
    m = Menus(rows, start=start, disc=disc, off=1)               # a bar read one row off: nobody
    play(m, 'P%d' % who)
    assert m.ejected in ([], [who])


@pytest.mark.parametrize('disc', (None, 'ULUS10202'))
def test_the_end_of_a_round_costs_no_try(disc):
    """: the round ended with the menu open, the next two tries fell between the rounds, one of four was left."""
    m = Menus([0, 2, 1], disc=disc)
    b, ev = play(m, ticks=2400, phase=lambda t: 2 if t < 30 or t >= 1500 else 4)
    assert m.ejected == [1], kinds(ev)
    assert kinds(ev).count('kick_start') <= 2 and kinds(ev)[-1] == 'kick_done'       # the one it broke off, the one after it
    assert not b.kick_fail.get('p1'), b.kick_fail


@pytest.mark.parametrize('lost', ((1,), (2,), (1, 2)))
def test_a_lost_press_does_not_change_the_player(lost):
    m = Menus([0, 2, 1], lose=lost)
    b, ev = play(m)
    assert m.ejected == [1] and 'kick_done' in kinds(ev), (m.ejected, ev)


def test_the_order_changing_at_any_moment_never_ejects_another():
    # the scores change at every second tick from the menu's opening to after the answer
    for t in range(6, 260, 2):
        m = Menus([0, 2, 1], resort=(t, [0, 1, 2]))
        b, ev = play(m, ticks=400)
        assert m.ejected == [1] and 'kick_done' in kinds(ev), (t, m.ejected, ev)


def test_a_bar_read_one_row_off_is_caught_at_the_dialog():
    # were the pointer to the bar wrong, the id the game keeps still is the last word: nobody is ejected
    m = Menus([0, 2, 1, 3], off=1)
    b, ev = play(m)
    assert m.ejected == [] and 'kick_refused_wrong_row' in kinds(ev) and m.at == 'closed', (m.ejected, ev, m.at)


def test_no_press_when_the_bar_cannot_be_read():
    m = Menus([0, 2, 1], readable=False)
    b, ev = play(m, ticks=1500)
    assert kinds(ev).count('kick_start') == MB.KICK_TRIES and b.kick_q == [], kinds(ev)
    assert m.ejected == [] and 'kick_refused_wrong_row' in kinds(ev) and m.at == 'closed', (m.ejected, ev, m.at)


def test_a_room_that_forbids_the_white_flag():
    # its row is skipped by the bar: counted presses would open SUICIDE's dialog
    m = Menus([0, 2, 1], no_flag=True)
    b, ev = play(m)
    assert m.ejected == [1] and not m.strayed and m.at == 'closed', (m.ejected, m.strayed, ev)


def test_off_by_default_orders_and_lists():
    m = Menus([0, 2, 1])
    b, ev = play(m, allow=False)
    assert m.ejected == [] and kinds(ev) == ['kick_refused'] and m.at == 'closed', ev

    def lists(b):
        b.lists_file = 'x'
        b._lists = lambda: dict(mode='white', white={'p0'}, black=set())
    m = Menus([0, 2, 1])
    b, ev = play(m, order=None, allow=False, setup=lists)
    assert m.ejected == [] and set(kinds(ev)) == {'kick_refused'} and len(ev) == 2, ev


def test_another_player_gone_is_never_a_success():
    # m26 again: whatever the presses did, the game ejects id 2; and a player who leaves by himself meanwhile
    m = Menus([0, 2, 1])
    m.eject = lambda pid: (m.ejected.append(2), m.lines.append(dict(list=2, code=K.EJECTED, sender=0, target=2)))
    b, ev = play(m, ticks=600)
    assert 'kick_wrong_player' in kinds(ev) and 'kick_done' not in kinds(ev), ev
    n = len(ev)
    b.on_command(T.Ctx(), 'kick P1')
    assert b.events[-1]['kind'] == 'kick_refused' and not b.kick_q, b.events[-1]
    m = Menus([0, 2, 1], readable=False)
    b, ev = play(m, leave=(100, 2))
    assert 'kick_done' not in kinds(ev), ev


def test_an_ejected_doll_ends_its_run():
    w = T.World(enemy=(9000, 0, 0), wall=True, rc=False)
    for line, voted_down, want in ((dict(code=0x31, sender=0, target=1), False, True),
                                   (dict(code=0x31, sender=0, target=1), True, False),
                                   (dict(code=0x31, sender=1, target=0), False, False)):
        b = MB.MpoBrain(level=5, seed=1, play=False)
        b.stage, b.aligned = 'n02kai', True
        s = w.snap()                                       # the doll is id 0 here
        for t in range(300):
            b.ticks += 1
            b.pending_events = []
            if t == 10:
                b.event('message_heard', list='system', **line)
            if t == 60 and voted_down:
                b.event('message_heard', list='system', code=0x33, sender=0, target=1)
            b._own_ejection(s)
        assert bool(b.exit_req) == want, (line, voted_down, b.exit_req)
        assert b.exit_code == (4 if want else None)      # its own code: 3 would bring it back
    for reason, code in ((0x138A, 4), (0x138B, 4), (0x138C, 4), (0x1389, None), (0, None)):
        b = MB.MpoBrain(level=5, seed=1, play=False)          # the game's own leave reason
        b.stage, b.aligned = 'n02kai', True
        s.leave_reason = reason
        for t in range(40):
            b.ticks += 1
            b.pending_events = []
            b._own_ejection(s)
        assert b.exit_code == code, (hex(reason), b.exit_code)
    s.leave_reason = 0
    b = MB.MpoBrain(level=5, seed=1, play=False)              # nominated, but leaving on order: not an ejection
    b.stage, b.aligned, b.leave_req = 'n02kai', True, True
    for t in range(300):
        b.ticks += 1
        b.pending_events = []
        if t == 10:
            b.event('message_heard', list='system', code=0x31, sender=0, target=1)
        b._own_ejection(s)
    assert b.exit_req is None and b.exit_code is None


def test_white_list_never_kicks_a_renamed_doll(tmp_path):
    # FOX_BOT renamed live to WOLF_BOT stays in the room under FOX_BOT until it has left (NET, 21/12): not a real player
    import json
    import os
    names, lists = tmp_path / 'names.json', tmp_path / 'lists.json'
    names.write_text(json.dumps({'names': {'1': 'FOX_BOT'}}))
    lists.write_text(json.dumps({'mode': 'white', 'black': [], 'white': ['friend']}))
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.kick.allow = True
    b.names_file, b.lists_file = str(names), str(lists)
    b._is_real('')

    def room(*who):
        s = G.Snapshot()
        s.my_id = 0
        for i, n in enumerate(('HOST',) + who):
            p = G.PSet.__new__(G.PSet)
            p.id, p.team, p.name, p.round, p.total = i, 0, n, (0,) * 40, (0,) * 40
            s.psets[i] = p
        s.works = [types.SimpleNamespace(id=i) for i in s.psets]
        return s
    b.ticks = 1000
    assert b._kick_next(room('FOX_BOT', 'SaveMGO_BOT_2', 'SAVEMGO_BOT_3', 'Friend')) is None
    names.write_text(json.dumps({'names': {'1': 'WOLF_BOT'}}))
    os.utime(names, (1, 1))
    assert b._kick_next(room('FOX_BOT', 'WOLF_BOT', 'Friend')) is None
    assert b._kick_next(room('FOX_BOT', 'STRANGER', 'Friend')) is None and b.kick_q == ['STRANGER']
    assert b._kick_next(room('FOX_BOT', 'STRANGER', 'Friend')).name == 'STRANGER'


def test_a_host_that_plays_goes_to_cover_first():
    # m30: the host stood still in the menu and was shot dead, the game closed the menu: both kicks took a second try
    w = T.World(enemy=(90000, 0, 90000))
    b = T._toy_brain(w)
    b.kick.allow, b.host = True, True
    b.nav.cover = [(3000.0, 0.0, 0.0, 1.0, 0.0, 1500.0, 'full')]
    before = b.cmd_order = dict(kind='defend', arg='')

    def ready(ticks, name='p1'):
        b.ticks += ticks
        w.secs -= 1                               # the round's clock runs
        s = w.snap()
        b.snap = s
        if b.cmd_order and b.cmd_order['kind'] == 'hide':
            b._cmd_order_goal(s, s.me)
        return b._kick_ready(s, name)
    b.ticks = 1000
    assert not ready(1) and b.cmd_order['kind'] == 'hide' and not ready(1)
    w.me['pos'][0] = 2900.0
    assert ready(1)                               # there, nobody in sight
    w.me['pos'][0] = 0.0
    assert not ready(1) and ready(240)            # 12 s are over
    w.me['life'] = 0
    b.kick_cover['t'] = b.ticks
    assert not ready(300)                         # dead: the menu would close when he comes back
    w.me['life'] = 200
    s = w.snap()
    b.kick.start = lambda *a: dict(kind='kick')
    b._start_kick(None, s, s.psets[1])
    assert b.cmd_order is before and b.kick_cover is None
    assert b._kick_ready(s, 'p1') is False
    b.kick_now.add('p1')
    assert b._kick_ready(s, 'p1')


def test_a_blacklisted_player_is_ejected_at_every_join(tmp_path):
    import json
    import types as ty
    lists = tmp_path / 'lists.json'
    lists.write_text(json.dumps({'mode': 'black', 'black': ['Bad Guy'], 'white': []}))
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.kick.allow, b.lists_file = True, str(lists)

    def room(bad_here):
        s = G.Snapshot()
        s.my_id = 0
        for i, n in enumerate(('HOST', 'BAD GUY', 'GOOD GUY')):
            p = G.PSet.__new__(G.PSet)
            p.id, p.team, p.name, p.round, p.total = i, 0, n, (0,) * 40, (0,) * 40
            s.psets[i] = p
        s.works = [ty.SimpleNamespace(id=i) for i in (0, 1, 2) if i != 1 or bad_here]
        return s

    def ask(bad_here, ticks):
        got = []
        for _ in range(ticks):
            b.ticks += 1
            k = b._kick_next(room(bad_here))
            if k is not None:
                got.append(k.name)
                b.kick_q = []                              # ejected
        return got
    assert ask(True, 60) == ['BAD GUY']                    # once per stay
    assert ask(False, 200) == []                           # gone, his name still in the player sets: nobody to eject
    assert ask(True, 60) == ['BAD GUY']                    # back again: ejected again


def _room_file(tmp_path):
    import json
    import os
    path, seq = tmp_path / 'room.json', [0]

    def real(*ids, room=True):
        seq[0] += 1
        path.write_text(json.dumps({'v': 1, 'seq': seq[0], 'room': room, 'real': [{'id': i, 'since': s} for i, s in ids]}))
        os.utime(path, ns=(seq[0], seq[0]))
    return path, real


def _players(*rows):
    s = G.Snapshot()
    s.my_id = 0
    for i, (n, uid) in enumerate(rows):
        p = G.PSet.__new__(G.PSet)
        p.id, p.team, p.name, p.uid, p.round, p.total = i, 0xFE, n, uid, (0,) * 40, (0,) * 40
        s.psets[i] = p
    s.works = [types.SimpleNamespace(id=0)]                    # nobody has a character
    return s


ROOM = (('HOST', 1), ('WATCHER', 85), ('FOX_BOT', 0x6F000001), ('FRIEND', 90), ('GONE', 91))


def test_the_lists_by_the_proxys_room_file(tmp_path):
    # a spectator without a character, a doll and somebody who left: only who the lobby has in the room
    import json
    lists = tmp_path / 'lists.json'
    lists.write_text(json.dumps({'mode': 'white', 'black': [], 'white': ['Friend']}))
    path, real = _room_file(tmp_path)
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.kick.allow, b.lists_file, b.room_file = True, str(lists), str(path)

    def ask(ticks=40):
        got = []
        for _ in range(ticks):
            b.ticks += 1
            k = b._kick_next(_players(*ROOM))
            if k is not None:
                got.append(k.name)
                b.kick_q = []
        return got
    assert ask() == []                                         # no file yet: by the characters, there are none
    real((85, 10.0), (90, 11.0))
    assert ask() == ['WATCHER'] and ask() == []                # once per stay; the doll, the friend and who left: never
    real((90, 11.0))
    assert ask() == []
    real((90, 11.0), (85, 30.0))
    assert ask() == ['WATCHER']                                # back again: a new stay
    real((85, 40.0), room=False)
    assert ask() == []


def test_the_real_players_names_go_back_to_the_proxy(tmp_path):
    import json
    path, real = _room_file(tmp_path)
    out = tmp_path / 'players.json'
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.room_file, b.ticks = str(path), 20
    b._tell_names(_players(*ROOM))
    assert not out.exists()                                    # the proxy has nobody yet
    real((85, 1.0))
    b._tell_names(_players(*ROOM))
    assert json.loads(out.read_text()) == {'v': 1, 'names': {'85': 'WATCHER'}}       # no doll, nobody it does not know
    before = out.stat().st_mtime_ns
    b._tell_names(_players(*ROOM))
    assert out.stat().st_mtime_ns == before
    real((85, 1.0), (90, 2.0))
    b._tell_names(_players(*ROOM))
    assert json.loads(out.read_text())['names'] == {'85': 'WATCHER', '90': 'FRIEND'}
    b.room_file = str(tmp_path / 'nowhere' / 'room.json')
    b._tell_names(_players(*ROOM))                             # no harm
