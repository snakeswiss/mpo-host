# SPDX-License-Identifier: GPL-2.0-or-later
"""The match PAUSE menu, driven by what the game holds: its state, the id of the row under the bar, the dialog's bar.

Why (21/12): END BATTLE, the host's notices and every HOST-ONLY MENU tool pressed DOWN a counted number of times. In a
room that forbids the white flag the bar skips that row, so each count was one
too far: no END BATTLE procedure and none of 8 notices worked in those rooms [logs of t5_*]. After a failure the menu
stayed open (TRIANGLE does not close it), the next START closed it, and the presses went to the soldier; the
second try answered with CIRCLE alone, which is NO. The menu's list has no fixed place in the heap.


RE's reading of the game's code (21/12):
- P = the pause screen's actor (handle at menus.eject_list `screen`); M = the pause menu's actor (handle at P + 0x40).
  M + 0x40: 0 closed, 1 / 2 opening, 3 the list is open. M + 0x44: bit 0 START allowed, bit 1 END BATTLE answered YES.
- W = the open lists' actor (handle at M + 0x228); its list elements, 0x58 bytes each, start at u32[W + 0x6C], count
  u32[W + 0x68]: element 0 the pause list, 10 the HOST-ONLY MENU, 11 the host's SHORT MESSAGES. Element + 0x4: 3 while
  this list has the focus, 0x1405 while a list opened from it has it; + 0x10 the bar's row, + 0x38 its
  descriptor D: row count D + 0x10, rows pointer D + 0x14; a row is 0x18 bytes, + 0x10 its id, + 0x14 its flags (0x10:
  the bar skips it; 0x8 alone: greyed, the bar stops on it).
- Pause rows' ids: ID below. END BATTLE is always the last row; the bar opens on row 0 and a fresh UP there wraps to it.
- A YES / NO dialog E = handle at M + 0x230, its list W2 = handle at E + 0xA8, L2 = u32[W2 + 0x6C]: row u32[L2 + 0x10],
  0 = YES, 1 = NO; it opens on NO.
- HOST-ONLY MENU rows' ids: 0 SHORT MESSAGES, 1 RESTART GAME, 2 SEND EJECTION WARNING, 3 EJECT PLAYER (2 and 3 greyed
  with nobody else in the room); the host's SHORT MESSAGES rows' ids are the notices' codes 1..8.
- The players' SHORT MESSAGES: element 1 the 8 categories (their rows carry no id), elements 2 to 9 the phrases,
  a row's id = the message's code. Read as `list`, the one that has the focus.
- START is ignored (not queued) while the game does not allow it: M + 0x44 bit 0 clear, or one of its big screens is up
  (P + 0x6C & 0x83E: 0x821 on the rule card, bit 0 of M + 0x44 still set, START lost).
- A death closes the menu, dialog included; it can be opened while dead.

MPO classic (RE's reading, 21/12):
 the
same code in the map's stage module, with the parts below at other places. P's handle is stage base + CLASSIC[disc]
['screen'][stage], or found on any other map by the code that clears it (KILL); W and E lie elsewhere in M. The pause list
is W's element 0, the HOST-ONLY MENU 10, the host's messages 11 as on MPO+; the one with the focus is told by its rows'
ids: HOST-ONLY MENU 0..3, the host's SHORT MESSAGES 1..8, anything else `list` (the players' SHORT MESSAGES: the phrases'
ids are their codes). The rows' ids are MPO+'s, without VIEW RULE SETTINGS; no row is ever skipped. A press before
state 3 is lost there.

Use, in a room procedure (MpoBrain._room_rules): steps = b.pausemenu.open() + b.pausemenu.goto('END BATTLE') +
b.pausemenu.choose() + b.pausemenu.yes(). Each step reads the menu again; when it is not as expected for too long, the
procedure stops: rp['aborted'] says why, no further press is made, and close() puts the menu away.
:
 every word above
read as RE says; the brain's `leave`: YES taken 3.0 s after the order, back in the lobby after 7.3 s."""
import re
import struct

ID = {'SHORT MESSAGES': 3, 'WHITE FLAG': 1, 'HOST-ONLY MENU': 2, 'SUICIDE': 4, 'RULES': 6, 'VIEW RULE SETTINGS': 9,
      'ADD TO FRIEND LIST': 5, 'GAME OPTIONS': 7, 'END BATTLE': 8}
NAME = {v: k for k, v in ID.items()}
OPEN = 3
# MPO classic: where the screen's handle is in the stage module per map, and W and E in M
CLASSIC = {
    'ULES00645': dict(w=0x220, e=0x228, screen={'n01': 0x33720, 'n02': 0x37360, 'n11': 0x32FF0, 'n15': 0x31CA0, 'n16': 0x304F0,
                                                'n17': 0x32590}),
    'ULUS10202': dict(w=0x1D8, e=0x1E0, screen={'n02': 0x35C40}),
    'ULJM05193': dict(w=0x1D8, e=0x1E0, screen={'n02': 0x35C80}),
}
# the stage code that clears that handle, one place in each of the 7 classic modules at hand (rec/findp.py); ?? = any
KILL = ('f0 ff bd 27 00 00 bf af ?? ?? ?? ?? 00 00 00 00 ?? ?? 04 3c ?? ?? 85 24 ?? ?? 82 8c ?? ?? a3 8c 25 10 43 00 '
        '07 00 40 10 00 00 bf 8f 21 10 00 00 21 18 00 00 ?? ?? 01 3c ?? ?? 22 ac ?? ?? 01 3c ?? ?? 23 ac')
KILL_RE = re.compile(b''.join(b'.' if x == '??' else re.escape(bytes([int(x, 16)])) for x in KILL.split()), re.S)
MODULE = 0x60000                                         # a classic map's stage module is smaller than this
ELEMENT = {'bar': 0, 'host': 10, 'messages': 11}         # W's list elements
FOCUS = 3
HOST_ID = {'SHORT MESSAGES': 0, 'RESTART GAME': 1, 'SEND EJECTION WARNING': 2, 'EJECT PLAYER': 3}
SKIP = 0x10
BIG_SCREENS = 0x83E
BAR_LISTS = {4: 'the member list', 7: 'the MOTION list'}      # the command bar's states while a list of its own is up


def u32(ctx, a):
    return struct.unpack('<I', ctx.read(a, 4))[0]


def in_ram(a):
    return 0x08800000 <= a < 0x10000000


def handle(ctx, at):
    """The actor that the two-word handle at `at` names, or None (empty, or the actor is gone)."""
    h = struct.unpack('<II', ctx.read(at, 8))
    a = (h[0] << 4) & 0xFFFFFFFF                 # the top digit is a tag (0x70990156 names 0x09901560)
    if not h[0] or not in_ram(a):
        return None
    return a if struct.unpack('<II', ctx.read(a + 0x18, 8)) == h else None


def kill_handle(buf, base):
    """The screen's handle address from a stage module's bytes (base: its address), by the code that clears it: the lowest
    address its lui / load / store pairs form. None when the code is not there or there twice."""
    hits = [m.start() for m in KILL_RE.finditer(buf) if m.start() % 4 == 0]
    if len(hits) != 1:
        return None
    hi, out = {}, []
    for (x,) in struct.iter_unpack('<I', buf[hits[0]:hits[0] + 0x44]):
        op, rs, rt, lo = x >> 26, (x >> 21) & 31, (x >> 16) & 31, x & 0xFFFF
        if op == 0x0F:
            hi[rt] = lo << 16
        elif op in (0x23, 0x2B) and rs in hi:
            out.append((hi[rs] + lo - (0x10000 if lo & 0x8000 else 0)) & 0xFFFFFFFF)
    a = min(out) if out else None
    return a if a is not None and base <= a < base + 0x100000 else None


class PauseMenu:
    WAIT_START = 200                # ticks START may stay refused (a rule card, results) before the procedure gives up
    WAIT_BUSY = 140                 # ticks for a motion to end; then START is tried all the same
    WAIT = 40                       # ticks for the menu to follow one press

    def __init__(self, brain):
        self.b = brain
        self.screens = {}               # MPO classic: map -> offset of the screen's handle in its stage module
        self.look_again = 0

    def known(self):
        """This disc's pause menu can be read."""
        t = self.b.layout.t
        return bool(t.eject_list) or self._classic() is not None

    def _classic(self):
        t = self.b.layout.t
        return CLASSIC.get(t.disc) if t.classic and t.a.get('stage_base') and t.a.get('stage_name') else None

    def _screen(self, ctx):
        """The address of the pause screen's handle, or None."""
        t = self.b.layout.t
        ej = t.eject_list
        if ej:
            return ej.get('screen') or ej['rows'] - 0x230        # 0x230 before the row array on the 3 discs
        c = self._classic()
        base = u32(ctx, t.a['stage_base']) if c else 0
        if not in_ram(base):
            return None
        stage = ctx.read(t.a['stage_name'], 16).split(b'\0')[0].decode('latin-1')
        if stage not in self.screens and self.b.ticks >= self.look_again:
            off = c['screen'].get(stage)
            if off is None:
                a = kill_handle(ctx.read_big(base, MODULE), base)
                off = a - base if a is not None else None
                self.b.event('pause_screen_found', stage=stage, offset=hex(off) if off is not None else None)
                if off is None:                      # a module still loading: looked for again in 10 s
                    self.look_again = self.b.ticks + 200
                    return None
            self.screens[stage] = off
        return base + self.screens[stage] if stage in self.screens else None

    # ---- reading ---------------------------------------------------------------------------------------------------
    def _element(self, ctx, w, i):
        base, n = u32(ctx, w + 0x6C), u32(ctx, w + 0x68)
        if not in_ram(base) or not i < n <= 64:
            return None
        return self._list(ctx, ctx.read(base + 0x58 * i, 0x58))

    @staticmethod
    def _list(ctx, e):
        """A list element (its 0x58 bytes): {row, rows: [(id, flags)], focus}."""
        d = struct.unpack_from('<I', e, 0x38)[0]
        if not in_ram(d):
            return None
        count, rows = struct.unpack('<II', ctx.read(d + 0x10, 8))
        if not 0 < count <= 100 or not in_ram(rows):
            return None
        raw = ctx.read(rows, 0x18 * count)
        return dict(row=struct.unpack_from('<I', e, 0x10)[0], focus=struct.unpack_from('<I', e, 4)[0] == FOCUS,
                    rows=[struct.unpack_from('<II', raw, 0x18 * k + 0x10) for k in range(count)])

    def _classic_lists(self, ctx, w):
        """The pause list (element 0) and the list that has the focus, told by its rows' ids."""
        base, n = u32(ctx, w + 0x6C), u32(ctx, w + 0x68)
        if not in_ram(base) or not 0 < n <= 64:
            return {}
        raw = ctx.read(base, 0x58 * n)
        out = {'bar': self._list(ctx, raw[:0x58])}
        for k in range(1, n):
            e = raw[0x58 * k:0x58 * (k + 1)]
            if struct.unpack_from('<I', e, 4)[0] != FOCUS:
                continue
            x = self._list(ctx, e)
            if x:
                ids = [i for i, _ in x['rows']]
                out['host' if ids == [0, 1, 2, 3] else 'messages' if ids == list(range(1, 9)) else 'list'] = x
        return out

    def read(self, ctx):
        """{state, allow, busy, bar / host / messages: {row, rows, focus}, answer} as far as readable; None: no pause menu
        known here (another disc, no match stage)."""
        c = None if self.b.layout.t.eject_list else self._classic()
        try:
            at = self._screen(ctx)
            p = handle(ctx, at) if at else None
            m = handle(ctx, p + 0x40) if p else None
            if m is None:
                return None
            # P + 0x6C: a big screen that swallows START, the same bits on MPO classic
            out = dict(state=u32(ctx, m + 0x40), allow=u32(ctx, m + 0x44), busy=u32(ctx, p + 0x6C))
            e = handle(ctx, m + (c['e'] if c else 0x230))
            if e is not None:
                w2 = handle(ctx, e + 0xA8)
                l2 = u32(ctx, w2 + 0x6C) if w2 else 0
                out['answer'] = u32(ctx, l2 + 0x10) if in_ram(l2) else None
                out['answer_focus'] = in_ram(l2) and u32(ctx, l2 + 4) == FOCUS
            w = handle(ctx, m + (c['w'] if c else 0x228))
            if w is not None and c:
                out.update(self._classic_lists(ctx, w))
            elif w is not None:
                out.update({k: self._element(ctx, w, i) for k, i in ELEMENT.items()})
                if not any(out[k] and out[k]['focus'] for k in ELEMENT):
                    base, n = u32(ctx, w + 0x6C), u32(ctx, w + 0x68)
                    if in_ram(base) and 0 < n <= 64:
                        i = next((i for i in range(1, n) if u32(ctx, base + 0x58 * i + 4) == FOCUS), None)
                        if i is not None:
                            out['list'] = self._element(ctx, w, i)
            return out
        except Exception:  # noqa: BLE001 (a read across a stage change)
            return None

    @staticmethod
    def brief(m):
        """What an event shows of a reading."""
        if not m:
            return m
        out = {k: m[k] for k in ('state', 'allow', 'busy', 'answer') if k in m}
        for k in tuple(ELEMENT) + ('list',):
            if m.get(k) and m[k]['focus']:
                out[k] = dict(row=m[k]['row'], rows=[(i, hex(f)) for i, f in m[k]['rows']])
        return out

    # ---- steps -----------------------------------------------------------------------------------------------------
    def open(self):
        return [('call', self._open)]

    def goto(self, name):
        return [('call', lambda ctx, snap, rp: self._goto(ctx, rp, 'bar', ID[name], name))]

    def goto_host(self, row_id, name):
        """The bar of the HOST-ONLY MENU onto the row of this id."""
        return [('call', lambda ctx, snap, rp: self._goto(ctx, rp, 'host', row_id, name))]

    def host_row(self, name):
        """The menu opened, HOST-ONLY MENU, the bar on this row of it."""
        return self.open() + self.goto('HOST-ONLY MENU') + self.choose() + self.goto_host(HOST_ID[name], name)

    def notice(self, code):
        """One of the host's SHORT MESSAGES, by its code."""
        name = 'notice %d' % code
        return self.host_row('SHORT MESSAGES') + self.choose() + \
            [('call', lambda ctx, snap, rp: self._goto(ctx, rp, 'messages', code, name))] + self.choose()

    def preset(self, row, code):
        """One of the players' SHORT MESSAGES: the category by its row, the phrase by its code."""
        return self.open() + self.goto('SHORT MESSAGES') + self.choose() + \
            [('call', lambda ctx, snap, rp: self._category(ctx, rp, row))] + self.choose() + \
            [('call', lambda ctx, snap, rp: self._goto(ctx, rp, 'list', code, 'message 0x%X' % code))] + self.choose()

    def _category(self, ctx, rp, row):
        m = self.read(ctx) or {}

        def again(c, s, r):
            return self._category(c, r, row)
        if self._closed(ctx, rp, m, again):
            return
        lst = m.get('list')
        n = len(lst['rows']) if lst else 0
        if not row < n or not lst['focus'] or len({i for i, _ in lst['rows']}) != 1:
            if not self._again(rp, 'categories', self.WAIT, again):
                self.abort(ctx, rp, 'the message categories are not open')
        elif lst['row'] != row and not self._again(rp, 'category bar', 2 * n, again, [('down', 2, 4)]):
            self.abort(ctx, rp, 'the bar does not reach category %d' % row)

    def choose(self):
        return [('circle', 2, 1)]                # (what it opens is waited for by its focus)

    def yes(self, blind=False):
        """The dialog answered YES as read. blind: a dialog that opens on YES (the white flag's) gets its CIRCLE after
        1 s even when its bar cannot be read, as before."""
        return [('call', self._yes_or_blind if blind else self._yes)]

    def _yes_or_blind(self, ctx, snap, rp):
        if (self.read(ctx) or {}).get('answer') is None:
            if not self._again(rp, 'blind dialog', 20, self._yes_or_blind):
                rp['pm_yes'] = rp['pm_blind'] = True
                self.b.taps.tap('circle', 2, 20)
            return
        self._yes(ctx, snap, rp)

    def close(self):
        return [('call', self._close)]

    def run(self, ctx, snap, rp):
        """One tick of a step list outside a room procedure (_room_rules runs those); ('wait', ticks) too. True while it
        goes on."""
        if self.b.taps.q:
            return True
        if rp.get('pm_hold', 0) > 0:
            rp['pm_hold'] -= 1
            return True
        if not rp['steps']:
            return False
        step = rp['steps'].pop(0)
        if step[0] == 'call':
            step[1](ctx, snap, rp)
        elif step[0] == 'wait':
            rp['pm_hold'] = step[1]
        else:
            self.b.taps.tap(*step)
        return True

    # each wait re-queues its own step until the menu is as wanted or its time is out
    def _again(self, rp, key, limit, step, presses=()):
        n = rp['pm_wait'] = rp.get('pm_wait', 0) + 1 if rp.get('pm_key') == key else 1
        rp['pm_key'] = key
        if n > limit:
            return False
        rp['steps'][:0] = list(presses) + [('call', step)]
        return True

    def _open(self, ctx, snap, rp):
        m = self.read(ctx)
        if m is None:
            return self.abort(ctx, rp, 'the pause menu cannot be read')
        if m['state'] == OPEN and rp.get('pm_opened'):
            return None
        if m['state'] == OPEN:
            # left open by an earlier procedure, at an unknown place: START closes it, then a fresh one
            if not self._again(rp, 'stale', 5, self._open, [('start', 2, 10)]):
                self.abort(ctx, rp, 'a menu left open does not close')
            return None
        if m['state'] != 0:
            if not self._again(rp, 'opening', self.WAIT, self._open):
                self.abort(ctx, rp, 'the menu does not finish opening')
            return None
        w = self._window(ctx)
        if w is not None:
            # START does nothing while one of these has the pad, though the menu's words allow it: a `leave` ordered with
            # the MOTION list open tried in vain for 30 s. CROSS closes it
            if not self._again(rp, 'window', 6, self._open, [('cross', 2, 8)]):
                self.abort(ctx, rp, '%s does not close' % w)
            return None
        if m['allow'] & 3 != 1 or m['busy'] & BIG_SCREENS:
            if not self._again(rp, 'refused', self.WAIT_START, self._open):
                self.abort(ctx, rp, 'the game does not allow START')
            return None
        if self.b.layout.t.motions and not m['allow'] & 4 and self._again(rp, 'busy', self.WAIT_BUSY, self._open):
            # MPO+: this bit is off while a list of the command bar is open or a motion plays (3 to 5 s), and START is lost:
            # 15 of 15 in vain without it, 14 of 14 opened with it
            return None
        rp['pm_opened'] = True
        if not self._again(rp, 'start', 4, self._open, [('start', 2, 6)]):
            self.abort(ctx, rp, 'START does not open the menu')
        return None

    def _window(self, ctx):
        """The command bar's list or the chat window when one is open (MPO+), or None."""
        so = getattr(self.b, 'social', None)
        if so is None or not self.b.layout.t.motions:
            return None
        bar = so.bar.read(ctx)
        if bar is not None and bar['state'] in BAR_LISTS:
            return BAR_LISTS[bar['state']]
        cw = so.chat.window
        line = cw.read(ctx) if cw is not None else None
        return 'the chat window' if line is not None and line[0] else None

    def _closed(self, ctx, rp, m, step):
        """The game closed the menu under the procedure (a death, results): seen for 3 ticks, no use waiting."""
        if m.get('state') != 0:
            return False
        if not self._again(rp, 'closed', 3, step):
            self.abort(ctx, rp, 'the game closed the menu')
        return True

    def _goto(self, ctx, rp, which, row_id, name):
        m = self.read(ctx) or {}
        lst = m.get(which)
        ids = [i for i, _ in lst['rows']] if lst else []

        def again(c, s, r):
            return self._goto(c, r, which, row_id, name)
        if self._closed(ctx, rp, m, again):
            return None
        if not lst or not lst['focus'] or lst['row'] >= len(ids) or (which == 'list' and row_id not in ids):
            if not self._again(rp, 'list ' + name, self.WAIT, again):
                self.abort(ctx, rp, 'the menu with %s is not open' % name)
            return None
        if row_id not in ids or lst['rows'][ids.index(row_id)][1] & (SKIP | 0x8):
            return self.abort(ctx, rp, '%s cannot be chosen here' % name)
        if ids[lst['row']] == row_id:
            rp['pm_row'] = lst['row']
            return None
        # the last row is one UP from the first; else DOWN, read again after every press (seen 2 ticks after it began,
        # the focus back after 3)
        press = 'up' if row_id == ids[-1] else 'down'
        if not self._again(rp, 'bar ' + name, 2 * len(ids), again, [(press, 2, 2)]):
            self.abort(ctx, rp, 'the bar does not reach %s' % name)
        return None

    def _yes(self, ctx, snap, rp):
        """The dialog's bar on YES as the game holds it, then CIRCLE in the same tick."""
        m = self.read(ctx) or {}
        if self._closed(ctx, rp, m, self._yes):
            return
        if m.get('answer') is None:
            if not self._again(rp, 'dialog', self.WAIT, self._yes):
                self.abort(ctx, rp, 'no YES / NO dialog')
        elif not m.get('answer_focus') and rp.get('pm_deaf', 0) < 12:
            # a press before the dialog has the focus is lost: 5 ticks after it appears, 1 after a LEFT
            rp['pm_deaf'] = rp.get('pm_deaf', 0) + 1
            rp['steps'].insert(0, ('call', self._yes))
        elif m['answer'] == 0:
            rp['pm_yes'] = True
            self.b.taps.tap('circle', 2, 6)
        elif rp.get('pm_left', 0) < 5:
            rp['pm_left'] = rp.get('pm_left', 0) + 1
            rp['steps'][:0] = [('left', 2, 1), ('call', self._yes)]
        else:
            self.abort(ctx, rp, 'the bar does not reach YES')

    def _close(self, ctx, snap, rp):
        """The menu put away by START, read; never an abort (it runs after one)."""
        m = self.read(ctx)
        if m and m['state'] != 0:
            # a dialog: CIRCLE on NO goes back to the menu; START closes the menu
            press = [('start', 2, 10)] if m.get('answer') is None else [('circle', 2, 10)] if m['answer'] == 1 else \
                [('right', 2, 4)]
            if not self._again(rp, 'close', 8, self._close, press):
                self.b.event('pause_menu_stuck', menu=self.brief(m))

    def abort(self, ctx, rp, why):
        del rp['steps'][:]
        rp['aborted'] = why
        self.b.event('pause_menu_abort', proc=rp.get('kind'), why=why, menu=self.brief(self.read(ctx)))
