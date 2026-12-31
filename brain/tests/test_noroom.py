# SPDX-License-Identifier: GPL-2.0-or-later
"""A member that is not in a room, unasked, ends its run with exit code 6 (the code audit of 21/12, M2)."""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
import test_play as T                          # noqa: E402


def member(stages, done=True, reason=None, **state):
    """stages: [(stage, ticks)]; True in a stage's third place: a soldier on the map."""
    b = T._toy_brain(T.World())
    b.script = object()
    b._script_done = lambda: done
    for k, v in state.items():
        setattr(b, k, v)
    for stage, n in stages:
        for _ in range(n):
            b.ticks += 1
            s = types.SimpleNamespace(ok=True, stage=stage, in_match=stage not in ('ntmenu2', 'loading'))
            if reason and s.in_match:
                b.leave_reason, b.leave_tick = reason, b.leave_tick or b.ticks
            b._no_room(s)
            if b.exit_req:
                return b
    return b


def test_back_in_the_lobby():
    b = member([('n02kai', 100), ('ntmenu2', 399)])
    assert b.exit_req is None
    b = member([('n02kai', 100), ('ntmenu2', 402)])
    assert b.exit_code == 6 and b.exit_req == 'back in the lobby without an order'


def test_a_join_that_failed():
    assert member([('ntmenu2', 2400)]).exit_req is None                  # still joining for two minutes
    b = member([('ntmenu2', 2402)])
    assert b.exit_code == 6 and 'join' in b.exit_req
    assert member([('ntmenu2', 5000)], done=False).exit_req is None      # its menus are not through yet
    assert member([('ntmenu2', 900), ('loading', 50), ('n02kai', 5000)]).exit_req is None


def test_the_host_gone():
    b = member([('n02kai', 402)], reason=0x1389)
    assert b.exit_code == 6 and 'host' in b.exit_req


def test_a_leave_under_way_is_not_disturbed():
    assert member([('n02kai', 9), ('ntmenu2', 3000)], room_proc={'kind': 'leave'}).exit_code is None
    b = member([('n02kai', 9), ('ntmenu2', 3000)], exit_req='seat: left the room')
    assert b.exit_code is None and b.exit_req == 'seat: left the room'


def test_through_the_whole_tick_in_the_lobby():
    # the lobby's ticks end early (menus): the check must stand before that
    w = T.World()
    b = T._toy_brain(w)
    b.script = types.SimpleNamespace(gate_state=None, gated=[], on_tick=lambda *a: None)
    b._script_done = lambda: True
    ctx = T.Ctx()

    def snap(mem, read):
        s = w.snap()
        s.stage, s.mode = 'ntmenu2', 0
        s.works, s.me = [], None
        return s
    b.layout.decode = snap
    b.been_on_map = True
    for _ in range(425):
        b._on_tick(ctx, {})
    assert b.exit_code == 6 and b.done(ctx), (b.exit_req, b.exit_code)


def test_a_menu_script_that_gave_up_ends_the_run():
    b = MB.MpoBrain(level=5, seed=1, disc='ULUS10290')
    b.script = types.SimpleNamespace(gated=[1, 2], gate_state={'i': 0}, failed='step 17 of 33, DOWN (): no menu for 60 s')
    s = types.SimpleNamespace(ok=True, stage='ntmenu2', in_match=False)
    b._no_room(s)
    assert b.exit_code == b.EXIT_NO_ROOM and 'step 17 of 33' in b.exit_req, (b.exit_code, b.exit_req)


def test_the_score_table_has_only_who_is_here():
    b = MB.MpoBrain(level=5, seed=1, disc='ULUS10290')

    def pset(pid, uid, *c):
        r = [0] * 40
        r[0], r[1], r[5], r[14] = c
        return types.SimpleNamespace(id=pid, uid=uid, name='P%d' % pid, round=r)
    s = types.SimpleNamespace(ok=True, stage='n02kai', room=object(), rule=0, my_id=0, works=[types.SimpleNamespace(id=i) for i in (0, 1, 2)],
                              psets={0: pset(0, 0x48, 3, 1, 5, 0), 1: pset(1, 0x6F000001, 1, 3, 1, 0), 2: pset(2, 0x4A, 0, 0, 0, 0)})
    b.ticks = 20
    b._score_table(s)
    assert b.status()['score'] == {'72': [3, 1, 5], str(0x6F000001): [1, 3, 1], '74': [0, 0, 0]}
    s.works = s.works[:2]                                          # player 2 ejected: his row stays in the game
    b.ticks = 300
    b._score_table(s)
    assert set(b.status()['score']) == {'72', str(0x6F000001)}
    b.room_file, b._room_real = 'x', lambda: {0x4A: 1}             # the proxy has him in the room: dead, or loading
    b._score_table(s)
    assert '74' in b.status()['score']
    s.stage = 'ntmenu2'
    b._score_table(s)
    assert b.status()['score'] == {}
