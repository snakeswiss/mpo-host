# SPDX-License-Identifier: GPL-2.0-or-later
"""Messages and social acts (brain/social.py) on toy data: the message slots read back, the "0" after deaths in a
row (pause menu presses), a greeting answered once, a radio order answered and obeyed, the T-bag after a revenge,
the motion chord.
  python3 -B -m pytest brain/tests/test_social.py"""
import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
from brain import social as S                  # noqa: E402
from brain.perception import Perception        # noqa: E402
from test_play import Ctx, FakeNav, World      # noqa: E402
from toymenu import ToyMenu                    # noqa: E402

HANDLE = 0x089CA460
H = 0x0899A000 >> 4
ACTOR = H << 4


class MemCtx(Ctx):
    """A toy memory: the message actor's handle, check word and slots."""

    def __init__(self):
        super().__init__()
        self.mem = {}
        self.put(HANDLE, struct.pack('<I', H))
        self.put(ACTOR + 0x18, struct.pack('<I', H))

    def put(self, a, b):
        for i, x in enumerate(b):
            self.mem[a + i] = x

    def read(self, a, n):
        return bytes(self.mem.get(a + i, 0) for i in range(n))

    def post(self, slot, typ, frm, to, lst, code, life=100):
        self.put(ACTOR + 0x40 + slot * 0x12F0, bytes([typ, frm, to, life, frm, 0, lst, code]) + bytes(4))


def brain(level=7, rule=0, team_of=None):
    b = MB.MpoBrain(level=level, seed=1)
    w = World(enemy=(9000, 0, 0), rc=False)
    b.nav = FakeNav(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.names_file = None
    b.doll_names = 'P0'
    b._is_real = lambda n: n != 'P0'
    s = w.snap()
    s.rule = rule
    if team_of:
        for pid, tm in team_of.items():
            s.psets[pid].team = tm
    return b, w, s


def test_board_reads_new_records():
    ctx = MemCtx()
    bd = S.Board(dict(handle=HANDLE, slots=0x40, stride=0x12F0, count=8))
    ctx.post(0, 2, 1, 0, 2, 0x11)                  # "Game successfully created": there before the first read
    assert bd.new(ctx) == []
    ctx.post(1, 3, 1, 0, 2, 3)                     # killed
    r = bd.new(ctx)
    assert [(x['list'], x['code'], x['sender'], x['target']) for x in r] == [(2, 3, 1, 0)]
    assert bd.new(ctx) == []
    ctx.post(1, 3, 1, 0, 2, 3, life=99)            # ages: not new
    assert bd.new(ctx) == []
    ctx.post(1, 3, 1, 0, 2, 3, life=100)           # the same line again: life went up
    assert len(bd.new(ctx)) == 1


def with_menu(b, s, ctx, **kw):
    """The toy pause menu of toymenu.py behind this context; -> it."""
    b.snap = s
    ctx.menu = menu = ToyMenu(**kw)
    below = ctx.read
    ctx.read = lambda a, n: menu.read(a, n, below)
    return menu


def run_proc(b, s, ctx, ticks=400):
    pressed = []
    for _ in range(ticks):
        b.ticks += 1
        if b.social.proc is None:
            r = b.social.want(ctx, s, s.me)
            if r is None and not b.social.queue:
                break
            if r is None:
                continue
        else:
            r = b.social.step(ctx, s, s.me)
            if r is None:
                continue
        held, st = r
        menu = getattr(ctx, 'menu', None)
        if menu is not None:                          # the toy pause menu gets the pad, the taps with it
            held = b.taps.apply(set(held))
            menu.tick(held)
        if abs(st[0]) + abs(st[1]) > 0.5:             # the toy doll walks with the stick (no menu open)
            x, y, z = s.me.pos
            s.me.pos = (x + 150 * st[0], y, z + 150 * st[1])
        for k in held:
            if not pressed or pressed[-1][1] != k or pressed[-1][0] < b.ticks - 1:
                pressed.append([b.ticks, k])
            else:
                pressed[-1][0] = b.ticks
    return [k for _, k in pressed]


def test_zero_after_three_deaths_in_a_row():
    b, w, s = brain(level=8)
    b.social.board = None                           # no slots: presses counted, the send not checked
    for _ in range(3):
        b.social._kill_line(s, 1, 0, True)          # BOT P1 killed(headshot) the doll
    q = [x for x in b.social.queue if x['kind'] == 'preset']
    assert q and q[0]['code'] == 0x66 and q[0]['zero']['count'] == 3, b.social.queue
    b.hit_tick = -10 ** 6
    ctx = Ctx()
    menu = with_menu(b, s, ctx)
    run_proc(b, s, ctx)
    ev = [e['kind'] for e in b.pending_events]
    # START, CIRCLE (SHORT MESSAGES), DOWN x 7 (NUMBERS), CIRCLE, row 0 ("0"), CIRCLE
    assert menu.log == ['start', 'circle'] + ['down'] * 7 + ['circle', 'circle'], menu.log
    assert menu.done == ['preset 0x66'] and 'zero_posted' in ev, (menu.done, ev)
    # never at level 2
    b2, _, s2 = brain(level=2)
    for _ in range(6):
        b2.social._kill_line(s2, 1, 0, False)
    assert not b2.social.queue


def test_greeting_answered_once_and_verified():
    b, w, s = brain(level=5)
    ctx = MemCtx()
    menu = with_menu(b, s, ctx)
    b.social.tick(ctx, s)                           # primes the board
    ctx.post(0, 0x10, 1, 0, 1, 0x0F)                # P1 (real): NICE TO MEET YOU
    b.ticks = 5
    b.social.tick(ctx, s)
    q = list(b.social.queue)
    assert len(q) == 1 and q[0]['code'] == 0x0F, q
    ctx.post(1, 0x10, 1, 0, 1, 0x0E, life=100)      # HELLO from him again: answered once only
    b.ticks = 10
    b.social.tick(ctx, s)
    assert len(b.social.queue) == 1
    b.social.queue[0]['due'] = 0
    b.hit_tick = -10 ** 6
    # the game posts the doll's own line once the last CIRCLE is in
    sent = []
    for _ in range(300):
        b.ticks += 1
        p = b.social.proc
        r = b.social.want(ctx, s, s.me) if p is None else b.social.step(ctx, s, s.me)
        if r is not None and abs(r[1][0]) + abs(r[1][1]) > 0.5:
            x, y, z = s.me.pos
            s.me.pos = (x + 150 * r[1][0], y, z + 150 * r[1][1])
        menu.tick(b.taps.apply(set(r[0]) if r is not None else set()))
        if menu.done and not sent:
            ctx.post(2, 0x10, 0, 0, 1, 0x0F)
            sent.append(b.ticks)
        if b.ticks % 5 == 0:
            b.social.tick(ctx, s)
        if b.social.proc is None and sent:
            break
    ev = [e for e in b.pending_events if e['kind'] == 'message_sent']
    assert ev and ev[0]['verified'] is True, [e['kind'] for e in b.pending_events]


def test_radio_order_answered_and_followed():
    b, w, s = brain(level=9, rule=1, team_of={0: 0, 1: 0})
    s.works[1].pos = (20000.0, 1030.0, 0.0)
    ctx = MemCtx()
    b.social.tick(ctx, s)
    ctx.post(0, 0x0E, 1, 0, 0, S.R_FOLLOW)
    b.ticks = 5
    b.social.tick(ctx, s)
    q = b.social.queue
    assert q and q[0]['kind'] == 'radio' and q[0]['code'] == S.R_ROGER, q
    g = b.social.order_goal(s, s.me)
    assert isinstance(g, tuple) and abs(g[0] - 17000) < 50, g
    q[0]['due'] = 0
    b.hit_tick = -10 ** 6
    b.snap = s
    ctx.menu = bar = ToyBar(b, ctx)
    run_proc(b, s, ctx, 120)
    assert bar.radio == ['right', 'up'], bar.radio     # RIGHT (Acknowledgements), UP (Roger that.)


def test_menu_left_open_is_closed():
    # after a send the doll that does not move with the stick is in a menu: TRIANGLE, TRIANGLE, START
    b, w, s = brain(level=5)
    b.hit_tick = -10 ** 6
    b.social._start_close('pause menu')
    keys, prev = [], set()
    for _ in range(200):
        b.ticks += 1
        r = b.social.step(Ctx(), s, s.me)                 # the toy doll never moves: a menu stays open
        if r is None or b.social.proc is None:
            break
        keys += [k for k in r[0] if k not in prev]           # press edges
        prev = set(r[0])
    assert keys == ['triangle', 'triangle', 'start'], keys
    assert 'menu_stuck' in [e['kind'] for e in b.pending_events]


def test_tbag_after_revenge():
    b, w, s = brain(level=9)
    b.rng.random = lambda: 0.0
    b.social._kill_line(s, 1, 0, False)              # P1 killed the doll
    c = b.perc.contacts.setdefault(1, b.perc.contacts.get(1) or __import__('brain.perception', fromlist=['Contact'])
                                   .Contact(1))
    c.pos = (1500.0, 1030.0, 0.0)
    c.dead = True
    b.social._kill_line(s, 0, 1, True)              # the doll killed P1: revenge
    q = [x for x in b.social.queue if x['kind'] == 'tbag']
    assert q, b.social.queue
    b.hit_tick = -10 ** 6
    b.stick.samples[1.0][2] = 99
    keys = run_proc(b, s, Ctx(), 300)
    n = [e for e in b.pending_events if e['kind'] == 'social_tbag'][0]['taps']
    assert keys.count('cross') >= n, (keys, n)


class ToyBar:
    """The command bar as the probe ml1 read it (21/12): SELECT held opens it, SQUARE the MOTION list, which has the focus
    3 ticks later; a press moves the bar 2 ticks later; CIRCLE or CROSS closes it after 5; TRIANGLE, START do nothing."""

    def __init__(self, b, ctx, offered=0x1F, lose=(), order=None):
        self.b, self.ctx, self.lose, self.n = b, ctx, lose, 0
        self.ids = order or [i for i in range(16) if offered >> i & 1]
        self.state, self.row, self.busy, self.end, self.prev, self.played, self.radio = 0, 0, 0, None, frozenset(), [], []
        gv = 0x08A00000
        ctx.put(b.layout.a['gv'], struct.pack('<I', gv))
        ctx.put(gv + 0x2AF4, struct.pack('<I', offered))
        b.social.b.squadbar._find = lambda c: 0x09100000
        b.social.b.squadbar._list = lambda c, a: self.list()
        self.req = 0xFFFFFFFF
        self.show()

    def list(self):
        return dict(row=self.row, focus=not self.busy, rows=[(i, 1) for i in self.ids] + [(0x1000030, 0x18)] * 2)

    def show(self):
        self.ctx.put(0x09100000 + 0x44, struct.pack('<I', self.state))
        self.ctx.put(0x09100000 + 0xDE0, struct.pack('<17I', len(self.ids), *(self.ids + [0] * 16)[:16]))
        self.ctx.put(self.b.layout.t.motions['requested'], struct.pack('<I', self.req))

    def tick(self, held):
        held = frozenset(held)
        new, self.prev = held - self.prev, held
        for x in sorted(new - {'select'}):
            self.n += 1
            if self.n not in self.lose:
                self.press(x, held)
        if self.state == 0 and 'select' in held:
            self.state = 1
        elif self.state in (1, 2) and 'select' not in held:
            self.state = 0
        self.busy = max(0, self.busy - 1)
        if self.end and not self.busy:
            if self.end == 'circle':
                self.req = self.ids[self.row]
                self.played.append(self.req)
                self.b.snap.me.act = self.b.social._motion_act(self.req)
            self.state, self.end = 0, None
        self.show()

    def press(self, x, held):
        if self.state == 1 and x == 'square':
            self.state, self.row, self.busy = 7, 0, 3
        elif self.state in (1, 2) and x in S.DPAD:
            self.radio.append(x)
            self.state = 2
        elif self.state == 7 and not self.busy:
            if x in ('down', 'up'):
                self.row, self.busy = (self.row + (1 if x == 'down' else -1)) % len(self.ids), 2
            elif x in ('circle', 'cross'):
                self.busy, self.end = 5, x


def play_motion(want, ticks=260, hit=None, **kw):
    b, w, s = brain(level=9)
    ctx = MemCtx()
    b.snap = s
    bar = ToyBar(b, ctx, **kw)
    b.hit_tick = -10 ** 6
    b.social._schedule('motion', 0, motion=want, why='test')
    for t in range(ticks):
        b.ticks += 1
        if hit is not None and t == hit:
            b.hit_tick = b.ticks
        r = b.social.step(ctx, s, s.me) if b.social.proc else b.social.want(ctx, s, s.me)
        bar.tick(r[0] if r else ())
        if bar.played and t % 60 == 59:
            s.me.act = b.layout.t.act_stand
    return b, bar, [e for e in b.pending_events if e['kind'].startswith(('social_emote_', 'social_not', 'menu_', 'social_abort'))]


def test_motion_by_the_rows_ids():
    for offered in (0x1F, 0b10111, 0b11000, 0xFFFF):
        for want in range(5):
            b, bar, ev = play_motion(want, offered=offered)
            if offered >> want & 1:
                assert bar.played == [want] and ev[-1]['kind'] == 'social_emote_done' and bar.state == 0, (offered, want, ev)
            else:
                assert not bar.played and ev[-1]['kind'] == 'social_not_now', (offered, want, ev)
    # the list in another order than the bits: the row is read, not worked out
    b, bar, ev = play_motion(S.M_PROVOKE, order=[4, 2, 0, 1, 3])
    assert bar.played == [S.M_PROVOKE], (bar.played, ev)


def test_a_lost_press_never_plays_another_motion():
    # counted (until 21/12), one DOWN the game dropped played the motion above the wanted one
    for lost in range(1, 7):
        b, bar, ev = play_motion(S.M_VICTORY, lose=(lost,))
        assert bar.played in ([S.M_VICTORY], []) and bar.state == 0, (lost, bar.played, bar.state, ev)
        assert lost > 4 or bar.played == [S.M_VICTORY], (lost, ev)


def test_a_hit_closes_the_motion_list():
    # the list stayed open after a hit: the next presses went into it, not to the soldier (closed by CROSS only)
    seen = set()
    for hit in range(4, 24):
        b, bar, ev = play_motion(S.M_DEFEAT, hit=hit)
        assert bar.state == 0 and b.social.proc is None, (hit, bar.state, ev)
        seen |= {e['kind'] for e in ev}
    assert {'social_abort', 'menu_closed'} <= seen, seen


def test_radio_by_the_bars_state():
    b, w, s = brain(level=9, rule=1, team_of={0: 0, 1: 0})
    ctx = MemCtx()
    b.snap = s
    bar = ToyBar(b, ctx)
    b.social._start_radio(dict(code=S.R_ROGER, why='test'))
    for _ in range(60):
        b.ticks += 1
        r = b.social.step(ctx, s, s.me) if b.social.proc else None
        bar.tick(r[0] if r else ())
    assert bar.radio == [S.DPAD[S.R_ROGER // 4 - 1], S.DPAD[S.R_ROGER % 4]] and bar.state == 0, bar.radio


def deaths(kills, level=8):
    """[(killer, headshot)] one after the other -> the "0"s asked for: [(killer, reason)]."""
    b, w, s = brain(level=level)
    extra = type(s.psets[1])
    for pid in {k for k, _ in kills} - set(s.psets):
        p = extra.__new__(extra)
        p.id, p.team, p.name, p.round, p.total = pid, 1, 'P%d' % pid, (0,) * 40, (0,) * 40
        s.psets[pid] = p
    s.is_enemy = lambda pid: True
    for killer, hs in kills:
        b.social._kill_line(s, killer, 0, hs)
        b.ticks += 400
    return [(q['zero']['enemy'], q['zero']['cause']) for q in b.social.queue if q['kind'] == 'preset' and q.get('zero')]


def test_zero_for_the_same_killer_without_a_headshot():
    # Snake, A24: the same player, too many times in a row, never by a headshot
    assert deaths([(1, False)] * 3) == [(1, '3 without a headshot')]
    assert deaths([(1, False)] * 2) == []
    assert deaths([(1, False), (1, False), (2, False), (1, False), (1, False)]) == []       # another killer: again from 1
    assert deaths([(1, False), (1, False), (1, True), (1, False), (1, False)]) == []        # his headshot: again from 0
    assert deaths([(1, False), (1, False), (1, True), (1, False), (1, False), (1, False)]) == [(1, '3 without a headshot')]
    # the number by level (4 below 6.5, never up to 3), once per killer in 5 minutes
    assert deaths([(1, False)] * 3, level=5) == [] and deaths([(1, False)] * 4, level=5) == [(1, '4 without a headshot')]
    assert deaths([(1, False)] * 9, level=3) == []
    assert len(deaths([(1, False)] * 9)) == 1
    # A15's other trigger stays: headshots in a row
    assert deaths([(1, True)] * 3) == [(1, '3 headshot')]


def test_a_knife_is_no_rocket():
    """[TEST a18_knives, 22/12]: every death within 6 s of a knock-down was called the RPG-7 combo, two by a knife among them."""
    def cause(dist):
        b, w, s = brain(level=8)
        so = b.social
        so.board = None
        s.me.pos, s.works[1].pos = (0.0, 0.0, 0.0), (float(dist), 0.0, 0.0)
        s.me.act = min(a for a in s.me.t.act_down if a != 0x32)
        assert s.me.down
        so.tick(Ctx(), s)                                    # down: who stands beside him?
        s.works[1].pos = (9000.0, 0.0, 0.0)
        for _ in range(40):
            b.ticks += 1
            so.tick(Ctx(), s)
        so._kill_line(s, 1, 0, False)
        return [e['cause'] for e in b.pending_events if e['kind'] == 'killed_by'], so.deaths_row.get(1, 0), so.body_row
    assert cause(900) == (['close combat'], 0, (1, 1))       # his knife: a body kill like any other for the "0"
    assert cause(15000) == (['rpg combo'], 1, (1, 1))


def test_an_unseen_victim_is_not_known_to_be_back():
    # H11: his LIFE is on no screen; the doll knows he is back when it sees him, or when the body it stands over is gone
    b, w, s = brain(level=9)
    so = b.social
    so.board = None
    v = s.works[1]
    s.me.pos = (0.0, 0.0, 0.0)
    v.pos, v.life = (3000.0, 0.0, 0.0), 0
    c = b.perc.contacts.setdefault(1, __import__('brain.perception', fromlist=['x']).Contact(1))
    c.pos, c.seen, c.dead = v.pos, False, True
    so._kill_line(s, 0, 1, True)
    v.life = 200                                             # alive again in memory, his copy still lies there
    b.ticks += 50
    so.tick(Ctx(), s)
    assert 1 in so.victims
    v.pos = (40000.0, 0.0, 0.0)                              # the body beside the doll is gone
    so.tick(Ctx(), s)
    assert 1 not in so.victims
    v.pos = (30000.0, 0.0, 0.0)
    c.pos, c.dead = v.pos, True
    so._kill_line(s, 0, 1, True)
    b.ticks += 50
    v.pos = (90000.0, 0.0, 0.0)                              # far away and unseen: not known
    so.tick(Ctx(), s)
    assert 1 in so.victims
    c.seen, c.dead = True, False                             # there he is
    so.tick(Ctx(), s)
    assert 1 not in so.victims


def send(code, ticks=400, hit=None, host=False, **kw):
    """One preset sent on the toy menu -> (toy, events). hit: the tick the doll is hit."""
    b, w, s = brain(level=8)
    b.host = host
    b.social.board = None
    b.hit_tick = -10 ** 6
    ctx = Ctx()
    linger = kw.pop('linger', 0)
    menu = with_menu(b, s, ctx, host=host, **kw)
    menu.linger = linger
    b.social._schedule('preset', 0, life=6000, code=code, why='test')
    for t in range(ticks):
        b.ticks += 1
        if hit is not None and t == hit:
            b.hit_tick = b.ticks
        r = b.social.want(ctx, s, s.me) if b.social.proc is None else b.social.step(ctx, s, s.me)
        menu.tick(b.taps.apply(set(r[0]) if r else set()))
        if b.social.proc is None and (menu.done or t > (hit or 10 ** 6) + 60):
            break
    return menu, [e['kind'] for e in b.pending_events]


def test_every_preset_by_its_code():
    b, w, s = brain(level=8)
    for row, n, first in b.layout.t.presets:
        if row == 6:
            continue                                         # RULES: never sent
        for code in (first, first + 3, first + n - 1):
            m, ev = send(code, host=bool(code & 1), white_flag='forbidden')
            assert m.done == ['preset 0x%X' % code] and 'message_sent' in ev and not m.field, (hex(code), m.done, ev)


def test_the_game_closes_the_menu_after_a_message():
    # pp6: the menu goes by itself 11 ticks after the send: no START then, it could open it again
    m, ev = send(0x2C, linger=11)
    assert m.done == ['preset 0x2C'] and m.log.count('start') == 1 and m.state == 0 and not m.field, m.log


def test_a_lost_press_never_sends_another_message():
    # code audit L6: counted, one DOWN missed said something else; now the phrase under the bar is read before it goes
    for a in range(1, 14):
        m, ev = send(0x2C, lose=(a,), ticks=600)             # THANKS: category 3, phrase 6
        assert m.done in ([], ['preset 0x2C']) and not m.field and m.state == 0, (a, m.done, m.log, m.field)


def test_hit_while_sending_the_menu_is_closed():
    for t in range(1, 60):
        m, ev = send(0x2C, hit=t)
        assert m.state == 0 and m.done in ([], ['preset 0x2C']) and not m.field, (t, m.state, m.log, m.field)


def test_the_menu_check_reads_the_menu():
    # code audit L7: at a round's end nobody can move, START was pressed on nothing. MPO+: the menu's state says it
    for state, want in ((0, []), (3, ['start'])):
        b, w, s = brain(level=8)
        b.snap = s
        menu = ToyMenu()
        menu.state = state
        ctx = Ctx()
        ctx.read = menu.read
        b.social._start_close('pause menu')
        pressed = []
        for _ in range(60):
            b.ticks += 1
            if b.social.proc is None:
                break
            held, st = b.social.step(ctx, s, s.me)
            menu.tick(held)
            pressed += [x for x in held if not pressed or pressed[-1] != x]
        assert b.social.proc is None and menu.state == 0 and pressed == want, (state, pressed)
    # another menu (the chat window) at a round's end: no press either
    b, w, s = brain(level=8)
    b.snap = s
    s.room.phase = 4
    b.social._start_close('chat window')
    held, st = b.social.step(Ctx(), s, s.me)
    assert not held and b.social.proc is None


def test_taunt_waits_for_the_victims_camera():
    b, w, s = brain(level=9)
    b.rng.random = lambda: 0.0
    b.perc.contacts.clear()
    b.social._kill_line(s, 0, 1, False)                 # a kill, no body place known: a taunt
    q = [x for x in b.social.queue if x['kind'] == 'motion']
    # the taunts in the doll's own order (brain/taste.py: PROVOKE first for most dolls)
    assert q and q[0]['due'] - b.ticks >= S.CAM_FROM and q[0]['motion'] == b.social.chat.pool('taunt'), b.social.queue
    assert set(q[0]['motion']) >= set(S.TAUNTS)


if __name__ == '__main__':
    for k, f in list(globals().items()):
        if k.startswith('test_'):
            f()
            print(k, 'ok')
