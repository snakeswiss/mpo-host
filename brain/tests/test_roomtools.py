# SPDX-License-Identifier: GPL-2.0-or-later
"""The host bot's room tools (brain/roomtools.py) on the toy world: the presses of a notice, RESTART GAME (with its
RESETTING notice first) and SEND EJECTION WARNING (this player or nobody), each checked against
the game's record in the message slots; the stall's own notices; the refusals.
  python3 -B -m pytest brain/tests/test_roomtools.py"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
from test_play import World                    # noqa: E402
from test_social import MemCtx                 # noqa: E402
from toymenu import ToyMenu                    # noqa: E402

EJ_HEADER, EJ_ROWS = 0x0897F3E8, 0x089CA910     # MPO+ US (tools/re/addr/ULUS10290.json menus.eject_list)


def host():
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.stage, b.aligned = 'n02kai', True
    b._is_real = lambda n: not n.startswith('DOLL')
    w = World(enemy=(9000, 0, 0), rc=False)
    return b, w


def run(b, w, ticks, edit=None, answer=None, lines=None, poke=None, rows=((0, 0x18), (1, 1)), menu=None):
    """The brain's whole tick on the toy world with a toy memory; `answer(rp)` -> the slot record the game posts once
    the presses are done (sender, target, list, code). Returns the presses [(tick, button)]."""
    ctx = MemCtx()
    b.menu = menu = menu or ToyMenu(host=True)            # the match pause menu over the toy memory
    below = ctx.read
    ctx.read = lambda a, n: menu.read(a, n, below)
    ctx.put(EJ_HEADER + 0x10, struct.pack('<I', len(rows)))
    for i, (pid, flag) in enumerate(rows):                # the pause player table: the host's row (greyed), then P1's
        ctx.put(EJ_ROWS + 0x18 * i + 0x10, struct.pack('<II', pid, flag))
    b.layout.decode = lambda mem, read, _w=w: _w.cur
    pressed, prev, slot, done = [], frozenset(), 0, set()
    for t in range(ticks):
        w.cur = w.snap()
        if menu.accepted:
            w.cur.mm_a4 = 6
        if lines:
            for pid, name in lines.items():
                w.cur.psets[pid].name = name
        if edit:
            edit(t, w.cur)
        if poke:
            poke(ctx)
        rp = b.room_proc
        if answer and rp and rp.get('verify') and id(rp) not in done:
            done.add(id(rp))
            r = answer(rp)
            if r:
                frm, to, lst, code = r
                ctx.post(slot % 8, code if lst == 2 else 0x10, frm, to, lst, code)
                slot += 1
        b._on_tick(ctx, {})
        held = frozenset(ctx.pad.held)
        menu.tick(held)
        for x in held - prev:
            pressed.append((t, x))
        prev = held
    return pressed


def events(b, kind):
    return [e for e in b.events if e['kind'] == kind]


def test_notice_by_command():
    b, w = host()
    b.on_command(None, 'notice ready')                    # ARE YOU READY? = host notice code 3, its row 2
    pr = run(b, w, 400, answer=lambda rp: (0, 0, 1, rp['code']))
    names = [x for _, x in pr]
    assert names[:8] == ['start', 'down', 'down', 'circle', 'circle', 'down', 'down', 'circle'], names[:10]
    done = events(b, 'room_tool_done')
    assert done and done[0]['code'] == 3 and done[0]['verified'], b.events[-6:]
    assert b.room_proc is None


def test_restart_game_posts_resetting_first():
    b, w = host()
    b.on_command(None, 'restart-game')
    ans = {'notice': lambda rp: (0, 0, 1, rp['code']), 'restart_game': lambda rp: (0, 0, 2, 0x18)}
    pr = run(b, w, 900, answer=lambda rp: ans[rp['kind']](rp))
    names = [x for _, x in pr]
    # RESETTING (code 1, row 0), then HOST-ONLY MENU row 1 RESTART GAME, "Restart the game?" LEFT + CIRCLE
    assert names[:6] == ['start', 'down', 'down', 'circle', 'circle', 'circle'], names[:8]
    assert names[6:14] == ['start', 'down', 'down', 'circle', 'down', 'circle', 'left', 'circle'], names[6:16]
    done = events(b, 'room_tool_done')
    assert [(e['code'], e['verified']) for e in done] == [(1, True), (None, True)], done


SCREEN, SCR, TABLE, LIST, DATA = 0x089CA6E0, 0x09A40000, 0x09A41000, 0x09A57D20, 0x09A57DB0


class ToyList:
    """The game's player list as RE reads its code (21/12): the bar opens on the first row that can be chosen, DOWN
    skips greyed rows and wraps, the CIRCLE keeps the row's id for the YES and removes the list. keep: the id kept
    instead (a fault); blind: the pointers are not readable; actor: the list actor scan sees it."""

    def __init__(self, b, rows, keep=None, blind=False, actor=True):
        self.b, self.rows, self.keep, self.blind = b, rows, keep, blind
        self.on = [i for i, (_, flag) in enumerate(rows) if not flag & 0x10]
        self.reset()
        b._menu_actors = lambda ctx: dict({0x09A57640: 2}, **({LIST: self.cur} if self.open and actor else {}))

    def reset(self):
        self.cur, self.open, self.kept = self.on[0], False, None

    def enter(self):
        self.reset()
        self.open = True

    def press(self, name):
        if name == 'circle' and self.open:
            self.kept, self.open = self.rows[self.cur][0] if self.keep is None else self.keep, False
        elif name == 'down' and self.open:
            self.cur = next((i for i in self.on if i > self.cur), self.on[0])

    def poke(self, ctx):
        def handle(at, actor, tag):
            # the top digit is a tag, as in the live game
            h = struct.pack('<II', actor >> 4 | 0x70000000 if actor else 0, tag if actor else 0)
            ctx.put(at, h)
            if actor:
                ctx.put(actor + 0x18, h)
        handle(SCR + 0x60, 0 if self.blind else TABLE, 8)     # SCR: the pause screen of tests/toymenu.py
        ctx.put(TABLE + 0x27C, struct.pack('<I', 4 if self.open else 2))
        ctx.put(TABLE + 0x290, struct.pack('<II', self.kept is not None, self.kept or 0))
        handle(TABLE + 0x338, LIST if self.open else 0, 9)
        ctx.put(LIST + 0x6C, struct.pack('<I', DATA))
        ctx.put(DATA + 0x10, struct.pack('<III', self.cur, 0, self.cur))


ROWS2 = ((0, 0x18), (1, 1))                            # the host (greyed), P1
ROWS3 = ((0, 0x18), (5, 1), (1, 1))                    # the host (greyed), another player, P1 on row 2 (m26)


def warn(rows, ticks=900, posted=None, edit=None, white_flag='greyed', **kw):
    b, w = host()
    toy = ToyList(b, rows, **kw)
    b.on_command(None, 'warn P1')
    pr = run(b, w, ticks, edit=edit and (lambda t, s: edit(toy, s)), poke=toy.poke, rows=rows,
             menu=ToyMenu(host=True, white_flag=white_flag, players=toy),
             answer=lambda rp: None if rp.get('confirmed_row') is None else
             (0, toy.kept if posted is None else posted, 2, 0x13))
    return b, toy, [x for _, x in pr]


def test_warning_moves_the_bar_onto_the_player():
    for rows, downs in ((ROWS2, 0), (ROWS3, 1), (((5, 1), (0, 0x18), (1, 1)), 1), (((1, 1), (5, 1), (0, 0x18)), 0),
                        (((5, 1), (6, 1), (0, 0x18), (7, 1), (1, 1)), 3)):
        b, toy, names = warn(rows, 600)
        assert names[:7] == ['start', 'down', 'down', 'circle', 'down', 'down', 'circle'], names
        assert names[7:10 + downs] == ['down'] * downs + ['circle', 'left', 'circle'], (rows, names)
        done, yes = events(b, 'room_tool_done'), events(b, 'player_list_yes')
        assert done and done[0]['name'] == 'P1' and done[0]['verified'] and done[0]['moves'] == downs, (rows, done)
        assert yes[0]['kept_id'] == toy.kept == 1, yes


def test_the_list_actor_is_enough_to_move_but_not_to_say_yes():
    # the pointers cannot be read: the bar still moves by the list actor, but the kept id is unknown, so no YES
    b, toy, names = warn(ROWS3, blind=True)
    fails = events(b, 'room_tool_failed')
    assert 'left' not in names and len(fails) == 2 and 'cannot be read' in fails[0]['aborted'], fails
    b, toy, names = warn(ROWS3, blind=True, actor=False)
    assert 'left' not in names and 'the bar cannot be read' in events(b, 'room_tool_failed')[0]['aborted']
    # the only player listed: nobody else can be reached
    b, toy, names = warn(ROWS2, blind=True, actor=False)
    assert toy.kept == 1 and events(b, 'room_tool_done'), b.events[-3:]


def test_no_yes_when_the_game_keeps_another_player():
    b, toy, names = warn(ROWS3, keep=5)
    assert 'left' not in names and 'keeps id 5' in events(b, 'room_tool_failed')[0]['aborted']


def test_an_id_given_to_another_player_is_not_chosen():
    # P1 leaves with the dialog open and the next one who joins gets his id: no YES
    def renamed(toy, snap):
        if toy.kept is not None:
            snap.psets[1].name = 'P9'
    b, toy, names = warn(ROWS2, 400, edit=renamed)
    assert 'left' not in names and 'not P1 any more' in events(b, 'room_tool_failed')[0]['aborted']


def test_a_warning_that_hit_another_player_is_reported_and_not_retried():
    b, toy, names = warn(ROWS2, posted=5)
    fails = events(b, 'room_tool_failed')
    assert len(fails) == 1 and fails[0]['wrong_player'] == 5, fails


def test_warning_refused_for_a_doll_or_an_absent_name():
    b, w = host()
    b.on_command(None, 'warn DOLL1')
    b.on_command(None, 'warn NOBODY')
    pr = run(b, w, 200, lines={1: 'DOLL1'})
    assert not pr
    why = [e['why'] for e in events(b, 'room_tool_refused')]
    assert why == ['a doll is never warned', 'not in the room'], why


def test_failed_notice_is_logged_and_the_proc_ends():
    b, w = host()
    b.on_command(None, 'notice waiting')
    run(b, w, 900)                                         # the game posts nothing: tried twice, then dropped
    assert len(events(b, 'room_tool_failed')) == 2 and b.room_proc is None and not b.roomtools.orders


def stall(t, s):
    s.psets[1].team = 0xFE                                 # the other member out of the battle
    s.room.secs_left = 300
    if t < 50:
        s.room.phase = 4


def test_stall_notices_then_end_battle():
    # WAITING FOR PLAYER when the stall watch starts, ENDING THE GAME before its end, then END BATTLE (BRAIN 6 rule 3)
    b, w = host()
    run(b, w, 1300, stall, answer=lambda rp: (0, 0, 1, rp['code']) if rp['kind'] == 'notice' else None)
    codes = [e['code'] for e in events(b, 'room_tool_done')]
    assert codes == [8, 2], codes
    assert [e for e in b.events if e['kind'] == 'room_rule' and e['technique'] == 'end_battle'], b.events[-5:]


def test_stall_notices_wait_for_a_real_stall():
    b, w = host()
    run(b, w, 1300, stall, answer=lambda rp: (0, 0, 1, rp['code']) if rp['kind'] == 'notice' else None)
    at = [(e['code'], e['tick']) for e in events(b, 'room_tool_start')]
    watch = events(b, 'stall_watch')[0]['tick']
    assert [c for c, _ in at] == [8, 2] and at[0][1] - watch >= b.roomtools.STALL_NOTE_TICKS, (watch, at)


def test_no_stall_notice_while_a_map_loads():
    # bc1: after a map change nobody has spawned, then one doll, then the host; the clock runs after 14 s:
    # a normal round start, the old code told the room WAITING FOR PLAYER and held the host in the menu
    b, w = host()

    def load(t, s):
        s.room.secs_left = 300 if t < 336 else 300 - (t - 336) // 20
        if t < 50:
            s.room.phase = 4
        elif t < 330:
            s.works, s.me = ([x for x in s.works if x.id == 1] if t >= 230 else []), None
    m = [x for _, x in run(b, w, 900, load)]
    assert events(b, 'stall_watch') and not events(b, 'room_tool_start') and 'start' not in m, (b.events[-8:], m)


def test_stall_notice_dropped_when_the_stall_is_over():
    # ordered while the host itself has not spawned (it cannot press yet); everybody is there when it has: no notice
    b, w = host()

    def late(t, s):
        s.room.secs_left = 300 if t < 600 else 300 - (t - 600) // 20
        if t < 50:
            s.room.phase = 4
        elif t < 600:
            s.works, s.me = [x for x in s.works if x.id == 1], None
    m = [x for _, x in run(b, w, 1000, late)]
    assert not events(b, 'room_tool_start') and not b.roomtools.orders and 'start' not in m, (b.events[-8:], m)
    assert [e['why'] for e in events(b, 'room_tool_skipped')] == ['the stall is over']


def test_notices_off_and_not_a_host():
    b, w = host()
    b.on_command(None, 'notices off')
    run(b, w, 1000, stall)
    assert not events(b, 'room_tool_start')
    d = MB.MpoBrain(level=5, seed=1, host=False, play=False)
    d.on_command(None, 'restart-game')
    assert d.events[-1]['kind'] == 'room_tool_refused' and not d.roomtools.orders
