# SPDX-License-Identifier: GPL-2.0-or-later
"""Lying or crouched: a way out of a passage, and no endless CROSS under a ceiling."""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
import test_play as T                          # noqa: E402


class Passage(T.World):
    """A tunnel along the body's length: the soldier lies in it, sideways pushes do nothing; its front end is a wall."""

    def __init__(self, yaw, front=False, ceiling=True):
        super().__init__(enemy=(90000, 0, 0), wall=True, rc=False)
        self.me['yaw'], self.front, self.ceiling, self.stance, self.stick, self.cross = yaw, front, ceiling, 'prone', (0, 0), 0
        self.crossed = False

    def step(self, pad):
        self.tick += 1
        self.stick = pad.st
        sx, sy = pad.st
        press = 'cross' in pad.held and not self.crossed
        self.crossed = 'cross' in pad.held
        self.cross += press
        if press and not self.ceiling:
            self.stance = 'stand'
        if math.hypot(sx, sy) < 0.5:
            return
        a = math.atan2(sx, sy) - self.me['yaw']             # (the toy's camera looks along +Z)
        along = math.cos(a)
        if abs(along) < 0.8 or along > 0 and not self.front:
            return
        k = 40.0 if along > 0 else -40.0
        self.me['pos'][0] += k * math.sin(self.me['yaw'])
        self.me['pos'][2] += k * math.cos(self.me['yaw'])

    def snap(self):
        s = super().snap()
        s.me.stance = self.stance
        s.me.held = 0x10000 if math.hypot(*self.stick) > 0.5 else 0
        return s


def crawl(w, ticks, goal, mesh_low=True):
    b = T._toy_brain(w)
    b.stick_seen = True
    b.stick.hand = -1.0                                     # (the toy's right is +X)
    if mesh_low:
        b._crawl_now = lambda me: True
    ctx, ev = T.Ctx(), []
    for t in range(ticks):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        b._observe_motion(s, s.me)
        if t == 0:
            b._set_goal(goal, 'roam')
        if b.goal is None or b.goal_why == 'roam':
            b.goal = goal
        held, st = b._move_to_goal(s, s.me, None, 'roam')
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    return b, ev


def test_a_lying_soldier_gets_out_along_his_length():
    for front in (True, False):                             # out ahead, or only backwards
        w = Passage(math.radians(-23), front=front)
        b, ev = crawl(w, 260, (30000.0, 0.0, 12000.0))      # the goal is to his side
        u = [e for e in ev if e['kind'] == 'unstuck']
        assert u and u[0]['low'] == 1, ev
        assert math.hypot(w.me['pos'][0], w.me['pos'][2]) > 800, (front, w.me['pos'], u)


def test_a_moving_crawler_is_left_alone():
    w = Passage(0.0, front=True)
    b, ev = crawl(w, 300, (0.0, 0.0, 90000.0))
    assert not [e for e in ev if e['kind'] == 'unstuck'] and w.me['pos'][2] > 8000, (ev, w.me['pos'])


def test_under_a_low_ceiling_he_goes_on_low():
    # the mesh does not know the passage as one: CROSS four times, then on, lying
    w = Passage(0.0, front=True)
    b, ev = crawl(w, 200, (0.0, 0.0, 90000.0), mesh_low=False)
    assert [e for e in ev if e['kind'] == 'no_room_to_stand'] and w.cross <= 8 and w.me['pos'][2] > 2000, (ev, w.cross, w.me['pos'])
    w = Passage(0.0, front=True, ceiling=False)
    b, ev = crawl(w, 60, (0.0, 0.0, 90000.0), mesh_low=False)
    assert w.stance == 'stand' and w.cross == 1, (w.stance, w.cross)


def test_he_creeps_only_at_the_end_of_the_way():
    # a noise one floor up: 8 m away on the map, 40 m to walk
    from brain.nav import Waypoint
    w = T.World(enemy=(90000, 0, 0), wall=True, rc=False)
    b = T._toy_brain(w)
    s = w.snap()
    P = [(0, 0, 0), (15000, 0, 0), (15000, 3000, 9000), (0, 3000, 8000)]
    b.path, b.wp = [Waypoint(p, 1, False) for p in P], 1
    assert b._way_left(s.me) > 35000
    s.me.pos = (100.0, 4000.0, 1000.0)
    b.wp = 3
    assert 6000 < b._way_left(s.me) < 9000
    b.path = []
    assert b._way_left(s.me) == 0


def test_creeping_along_a_wall_lets_go_of_it():
    from brain.perception import Contact
    n = {}
    for act in (6, 0x60, 0x66):
        w = T.World(enemy=(90000, 0, 0), wall=True, rc=False)
        b, n[act] = T._toy_brain(w, level=9), 0
        for t in range(12):
            c = Contact(-1)
            c.pos, c.source, c.tick, c.name = (0.0, 1030.0, 7000.0), 'noise', b.ticks, 'noise'
            b.perc.contacts[-1] = c
            s = w.snap()
            s.me.act = act
            b.ticks += 1
            b.snap = s
            held, st = b._play(T.Ctx(), s)
            n[act] += 'triangle' in held
    assert n[6] > 3 and n[0x60] == 0 and n[0x66] == 0, n


class LowRoom(T.World):
    """A space under a ceiling, X -1200 to 1200, Z 0 to 6000, open at both ends of Z; a lying man moves as the records say: 45 a tick head first,
    26 feet first, 4 degrees a tick round, nothing to his side; CROSS lifts him only where there is room."""

    def __init__(self, at, yaw, shut=None):
        super().__init__(enemy=(90000, 0, 0), wall=False, rc=False)
        self.me['pos'], self.me['yaw'], self.shut = list(at), yaw, shut
        self.stance, self.crossed, self.cross, self.t_out = 'prone', False, 0, None

    def low(self, z):
        return 0 <= z <= 6000

    def step(self, pad):
        self.tick += 1
        p, (sx, sy) = self.me['pos'], pad.st
        press, self.crossed = 'cross' in pad.held and not self.crossed, 'cross' in pad.held
        self.cross += press
        if press and not self.low(p[2]):
            self.stance = 'stand'
        if self.stance == 'stand' or math.hypot(sx, sy) < 0.5:
            return
        off = MB.wrap(math.atan2(sx, sy) - self.me['yaw'])
        back = abs(off) > math.pi / 2
        off = MB.wrap(off - math.pi) if back else off
        if abs(off) > math.radians(75):
            return
        self.me['yaw'] += max(-math.radians(4), min(math.radians(4), off))
        k = -26.0 if back else 45.0
        x, z = p[0] + k * math.sin(self.me['yaw']), p[2] + k * math.cos(self.me['yaw'])
        if self.low(z) and abs(x) > 1200 or self.shut == 'far' and z > 5900:
            return
        p[0], p[2] = x, z

    def snap(self):
        s = super().snap()
        s.me.stance = self.stance
        s.me.held = 0
        return s


class LowNav(T.LowWallNav):
    """Ways to the near goals lead out at Z 0, to the far ones at Z 6000; the mesh calls the middle a standing place, which is wrong."""

    def __init__(self, w):
        super().__init__(w, -1e9)
        self.dir = 'toy'

    def clear(self, a, b, kind=0):
        return not (abs(a[0] - b[0]) < 1 and abs(a[2] - b[2]) < 1 and self.w.low(a[2]))

    def near(self, p):
        return (p[0], 0.0, p[2]), 1, 0

    def path(self, a, b):
        wp = MB.N.Waypoint if hasattr(MB, 'N') else T.N.Waypoint
        if self.w.low(a[2]):
            end = -700.0 if b[2] < 3000 else 6700.0
            return [wp(tuple(a), 3, False), wp((0.0, 0.0, 3000.0 if end < 0 and a[2] > 3500 or end > 0 and a[2] < 2500 else end), 1, False),
                    wp((0.0, 0.0, end), 1, False), wp(tuple(b), 1, False)], 1
        return [wp(tuple(a), 1, False), wp(tuple(b), 1, False)], 1

    def random_goal(self, *a, **k):
        return (0.0, 0.0, -20000.0)


def burrowed(w, ticks, flip=25, first=0):
    b = T._toy_brain(w, nav=LowNav(w))
    b.stick_seen, b.stick.hand = True, -1.0
    b._observe_motion = lambda *a: None
    ctx, ev = T.Ctx(), []
    for t in range(ticks):
        s = b.snap = w.snap()
        b.ticks += 1
        if t % flip == 0:                                   # a noise here, a noise there
            b._set_goal(((3000.0, 0.0, -9000.0), (-2000.0, 0.0, 15000.0), (9000.0, 0.0, -4000.0))[(first + t // flip) % 3], 'hunt -%d' % t)
        held, st = b._move_to_goal(s, s.me, None, 'hunt')
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
        if not w.low(w.me['pos'][2]):
            return b, ev, t
    return b, ev, None


def test_one_way_out_is_kept_whatever_he_hears():
    # mb_R5: 56 s on the hangar's roof, a new goal every second or two
    for at, yaw in (((0.0, 0.0, 2500.0), 3.0), ((900.0, 0.0, 3500.0), 0.2), ((-600.0, 0.0, 3000.0), 1.4)):
        w = LowRoom(at, yaw)
        b, ev, t = burrowed(w, 600)
        assert t is not None and t < 330 and len([e for e in ev if e['kind'] == 'burrow']) == 1 and w.cross == 0, (at, yaw, t, w.me['pos'], ev)


def test_a_way_out_that_is_shut_is_left_for_the_other():
    w = LowRoom((0.0, 0.0, 4000.0), 0.0, shut='far')
    b, ev, t = burrowed(w, 900, flip=10 ** 6, first=1)
    kinds = [e['kind'] for e in ev]
    assert t is not None and w.me['pos'][2] < 0 and kinds.count('burrow') == 2 and 'burrow_blocked' in kinds, (t, w.me['pos'], ev)


def test_the_way_out_ends_clear_of_the_edge():
    # bc_gestc: the point just past the edge lay beside him, he turned round it and crept back in (13 s in all)
    from brain.nav import Waypoint
    w = LowRoom((0.0, 0.0, 400.0), 3.0)
    b = T._toy_brain(w, nav=LowNav(w))
    P = lambda *z: [Waypoint((0.0, 0.0, float(v)), 1, False) for v in z]
    assert -1500 <= b.burrow._out(P(400, -5000))[-1][2] <= -900
    assert b.burrow._out(P(400, -500))[-1][2] == -500       # the way itself ends sooner
    assert b.burrow._out(P(400, -200)) is None and b.burrow._out(P(400, -200), wide=False)[-1][2] == -200
    assert b.burrow._out(P(3000, 1000)) is None


def test_a_new_life_begins_without_the_old_way():
    # n01kai_rules2: the round ended while he crept; "out after 37 s, 24 m" was his next respawn
    w = LowRoom((0.0, 0.0, 3000.0), 3.0)
    b, ev, t = burrowed(w, 6)
    assert b.burrow.way is not None
    b.pending_events, b.ticks = [], b.ticks + 200
    w.me['pos'] = [0.0, 0.0, -20000.0]
    s = b.snap = w.snap()
    assert b.burrow.step(s, s.me) is None and b.burrow.way is None and b.pending_events == []


def test_a_climb_is_no_low_space():
    # mb_R7 on HELIPORT: 24 "ways out" of 0.1 s while he pulled himself up below an edge
    w = LowRoom((0.0, 0.0, 3000.0), 3.0)
    b = T._toy_brain(w, nav=LowNav(w))
    s = w.snap()
    s.me.act = 0xD
    assert b.burrow.under(s.me)
    for act in (0x78, 0x79, 0x75, 6, 0x11):
        s.me.act = act
        assert not b.burrow.under(s.me), act


def test_nobody_dances_under_a_ceiling():
    w = LowRoom((0.0, 0.0, 3000.0), 3.0)
    b = T._toy_brain(w, nav=LowNav(w))
    b.social._schedule('tbag', 0, life=400, victim=3, body=(0.0, 0.0, 3500.0), kill_t=0, why='test', any_place=True)
    s = b.snap = w.snap()
    s.me.act = 0xD
    n = len(b.social.queue)
    b.ticks += 5
    assert b.social.want(T.Ctx(), s, s.me) is None
    assert n == 1 and not b.social.queue and b.social.proc is None
    assert [e['why'] for e in b.pending_events if e['kind'] == 'social_not_now'] == ['no room to stand up']


class Tunnel(LowNav):
    """Every way leads through the low space to the other side, as on HELIPORT under the towers and the helicopter."""

    def path(self, a, b):
        P = lambda z, area: MB.N.Waypoint((0.0, 0.0, float(z)), area, False)
        far = 6700.0 if b[2] > 3000 else -700.0
        mid = [P(0.0, 3), P(6000.0, 3)] if far > 0 else [P(6000.0, 3), P(0.0, 3)]
        first = [MB.N.Waypoint(tuple(a), 3 if self.w.low(a[2]) else 1, False)]
        mid = [q for q in mid if (q.p[2] - a[2]) * (1 if far > 0 else -1) > 0]
        return first + mid + [P(far, 1), MB.N.Waypoint(tuple(b), 1, False)], 1


def test_out_of_the_low_space_he_gets_up_before_he_goes_on():
    # mb_S1: out feet first, left lying, the next way (it leads through) took him back in: 314 s, 60 times out and in
    w = LowRoom((0.0, 0.0, 400.0), 0.2)
    b = T._toy_brain(w, nav=Tunnel(w))
    b.stick_seen, b.stick.hand = True, -1.0
    b._observe_motion = lambda *a: None
    ctx, q, ev, stood = T.Ctx(), [], [], None
    b._set_goal((0.0, 0.0, -9000.0), 'hunt -1')
    for t in range(400):
        s = b.snap = w.snap()
        s.me.act = 0xD if w.stance == 'prone' else 1
        b.ticks += 1
        if t == 12:
            b._set_goal((0.0, 0.0, 15000.0), 'hunt -2')
        held, st = b._move_to_goal(s, s.me, None, 'hunt')
        ev += [e for e in b.pending_events if e['kind'].startswith('burrow')]
        b.pending_events = []
        q.append((b.taps.apply(set(held)), st))
        if len(q) > 5:                                      # the game answers 5 ticks later
            h, s2 = q.pop(0)
            ctx.pad.release()
            ctx.pad.hold(*h)
            ctx.pad.stick(*s2)
            w.step(ctx.pad)
        if w.stance == 'stand' and stood is None:
            stood = t
            break
    assert stood is not None and stood < 200 and [e['kind'] for e in ev] == ['burrow'], (stood, w.me['pos'], ev)
    assert w.me['pos'][2] < -200
