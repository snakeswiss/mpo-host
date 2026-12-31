# SPDX-License-Identifier: GPL-2.0-or-later
"""The camera on the d-pad (brain/gaze.py), the answer to a shot from somebody unseen (brain/answer.py), the figure nobody can hit."""
import math
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

import test_play as T                          # noqa: E402
from brain import mpo_brain as MB              # noqa: E402
from brain.gaze import Gaze                    # noqa: E402
from brain.perception import Contact           # noqa: E402

CURVE = (0.5, 1.9, 3.5, 4.9, 6.1, 7.0, 7.8, 8.4, 8.8, 9.1, 9.4, 9.6)          # the game's, degrees a tick


class Cam:
    """The game's camera: LEFT turns it to the side the yaw grows to; a press shows a tick later; let go it runs on for four times its speed."""

    def __init__(self, yaw=0.0, reverse=False):
        self.yaw, self.v, self.n, self.sent, self.k = yaw, 0.0, 0, None, -1.0 if reverse else 1.0

    def tick(self, press):
        p, self.sent = self.sent, press
        side = {'left': 1.0, 'right': -1.0, None: 0.0}[p] * self.k
        if side and self.v * side >= -0.5:
            self.v, self.n = side * CURVE[min(self.n, len(CURVE) - 1)], self.n + 1
        else:
            self.v, self.n = self.v * 0.78, 0
        self.yaw = (self.yaw + self.v + 180.0) % 360.0 - 180.0

    def snap(self):
        a = math.radians(self.yaw)
        return NS(cam_forward=lambda: (math.sin(a), math.cos(a)))


def contact(i, pos, tick, source='noise', seen_tick=-1):
    c = Contact(i)
    c.pos, c.tick, c.source, c.seen_tick = pos, tick, source, seen_tick
    return c


def looker(level=10):
    b = MB.MpoBrain(level=level, seed=3)
    b.perc = NS(contacts={}, visible=lambda: [])
    b.mode, b.ticks = 'hunt', 100
    b.gaze.back_at = 10 ** 9
    return b


ME = NS(pos=(0.0, 0.0, 0.0), fpv=False, locked=False, dead=False)


def run(b, cam, ticks, me=ME, held=()):
    out = []
    for _ in range(ticks):
        b.ticks += 1
        s = cam.snap()
        b.gaze.see(s)
        p = b.gaze.dpad(s, me, b.level.skill(None), set(held))
        cam.tick(p)
        out.append(p)
    return out


def test_the_camera_goes_to_steps_behind_him_and_stops_there():
    for deg in (170.0, -120.0, 60.0, 20.0):
        b, cam, a = looker(), Cam(), math.radians(deg)
        b.perc.contacts[-1] = contact(-1, (9000.0 * math.sin(a), 0.0, 9000.0 * math.cos(a)), 10 ** 6)
        b.perc.contacts[-1].tick = 130
        run(b, cam, 45)
        assert abs((cam.yaw - deg + 180) % 360 - 180) < 14.0, (deg, cam.yaw)
        assert abs(cam.v) < 0.5
    b, cam = looker(), Cam()                             # half a turn in a second and a half at most
    b.perc.contacts[-1] = contact(-1, (0.0, 0.0, -9000.0), 130)
    n = next(i for i in range(60) if run(b, cam, 1) and abs(abs(cam.yaw) - 180) < 27)
    assert n <= 28, n


def test_a_reversed_camera_is_learned():
    b, cam = looker(), Cam(reverse=True)
    b.perc.contacts[-1] = contact(-1, (9000.0, 0.0, -2000.0), 200)
    run(b, cam, 130)
    assert b.gaze.sign == -1.0 and abs(cam.yaw - math.degrees(math.atan2(9000, -2000))) < 14.0, cam.yaw


def test_who_shot_goes_before_steps_and_far_steps_draw_no_look():
    b = looker()
    b.gaze.yaw = 0.0
    b.perc.contacts = {-1: contact(-1, (3000.0, 0.0, 0.0), 100), -2: contact(-2, (0.0, 0.0, -20000.0), 95, 'hit')}
    assert b.gaze.threat(ME).id == -2
    b.perc.contacts = {-1: contact(-1, (0.0, 0.0, 25000.0), 100)}
    assert b.gaze.threat(ME) is None
    b.perc.contacts[-1].source = 'hit'
    assert b.gaze.threat(ME).id == -1


def test_no_press_beside_other_uses_of_the_pad():
    b, cam = looker(), Cam()
    b.perc.contacts[-1] = contact(-1, (0.0, 0.0, -9000.0), 200)
    assert set(run(b, cam, 5)) != {None}
    for kw in ({'held': ('circle',)}, {'held': ('ltrigger',)}, {'held': ('select',)}, {'me': NS(pos=(0.0, 0.0, 0.0), fpv=True, locked=False, dead=False)}):
        assert set(run(b, cam, 3, **kw)) == {None}, kw
    b.mode = 'equip'
    assert set(run(b, cam, 3)) == {None}
    b.mode = 'hunt'
    assert set(run(looker(level=2), cam, 3)) == {None}           # a beginner lets the camera be


def test_he_is_quicker_with_somebody_he_looks_for():
    b = looker()
    sk = b.level.skill(None)
    c = contact(1, (0.0, 0.0, 9000.0), 100, 'view', 100)
    c.first_seen, c.seen = 100, True
    assert b._react(ME, c, sk) == 5
    b.perc.contacts = {1: c, -4: contact(-4, (1500.0, 0.0, 12500.0), 90)}
    assert b._react(ME, c, sk) == 3                              # his steps were heard over there
    b.perc.contacts = {1: c, -4: contact(-4, (12500.0, 0.0, 1500.0), 90)}
    assert b._react(ME, c, sk) == 5                              # steps from elsewhere
    c.last_seen = 75
    assert b._react(ME, c, sk) == 3                              # he had just gone behind the crate


def shot_from(pos, level=10, ticks=40, life=300, radar=True, before=20):
    """The toy world: the man stands at `pos`, out of the screen, and shoots once at tick `before`: the radar tells the shot."""
    random.seed(2)
    w = T.World(enemy=pos, rc=False)
    w.en['life'] = 10 ** 6
    b = T._toy_brain(w, level=level)
    b.noise_list = True
    w.me['life'] = life
    ctx, ev, out = T.Ctx(), [], []
    real = MB.read_noises
    try:
        for t in range(ticks):
            w.secs -= t % 20 == 0
            if t == before:
                w.me['life'] -= 40
            MB.read_noises = lambda c, d, t=t: [(76, w.en['pos'])] if radar and t == before else []
            s = w.snap()
            b.ticks += 1
            b.snap = s
            held, st = b._play(ctx, s)
            ctx.pad.release()
            ctx.pad.hold(*b.taps.apply(set(held)))
            ctx.pad.stick(*st)
            out.append((t, b.mode, sorted(held), s.me.yaw()))
            w.step(ctx.pad)
            ev += b.pending_events
            b.pending_events = []
    finally:
        MB.read_noises = real
    return b, w, ev, out


def test_shot_from_behind_he_turns_and_fires_back():
    b, w, ev, out = shot_from((1000, 0, -9000))
    k = [e['kind'] for e in ev]
    assert 'answers' in k, k
    a = next(e for e in ev if e['kind'] == 'answers')
    s = next((e for e in ev if e['kind'] == 'shot'), None)
    assert a['tick'] <= 21 + 5 and s is not None and s['tick'] <= a['tick'] + 26, (a, s, [x for x in out if x[0] > 18])
    assert [e['why'] for e in ev if e['kind'] == 'answer_end'] == ['fight']


def test_no_answer_without_the_radar_or_with_little_life():
    assert 'answers' not in [e['kind'] for e in shot_from((1000, 0, -9000), radar=False)[2]]
    assert 'answers' not in [e['kind'] for e in shot_from((1000, 0, -9000), life=70)[2]]
    assert 'answers' not in [e['kind'] for e in shot_from((1000, 0, -9000), level=2)[2]]


def test_a_figure_that_no_volley_harms_is_left_alone():
    b = looker()
    c = contact(1, (0.0, 0.0, 9000.0), 100, 'view', 100)
    for _ in range(3):
        b._volley(c)
    assert not b._ghost(c)
    b._volley(c)
    assert b._ghost(c)
    c.pos = (900.0, 0.0, 9000.0)                                 # he moves: alive
    assert not b._ghost(c)
    for _ in range(4):
        b._volley(c)
    b.ticks += 30
    b.hit_tick = b.ticks
    assert not b._ghost(c)                                       # somebody shoots at the doll: it may be he
