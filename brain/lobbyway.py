# SPDX-License-Identifier: GPL-2.0-or-later
"""The way from the game's base menu into a room (host: make it; doll: join it), by the screen the game shows.

Why (22/12, HOSTOPS's private room): the lobby answered 10 s late. The menu script counted its steps: one was "ok" as soon as
the old list was gone, and the next 17 were pressed on time-out into nothing; no room, 6 minutes lost. Even in a good run 13 of
34 steps went on by time-out, because the script could not see the bar move on the forms.

How the screens are known: the lobby's lists are objects of the
pause menu's class (pausemenu.py): W with u32[W + 0x68] list elements of 0x58 bytes from u32[W + 0x6C]; an element's word
+ 0x4 is 3 only while it takes presses (it opens and closes through other values), + 0x10 the bar's row, + 0x38 its
descriptor with the rows (id, flags: 0x10 the bar skips it, 0x8 greyed). W is an actor of ring 7 whose function is the list
method (tables menus.list_actor). Each screen has its own rows:

  connect page 1, 2, 1, 0, its last row = CONNECT TO SERVER | terms (1, 0) without flags | a box with one row: its OK |
  a question (1 = YES, 0 = NO) | log-in menu 0..3 (classic 0..4), 0 = LOG IN TO SERVER |
  the log-in form 0 id, 1 password, 2 a switch, 3 OK | the lobbies: a header -1, then the lobbies |
  the lobby menu 5 QUICK JOIN, 1 JOIN GAME, 2 CREATE GAME, 6 ... |
  host: basic info 0..6, 6 = NEXT | rules and maps, pairs, last = NEXT | detailed settings 1, 2, 3, 0 = CUSTOMIZE |
  join: the rooms: a header -1 with 0x10000, then the rooms | a room's menu 1, 3, 2, 1 = JOIN GAME |
  a private room: a field that opens the keyboard, then OK |
  both: host info, 30 rows and more, last = NEXT or OK | team select 0..7 (classic 0..3), then a question.

So nothing is counted and no time-out presses on: a press is made only on a list that takes it, on the row read under the bar;
a slow answer is waited for; a lost press is seen (the same list still takes presses) and made again; an error is read and
closed, and whatever screen comes then, its own step is done again (after most errors the game leaves the network and stands
at the base menu's MATCH list: INFRASTRUCTURE+, CONNECT TO SERVER, the log-in, all again). Only when nothing helps
does it give up, with the reason in words (`failed`; the brain ends its run with exit code 6)."""
import re
import struct
import time

from .pausemenu import SKIP, in_ram, u32

UI_RING = 7
GREY = 0x8
TYPED = 0x1000               # a row of the log-in form that opens the keyboard
HEADER = 0xFFFFFFFF
QUICK_JOIN, JOIN_GAME, CREATE_GAME = 5, 1, 2
# "Server login failed. (Error : P816 MC0FFEE01)": the game's code, then the server's: 01 a wrong account or
# password (or trouble in its data), 02 a banned one. Asked twice at most: a lobby may bar who keeps knocking. A full room is
# "Failed to connect to host. (Error : P1052 MC0FFEE10)"
LOGIN_REFUSED, BANNED = 'P816', 'C0FFEE02'
# The base menu (stage briefing): the functions of its own actor, its bar's and its MATCH list's, offsets in the stage's module.
#  The menu: + 0x80 its state (1 = waits for a button; 5, 10, 11 = it still shows pages of its own).
# The bar: + 0x54 its place, + 0x5C its state (1 put away, 4 open and taking presses)
BASE_MENU = {'ULUS10290': (0xBD998, 0xBECA8, 0xD3C00), 'ULES01003': (0xBE0BC, 0xBF4BC, 0xD435C),
             'ULJM05261': (0xBDC80, 0xBEF90, 0xC8748),
             'ULUS10202': (0x269B0, 0x27D14, 0x2E8EC), 'ULES00645': (0x27CC0, 0x29198, 0x30328),
             'ULJM05193': (0x26D14, 0x28078, 0x2EC84)}
MENU_PAGES = (5, 10, 11)
MENU_ASKS = 6                # normally over after 0.1 s. "You cannot recruit any more comrades. Edit your unit down to less than ...":
#                              the unit's 200 places do not hold the recruits still waiting, and the game asks whom to discharge.
#                               Never answered here: it would discharge an owner's
#                              soldiers for good
MENU_STATE, MENU_WAITS, BAR_AT, BAR_STATE, BAR_AWAY, BAR_OPEN = 0x80, 1, 0x54, 0x5C, 1, 4
WORDS = {
    'page': 'a page after the save was loaded', 'pages': 'the base menu\'s own pages', 'base': 'the base menu', 'bar': 'the base menu: MATCH', 'match': 'MATCH: INFRASTRUCTURE+', 'server': 'CONNECT TO SERVER',
    'terms': 'Terms of Use', 'box': 'a message with OK', 'connect': 'LOG IN TO SERVER', 'form': 'account and password',
    'question': 'Is this OK?', 'registered': 'the log-in\'s OK', 'lobbies': 'Select Lobby', 'menu': 'Lobby Menu',
    'basic': 'CREATE GAME: Basic Info', 'rules': 'Rules and Map List', 'detail': 'Detailed Settings', 'info': 'Host Info',
    'rooms': 'JOIN GAME: the rooms', 'popup': 'the room\'s menu', 'lock': 'Remove Password Lock', 'team': 'Team Select', 'last': 'the last "Is this OK?"',
    'map': 'the room'}
LOG_IN = ('page', 'pages', 'base', 'bar', 'match', 'server', 'terms', 'box', 'connect', 'form', 'question', 'registered', 'lobbies', 'menu')
ORDER = {'host': LOG_IN + ('basic', 'rules', 'detail', 'info', 'team', 'last', 'map'),
         'join': LOG_IN + ('rooms', 'popup', 'info', 'team', 'last', 'map')}


class LobbyWay:
    LOOK = 4                    # brain ticks (30 a second in the menus) between two looks
    HOLD = 5                    # ticks a button is held
    MOVED = 20                  # ticks a cursor press may take to show
    AGAIN = 90                  # ticks after a CIRCLE: the same list still takes presses = it was lost
    # The game itself waits 10 s for an answer (P803; about 5 s for the first one after "create" and for a room's details: P1201,
    # P1413) and then says so: a lobby slower than that lets nobody in, and the way goes in again
    # until it answers.
    SLOW = 90.0                 # s without any list before the first step back: up to 6 questions to the lobby follow one another
                                # without a page between them (the log-in). CROSS also closes a message it could not read
    BACK = 25.0                 # s between two steps back
    READ = 100                  # ticks an error stays up before its OK (P519 is read there by the brain: _port_refused)
    ERRORS = 6                  # the game's own error boxes before it gives up
    PAUSE = (5, 15, 30)         # s before it goes in again after the 1st, 2nd, 3rd ... error: a slow lobby is not hammered
    LIMIT = 1200.0              # s for the whole way

    @staticmethod
    def can(t):
        """Whether this disc's lists can be read (the tables' menus.list_actor) and its screens are known."""
        return bool(t.list_actor.get('m04') or 'ntmenu2' in t.stage_m04)

    def __init__(self, brain, goal, log=None, ready=None, presses=(), team=0):
        self.b, self.goal, self.log = brain, goal, log or (lambda s: None)
        self.presses, self.team = list(presses), team        # [(the n-th row of Host Info, button, count)]; the team's row
        self.ready = ready or (lambda: True)     # (a doll: its host's room exists)
        self.done, self.failed = False, None
        self.press = None                        # (button, last tick held)
        self.acted = None                        # (screen, tick, row) of the CIRCLE whose effect is awaited
        self.last_look = None
        self.gone = False                        # no list took presses since: it had an effect
        self.box_t = None                        # the tick an error came up
        self.paged = True                        # a page of the lobby was up since the last error
        self.codes, self.refusals = {}, 0        # the last error's codes; refused log-ins
        self.pause_end = None                    # after an error: when it goes in again
        self.rows_done = 0                       # presses made on Host Info
        self.fresh, self.stale = None, False     # the room list: when it was asked for again; a join from it failed
        self.cursor = None                       # (list, row, tick) of a cursor press
        self.form = set()
        self.last = None                         # the last screen acted on
        self.seen = None                         # the screen as last read, for the log
        self.t0 = self.none_t = None
        self.backs = self.errors = self.tries = 0
        self.says = None
        self.look_at, self.look_s = 0, None
        self.paced = False
        self.ring_now, self.same, self.where, self.own, self.why = None, 0, None, None, None
        self.match = self.match_seen = None      # the menu actors of the base menu with its MATCH list open
        self.state = {}

    # ---- reading -----------------------------------------------------------------------------------------------------
    def lists(self, ctx):
        """[(W, elements, index, element)] of the lists that take presses now."""
        a, t = self.b.layout.a, self.b.layout.t
        m04 = t.list_actor['m04']
        if t.classic:
            off = t.stage_m04.get('ntmenu2')
            if off is None:
                return []
            m04 = (u32(ctx, a['stage_base']) + off) & 0xFFFFFFFF
        out, head = [], a['rings'] + 0x90 * UI_RING
        n, k = u32(ctx, head), 0
        while n != head and in_ram(n) and k < 256:
            nxt, fn = struct.unpack('<II', ctx.read(n, 8))
            if fn == m04:
                cnt = u32(ctx, n + 0x68)
                for i in range(cnt if cnt <= 64 else 0):
                    e = self.b.pausemenu._element(ctx, n, i)
                    if e and e['focus'] and e['row'] < len(e['rows']) and not self.shut(e['rows']):
                        out.append((n, cnt, i, e))
                        break
            n, k = nxt, k + 1
        return out

    @staticmethod
    def shut(rows):
        """A page's other lists (a question, a rule's choice) keep the focus word for a moment while the page opens; their
        rows are 0x200 then, 0x201 / 0x202 once open."""
        return all(f & 0xFFF == 0x200 for _, f in rows)

    def ring(self, ctx):
        """{function (its place in the stage's module): actor} of the menus' actor ring."""
        a, out = self.b.layout.a, {}
        base, head = u32(ctx, a['stage_base']), a['rings'] + 0x90 * UI_RING
        n, k = u32(ctx, head), 0
        while n != head and in_ram(n) and k < 256:
            nxt, fn = struct.unpack('<II', ctx.read(n, 8))
            out[(fn - base) & 0xFFFFFFFF] = n
            n, k = nxt, k + 1
        return out

    def observe(self, ctx):
        """During the boot script, before the way begins: which menu actors the base menu has while its MATCH list is open, the
        last thing seen before the network starts. After an error of the lobby the game goes back to just that list."""
        if self.b.ticks % 10:
            return
        if self.stage(ctx) == 'briefing':
            now = set(self.ring(ctx))
            self.same = self.same + 1 if now == self.ring_now else 0
            self.ring_now = now
            if self.same >= 3:                               # (not a menu that opens or goes)
                self.match_seen = now
        elif self.match_seen and self.match is None and self.stage(ctx) == 'ntconnect':
            self.match = self.match_seen

    def stage(self, ctx):
        return ctx.read(self.b.layout.a['stage_name'], 16).split(b'\0')[0].decode('latin-1')

    def read(self, ctx):
        """{stage, name, at, row, want, rows} of the screen that takes presses; name None: none does (yet)."""
        stage = self.stage(ctx)
        if stage == 'briefing':
            return dict(self.base_menu(ctx), stage=stage)
        if stage not in ('ntmenu2', 'title'):
            return dict(stage=stage, name=None)
        ls = self.lists(ctx)
        if not ls:
            return dict(stage=stage, name=None)
        w, cnt, i, e = ls[0]
        name = 'page' if stage == 'title' else self.name(cnt, e['rows'])      # (the title screen has no such list of its own)
        return dict(stage=stage, name=name, at=(w, i), row=e['row'], rows=e['rows'], lists=len(ls))

    def base_menu(self, ctx):
        ring, (menu, bar, lst) = self.ring(ctx), BASE_MENU.get(self.b.disc, (None, None, None))
        if lst in ring or self.match and set(ring) == self.match:
            return dict(name='match', at=0, row=0, rows=[(0, 0)])
        if bar in ring:
            at, state = u32(ctx, ring[bar] + BAR_AT), u32(ctx, ring[bar] + BAR_STATE)
            own = self.own = u32(ctx, ring[menu] + MENU_STATE) if menu in ring else None
            if own in MENU_PAGES:
                return dict(name='pages', at=0, row=0, rows=[(0, 0)])
            if state == BAR_AWAY and own == MENU_WAITS:
                return dict(name='base', at=0, row=0, rows=[(0, 0)])
            if state == BAR_OPEN and at < 8:
                return dict(name='bar', at=0, row=at, rows=[(k, 0) for k in range(8)])
        return dict(name=None)

    def begins(self, ctx, loaded):
        """The base menu is up and can be read, or a page stands on the title screen after the save was `loaded`: from here on
        the way walks, not the scenario's fixed presses. (An online save brought such a page: the fixed presses went into it,
        the base menu came 32 s later than they thought, MATCH was never opened.)"""
        if self.b.disc not in BASE_MENU or self.b.ticks % 5:
            return False
        stage = self.stage(ctx)
        return stage == 'briefing' or loaded and stage == 'title' and bool(self.lists(ctx))

    @staticmethod
    def name(cnt, rows):
        """Which screen this is, by its rows; '?...' when it is none that is known."""
        ids, fl = [i for i, _ in rows], [f for _, f in rows]
        if len(ids) == 1:
            return 'box'
        if len(ids) == 2 and ids[0] != HEADER and fl[0] & TYPED:                  # (a private room: PASSWORD, then OK [HOSTOPS priv1b, MPO+ US; its rows not read yet])
            return 'lock'
        if ids == [1, 0]:
            return 'question' if fl[0] & 0x200 else 'terms'
        if ids == [1, 2, 1, 0]:
            return 'server'
        if ids in ([0, 1, 2, 3], [0, 1, 2, 3, 4]):           # (MPO classic: a fifth row in the log-in menu, four teams' rows)
            return 'form' if fl[0] & 0x5000 else 'connect' if fl[0] & 1 else 'team'
        if ids == [1, 3, 2]:
            return 'popup'
        if ids[0] == HEADER:
            return 'rooms' if fl[0] & 0x10000 else 'lobbies'
        if ids[:3] == [QUICK_JOIN, JOIN_GAME, CREATE_GAME]:
            return 'menu'
        if ids == list(range(7)) and fl[0] & 0x1000:
            return 'basic'
        if ids == [1, 2, 3, 0]:
            return 'detail'
        if ids == list(range(8)):
            return 'team'
        if len(ids) >= 30:
            return 'rules' if ids[:4] == [0, 0, 1, 1] else 'info'
        return '? rows %s' % [(i, hex(f)) for i, f in rows[:12]]

    # ---- what to press on a screen -----------------------------------------------------------------------------------
    @staticmethod
    def free(rows, i):
        return not rows[i][1] & (SKIP | GREY) and rows[i][0] != HEADER       # (an empty list has one row without an id: 0x11040)

    def target(self, s):
        """The row (index) this screen's step needs, or None: nothing to press here now."""
        rows, name = s['rows'], s['name']
        by_id = {i: k for k, (i, _) in reversed(list(enumerate(rows)))}
        if name in ('terms', 'question'):
            return by_id[1]
        if name in ('box', 'connect', 'match', 'base', 'pages'):
            return 0
        if name == 'page':
            return s['row']
        if name == 'bar':                                    # (TEAM ... MATCH: the fifth, on MPO classic the sixth)
            return 5 if self.b.layout.t.classic else 4
        if name == 'form':
            # (a save that belongs to an online account shows its ID as a fixed value, not as a field to type in: 0x4328 instead
            # of 0x5200: then the password alone)
            return next((k for k in (0, 1) if k not in self.form and rows[k][1] & TYPED), by_id[3])
        if name == 'popup':
            return by_id[1]
        if name == 'lock':
            return 1 if 0 in self.form else 0
        if name in ('lobbies', 'rooms'):
            return s['row'] if self.free(rows, s['row']) else next((k for k in range(len(rows)) if self.free(rows, k)), None)
        if name == 'menu':
            return by_id[CREATE_GAME if self.goal == 'host' else JOIN_GAME] if self.ready() else None
        if name in ('server', 'basic', 'rules', 'info'):
            return len(rows) - 1
        if name == 'detail':
            return by_id[0]
        if name == 'team':
            free = [k for k in range(len(rows)) if self.free(rows, k)]
            return free[min(self.team, len(free) - 1)] if free else None
        return None

    # ---- one tick ----------------------------------------------------------------------------------------------------
    def tick(self, ctx, now=None):
        """The buttons to hold this tick."""
        b, now = self.b, now if now is not None else time.monotonic()
        if self.done or self.failed:
            return set()
        if self.press:
            if b.ticks <= self.press[1]:
                return {self.press[0]}
            self.press = None
        if b.ticks < self.look_at:
            return set()
        self.look_at = b.ticks + self.LOOK
        self.t0 = self.t0 if self.t0 is not None else now
        if now - self.t0 > self.LIMIT:
            return self.fail('not in a room after %d minutes' % (self.LIMIT / 60))
        s = self.read(ctx)
        self.where = s['stage']
        if self.where == 'ntmenu2' and not self.paced and hasattr(ctx, 'set_pace'):
            self.paced = True
            ctx.set_pace(1.0)                                # (the boot runs as fast as it can; from here on others wait for it.
                                                             # MPO US and JP have no connect page, they connect by themselves)
        if b._on_map(b.snap):
            self.done = True
            self.tell('map', now)
            self.log('way: in the room (%s) after %d s' % (s['stage'], now - self.t0))
            return set()
        box = self.message(ctx, s['stage'])
        if box is not None and s['stage'] != 'ntconnect':    # (there: "Disconnecting from network...", nothing to answer)
            return self.error(box, now)
        self.box_t = None
        if s['name'] is None:
            self.gone = True
            return self.nothing(s, now)
        still, self.last_look = (s['name'], s['at'], s['row']) == self.last_look, (s['name'], s['at'], s['row'])
        if not still:
            return set()                                     # (a page that still opens: two looks alike)
        held = self.act(ctx, s, now)
        self.look_s = now
        return held

    def hold(self, button):
        self.press = (button, self.b.ticks + self.HOLD - 1)
        self.look_at = self.b.ticks + self.HOLD + 2
        return {button}

    def act(self, ctx, s, now):
        b, name = self.b, s['name']
        if name != self.seen:
            self.log('way: %s' % WORDS.get(name, name) + (', rows %s' % [hex(f) for _, f in s['rows']] if name == 'team' else
                     ', the save has its own account: the password alone' if name == 'form' and not s['rows'][0][1] & TYPED else ''))
            self.seen = name
        self.paged = True
        if name[0] == '?':
            return self.nothing(s, now, 'an unknown screen (%s)' % name[2:])
        self.none_t, self.backs = None, 0
        here = (name, s['at'])
        if self.acted is not None:
            same, since = self.acted[0] == here, b.ticks - self.acted[1]
            if same and not self.gone:
                if since < self.AGAIN:
                    return set()                             # it still closes, or the answer is on its way
                self.tries += 1
                self.log('way: %s: CIRCLE changed nothing, again (%d)' % (WORDS[name], self.tries))
                if self.tries >= 6:
                    return self.fail('%s: CIRCLE pressed %d times, nothing changed' % (WORDS[name], self.tries))
            else:
                self.tries = 0
                if same and self.acted[2] < {'form': 2, 'lock': 1}.get(name, 0):
                    self.form.add(self.acted[2])             # its keyboard was open: this field is filled
            self.acted = None
        self.gone = False
        if name not in ('form', 'question', 'lock') or name == 'lock' and self.last == 'popup':
            self.form.clear()
        if name != 'info':
            self.rows_done = 0
        self.tell(name, now)
        shown = b.ticks - self.at_tick
        if name == 'pages':                                  # (some go by themselves, within 4 s; no CIRCLE too many: with the
            self.acted = None                                # menu itself it would open another list)
            return self.hold('circle') if shown > 150 and shown % 24 < self.LOOK else set()
        if name == 'box' and 'terms' not in self.state['times'] and shown < self.READ or name == 'match' and shown < 15:
            return set()                                     # (a CIRCLE as the MATCH list opens is lost)
        if self.pause_end is not None:                       # (wherever the game put it after its error)
            if now < self.pause_end:
                return set()
            self.pause_end = None
            self.log('way: in again')
        if name == 'info' and self.presses:
            held = self.set_rows(s)
            if held is not None:
                return held
        want = self.target(s)
        if name == 'rooms' and (want is None or self.stale):
            return self.refresh(now)
        if want is None:
            self.t0 += now - self.look_s if self.look_s else 0      # (waiting for its host does not count)
            return set()
        if s['row'] != want:
            return self.move(here, s, want)
        if name == 'box' and self.last == 'last':            # (a full room, or one that has gone: said by a page, not by the PSP)
            self.refused(now)
            if self.failed:
                return set()
        self.acted, self.last, self.cursor = (here, b.ticks, want), self.state['at'], None
        return self.hold('cross' if name == 'base' else 'circle')      # (CROSS brings the bar up)

    def refused(self, now):
        """The last question was answered YES and a message with OK came instead of the room: not at once again."""
        self.errors += 1
        self.says = self.state['says'] = 'refused'
        self.log('way: the room was refused (%d)' % self.errors)
        if self.errors > self.ERRORS:
            self.fail('the room was refused %d times' % self.errors, 'room')
        self.stale, self.pause_end = True, now + self.PAUSE[min(self.errors, len(self.PAUSE)) - 1]

    def refresh(self, now):
        """TRIANGLE: the rooms are asked for again; every 5 s while there is none to join."""
        if self.fresh is not None and self.b.ticks - self.fresh < 150:
            return set()
        self.fresh, self.stale = self.b.ticks, False
        return self.hold('triangle')

    def move(self, here, s, want):
        c = self.cursor
        if c is not None and c[0] == here and c[1] == s['row'] and self.b.ticks - c[2] < self.MOVED:
            return set()                                     # the last press is still on its way
        self.cursor = (here, s['row'], self.b.ticks)
        return self.hold(('right' if want > s['row'] else 'left') if s['name'] == 'bar' else self.way_to(s['rows'], s['row'], want))

    def set_rows(self, s):
        """Host Info's rows that only presses can set: the buttons, or None when all are made."""
        n = 0
        for row, button, count in self.presses:
            if self.rows_done < n + count:
                want = [k for k in range(len(s['rows'])) if not s['rows'][k][1] & SKIP][row]
                if s['row'] != want:
                    return self.move(('info', s['at']), s, want)
                self.rows_done += 1
                self.cursor = None
                return self.hold(button)
            n += count
        return None

    @staticmethod
    def way_to(rows, row, want):
        """UP or DOWN: the shorter way round (the bar wraps; skipped rows are not counted)."""
        n = len(rows)
        steps = lambda d: sum(1 for k in range(1, (want - row) * d % n + 1) if not rows[(row + k * d) % n][1] & SKIP)
        return 'down' if steps(1) <= steps(-1) else 'up'

    def nothing(self, s, now, why='no list that takes presses'):
        """No screen to act on: the answer is awaited, nothing is pressed. After SLOW seconds one step back (CROSS), again
        every BACK seconds, three times; then it gives up."""
        self.none_t = self.none_t if self.none_t is not None else now
        waited = now - self.none_t
        if self.where == 'briefing' and self.own == MENU_ASKS and waited > 20:
            return self.fail('the save stops in the base menu: its unit is full and the game asks whom to discharge. '
                             'Load it once in the game, discharge soldiers and save', 'save')
        if waited < self.SLOW + self.BACK * self.backs:
            return set()
        self.backs += 1
        if self.backs > 3:
            return self.fail('%s for %d s after %s' % (why, waited, WORDS.get(self.last, 'the start')))
        self.log('way: %s for %d s after %s: one step back (%d)' % (why, waited, WORDS.get(self.last, 'the start'), self.backs))
        self.acted = None
        return self.hold('cross')

    # ---- the game's own words --------------------------------------------------------------------------------------------
    def message(self, ctx, stage='ntmenu2'):
        """The text of the PSP message dialog while it is up ("Failed to connect to Lobby" ...), else None."""
        dl = self.b.layout.t.dialog
        at = dl['ptr'] or stage in dl['stage'] and u32(ctx, self.b.layout.a['stage_base']) + dl['stage'][stage]
        if not at or not in_ram(at):
            return None
        d = u32(ctx, at)
        if not in_ram(d) or u32(ctx, d + 0x40) not in (1, 2):
            return None
        return ctx.read(d + dl['text'], 256).split(b'\0')[0].decode('utf-8', 'replace').replace('\n', ' / ').strip()

    def error(self, text, now):
        if self.box_t is None:
            self.box_t = self.b.ticks
            self.log('way: the game says "%s"' % text)
            if self.paged:                                   # (one fault, two messages: P1506 then P1000: the first counts)
                self.paged = False
                self.errors += 1
                self.says = self.state['says'] = text
                self.codes = {k: m.group(1) for k, m in (('error', re.search(r'\b(P\d{3,4})\b', text)),
                                                         ('server', re.search(r'\bM([0-9A-F]{8})\b', text))) if m}
                if self.codes.get('error') == LOGIN_REFUSED:
                    self.refusals += 1
                    if self.refusals >= 2 or self.codes.get('server') == BANNED:
                        return self.fail('the lobby refused the log-in: "%s"' % text, 'login')
            if self.errors > self.ERRORS:
                return self.fail('the game says "%s"' % self.says)
        self.none_t, self.acted, self.gone, self.stale = None, None, False, True
        self.pause_end = now + self.PAUSE[min(self.errors, len(self.PAUSE)) - 1]
        self.form.clear()
        n = self.b.ticks - self.box_t - self.READ
        if n < 0 or n % self.AGAIN >= self.LOOK:
            return set()
        return self.hold('circle' if n // self.AGAIN % 2 else 'cross')      # (the PSP's dialog: CROSS is its OK)

    # ---- saying where it is --------------------------------------------------------------------------------------------
    def tell(self, name, now):
        order = ORDER[self.goal]
        if name == 'question' and self.last in ('team', 'last'):
            name = 'last'
        elif name == 'box' and self.last in ('question', 'registered'):
            name = 'registered'
        if self.state.get('at') != name:
            self.at_tick = self.b.ticks
            n = order.index(name) + 1 if name in order else self.state.get('n', 0)
            nxt = order[order.index(name) + 1] if name in order and name != order[-1] else None
            times = self.state.get('times', {})
            times[name] = times.get(name, 0) + 1
            self.state = dict(at=name, step=WORDS.get(name, name), n=n, of=len(order), waits_for=WORDS.get(nxt), since=round(time.time()),
                              times=times, says=self.says)
        self.state['try'] = self.state['times'].get(name, 1)

    def status(self, now=None):
        """The state for status.json. `code` is for a program that says it in its own language (boot, step, slow, network, host,
        error, failed, in_room; with `at`, `waits_s`, `again_s`, `says`, `why` when failed, and `error`, `server`: the codes in the game's last error), `words` the same as one plain English sentence."""
        now, st = time.monotonic() if now is None else now, {k: v for k, v in self.state.items() if k != 'times'}
        st.update(self.codes)
        waited = 0 if self.none_t is None or self.done else now - self.none_t
        if self.failed:
            st['code'], st['why'], st['words'] = 'failed', self.why, 'no room: ' + self.failed
        elif self.done:
            st['code'], st['words'] = 'in_room', 'in the room'
        elif self.pause_end is not None:
            st['again_s'] = max(0, round(self.pause_end - now))
            st['code'], st['words'] = 'error', 'the game says "%s"; trying again in %d s' % (self.says, st['again_s'])
        elif waited >= 10 and self.where in ('title', 'briefing'):
            st['code'], st['words'] = 'boot', 'the game starts (%d s)' % waited
        elif waited >= 10 and self.where != 'ntmenu2':
            st['code'], st['words'] = 'network', 'the game connects to the network (%d s)' % waited
        elif waited >= 10:
            st['code'] = 'slow'
            st['words'] = 'the lobby answers slowly, waiting (%d s) for: %s' % (waited, st.get('waits_for') or 'the lobby')
        elif self.state.get('at') == 'menu' and not self.ready():
            st['code'], st['words'] = 'host', 'waiting for the host\'s room'
        elif not self.state.get('at'):
            st['code'], st['words'] = 'boot', 'the game starts'
        else:
            st['code'], st['words'] = 'step', 'on the way: %s' % st.get('step', 'the lobby')
        if waited:
            st['waits_s'] = round(waited)
        return st

    def fail(self, why, key='lobby'):
        """Given up. `key` for a program that says it in its own language: save, login, room (refused), lobby (all the rest)."""
        self.failed, self.why = why, key
        self.state['failed'] = why
        self.log('way: given up: %s' % why)
        return set()
