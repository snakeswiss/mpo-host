# SPDX-License-Identifier: GPL-2.0-or-later
"""The host bot's HOST-ONLY MENU tools (COVERAGE 4.2 item 9): its notices (the HOST-ONLY MENU's own SHORT MESSAGES),
RESTART GAME and SEND EJECTION WARNING, on the program's order (the host's command file) and, for two notices, by
themselves. Each is a room procedure run by MpoBrain._room_rules, its rows chosen by brain/pausemenu.py (the ids the
game holds, nothing counted), a player by brain/playerlist.py only, then checked here against the game's own record of
it in the message slots (social.Board).

Facts (MEMORY_MAP 8, 15, 16.2; stage text of n02kai, work/re/s9): the host's pause menu row 2 HOST-ONLY MENU holds
0 SHORT MESSAGES, 1 RESTART GAME, 2 SEND EJECTION WARNING, 3 EJECT PLAYER. Its SHORT MESSAGES are list 1 codes 1..8
(text id 0x18B + code, as the players' presets): 1 RESETTING, 2 ENDING THE GAME, 3 ARE YOU READY?, 4 THIS WILL BE THE
LAST ROUND, 5 LET'S FINISH AFTER ONE MORE ROUND, 6 THIS WILL BE THE LAST MAP WE PLAY, 7 LET'S PLAY ONE MORE MAP, 8
WAITING FOR PLAYER. RESTART GAME asks "Restart the game?", SEND EJECTION WARNING lists the players and asks "Send a
warning to the selected player?" (YES / NO; the same list and dialog as EJECT PLAYER, NO preselected).
 The kill feed (list 2, code = type): 0x13 "<d> given ejection warning", 0x18 "Restarting game"; list 1 code
0x0C RESTARTING THE GAME.

Command-file lines (agreed with PANEL, 21/12): `restart-game` (one word: the runtime itself takes a line starting
with `restart`), `warn NAME`, `notices on`, `notices off`, and `notice WORD` (WORD: a name of NOTICES or 1..8)."""
from .social import Board

NOTICES = {'resetting': 1, 'ending': 2, 'ready': 3, 'last_round': 4, 'one_more_round': 5, 'last_map': 6,
           'one_more_map': 7, 'waiting': 8}
K_WARNED, K_RESTARTING = 0x13, 0x18          # kill feed (list 2)
P_RESTARTING = 0x0C                          # list 1 notice
MM_RESTART = 5                               # match manager +0xA4 after the YES
KINDS = ('notice', 'restart_game', 'warn')

# HOST-ONLY MENU rows and the pause menu's row of it (host row 2)
HOST_MENU_PAUSE_ROW = 2
ROW_MESSAGES, ROW_RESTART, ROW_WARN = 0, 1, 2


class RoomTools:
    # a side is empty at every round start too, while the members load: 138 of 139 recorded watches at a round start
    # ended within 14.2 s (one: 33 s), the 16 real stalls all ran the full 45 s. The 20 s: our choice
    STALL_NOTE_TICKS = 400

    def __init__(self, brain):
        self.b = brain
        self.notices_on = True
        self.orders = []                     # dict(kind, why, code / name)
        self.board = None
        self.last_t = {}                     # kind or (kind, key) -> tick of its last start
        self.stall_noted = None              # the stall watch's start tick already announced
        self.stall_end_noted = None
        self.retry_at = 0
        # one flat list, row of code c = c - 1 (MPO classic:)
        self.notice_rows = {c: c - 1 for c in range(1, 9)}

    # ---- orders --------------------------------------------------------------------------------------------------
    def on_command(self, line):
        """True when the line was one of the room tools' (a host bot's)."""
        w = line.split()
        if not w:
            return False
        word = w[0].lower()
        if word not in ('restart-game', 'warn', 'notices', 'notice'):
            return False
        if not self.b.host:
            self.b.event('room_tool_refused', line=line, why='not the host bot')
            return True
        if word == 'restart-game':
            self._order('restart_game', why='command')
        elif word == 'warn' and len(w) > 1:
            self._order('warn', name=line.split(None, 1)[1].strip(), why='command')
        elif word == 'notices' and len(w) > 1 and w[1].lower() in ('on', 'off'):
            self.notices_on = w[1].lower() == 'on'
            self.b.event('notices', on=self.notices_on)
        elif word == 'notice' and len(w) > 1:
            a = w[1].lower()
            code = NOTICES.get(a) if not a.isdigit() else int(a)
            if code is None or not 1 <= code <= 8:
                self.b.event('room_tool_refused', line=line, why='notice: %s or 1..8' % ', '.join(NOTICES))
            else:
                self._order('notice', code=code, why='command')
        else:
            self.b.event('room_tool_refused', line=line, why='usage')
        return True

    def _order(self, kind, why, **kw):
        if kind == 'restart_game' and self.notices_on:
            self.orders.append(dict(kind='notice', code=NOTICES['resetting'], why='before RESTART GAME'))
        self.orders.append(dict(kind=kind, why=why, **kw))
        self.b.event('room_tool_order', kind=kind, why=why, **kw)

    # ---- the host's own notices ------------------------------------------------------------------------------------
    def _others(self, snap):
        """Other members in the room, the dolls included (each has a character: a member who left keeps his player
        set's name, m8)."""
        ids = {w.id for w in snap.works if w.id not in (snap.my_id, 0xFF)}
        return [p for p in snap.psets.values() if p.name and p.id in ids]

    def _auto(self, snap):
        """WAITING FOR PLAYER once the stall watch (a side or the room has nobody playing: room rule 3) has run longer
        than a round start takes, and ENDING THE GAME about 7 s before it ends the battle; both only when somebody is
        there to read them, and neither once the stall is over (bc1 21/12: posted 0.1 s after everybody was there)."""
        b = self.b
        t0 = b.stall_t0 if b._stalled_side(snap) else None     # (the watch itself is only updated later in this tick)
        for o in [o for o in self.orders if o.get('stall') is not None and o['stall'] != t0]:
            self.orders.remove(o)
            b.event('room_tool_skipped', kind='notice', code=o['code'], why='the stall is over')
        if not self.notices_on or t0 is None or not self._others(snap):
            return
        on = b.ticks - t0
        if on >= b.STALL_TICKS - 140:
            if self.stall_end_noted != t0:
                self.stall_end_noted = self.stall_noted = t0
                self.orders.append(dict(kind='notice', code=NOTICES['ending'], why='the stalled battle ends',
                                        stall=t0))
        elif on >= self.STALL_NOTE_TICKS and self.stall_noted != t0:
            self.stall_noted = t0
            self.orders.append(dict(kind='notice', code=NOTICES['waiting'], why='stall watch: a side is empty',
                                    stall=t0))

    # ---- procedures ------------------------------------------------------------------------------------------------
    def next(self, ctx, snap):
        """A room procedure (MpoBrain.room_proc) to start now, or None."""
        b = self.b
        if not b.host or snap is None or snap.room is None or not snap.stage or snap.stage == 'ntmenu2':
            return None
        self._auto(snap)
        if not snap.in_match or b.ticks < self.retry_at:
            # spawned first: on the rule card (own work unspawned, 0xFFFF) the presses went nowhere
            return None
        while self.orders:
            o = self.orders[0]
            k = o['kind']
            key = (k, o.get('name', '').lower()) if k == 'warn' else k
            gap = {'notice': 300, 'restart_game': 1200, 'warn': 600}[k]
            if b.ticks - self.last_t.get(key, -10 ** 6) < gap and o['why'] != 'before RESTART GAME':
                if o['why'] == 'command':
                    return None                       # an order waits its turn
                self.orders.pop(0)
                b.event('room_tool_skipped', kind=k, why='too soon after the last one')
                continue
            if k == 'warn':
                n = o['name'].strip().lower()
                p = next((p for p in snap.psets.values() if p.name and p.name.strip().lower() == n
                          and p.id != snap.my_id), None)
                if p is None or not b._is_real(p.name):
                    self.orders.pop(0)
                    b.event('room_tool_refused', kind='warn', name=o['name'],
                            why='not in the room' if p is None else 'a doll is never warned')
                    continue
                o['pid'] = p.id
            self.orders.pop(0)
            self.last_t[key] = b.ticks
            return self._proc(ctx, snap, o)
        return None

    def _proc(self, ctx, snap, o):
        b = self.b
        if self.board is None and b.layout.t.msg:
            self.board = Board(b.layout.t.msg)
        if self.board is not None:
            self.board.new(ctx)                       # learn what the slots hold now: the answer is what comes after
        pre = [] if snap.in_match else [('circle', 2, 6)]           # a rule card's OK first
        k = o['kind']
        pm = b.pausemenu
        # every row by the id the game holds (pausemenu.py), nothing counted, on every disc
        if k == 'notice':
            st, how = pre + pm.notice(o['code']), 'HOST-ONLY MENU, SHORT MESSAGES, the notice, each by its id'
        elif k == 'restart_game':
            st = pre + pm.host_row('RESTART GAME') + pm.choose() + pm.yes()
            how = 'HOST-ONLY MENU, RESTART GAME by its id, YES read'
        else:
            st = pre + pm.host_row('SEND EJECTION WARNING') + b.playerlist.steps()   # this player or nobody
            how = 'HOST-ONLY MENU, SEND EJECTION WARNING, the player, each by the id the game holds'
        rp = {'kind': k, 'try': 1, 'how': how, 't': b.ticks, 'steps': st, 'why': o['why'],
              'menu': True, 'name': o.get('name', ''), 'row': 0,
              'pid': o.get('pid'), 'code': o.get('code'), 'order': o}
        b.event('room_tool_start', kind=k, how=how, why=o['why'], code=o.get('code'), name=o.get('name'))
        b._shot_now = True
        return rp

    def verify(self, ctx, snap, rp):
        """After the presses: the game's record (sender = the host for a notice, the warned player as target, the
        restart lines), at most 5 s (a notice) to 10 s; then the menu closed if it is still open. Always True (the
        room procedure owns the pad until it ends here)."""
        b = self.b
        k = rp['kind']
        seen = rp.setdefault('seen', [])
        if self.board is not None and b.ticks % 5 == 0:
            for r in self.board.new(ctx):
                seen.append(r)
        me = snap.my_id
        ok = False
        for r in seen:
            if k == 'notice' and r['list'] == 1 and r['code'] == rp['code'] and r['sender'] == me:
                ok = True
            elif k == 'warn' and r['list'] == 2 and r['code'] == K_WARNED:
                if r['target'] == rp['pid']:
                    ok = True
                else:
                    rp['wrong'] = r['target']                     # somebody else was warned
            elif k == 'restart_game' and ((r['list'] == 2 and r['code'] == K_RESTARTING)
                                          or (r['list'] == 1 and r['code'] == P_RESTARTING)):
                ok = True
        if k == 'restart_game' and rp.get('pm_yes') and (snap.mm_a4 == MM_RESTART or snap.room.phase == 5):
            ok = True                                 # the game restarts, its line read or not
        limit = 100 if k == 'notice' else 200
        if self.board is None:
            limit = 20                                # no readable slots (MPO classic): sent, not checked
        if rp.get('aborted') or rp.get('wrong') is not None:
            limit = 0
        if not ok and b.ticks - rp['verify'] < limit:
            return True
        if self.board is None and not rp.get('aborted'):
            ok = True
        if not rp.get('closing'):
            rp['closing'] = b.ticks
            b.event('room_tool_done' if ok else 'room_tool_failed', kind=k, why=rp['why'], code=rp.get('code'),
                    name=rp.get('name') or None, row=rp.get('row') if k == 'warn' else None, cursor=rp.get('cursor'),
                    moves=rp.get('moves'), aborted=rp.get('aborted'), wrong_player=rp.get('wrong'),
                    verified=ok if self.board is not None else None, secs=round((b.ticks - rp['t']) / 20.0, 1),
                    gate_misses=rp.get('gate_misses', 0),
                    lines=[(r['list'], r['code'], r['sender'], r['target']) for r in seen][:12])
            b._shot_now = True
            o = rp.get('order') or {}
            if not ok and self.board is not None and not o.get('retry') and rp.get('wrong') is None \
                    and not (k == 'restart_game' and rp.get('pm_yes')):
                # once more, 5 s later (a menu that did not open, a press lost); never a second YES to a restart: a round
                # that did start again would start again twice for everybody
                self.orders.insert(0, dict(o, retry=True))
                self.last_t.pop((k, o.get('name', '').lower()) if k == 'warn' else k, None)
                self.retry_at = b.ticks + 100
            if rp['menu']:
                # whatever happened, the menu is closed, read, before anything else is pressed
                rp['steps'] = b.pausemenu.close()
            elif b._pause_cursor(ctx) is not None:
                rp['close'] = ([] if ok else [('triangle', 2, 8)] * 3) + [('start', 2, 10)]
            return True
        c = rp.get('close') or []
        if c and not b.taps.q:
            if b._pause_cursor(ctx) is None:
                rp['close'] = []
            else:
                b.taps.tap(*c.pop(0))
            return True
        if b.ticks - rp['closing'] < 20 + 14 * len(c):
            return True
        b.room_proc = None
        return True
