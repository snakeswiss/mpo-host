# SPDX-License-Identifier: GPL-2.0-or-later
"""Taste profiles and the chatter (brain/taste.py, brain/chatter.py) on toy data: tastes differ per name and stay the
same for a name; the keyboard paths; the chat window's new lines; a typed "gg" sent and checked; answers to players'
presets and to the host's notices; sorry after a team kill; thanks to the ally who saved it; the pause menu looked
at while dead and closed before the respawn.
  python3 -B -m pytest brain/tests/test_chatter.py"""
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain.perception import Contact           # noqa: E402
from brain import chatter as C                 # noqa: E402
from brain import game as G                    # noqa: E402
from brain.taste import Taste, TYPED, POOLS    # noqa: E402
from test_social import MemCtx, ToyBar, brain  # noqa: E402
from toymenu import ToyMenu                    # noqa: E402
from hostnet.names import default_name         # noqa: E402

CHAT_HANDLE = 0x089CA508                       # MPO+ US (messages.chat)
CH = 0x0899E000 >> 4
CHAT = CH << 4


def test_taste_differs_per_name_and_stays():
    a, a2, b = Taste(default_name(1)), Taste(default_name(1)), Taste(default_name(2))
    assert a.summary() == a2.summary()
    tastes = [Taste(default_name(i)).summary() for i in range(1, 9)]
    assert len({str(t) for t in tastes}) == 8
    for k, pool in POOLS.items():
        assert sorted(a.motions[k]) == sorted(pool) and a.motions[k][-1] == pool[-1]
    for kind, words in TYPED.items():
        for w in words:
            assert set(w) <= C.TYPEABLE, w


def put_lines(ctx, lines):
    ctx.put(CHAT_HANDLE, struct.pack('<I', CH))
    ctx.put(CHAT + 0x18, struct.pack('<I', CH))
    ctx.put(CHAT + 0xF4C, struct.pack('<I', len(lines)))
    for i, (snd, text) in enumerate(lines):
        ctx.put(CHAT + 0xF50 + i, bytes([snd]))
        ctx.put(CHAT + 0xF5C + 0x60 * i, text.encode() + b'\0')


def test_chat_window_new_lines():
    ctx = MemCtx()
    win = C.ChatWindow(C.table_section('ULUS10290', 'messages.chat'))
    put_lines(ctx, [(1, 'hi')])
    assert win.new(ctx) == []
    put_lines(ctx, [(0, 'gg'), (1, 'hi')])
    assert win.new(ctx) == [(0, 'gg')]
    put_lines(ctx, [(1, 'GG'), (0, 'gg'), (1, 'hi')])
    assert win.new(ctx) == [(1, 'GG')]


def setup(level=7, rule=0, team_of=None):
    b, w, s = brain(level=level, rule=rule, team_of=team_of)
    b.snap = s
    b.hit_tick = -10 ** 6
    ch = b.social.chat
    ch.tick(MemCtx(), s)                                    # the taste and the chat window
    return b, w, s, ch


AZ, DIG = ('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), ('0123456789!"#$%&\'()]^_`', '*+,-./:;<=>?@[')
# the pages {number: its two rows} and the one it opens on; US, EU and JP (JP's kana shortened)
KEYBOARDS = {
    'US': ({2: AZ, 3: DIG}, 2),
    'EU': ({0: ('ABCÇÀÁÂÄDEFÈÉÊËGHIÌÍÎÏ', 'abcçàáâädefèéêëghiìíîï'), 1: ('JKLMNOÑÒÓÔÖŒPQRSßTUVÙÚÛÜW', 'jklmnoñòóôöœpqrs tuvùúûüw'),
            2: ('XYZ', 'xyzÿ'), 3: ('0123456789.,!¡?¿/-=_&^@"*', '+#$%«»<>\'`:;()[]')}, 0),
    'JP': ({0: ('アイウエオ', 'カキクケコ'), 1: ('ァィゥェォッ', 'ガギグゲゴ'), 2: AZ, 3: DIG}, 0)}


def test_the_playing_hosts_notice_is_answered_by_the_next_doll():
    # the host bot plays too and has the lowest id: it skips its own notice, so the doll after it answers (until 21/12: nobody)
    b, w, s, ch = setup()
    b.rng.random = lambda: 0.0
    b._is_real = lambda n: False
    s.my_id = 1
    b.social._heard(s, dict(list=1, code=C.N_READY, sender=0, target=0, life=100, type=0x10, poster=0))
    assert [x['code'] for x in b.social.queue if x['kind'] == 'preset'] == [ch.code('yes')], b.social.queue
    # a player's own line still gets one answer, from the lowest of all
    del b.social.queue[:]
    b._is_real = lambda n: n == 'P2'
    b.social._heard(s, dict(list=1, code=ch.code('can_i_play'), sender=2, target=0, life=100, type=0x10, poster=2))
    assert not b.social.queue, b.social.queue


class ToyChat(ToyBar):
    """The chat window behind the command bar as the probe ml2 read it (21/12): SELECT + CIRCLE opens the keyboard, pages of
    two rows, DOWN on the last row goes to the next page; CIRCLE puts a letter, SQUARE takes one back, SELECT or START sends
    and empties the text, the window stays open; CROSS closes it."""

    def __init__(self, b, ctx, disc='US', **kw):
        self.pages, self.first = KEYBOARDS[disc]
        self.open, self.page, self.r, self.c, self.text, self.lines, self.preset = 0, self.first, 0, 0, '', [(1, 'hi')], False
        super().__init__(b, ctx, **kw)

    def key(self):
        return self.pages[self.page][self.r][self.c]

    def show(self):
        super().show()
        put_lines(self.ctx, self.lines)
        self.ctx.put(CHAT + 0x40, struct.pack('<II', 4 if self.open else 0, 4 if self.preset else self.page))
        self.ctx.put(CHAT + 0xC98, self.text.encode().ljust(0x60, b'\0'))
        n, rows = len(self.text.encode()), self.pages[self.page]
        self.ctx.put(CHAT + 0xCF8, bytes([0, n, n, self.c, self.r, len(rows[0]), len(rows[1]), 2]))
        for r, row in enumerate(rows):
            for c in range(32):
                self.ctx.put(CHAT + 0xD00 + 8 * c + 4 * r, (row[c] if c < len(row) else '').encode().ljust(4, b'\0'))

    def press(self, x, held):
        if not self.open:
            if self.state == 1 and x == 'circle':
                self.open, self.page, self.r, self.c = 4, self.first, 0, 0
            else:
                super().press(x, held)
        elif x == 'cross':
            self.open = 0
        elif x == 'triangle':
            self.preset = not self.preset
        elif x in ('up', 'down'):
            self.r += 1 if x == 'down' else -1
            if not 0 <= self.r <= 1:
                nr = sorted(self.pages)
                self.page = nr[(nr.index(self.page) + (1 if self.r > 1 else -1)) % len(nr)]
                self.r = 0 if self.r > 1 else 1
            self.c = min(self.c, len(self.pages[self.page][self.r]) - 1)
        elif x in ('left', 'right'):
            self.c = (self.c + (1 if x == 'right' else -1)) % len(self.pages[self.page][self.r])
        elif x == 'circle':
            self.text += self.key()
        elif x == 'square':
            self.text = self.text[:-1]
        elif x == 'start':
            self.sent()

    def sent(self):
        if self.text:
            self.lines, self.text = [(0, self.text)] + self.lines[:3], ''

    def tick(self, held):
        select = 'select' in held and 'select' not in self.prev
        if self.open and select:
            self.n += 1
            if self.n not in self.lose:
                self.sent()
        super().tick(held if not self.open else set(held) - {'select'})
        self.prev = frozenset(held)


def type_line(word, ticks=700, hit=None, **kw):
    b, w, s, ch = setup()
    ctx = MemCtx()
    toy = ToyChat(b, ctx, **kw)
    ch.window.new(ctx)
    b.social._schedule('chat', 0, word=word, team=False, why='test')
    for t in range(ticks):
        b.ticks += 1
        if t == hit:
            b.hit_tick = b.ticks
        r = b.social.step(ctx, s, s.me) if b.social.proc else b.social.want(ctx, s, s.me)
        toy.tick(r[0] if r else ())
    return b, toy, [e for e in b.events if e['kind'].startswith(('chat_', 'menu_', 'social_abort'))]


@pytest.mark.parametrize('disc', KEYBOARDS)
@pytest.mark.parametrize('word', ['gg', 'GG', '0', 'sry', 'ty', 'nice', 'gg!', 'z0AX'])
def test_a_typed_line_is_sent_and_checked(word, disc):
    b, toy, ev = type_line(word, disc=disc)
    assert toy.lines[0] == (0, word) and len(toy.lines) == 2 and not toy.open and b.social.proc is None, (toy.lines, ev)
    assert [e for e in ev if e['kind'] == 'chat_sent' and e['word'] == word], ev


def test_a_lost_press_never_sends_another_word():
    # counted (until 21/12), one dropped press typed another letter, sent to everybody
    for lost in range(1, 26):
        b, toy, ev = type_line('sry', lose=(lost,))
        assert toy.lines in ([(0, 'sry'), (1, 'hi')], [(1, 'hi')]) and not toy.open, (lost, toy.lines, ev)
        assert toy.lines[0] == (0, 'sry'), (lost, ev)


def test_a_wrong_letter_and_the_preset_page_are_put_right():
    k = dict(page=2, row=0, col=0, text='x', keys={'g': (1, 6)})
    assert C.Chatter._key(k, 'gg') == 'square' and C.Chatter._key(dict(k, page=4), 'gg') == 'triangle'


def test_a_hit_closes_the_chat_window():
    for hit in range(3, 60, 3):
        b, toy, ev = type_line('nice', hit=hit)
        assert not toy.open and b.social.proc is None, (hit, ev)
        assert toy.lines in ([(1, 'hi')], [(0, 'nice'), (1, 'hi')]), (hit, toy.lines)


def test_answers_to_presets_and_host_notices():
    b, w, s, ch = setup()
    b.rng.random = lambda: 0.0
    code = ch.code
    b.social._heard(s, dict(list=1, code=code('can_i_play'), sender=1, target=0, life=100, type=0x10, poster=1))
    b.social._heard(s, dict(list=1, code=3, sender=1, target=0, life=100, type=0x10, poster=1))     # ARE YOU READY?
    b.social._heard(s, dict(list=1, code=0x0E, sender=1, target=0, life=100, type=0x10, poster=1))  # HELLO (greeted)
    b.social._heard(s, dict(list=1, code=code('good_game'), sender=1, target=0, life=100, type=0x10, poster=1))
    q = [(x['kind'], x.get('code'), x.get('word')) for x in b.social.queue]
    assert ('preset', code('yes'), None) in q, q
    assert ('preset', 0x0E, None) in q                       # HELLO answered (social.py)
    assert ('preset', code('good_game'), None) in q or ('chat', None, ch.taste.typed('gg')) in q, q


def test_sorry_after_a_team_kill_and_thanks_when_saved():
    b, w, s, ch = setup(rule=1, team_of={0: 0, 1: 0})
    b.rng.random = lambda: 0.0
    b.social._kill_line(s, 0, 1, False)                     # the doll killed its teammate P1
    q = [x for x in b.social.queue if x['kind'] in ('preset', 'chat')]
    assert q and (q[0].get('code') == ch.code('sorry') or q[0].get('word') == ch.taste.typed('sorry')), q
    b2, w2, s2, ch2 = setup(rule=1, team_of={0: 0, 1: 0})
    s2.psets[2] = s2.psets[1].__class__.__new__(s2.psets[1].__class__)
    p2 = s2.psets[2]
    p2.id, p2.team, p2.name, p2.round, p2.total = 2, 1, 'P2', (0,) * 40, (0,) * 40
    b2.rng.random = lambda: 0.0
    c = Contact(2)                                          # P2 (an enemy) in its sight while it was hit
    b2.ticks = max(b2.ticks, 100)
    b2.hit_tick = c.seen_tick = b2.ticks - 5
    b2.perc.contacts[2] = c
    b2.social._kill_line(s2, 1, 2, False)                    # its teammate P1 killed him
    q2 = [x for x in b2.social.queue if x['kind'] in ('preset', 'chat', 'motion')]
    assert q2 and (q2[0].get('code') == ch2.code('thanks') or q2[0].get('word') == ch2.taste.typed('thanks')), q2


def test_real_players_typed_gg_answered_once():
    b, w, s, ch = setup()
    b.rng.random = lambda: 0.0
    ch.chat_ok = True
    ch._chat_line(s, 1, 'GG!')
    ch._chat_line(s, 1, 'gg')
    q = [x for x in b.social.queue if x['kind'] == 'chat']
    assert len(q) == 1 and q[0]['word'] == ch.taste.typed('gg'), q


def look(white_flag, page, host=False, respawn=None):
    """A look at the pause menu on the toy menu of toymenu.py: -> (toy, events, the presses)."""
    b, w, s, ch = setup()
    b.host = host
    menu = ToyMenu(host=host, white_flag=white_flag)
    ctx = MemCtx()
    below = ctx.read
    ctx.read = lambda a, n: menu.read(a, n, below)
    s.room.real_combat = False
    ch.taste.curious = 1.0
    b.rng.random = lambda: 0.0
    b.rng.choice = lambda xs: page if page in xs else xs[0]
    if not page:
        seq = iter([0.0, 0.9])
        b.rng.random = lambda: next(seq, 0.9)
    s.me.life, s.me.act = 0, G.ACT_DEAD
    b.dead_since = b.ticks
    for t in range(260):
        b.ticks += 1
        b.snap = s
        if respawn is not None and t == respawn:
            s.me.life, s.me.act = 200, 1
        if b.social.proc is not None:
            b.social.step(ctx, s, s.me)
        elif s.me.life == 0:
            b.social.dead(ctx, s, s.me)
        held = b.taps.apply(set())
        menu.tick(held)
    return menu, b, [e for e in b.events if e['kind'].startswith('pause')]


def test_pause_look_while_dead():
    for flag in ('greyed', 'forbidden'):
        for page, rid in ((None, None), ('RULES', 6), ('VIEW RULE SETTINGS', 9)):
            m, b, ev = look(flag, page)
            assert m.done == ([rid] if rid else []) and not m.field, (flag, page, m.done, m.log)
            done = [e for e in ev if e['kind'] == 'pause_look_done']
            assert done and not done[0]['failed'] and done[0]['menu_state'] == 0 == m.state, (flag, page, ev)
            assert done[0]['tick'] <= b.dead_since + 190, ev                  # before the respawn (about 198 ticks)
    # respawned in the middle of it: closed at once, nothing chosen, no press to the soldier
    m, b, ev = look('forbidden', 'RULES', respawn=75)
    assert m.state == 0 and m.done == [] and not m.field and ev[-1]['respawned'], (m.log, ev)
    b, w, s, ch = setup()
    ctx = MemCtx()
    # Real Combat: never
    b3, w3, s3, ch3 = setup()
    ch3.taste.curious = 1.0
    b3.rng.random = lambda: 0.0
    s3.room.real_combat = True
    s3.me.life, s3.me.act = 0, G.ACT_DEAD
    b3.dead_since = b3.ticks
    for _ in range(100):
        b3.ticks += 1
        assert b3.social.dead(ctx, s3, s3.me) is None
