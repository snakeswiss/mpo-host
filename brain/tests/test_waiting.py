# SPDX-License-Identifier: GPL-2.0-or-later
"""How the bots wait while no real player is in the room (brain/waiting.py): a doll leaves its rule card and TEAM SELECT
unanswered and presses one direction button a minute; it answers at once when somebody real is accepted; the host stands and
does not end the room for a stall.
  python3 -B -m pytest brain/tests/test_waiting.py"""
import json
import os
import random
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
from brain.perception import Perception        # noqa: E402
from test_play import FakeNav, World, _room_world  # noqa: E402
from toymenu import ToyMenu                    # noqa: E402


class Room:
    """A doll at the rule card of a round, the seat file as the proxy writes it."""

    def __init__(self, tmp_path, play, rule=0, script_left=0):
        self.path = tmp_path / 'doll1.json'
        self.seq = 0
        self.say(play)
        self.w = World(enemy=(9000, 0, 0), wall=True, rc=False)
        self.w.rule = rule
        self.b = b = MB.MpoBrain(level=5, seed=1, play=True)
        b.stage, b.aligned = 'n06kai', True
        b.seat_file = str(self.path)
        b.seat = json.loads(self.path.read_text())         # (read in the lobby already)
        n = 5
        b.script = types.SimpleNamespace(gated=list(range(n)), gate_state={'i': n - script_left, 'phase': 'pre'},
                                         on_tick=self.script_tick)
        self.menu = ToyMenu()
        self.menu.busy = 0x821                             # the card is up
        self.spawned = None
        self.scripted = 0
        self.changes = {}

    def script_tick(self, ctx, mem):
        self.scripted += 1

    def say(self, play, leave=False):
        self.seq += 1
        self.path.write_text(json.dumps({'v': 1, 'doll': 1, 'seq': self.seq, 'room': True, 'in_room': True, 'play': play,
                                         'leave': leave, 'leave_reason': 'seat' if leave else None}))
        os.utime(self.path, (self.seq * 1000, self.seq * 1000))

    def edit(self, t, s):
        if t in self.changes:
            self.changes[t]()
        s.stage, s.room.phase, s.room.secs_left = 'n06kai', 2, 300 - (max(0, t - self.spawned) // 20 if self.spawned else 0)
        if self.menu.busy != 1 and 'circle' in self.menu.field:
            self.menu.busy, self.spawned = 1, t           # the OK: the soldier is there
        if self.spawned is None:
            s.works = [x for x in s.works if x.id != 0]
            s.me = None

    def run(self, ticks):
        self.pr = _room_world(self.b, self.w, ticks, self.edit, menu=self.menu)
        return [x for _, x in self.pr]

    def kinds(self):
        return [e['kind'] for e in self.b.events]


def test_a_doll_waits_at_the_card_and_answers_when_somebody_comes(tmp_path):
    r = Room(tmp_path, play=False)
    r.changes[7000] = lambda: r.say(True)                  # accepted 5:50 later: longer than the 5 minutes of the eject
    r.run(7200)
    waited = [(t, x) for t, x in r.pr if t < 7000]
    assert {x for _, x in waited} == {'left'} and len(waited) == 5, waited[:8]
    gaps = [b - a for a, b in zip([0] + [t for t, _ in waited], [t for t, _ in waited])]
    assert max(gaps) <= 1300, gaps                         # never near the 300 s = 6000 ticks of the inactivity eject
    assert r.spawned is not None and r.spawned - 7000 <= 60, (r.spawned, r.kinds())
    assert 'waiting_for_a_player' in r.kinds() and 'wait_over' in r.kinds()


def test_a_doll_answers_as_before_with_somebody_there(tmp_path):
    r = Room(tmp_path, play=True)
    r.run(200)
    assert r.spawned is not None and r.spawned <= 60 and 'waiting_for_a_player' not in r.kinds()


def test_team_select_waits_too(tmp_path):
    r = Room(tmp_path, play=False, rule=1)
    asked = []
    r.b.teammenu.step = lambda ctx, snap: asked.append(r.b.ticks) or True
    r.changes[400] = lambda: r.say(True)
    r.run(450)
    assert asked and min(asked) >= 400, asked[:3]


def test_the_join_script_does_not_answer_the_card(tmp_path):
    # its last two presses are the rule card's OK
    r = Room(tmp_path, play=False, script_left=2)
    r.run(100)
    assert r.scripted == 0 and r.spawned is None and 'join_cut_short' in r.kinds()
    r2 = Room(tmp_path, play=True, script_left=2)
    r2.run(100)
    assert r2.scripted == 100 and 'join_cut_short' not in r2.kinds()


def test_a_leave_while_waiting(tmp_path):
    r = Room(tmp_path, play=False)
    r.changes[300] = lambda: r.say(False, leave=True)
    names = r.run(700)
    assert r.menu.done == [8] and 'room_rule_accepted' in r.kinds(), (names, r.kinds())


def test_the_last_real_player_leaves_in_the_middle_of_a_round(tmp_path):
    r = Room(tmp_path, play=True)
    r.b.nav, r.b.perc = FakeNav(r.w), Perception(FakeNav(r.w), random.Random(1))
    r.changes[400] = lambda: r.say(False)
    r.run(3200)
    late = [x for t, x in r.pr if t > 420]
    assert r.b.mode == 'spectate' and not late and r.b.fight is None, (r.b.mode, late[:5])


def host(tmp_path, real, play=None):
    f = tmp_path / 'room.json'
    d = {'v': 1, 'room': True, 'real': [{'id': 85, 'since': 1.0}] if real else [], 'seq': 1}
    if play is not None:
        d['play'] = play
    f.write_text(json.dumps(d))
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.stage, b.aligned, b.room_file = 'n02kai', True, str(f)
    b.roomtools.notices_on = False
    return b


@pytest.mark.parametrize('real,play,ends', [(False, None, False), (True, None, True), (False, True, True), (False, False, False)])
def test_the_host_does_not_end_the_room_while_the_dolls_wait(tmp_path, real, play, ends):
    # after a round's end the dolls wait at the card: the host stands alone in it, longer than the 45 s of the stall rule
    b = host(tmp_path, real, play)

    def edit(t, s):
        s.room.secs_left = 300
        for p in s.psets.values():
            p.uid = p.id
        s.works = [x for x in s.works if x.id == 0]
        if t < 50:
            s.room.phase = 4
    names = [x for _, x in _room_world(b, World(enemy=(9000, 0, 0), wall=True, rc=True), 1300, edit)]
    assert ('start' in names) == ends, names[:6]
    assert b.seat_play() == (real or bool(play))


def test_without_the_proxys_files_nothing_changes(tmp_path):
    b = MB.MpoBrain(level=5, seed=1, host=True)
    assert b.seat_play()
    b.room_file = str(tmp_path / 'nowhere.json')
    assert b.seat_play()
    d = MB.MpoBrain(level=5, seed=1)
    assert d.seat_play()
