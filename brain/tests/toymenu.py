# SPDX-License-Identifier: GPL-2.0-or-later
"""A toy of the match PAUSE menu for the unit tests, as RE reads the game's code and the probes pp1 and pp2 saw it
(21/12, n06kai, the white flag forbidden): START opens it (ignored while the game does not allow it) and closes it;
TRIANGLE does nothing; the bar skips rows with flag 0x10, stops on greyed ones (0x8) and wraps on a fresh press; the
YES / NO dialog opens on NO, CIRCLE on NO goes back to the menu; the list's actor has another address at every opening;
handles carry a tag in the top digit. `read` gives the words brain/pausemenu.py reads."""
import struct

SCREEN = 0x089CA6E0                                      # MPO+ US: the pause screen's handle
P, M, E, W2, L2 = 0x09A40000, 0x09A40800, 0x09A42000, 0x09A42800, 0x09A42900
DESC, HDESC, MDESC, ROWS, HROWS, MROWS, CDESC, PDESC, CROWS, PROWS = (0x09A44000 + 0x1000 * i for i in range(10))
PRESETS = [range(0x0E + 8 * k, 0x16 + 8 * k) for k in range(6)] + [range(0x3E, 0x62), range(0x66, 0x66 + 79)]
LISTS = (0x099C2390, 0x099C22C0, 0x099C2180)             # where W was / may be
STAGE = 0x08CA5F00                                       # MPO classic: where a map's stage module is loaded
# the stage code that clears the screen's handle (brain/pausemenu.py KILL), with one call and the handle at STAGE + HI:LO
KILL = [0x27BDFFF0, 0xAFBF0000, 0x0E001234, 0, None, None, None, None, 0x00431025, 0x10400007, 0x8FBF0000, 0x00001021,
        0x00001821, None, None, None, None]


def kill_code(at):
    """That code for a handle at `at`: lui / addiu / lw / lw ... lui / sw, lui / sw + 4."""
    lo = lambda x: x & 0xFFFF
    hi = lambda x: (x + 0x8000) >> 16
    fill = iter([0x3C040000 | hi(at), 0x24850000 | lo(at), 0x8C820000 | lo(at), 0x8CA30000 | 4,
                 0x3C010000 | hi(at), 0xAC220000 | lo(at), 0x3C010000 | hi(at + 4), 0xAC230000 | lo(at + 4)])
    return b''.join(struct.pack('<I', next(fill) if x is None else x) for x in KILL)

GUEST = (3, 1, 4, 6, 9, 5, 7, 8)
HOST = (3, 1, 2, 4, 6, 9, 5, 7, 8)


class ToyMenu:
    def __init__(self, host=False, white_flag='greyed', allowed=lambda: True, slow=2, lose=(), players=None, classic=None,
                 stage='n02', screen=0x37360):
        """white_flag: 'usable', 'greyed' (allowed, not now) or 'forbidden' (the bar skips it); slow: ticks from START to
        the open list; lose: the numbers of the presses (1..) that the game misses; players: the toy of the player
        list (press(name), enter()) behind SEND EJECTION WARNING and EJECT PLAYER; classic: the table of an MPO disc
        (brain/game.py DiscTable): its layout, its rows, the map `stage` with the screen's handle at `screen`."""
        self.classic, self.stage, self.screen = classic, stage, screen
        fl = {'usable': 1, 'greyed': 0x9, 'forbidden': 0x19}[white_flag]
        self.rows = [(i, fl if i == 1 else 0x9 if i == 5 else 1) for i in (HOST if host else GUEST)
                     if not (classic and i == 9)]
        self.players = players
        self.hrows = [(i, 0 if i < 2 or players else 0x8) for i in range(4)]
        self.mrows = [(i, 1) for i in range(1, 9)]
        self.ccur = self.pcur = 0                        # the players' SHORT MESSAGES: category, phrase
        self.allowed, self.slow, self.lose = allowed, slow, set(lose)
        self.state, self.cur, self.hcur, self.mcur, self.level, self.answer = 0, 0, 0, 0, 'pause', 1
        self.opened = self.n = 0
        self.prev, self.log, self.field, self.done = frozenset(), [], [], []      # field: presses the soldier got
        self.linger = 0                                  # ticks the menu stays open after a preset is sent (pp6: 11)
        self.busy = 1                                    # P + 0x6C: 0x821 on the rule card, START lost
        self.unread = False                              # True: a dialog's bar cannot be read
        self.accepted = False                            # END BATTLE answered YES: match manager state 6
        self.window = None                               # a list of the command bar is up (its state): CROSS closes it
        self.playing = 0                                 # ticks a motion still plays: START lost, `allow` without 0x4
        self.deaf = 0                                    # ticks the dialog still takes no press

    # ---- the game ------------------------------------------------------------------------------------------------
    def tick(self, held):
        held, was = frozenset(held), self.level
        for x in sorted(held - self.prev):
            self.n += 1
            self.log.append(x)
            if self.n not in self.lose:
                self.press(x)
        self.prev = held
        self.playing, self.deaf = max(0, self.playing - 1), max(0, self.deaf - 1)
        if self.level == 'dialog' and was != 'dialog':
            self.deaf = 5
        if self.level == 'sent' and self.state == 3:
            self.left -= 1
            if self.left <= 0:
                self.state = 0
        if self.state in (1, 2):
            self.t -= 1
            if self.t <= 0:
                self.state = 3

    def _move(self, rows, cur, d):
        for _ in rows:
            cur = (cur + d) % len(rows)
            if not rows[cur][1] & 0x10:
                return cur
        return cur

    def press(self, x):
        if self.accepted:
            return
        if self.window:
            self.window = None if x == 'cross' else self.window
            return
        if self.state != 3:
            if x != 'start':
                self.field.append(x)
            elif self.state == 0 and self.allowed() and not self.busy & 0x83E and not self.playing:
                self.state, self.t, self.level, self.cur = 1, self.slow, 'pause', 0
                self.opened += 1
            return
        if self.level == 'dialog':
            if self.deaf:
                return
            if x in ('left', 'right'):
                self.deaf = 1
                self.answer = 0 if x == 'left' else 1
            elif x == 'circle':
                if self.answer == 0:
                    self.done.append(self.what)
                    self.state = 0
                    self.accepted = self.what == 8
                self.level = self.back
            return
        if self.level == 'players' and x != 'start':
            self.players.press(x)
        elif x == 'start':
            self.state = 0
        elif x in ('up', 'down'):
            d = 1 if x == 'down' else -1
            if self.level == 'pause':
                self.cur = self._move(self.rows, self.cur, d)
            elif self.level == 'host':
                self.hcur = self._move(self.hrows, self.hcur, d)
            elif self.level == 'categories':
                self.ccur = (self.ccur + d) % len(PRESETS)
            elif self.level == 'phrases':
                self.pcur = (self.pcur + d) % len(PRESETS[self.ccur])
            else:
                self.mcur = self._move(self.mrows, self.mcur, d)
        elif x == 'circle':
            self.choose()

    def choose(self):
        if self.level == 'pause':
            i, f = self.rows[self.cur]
            if f & 0x8:
                return
            if i in (1, 4, 8):
                # "Really surrender?" opens on YES, the others on NO
                self.level, self.answer, self.what, self.back = 'dialog', 0 if i == 1 else 1, i, 'pause'
            elif i == 2:
                self.level, self.hcur = 'host', 0
            elif i == 3:
                self.level, self.ccur = 'categories', 0
            else:
                self.done.append(i)
        elif self.level == 'categories':
            self.level, self.pcur = 'phrases', 0
        elif self.level == 'phrases':
            self.done.append('preset 0x%X' % PRESETS[self.ccur][self.pcur])
            self.state, self.left = (3, self.linger) if self.linger else (0, 0)
            self.level = 'sent'
        elif self.level == 'host':
            i, f = self.hrows[self.hcur]
            if i == 0:
                self.level, self.mcur = 'messages', 0
            elif i == 1:
                self.level, self.answer, self.what, self.back = 'dialog', 1, 'restart', 'host'
            elif not f & 0x8:
                self.level = 'players'
                self.players.enter()
        else:
            self.done.append('message%d' % self.mrows[self.mcur][0])
            self.state = 0

    # ---- its memory ------------------------------------------------------------------------------------------------
    @staticmethod
    def _h(actor, tag):
        return struct.pack('<II', actor >> 4 | 0x70000000, tag)

    def mem(self):
        """{address: bytes}"""
        w = LISTS[self.opened % len(LISTS)]
        base = w + 0x90
        c, w_at, e_at, elements = self.classic, 0x228, 0x230, (0, 10, 11)
        scr = SCREEN
        if c is not None:
            w_at, e_at = (0x220, 0x228) if c.disc == 'ULES00645' else (0x1D8, 0x1E0)
            scr, elements = STAGE + self.screen, (0, 4, 6)
        out = {scr: self._h(P, 7), P + 0x18: self._h(P, 7), P + 0x40: self._h(M, 8), M + 0x18: self._h(M, 8),
               P + 0x6C: struct.pack('<I', self.busy), M + 0x40: struct.pack('<II', self.state, (0 if not self.allowed() else 1 if self.playing or self.window else 5))}
        if c is not None:
            out.update({c.a['stage_base']: struct.pack('<I', STAGE), c.a['stage_name']: self.stage.encode() + b'\0',
                        STAGE + 0x1D000: kill_code(scr)})
        if self.state == 3 and self.level == 'dialog' and not self.unread:
            out.update({M + e_at: self._h(E, 9), E + 0x18: self._h(E, 9), E + 0xA8: self._h(W2, 10),
                        W2 + 0x18: self._h(W2, 10), W2 + 0x6C: struct.pack('<I', L2),
                        L2 + 0x4: struct.pack('<I', 0x49 if self.deaf else 3), L2 + 0x10: struct.pack('<I', self.answer)})
        elif self.state == 3 and self.level != 'dialog':
            out.update({M + w_at: self._h(w, 11), w + 0x18: self._h(w, 11), w + 0x68: struct.pack('<II', 14, base)})
            for i, lv, cur, desc, at, rows in ((elements[0], 'pause', self.cur, DESC, ROWS, self.rows),
                                               (elements[1], 'host', self.hcur, HDESC, HROWS, self.hrows),
                                               (elements[2], 'messages', self.mcur, MDESC, MROWS, self.mrows),
                                               (1, 'categories', self.ccur, CDESC, CROWS, [(0, 0)] * len(PRESETS)),
                                               (2, 'phrases', self.pcur, PDESC, PROWS,
                                                [(c, 1) for c in PRESETS[self.ccur]])):
                focus = lv == self.level
                out[base + 0x58 * i + 0x4] = struct.pack('<I', 3 if focus else 0x1405)
                out[base + 0x58 * i + 0x10] = struct.pack('<I', cur)
                out[base + 0x58 * i + 0x38] = struct.pack('<I', desc)
                out[desc + 0x10] = struct.pack('<II', len(rows), at)
                for k, (rid, flag) in enumerate(rows):
                    out[at + 0x18 * k + 0x10] = struct.pack('<II', rid, flag)
        return out

    def read(self, a, n, below=None):
        """n bytes at a: the menu's words over what `below(a, n)` gives (zeros without it)."""
        out = bytearray(below(a, n) if below else bytes(n))
        for at, b in self.mem().items():
            lo, hi = max(a, at), min(a + n, at + len(b))
            if lo < hi:
                out[lo - a:hi - a] = b[lo - at:hi - at]
        return bytes(out)
