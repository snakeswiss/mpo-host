# SPDX-License-Identifier: GPL-2.0-or-later
"""More of what players say and do (COVERAGE 4.2 item 11, social part): SHORT MESSAGES beyond the greetings where a
player would use them, the motions each save offers (by the doll's taste), a few typed lines in the MPO+ chat window
("gg", "0", "ty", "sry": the project's default D8 b), and a look at the pause menu now and then while dead. Owned by
social.Social (`self.chat`): it plans into Social's queue and runs its own two procedures ('chat', 'pause') when
Social hands them over.

What it reads is what a player's screen shows: the message slots (social.Board, through Social._heard), the chat
window's four lines (sender id and text, MEMORY_MAP 15.5: actor = (u32 at the handle) << 4, count +0xF4C, senders
+0xF50, texts +0xF5C + 0x60 x line), the kill feed. Game text is never read or kept: presets are codes. Players' own
typed lines are read (that is what the chat window shows), only to answer a "gg".

Codes (MEMORY_MAP 15.2, category first code + row; the same on every disc's categories 0 to 5): see PRESET below."""
import json
import os
import struct

from . import game as G
from .barlists import OPEN
from .taste import Taste

U32 = struct.Struct('<I')

# SHORT MESSAGES as (category row, phrase row): the code is the disc's first code of the category + the row
PRESET = {
    'can_i_play': (0, 4), 'better_go': (0, 5), 'good_game': (0, 6), 'seeya': (0, 7),
    'lets_keep': (1, 2), 'whats_next': (1, 7),
    'wait': (2, 2), 'lets_start': (2, 5), 'good_job': (2, 6),
    'annihilated': (3, 0), 'shouldve_flag': (3, 1), 'fulton_miss': (3, 2), 'they_got_it': (3, 3),
    'messed_up': (3, 4), 'continue': (3, 5), 'thanks': (3, 6), 'congrats': (3, 7),
    'rookie': (4, 0), 'go_easy': (4, 1), 'show_me': (4, 2), 'best_shot': (4, 3), 'leave_it': (4, 4),
    'next_mine': (4, 5), 'too_good': (4, 6), 'fun': (4, 7),
    'roger': (5, 0), 'no_good': (5, 1), 'sorry': (5, 2), 'please': (5, 3), 'yes': (5, 4), 'no': (5, 5),
    'agree': (5, 6), 'disagree': (5, 7),
}
# the host's notices (list 1 codes 1..8, brain/roomtools.py)
N_READY, N_LAST_ROUND, N_ONE_MORE_ROUND, N_LAST_MAP, N_ONE_MORE_MAP = 3, 4, 5, 6, 7
# kill feed (list 2, code = type): 0x06 "The Kerotan was captured by <o>!", 0x0A Friendly Fire
K_KILLED, K_KILLED_HS, K_CAPTURED, K_FRIENDLY_FIRE = 0x03, 0x04, 0x06, 0x0A

# what a typed line may hold: on the keyboards of all three MPO+ discs, each on another page (RE 21/12)
TYPEABLE = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!')

_TABLES = {}


def table_section(disc, key):
    """A section of the disc's address table (tools/re/addr/<DISC>.json), or None."""
    if disc not in _TABLES:
        p = os.path.join(G.ADDR_DIR, disc + '.json')
        try:
            _TABLES[disc] = json.load(open(p))
        except (OSError, ValueError):
            _TABLES[disc] = {}
    v = _TABLES[disc]
    for k in key.split('.'):
        v = v.get(k) if isinstance(v, dict) else None
    return v


def _hex(v, d=None):
    if v is None:
        return d
    return int(v, 16) if isinstance(v, str) else int(v)


class ChatWindow:
    """The MPO+ chat window's four lines (newest on top)."""

    def __init__(self, sec):
        self.handle = _hex(sec['handle'])
        self.open_off = _hex(sec.get('open'), 0x40)
        self.count_off = _hex(sec.get('count'), 0xF4C)
        self.sender_off = _hex(sec.get('sender'), 0xF50)
        self.text_off = _hex(sec.get('text'), 0xF5C)
        self.stride = _hex(sec.get('text_stride'), 0x60)
        self.n = int(sec.get('max_lines', 4))
        self.prev = None

    def actor(self, ctx):
        h = U32.unpack(ctx.read(self.handle, 4))[0]
        a = (h << 4) & 0xFFFFFFFF
        if not h or not G.is_ram(a):
            return None
        return a if U32.unpack(ctx.read(a + 0x18, 4))[0] in (h, self.handle) else None

    def read(self, ctx):
        """(open flag, [(sender, text)] newest first) or None."""
        try:
            a = self.actor(ctx)
            if a is None:
                return None
            opened = U32.unpack(ctx.read(a + self.open_off, 4))[0]
            cnt = min(self.n, U32.unpack(ctx.read(a + self.count_off, 4))[0])
            snd = ctx.read(a + self.sender_off, self.n)
            lines = []
            for i in range(cnt):
                t = ctx.read(a + self.text_off + self.stride * i, self.stride).split(b'\0')[0]
                lines.append((snd[i], t.decode('latin-1', 'replace')))
            return opened, lines
        except Exception:  # noqa: BLE001 (a stage change under the read)
            return None

    def keyboard(self, ctx):
        """The open window's {page, row, col, text, keys}, None when it is closed. +0x44 the page (4 = PRESET), +0xC98 the text
        typed so far, +0xCF9 its length, +0xCFB the key's column, +0xCFC its row on the page; the open
        page's own keys: row lengths +0xCFD / +0xCFE, rows +0xCFF, the key at (column c, row r) +0xD00 + 8c + 4r, its UTF-8
        bytes. The layouts differ: US two pages, EU four with accents, JP four,
        the first two katakana. `keys` = {letter: (row, column)} of the open page."""
        try:
            a = self.actor(ctx)
            if a is None or not U32.unpack(ctx.read(a + self.open_off, 4))[0]:
                return None
            page, m = U32.unpack(ctx.read(a + 0x44, 4))[0], ctx.read(a + 0xC98, 0x168)
            keys = {}
            for r in range(min(m[0x67], 2)):
                for c in range(min(m[0x65 + r], 32)):
                    ch = m[0x68 + 8 * c + 4 * r:0x6C + 8 * c + 4 * r].split(b'\0')[0].decode('utf-8', 'replace')
                    if ch.strip():
                        keys.setdefault(ch, (r, c))
            return dict(page=page, row=m[0x64], col=m[0x63], keys=keys,
                        text=m[:min(m[0x61], 0x60)].split(b'\0')[0].decode('utf-8', 'replace'))
        except Exception:  # noqa: BLE001 (a stage change under the read)
            return None

    def new(self, ctx):
        """Lines added since the last call (the first call only learns what is there)."""
        r = self.read(ctx)
        if r is None:
            return []
        cur = r[1]
        prev, self.prev = self.prev, cur
        if prev is None or cur == prev:
            return []
        for k in range(1, len(cur) + 1):
            if cur[k:] == prev[:len(cur) - k]:
                return cur[:k]
        return cur


class Chatter:
    def __init__(self, social):
        self.s = social
        self.b = social.b
        self.taste = None
        self.window = None
        self.said_n = 0                        # optional lines this match
        self.last_line_t = -10 ** 6
        self.answered = set()                  # (player id, kind) answered once a match
        self.round_pending = None              # (won, tick) of the last round's end, said at the next round
        self.loss_seen = 0                     # Real Combat losses counted (b.pending_loss rising)
        self.deaths_by = {}                    # real enemy id -> deaths to him in a row (any kind)
        self.humble_done = False
        self.humble_pending = None
        self.pause_death = None                # the death tick whose pause look was decided
        self.chat_ok = None                    # the disc has the chat window (MPO+)

    # ---- helpers ----------------------------------------------------------------------------------------------
    def _taste(self, snap):
        if self.taste is None:
            p = snap.psets.get(snap.my_id) if snap is not None else None
            key = p.name.strip() if p is not None and p.name and p.name.strip() else 'doll%d' % self.b.level.number
            self.taste = Taste(key)
            self.b.event('taste', **self.taste.summary())
        return self.taste

    def code(self, name):
        cat, row = PRESET[name]
        c = next((c0 for r, n, c0 in self.b.layout.t.presets if r == cat), None)
        return None if c is None else c + row

    def pool(self, kind):
        t = self.taste or Taste('doll%d' % self.b.level.number)
        return t.motions[kind]

    def _rate_ok(self, gap=800):
        t = self.taste
        cap = 3 + int(6 * (t.chatty if t else 0.5))
        return self.b.ticks - self.last_line_t > gap and self.said_n < cap

    def say(self, name, why, delay=(1.5, 3.5), typed=None, life=600, team=False, need_rate=True):
        """Queue a preset (or its typed form, by taste) for Social's next safe moment."""
        code = self.code(name)
        if code is None or (need_rate and not self._rate_ok()):
            return False
        if self.b.ticks - self.s.said.get(('preset', code), -10 ** 6) < 400:
            return False                      # somebody said it just now
        t = self.taste
        d = int(20 * self.b.rng.uniform(*delay))
        if t is not None:
            d = t.delay(d)
        if typed and t is not None and self.chat_ok and self.b.rng.random() < t.typer:
            self.s._schedule('chat', d, life=life, word=t.typed(typed), team=team, why=why + ' (typed)')
        else:
            self.s._schedule('preset', d, life=life, code=code, why=why)
        self.last_line_t = self.b.ticks
        self.said_n += 1
        return True

    def motion(self, kind, why, delay=40, life=300, base=0.3):
        if not self.b.layout.t.motions or self.taste is None:
            return False
        if self.b.rng.random() >= self.taste.p(base, 'chatty'):
            return False
        self.s._schedule('motion', self.taste.delay(delay), life=life, motion=self.pool(kind), why=why)
        return True

    # ---- reading ----------------------------------------------------------------------------------------------
    def tick(self, ctx, snap):
        self._taste(snap)
        if self.chat_ok is None:
            sec = table_section(self.b.disc, 'messages.chat')
            self.chat_ok = bool(sec and sec.get('handle'))
            if self.chat_ok:
                self.window = ChatWindow(sec)
        if self.window is not None and self.b.ticks % 10 == 3:
            for sender, text in self.window.new(ctx):
                self._chat_line(snap, sender, text)
        # Real Combat: a death the fulton did not save (the brain's pending losses rising)
        pl = getattr(self.b, 'pending_loss', 0) or 0
        if pl > self.loss_seen and snap.room is not None and snap.room.real_combat:
            if snap.fulton_allowed and self.b.rng.random() < self.taste.p(0.12, 'chatty'):
                self.say('fulton_miss', 'a soldier lost: the fulton missed', delay=(4, 8), life=900)
        self.loss_seen = pl
        hp = self.humble_pending
        if hp is not None and self.b.ticks - hp[2] >= 40:
            self.humble_pending = None
            killer, n, t0 = hp
            if self.s.zero_at.get(killer, -10 ** 6) < t0:
                self.say('next_mine' if self.taste.cocky >= 0.9 else 'too_good',
                         '%d killed it %d times in a row' % (killer, n), delay=(10, 13), life=900)
        # the last round's result 1 s after its end (the round-win counters come at the end); its line once the next
        # round runs
        rp = self.round_pending
        if rp is not None and rp[0] is None and self.b.ticks - rp[1] >= 20:
            self.round_pending = rp = (bool(self.b._round_won(snap)), rp[1])
        if rp is not None and rp[0] is not None and snap.room is not None and snap.room.phase == 2 \
                and self.b._clock_live(snap.room):
            self.round_pending = None
            self._round_line(snap, *rp)

    def _chat_line(self, snap, sender, text):
        me = snap.my_id
        self.b.event('chat_heard', sender=sender, mine=sender == me, real=self.s._real(snap, sender),
                     length=len(text))
        if sender == me:
            p = self.s.proc
            if p is not None and p.get('kind') == 'chat' and text.strip() == p.get('word'):
                p['verified'] = True
            return
        w = text.strip().lower().rstrip('!.')
        if w in ('gg', 'ggs', 'gg wp', 'good game') and self.s._real(snap, sender) and self.s._lowest_doll(snap) \
                and (sender, 'gg') not in self.answered and self.chat_ok:
            self.answered.add((sender, 'gg'))
            if self.b.rng.random() < 0.6:
                self.s._schedule('chat', self.taste.delay(int(20 * self.b.rng.uniform(2, 5))), life=600,
                                 word=self.taste.typed('gg'), team=False, why='answer %d\'s typed gg' % sender)

    def heard(self, snap, r):
        """Every slot line heard (Social._heard): answers to players' presets and to the host's notices."""
        lst, code, frm = r['list'], r['code'], r['sender']
        me = snap.my_id
        if frm == me:
            return
        self._taste(snap)
        real = self.s._real(snap, frm)
        lowest = self.s._lowest_doll(snap, but=frm)
        t = self.taste
        if lst == 1 and 1 <= code <= 8:
            # a host notice (list 1, codes 1..8: only a host's menu sends them)
            if not lowest:
                return
            if code == N_READY and self.b.rng.random() < 0.8:
                self.say('yes', 'host asks: ready?', delay=(1, 3), need_rate=False)
            elif code in (N_ONE_MORE_MAP, N_ONE_MORE_ROUND) and self.b.rng.random() < t.p(0.6, 'polite'):
                self.say('agree', 'host: one more', delay=(1.5, 3.5))
            elif code in (N_LAST_ROUND, N_LAST_MAP) and self.b.rng.random() < t.p(0.35, 'chatty'):
                self.say('roger', 'host: the last one', delay=(1.5, 3.5))
            return
        if lst == 1 and real and lowest:
            key = None
            if code == self.code('good_game') or code == self.code('seeya'):
                key = ('gg' if code == self.code('good_game') else 'seeya')
                if (frm, key) not in self.answered and self.b.rng.random() < t.p(0.9, 'polite', hi=0.95):
                    self.answered.add((frm, key))
                    self.say('good_game' if key == 'gg' else 'seeya', 'answer %d\'s %s' % (frm, key),
                             typed='gg' if key == 'gg' else None, need_rate=False)
            elif code == self.code('can_i_play'):
                self.say('yes', 'answer %d: can I play?' % frm, delay=(1, 3), need_rate=False)
            elif code == self.code('lets_start') and self.b.rng.random() < 0.4:
                self.say('yes', 'answer %d: let\'s start' % frm)
            elif code in (self.code('good_job'), self.code('congrats')) and self.b.rng.random() < t.p(0.5, 'polite'):
                self.say('thanks', 'answer %d\'s praise' % frm, typed='thanks')
            elif code in (self.code('rookie'), self.code('go_easy')) and self.b.rng.random() < t.p(0.5, 'polite'):
                self.say('roger', 'answer %d: a rookie' % frm)
            elif code in (self.code('show_me'), self.code('best_shot')) and self.b.rng.random() < t.p(0.35, 'cocky'):
                self.say('leave_it', 'answer %d\'s challenge' % frm)
            return
        if lst == 2 and code == K_CAPTURED and self.s._team_rule(snap):
            if frm == me:
                self.motion('win', 'it captured the Kerotan', delay=20, base=0.35)
            elif snap.is_enemy(frm):
                if lowest and self.b.rng.random() < t.p(0.15, 'chatty'):
                    self.say('they_got_it', 'the enemy captured the Kerotan')
            elif real and self.b.rng.random() < t.p(0.35, 'polite'):
                self.say('good_job', 'ally %d captured the Kerotan' % frm, typed='nice')

    def kill_line(self, snap, killer, victim, headshot):
        me = snap.my_id
        t = self._taste(snap)
        team = self.s._team_rule(snap)
        if killer == me and victim != me and team and not snap.is_enemy(victim):
            # its own team kill (friendly fire on): sorry, at once
            self.say('sorry', 'team kill of %d' % victim, delay=(1, 2.5), typed='sorry', team=True, need_rate=False)
            if self.b.rng.random() < 0.5:
                self.motion('sorry', 'team kill', delay=80, base=0.6)
            return
        if team and killer not in (me, victim) and not snap.is_enemy(killer) and snap.is_enemy(victim):
            # an ally killed the enemy who was on the doll (its fight's target, or one it saw while it was hit, these 5 s)
            f = self.b.fight
            c = self.b.perc.contacts.get(victim) if self.b.perc else None
            on_me = self.b.hit_tick >= 0 and self.b.ticks - self.b.hit_tick < 100 and c is not None and c.seen_tick >= 0 \
                and self.b.ticks - c.seen_tick < 100
            if (f is not None and f.target.id == victim) or on_me:
                if self.s._real(snap, killer) or self.b.rng.random() < 0.3:
                    if self.b.rng.random() < t.p(0.45, 'polite'):
                        self.say('thanks', 'ally %d saved it' % killer, typed='thanks', team=True)
                    elif self.b.rng.random() < 0.3:
                        self.motion('thanks', 'ally %d saved it' % killer, delay=40, base=0.6)
            return
        if victim == me and killer != me and snap.is_enemy(killer) and self.s._real(snap, killer):
            n = self.deaths_by.get(killer, 0) + 1
            self.deaths_by[killer] = n
            if n >= 3 and not self.humble_done and self.b.rng.random() < 0.5:
                # decided 2 s later: not when the "0" was planned for the same deaths (Social._kill_line, after this)
                self.humble_done = True
                self.humble_pending = (killer, n, self.b.ticks)
        elif killer == me:
            self.deaths_by[victim] = 0

    def round_end(self):
        self.round_pending = (None, self.b.ticks)

    def _round_line(self, snap, won, t_end):
        """Said once the next round runs (the round result screen freezes everybody): by one doll only."""
        t = self.taste
        if not self.s._lowest_doll(snap) or self.b.ticks - t_end > 1600:
            return
        team = self.s._team_rule(snap)
        r = self.b.rng.random()
        if won and team and r < t.p(0.2, 'chatty'):
            self.say('continue', 'its team won the round')
        elif not won and r < t.p(0.18, 'cocky'):
            self.say('next_mine', 'it lost the round')
        elif not won and r < t.p(0.18, 'cocky') + t.p(0.1, 'humble'):
            self.say('too_good', 'it lost the round')

    # ---- typed chat (MPO+): SELECT + CIRCLE = the keyboard page; SELECT sends to all (START to the team); CROSS closes the
    # window. Every press follows what the window holds; counted until then: one press the game dropped
    # typed another letter for everybody to read ------------------------------------------------------------------------
    def start_chat(self, q):
        word = q.get('word') or ''
        if not word or not self.chat_ok or not set(word) <= TYPEABLE:
            self.b.event('chat_not_sent', word_len=len(word), why='no such key' if word else 'empty')
            return None
        self.s.proc = dict(kind='chat', k=0, t0=self.b.ticks, why=q['why'], word=word, phase='open', pt=self.b.ticks,
                           verified=False, q=q, code=None,
                           send='start' if q.get('team') and self.s._team_rule(self.b.snap) else 'select')
        self.b.event('chat_send', word=word, team=bool(q.get('team')), why=q['why'])
        self.b._shot_now = True
        return {'select'}, (0.0, 0.0)

    def window_open(self, ctx):
        r = self.window.read(ctx) if self.window is not None else None
        return bool(r and r[0])

    def _step_chat(self, ctx, me, p):
        b, t = self.b, self.b.ticks
        bar = self.s.bar
        hold = bar._held(p, t)
        if hold is not None:
            return hold, (0.0, 0.0)
        since, age = t - p.get('press_t', -99), t - p['pt']
        held = set()

        def go(x):
            p['phase'], p['pt'] = x, t
        if p['phase'] in ('send', 'sent') and self.window is not None:
            for sender, text in self.window.new(ctx):
                self._chat_line(b.snap, sender, text)            # (sets p['verified'] on the doll's own line)
        k = self.window.keyboard(ctx) if self.window is not None else None
        if p['phase'] == 'open':
            r = bar.read(ctx)
            if k is not None:
                go('type')
            elif age > 60 or r is None and age > 10:
                p['failed'] = 'the chat window does not open'
            elif r is not None and r['state'] == OPEN and since >= 8:
                held = bar._press(p, t, 'circle', ('select',))
            else:
                held = {'select'}
        elif p['phase'] == 'type':
            if k is None or age > 200 + 40 * len(p['word']):
                p['failed'] = 'the chat window closed' if k is None else 'the keyboard does not follow'
            elif since >= 4:
                if k['text'] == p['word']:
                    go('send')                                   # exactly the word, read in this tick
                    held = bar._press(p, t, p['send'])
                else:
                    held = bar._press(p, t, self._key(k, p['word']))
        elif p['phase'] == 'send':
            if k is None or k['text'] != p['word']:
                go('sent')                                       # the window took it: its text is empty again
            elif age > 30:
                p['failed'] = 'the line was not taken'
            elif since >= 12:
                held = bar._press(p, t, p['send'])
        elif p['phase'] == 'sent' and (p['verified'] or age > 40):
            p['failed'] = None if p['verified'] else 'no line of its own in the window'
            p['over'] = True
        if p.get('failed') or p.get('over'):
            b.event('chat_sent' if p['verified'] else 'chat_failed', word=p['word'], why=p['why'], ticks=t - p['t0'],
                    aborted=p.get('failed'), typed=k and k['text'])
            z = (p.get('q') or {}).get('zero')
            if z:
                b.event('zero_posted', enemy=z['enemy'], count=z['count'], cause=z['cause'], verified=p['verified'],
                        via='typed')
            if p['verified']:
                self.s.said[('chat', p['word'])] = t
            b._shot_now = True
            self.s.proc = None
            if self.window_open(ctx):
                self.s._start_shut('chat window')                # it stays open after a send
        return held, (0.0, 0.0)

    @staticmethod
    def _key(k, word):
        """The next press toward `word` from what the keyboard holds."""
        if k['page'] == 4:
            return 'triangle'                                    # the PRESET page: back to the keyboard
        if not word.startswith(k['text']):
            return 'square'                                      # a wrong letter: taken back
        at = k['keys'].get(word[len(k['text'])])
        if at is None:
            return 'down'                                        # not on this page: DOWN on its last row opens the next one
        row, col = at
        if k['row'] != row:
            return 'down' if k['row'] < row else 'up'            # the row first: the rows are not the same length
        if k['col'] != col:
            return 'right' if k['col'] < col else 'left'
        return 'circle'

    # ---- the pause menu now and then (while dead: the score table, sometimes RULES or VIEW RULE SETTINGS) ----------
    def dead(self, ctx, snap, me):
        """Called every dead tick (no procedure running): a look at the pause menu by taste, 3 s after the death,
        ended before the respawn (about 10 s); never in Real Combat (the fulton window, the white flag)."""
        b = self.b
        ds = b.dead_since
        t = self._taste(snap)
        if ds is None or self.s.proc is not None or self.pause_death == ds:
            return None
        if b.ticks - ds < 60:
            return None
        self.pause_death = ds
        test = self.s.test and not getattr(self, 'test_pause_done', False)    # --test-social: the first death
        if snap.room is None or snap.room.real_combat or b.room_proc or b.flag or (t.curious <= 0 and not test):
            return None
        if not test and b.rng.random() >= t.curious:
            return None
        self.test_pause_done = True
        rows = table_section(b.disc, 'menus.pause_rows_host' if b.host else 'menus.pause_rows_guest') or []
        page = None
        if b.rng.random() < 0.4:
            pick = [r for r in ('RULES', 'VIEW RULE SETTINGS') if r in rows]
            page = b.rng.choice(pick) if pick else None
        look = int(20 * b.rng.uniform(1.5, 2.8))
        if not b.pausemenu.known():
            return None
        # by the rows' ids (pausemenu.py): counted, a room that forbids the white flag gave the row after it
        pm = b.pausemenu
        steps = pm.open() + [('wait', look)]
        if page:
            steps += pm.goto(page) + pm.choose() + [('wait', int(20 * b.rng.uniform(1.5, 2.5)))]
        self.s.proc = dict(kind='pause', k=0, t0=b.ticks, why='a look at the pause menu', dead_ok=True, page=page,
                           deadline=ds + 160, q={}, rp=dict(kind='pause look', steps=steps + pm.close()))
        b.event('pause_look', page=page, since_death=b.ticks - ds)
        b._shot_now = True
        return set(), (0.0, 0.0)

    def _step_pause(self, ctx, me, p):
        b = self.b
        rp = p['rp']
        if not p.get('late') and (not me.dead or b.ticks > p['deadline']):
            # respawned during it, or soon: closed at once
            p['late'] = not me.dead
            p['deadline'] = 10 ** 9
            rp['steps'][:] = b.pausemenu.close()
        if b.ticks - p['t0'] in (30, 80):
            b._shot_now = True
        if b.pausemenu.run(ctx, b.snap, rp):
            return set(), (0.0, 0.0)
        if rp.pop('aborted', None):
            rp['steps'][:] = b.pausemenu.close()         # whatever it was: the menu closed, read
            p['failed'] = True
            return set(), (0.0, 0.0)
        m = b.pausemenu.read(ctx)
        b.event('pause_look_done', page=p['page'], failed=bool(p.get('failed')), menu_state=m and m['state'],
                ticks=b.ticks - p['t0'], respawned=bool(p.get('late')))
        self.s.proc = None
        return set(), (0.0, 0.0)

    def step(self, ctx, snap, me, p):
        if p['kind'] == 'chat':
            return self._step_chat(ctx, me, p)
        return self._step_pause(ctx, me, p)
