# SPDX-License-Identifier: GPL-2.0-or-later
"""The match pause menu by the ids and the state the game holds (brain/pausemenu.py), on the toy of toymenu.py: every kind
of room, a menu left open, lost presses, START refused, a dialog that never comes; and the same on
MPO classic's discs, in the map's stage module.
  python3 -B -m pytest brain/tests/test_pausemenu.py"""
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G                    # noqa: E402
from brain import mpo_brain as MB              # noqa: E402
from test_play import LEAVE, World, _room_world      # noqa: E402
from toymenu import ToyMenu                    # noqa: E402

FLAGS = ('usable', 'greyed', 'forbidden')


def leave(menu, host=False, ticks=600, line='leave', lobby=True, setup=None):
    """The ordered leave on the toy menu; the lobby 85 ticks after the YES. -> brain, presses, ticks to the YES."""
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, host=host, play=False)
    b.stage, b.aligned = 'n06kai', True
    b.roomtools.notices_on = False
    if setup:
        setup(b)
    t_yes = []

    def edit(t, s):
        s.room.secs_left = 300 - t // 20
        if t == 5 and line:
            b.snap = s
            b.on_command(None, line)
        if menu.accepted:
            t_yes.append(t)
            if lobby and t - t_yes[0] > 85:
                s.stage, s.mode = 'ntmenu2', 1
    pr = _room_world(b, w, ticks, edit, menu)
    return b, [x for _, x in pr], (t_yes[0] - 5 if t_yes else None)


def kinds(b):
    return [e['kind'] for e in b.events]


@pytest.mark.parametrize('flag', FLAGS)
@pytest.mark.parametrize('host', (False, True))
def test_end_battle_in_every_room(host, flag):
    b, names, secs = leave(ToyMenu(host=host, white_flag=flag), host)
    assert names == LEAVE and b.menu.done == [8] and not b.menu.field, (names, b.menu.done)
    assert 'room_rule_accepted' in kinds(b) and 'room_left' in kinds(b) and secs <= 70, (secs, kinds(b)[-5:])


@pytest.mark.parametrize('level', ('pause', 'host', 'messages', 'dialog'))
def test_a_menu_left_open_is_closed_first(level):
    m = ToyMenu(host=True, white_flag='forbidden')
    m.state, m.level, m.cur, m.what, m.back = 3, level, 4, 4, 'pause'        # the dialog: SUICIDE's, on NO
    b, names, secs = leave(m, True)
    assert m.done == [8] and not m.field, (names, m.done, m.field)


@pytest.mark.parametrize('up', [4, 7, 'chat'])
def test_a_leave_with_another_window_open(up):
    # ml1: ordered while the MOTION list was open, START did nothing and the doll never left by the menu
    m = ToyMenu()
    m.window = up

    def setup(b):
        b.social.bar.read = lambda ctx: dict(state=m.window if m.window in (4, 7) else 0, motions=[], list=None)
        b.social.chat.window = type('W', (), dict(read=lambda self, ctx: (4 if m.window == 'chat' else 0, []),
                                                  new=lambda self, ctx: []))()
    b, pr, t = leave(m, setup=setup)
    assert m.done == [8] and m.log[0] == 'cross' and m.window is None and not m.field, (up, m.log, kinds(b))


def test_a_leave_while_a_motion_plays():
    # START is lost while the soldier plays a motion (3 to 5 s): waited for by the menu's own word, not pressed
    for left in (30, 90):
        m = ToyMenu()
        m.playing = left
        b, pr, t = leave(m)
        assert m.done == [8] and m.log.count('start') == 1 and t < left + 60, (left, t, m.log, kinds(b))


def test_the_dialog_gets_one_left():
    m = ToyMenu()
    b, pr, t = leave(m)
    assert m.log == ['start', 'up', 'circle', 'left', 'circle'] and t <= 40, (t, m.log)


def test_every_lost_press():
    # any press the game misses, or two in a row: END BATTLE all the same, nothing else chosen, no press to the soldier
    for a in range(1, 12):
        for lose in ((a,), (a, a + 1)):
            m = ToyMenu(host=True, white_flag='forbidden', lose=lose)
            b, names, secs = leave(m, True, 900)
            assert m.done == [8] and not m.field, (lose, names, m.done, m.field)


def test_start_refused_for_a_while_then_for_good():
    m = ToyMenu(white_flag='forbidden')
    m.allowed = lambda: b_ticks() > 120                       # results on the screen for 6 s
    hold = {}

    def b_ticks():
        return hold['b'].ticks if hold else 0
    b, names, secs = leave(m, setup=lambda b: hold.update(b=b))
    assert names == LEAVE and m.done == [8], names
    m = ToyMenu(allowed=lambda: False)
    b, names, secs = leave(m, ticks=700)
    ev = [e for e in b.events if e['kind'] == 'pause_menu_abort']
    assert ev and 'does not allow START' in ev[0]['why'] and names == [], (names, ev)


def test_no_start_on_the_rule_card():
    # pp5: START allowed by its own bit, the rule card up (0x821): the press was lost, one try with it
    m = ToyMenu(white_flag='greyed')
    m.busy = 0x821
    n = []

    def tick(b):
        real = m.tick
        m.tick = lambda held: (n.append(1), setattr(m, 'busy', 1 if len(n) > 90 else 0x821), real(held))
    b, names, secs = leave(m, setup=tick)
    assert names == LEAVE and 'room_rule_retry' not in kinds(b), (names, kinds(b))


def test_a_death_closes_the_menu_and_the_next_try_leaves():
    # bb1: the doll was shot while its "End the game?" was open; the menu closed, 2 s were lost waiting
    for at in range(8, 40):
        m = ToyMenu(white_flag='forbidden')
        n = []

        def shot(b):
            real = m.tick

            def tick(held):
                real(held)
                n.append(1)
                if len(n) == at and not m.accepted:
                    m.state, m.level = 0, 'pause'
            m.tick = tick
        b, names, secs = leave(m, setup=shot)
        assert m.done == [8] and secs <= 75, (at, secs, names, kinds(b))


def test_no_yes_without_the_dialog_and_the_menu_closed_after_it():
    # the CIRCLE on END BATTLE opens nothing: no blind LEFT + CIRCLE; tried twice, and the menu does not stay open
    m = ToyMenu(host=True)
    m.choose = lambda: None
    b, names, secs = leave(m, True, 400, line='', setup=lambda b: (setattr(b, 'snap', None),
                                                                   b._start_room_proc('end_battle', 1)))
    assert 'left' not in names and m.done == [] and m.state == 0, (names, m.state)
    assert 'room_rule_failed' in kinds(b) and b.room_proc is None, kinds(b)[-6:]


def test_both_tries_answer_yes():
    # the YES is taken but the game does not leave: the second try says YES again, never NO
    m = ToyMenu(white_flag='forbidden')
    b, names, secs = leave(m, ticks=540, lobby=False)
    assert names[:5] == LEAVE and 'room_rule_retry' in kinds(b), (names, kinds(b)[-6:])
    m = ToyMenu(white_flag='forbidden')
    real = m.press

    def deaf(x):                                               # the first YES gets lost in the game
        if m.level == 'dialog' and x == 'circle' and m.answer == 0 and not m.log.count('start') > 1:
            m.level, m.state = 'pause', 3
            return
        real(x)
    m.press = deaf
    b, names, secs = leave(m, ticks=700)
    assert m.done == [8] and names.count('left') == 2, (names, m.done)


@pytest.mark.parametrize('flag', FLAGS)
def test_the_hosts_notices_and_restart_in_every_room(flag):
    for line, want in (('notice ready', ['message3']), ('notice waiting', ['message8']), ('restart-game', ['restart'])):
        m = ToyMenu(host=True, white_flag=flag)
        b, names, secs = leave(m, True, 200, line=line)
        assert m.done[:1] == want and not m.field and m.state == 0, (flag, line, names, m.done)


def restart(ticks=900, state5=False, reload=None, line=None):
    """`restart-game` on the toy menu; the game shows it by match manager state 5 (state5), by a map reload (reload: ticks
    after the YES), by nothing."""
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.stage, b.aligned = 'n06kai', True
    b.roomtools.notices_on = False
    menu = ToyMenu(host=True)
    yes = []

    def edit(t, s):
        s.room.secs_left = 300 - t // 20
        if t == 5:
            b.on_command(None, 'restart-game')
        if menu.done:
            yes.append(t)
            n = t - yes[0]
            if state5 and n < 60:
                s.mm_a4 = 5
            if reload is not None and reload <= n < reload + 30:
                s.mode, s.room.phase = 1, 0
    from test_social import MemCtx
    import test_play
    real = test_play.Ctx
    test_play.Ctx = MemCtx                                     # readable message slots, nothing posted in them
    try:
        pr = _room_world(b, w, ticks, edit, menu)
    finally:
        test_play.Ctx = real
    return b, menu, [x for _, x in pr]


def test_a_restart_is_never_sent_twice():
    # its line in the message slots is not seen: the game's own state says that it restarts
    b, m, names = restart(state5=True)
    assert m.done == ['restart'] and 'room_tool_done' in kinds(b), (m.done, kinds(b)[-6:])
    # nothing shows it: reported as failed, no second YES (code audit M4)
    b, m, names = restart()
    assert m.done == ['restart'] and kinds(b).count('room_tool_failed') == 1 and names.count('left') == 1, (m.done, names)


def test_a_map_reload_ends_the_hosts_tools_not_its_game():
    # the restart reloads the map while the tool still checks: no "battle ended", the host's game goes on
    b, m, names = restart(reload=3)
    assert m.done == ['restart'] and b.exit_req is None and 'battle_ended' not in kinds(b), (kinds(b)[-6:], b.exit_req)
    assert 'room_proc_dropped' in kinds(b) and b.room_proc is None


def test_presses_do_not_go_on_on_the_next_map():
    # a notice cut by the map's end: what was left of it is dropped; a seat's leave starts again
    for line, done in (('notice waiting', []), ('leave', [8])):
        m = ToyMenu(host=True)
        w = World(enemy=(9000, 0, 0), wall=True, rc=False)
        b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
        b.stage, b.aligned = 'n06kai', True
        b.roomtools.notices_on = False

        def edit(t, s):
            s.room.secs_left = 300
            if t == 5:
                b.snap = s
                b.on_command(None, line)
            if 14 <= t < 60:
                s.mode, s.room.phase, m.state = 1, 0, 0
        pr = _room_world(b, w, 200, edit, m)
        assert 'room_proc_dropped' in kinds(b) and m.done == done, (line, m.done, pr, kinds(b))
        assert not m.field and b.exit_req is None, (line, m.field)


def test_suicide_in_every_room():
    for host in (False, True):
        for flag in FLAGS:
            m = ToyMenu(host=host, white_flag=flag)

            def stuck(b):
                pm = b.pausemenu
                b.room_proc = {'kind': 'suicide', 'try': 1, 'how': '', 't': 0,
                               'steps': pm.open() + pm.goto('SUICIDE') + pm.choose() + pm.yes()}
            b, names, secs = leave(m, host, 200, line='', setup=stuck)
            assert m.done == [4] and not m.field, (host, flag, names, m.done)


CLASSIC = [('ULES00645', 'n02', 0x37360), ('ULES00645', 'n11', 0x32FF0), ('ULES00645', 'n05', 0x34F28),
           ('ULUS10202', 'n02', 0x35C40), ('ULUS10202', 'n14', 0x31234), ('ULJM05193', 'n02', 0x35C80)]


@pytest.mark.parametrize('disc,stage,screen', CLASSIC)
def test_mpo_classic_by_the_same_ids(disc, stage, screen):
    # MPO classic: the same menu in the map's stage module, on the maps whose place is known (n02, n11) and on others (found
    # by the code that clears the handle): END BATTLE, SUICIDE, a notice and a restart, a press lost, nothing counted
    t = G.table(disc)

    def on_disc(b):
        b.layout.t = t
    for host in (False, True):
        for lose in ((), (2,), (4,)):
            m = ToyMenu(host=host, classic=t, stage=stage, screen=screen, lose=lose)
            b, names, secs = leave(m, host, setup=on_disc)
            assert m.done == [8] and not m.field and b.exit_req, (host, lose, names, m.done, kinds(b))
        m = ToyMenu(host=host, classic=t, stage=stage, screen=screen)

        def stuck(b):
            on_disc(b)
            pm = b.pausemenu
            b.room_proc = {'kind': 'suicide', 'try': 1, 'how': '', 't': 0,
                           'steps': pm.open() + pm.goto('SUICIDE') + pm.choose() + pm.yes()}
        b, names, secs = leave(m, host, 200, line='', setup=stuck)
        assert m.done == [4] and not m.field, (host, names, m.done)
    for line, want in (('notice ready', 'message3'), ('restart-game', 'restart')):
        m = ToyMenu(host=True, classic=t, stage=stage, screen=screen)
        b, names, secs = leave(m, True, 200, line=line, setup=on_disc)
        assert m.done[:1] == [want] and not m.field, (line, names, m.done)


def test_mpo_classic_menu_that_cannot_be_read_is_left_alone():
    # the handle's code is not on this map: START is never pressed, no press reaches the soldier
    t = G.table('ULES00645')
    m = ToyMenu(classic=t, stage='n05', screen=0x34F28)
    mem = m.mem
    m.mem = lambda: {a: x for a, x in mem().items() if len(x) != 0x44}
    b, names, secs = leave(m, False, 200, setup=lambda b: setattr(b.layout, 't', t))
    assert names == [] and 'pause_menu_abort' in kinds(b), (names, kinds(b))


def test_mpo_classic_player_list_reads_its_own_rows_and_the_kept_id():
    # MPO classic: the rows come from the list itself, the bar's row and the id the game keeps for the YES from the score
    # table actor's own fields; the host's own row (0x10) and a greyed one (0x8) cannot be chosen
    import struct
    for disc in ('ULES00645', 'ULUS10202', 'ULJM05193'):
        t = G.table(disc)
        m = ToyMenu(host=True, classic=t, screen=0x37360 if disc == 'ULES00645' else 0x35C40 if disc == 'ULUS10202' else 0x35C80)
        b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
        b.layout.t = t
        T, W, L, D, R = (0x09B00000 + 0x1000 * i for i in range(5))
        words = {0x09A40000 + 0x60: m._h(T, 5), T + 0x18: m._h(T, 5), T + 0x354: struct.pack('<I', 4),
                 T + 0x368: struct.pack('<II', 1, 3), T + 0x3F0: m._h(W, 6), W + 0x18: m._h(W, 6),
                 W + 0x6C: struct.pack('<I', L), L + 0x10: struct.pack('<III', 2, 0, 2), L + 0x38: struct.pack('<I', D),
                 D + 0x10: struct.pack('<II', 4, R)}
        for i, (pid, f) in enumerate(((0, 0x11), (2, 1), (3, 1), (5, 9))):
            words[R + 0x18 * i + 0x10] = struct.pack('<II', pid, f)

        class Ctx:
            def read(self, a, n):
                out = bytearray(m.read(a, n))
                for at, w in words.items():
                    lo, hi = max(a, at), min(a + n, at + len(w))
                    if lo < hi:
                        out[lo - a:hi - a] = w[lo - at:hi - at]
                return bytes(out)
        pl = b.playerlist
        assert pl.rows(Ctx()) == [(0, False), (2, True), (3, True), (5, False)], pl.rows(Ctx())
        x = pl.table(Ctx())
        assert (x['state'], x['row'], x['kept'], pl.kept_id(Ctx())) == (4, 2, 3, 3), x
