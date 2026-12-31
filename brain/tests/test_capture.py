# SPDX-License-Identifier: GPL-2.0-or-later
"""The capture rules (brain/capture.py) on a toy world: a Kerotan that follows the game's rules as RE read them (taken
by 8 ticks within 1,500, blocked 3 s after a drop, placed within 2,300 of the own X, the areas' square of half side 875)
in a memory image with the actor's own layout, so the whole way is tested: found, followed, taken, brought, held or
defended. The last test runs every brain module with nothing but the standard library (what a server has)."""
import math
import os
import random
import struct
import subprocess
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import capture as C                 # noqa: E402
from brain import game as G                    # noqa: E402
from brain import mpo_brain as MB              # noqa: E402
import test_play as TP                         # noqa: E402

HOME = (12000.0, 0.0, 9000.0)
RED_X, BLUE_X = (-9000.0, 0.0, 15000.0), (20000.0, 0.0, -9000.0)
AREAS = [(18000.0, 0.0, 9000.0), (-20000.0, 0.0, -20000.0), (12000.0, 0.0, -30000.0)]
ACTOR = 0x09B0FCE0
PTR = 0x08DA8F00


class Nav(TP.LowWallNav):
    def __init__(self, world, cm=True):
        super().__init__(world, -1e9)
        self.points, self.cover, self.sniper, self.chokes = [], [], [], []
        for r in (2, 3):
            self.points.append((r, 'objective', '-', 'KEROTAN') + HOME + (-1,))
        if cm:
            self.points += [(2, 'objective', '-', 'CM_GOAL') + a + (-1,) for a in AREAS]
        self.points += [(3, 'objective', 'A', 'GOAL_A') + RED_X + (-1,), (3, 'objective', 'B', 'GOAL_B') + BLUE_X + (-1,)]

    def path(self, a, b):
        w, _ = super().path(a, b)
        return w, int(C.d2(a, b))

    def clear(self, a, b, kind=0):
        return True

    def ask(self, line):
        return '0'


class Mem:
    """24 MB from RAM_LO, sparse: the pages written; everything else reads 0."""

    def __init__(self):
        self.b = {}

    def put(self, a, data):
        for i, x in enumerate(data):
            pg = self.b.setdefault((a + i) >> 12, bytearray(4096))
            pg[(a + i) & 0xFFF] = x

    def read(self, a, n):
        out = bytearray()
        while n:
            k = min(n, 4096 - (a & 0xFFF))
            pg = self.b.get(a >> 12)
            out += pg[a & 0xFFF:(a & 0xFFF) + k] if pg else bytes(k)
            a, n = a + k, n - k
        return bytes(out)


class Kero:
    """The Kerotan's actor as the game keeps it, stepped with the players' places."""

    def __init__(self, mem, rule, keep, shift=0, pointer=True):
        self.m, self.rule, self.keep, self.sh = mem, rule, keep * 20, shift
        self.p, self.state, self.car, self.block, self.team, self.near = [HOME[0], 1000.0, HOME[2]], 0, None, 0, 0xFF, {}
        self.left, self.saved, self.won = self.keep, [self.keep] * 10, None
        if pointer:                              # the command's id, its function, lui / lw at + 0xC4 (PTR)
            f = 0x08CC2000
            mem.put(0x08D90000, struct.pack('<II', 0x00BF76C9, f))
            hi, lo = (PTR + 0x8000) >> 16, PTR & 0xFFFF
            mem.put(f + 0xC4, struct.pack('<II', 0x3C020000 | hi, 0x8C430000 | lo))
            mem.put(PTR, struct.pack('<I', ACTOR))
        self.write()

    def write(self):
        o = lambda k: ACTOR + self.sh + C.ACTOR[k]
        self.m.put(o('place'), struct.pack('<3f', *self.p))
        self.m.put(o('home'), struct.pack('<3f', HOME[0], 1000.0, HOME[2]))
        self.m.put(o('state'), struct.pack('<III', self.state, self.car.addr if self.car else 0, self.block))
        self.m.put(o('on_goal'), struct.pack('<IBB', int(self.team != 0xFF), self.team, 0))
        self.m.put(o('keep'), struct.pack('<II', self.keep, self.left))
        self.m.put(o('saved'), struct.pack('<10I', *self.saved))

    def drop(self):
        self.state, self.car, self.block, self.p[1] = 0, None, 60, 0.0

    def step(self, works, team_of):
        self.block = max(0, self.block - 1)
        if self.state == C.CARRIED:
            w = self.car = next(x for x in works if x.id == self.car.id)
            if w.dead:
                self.drop()
            else:
                self.p = [w.pos[0] + 200, w.feet[1] + 1700, w.pos[2]]
                if self.rule == 3:
                    t = team_of(w.id)
                    x = RED_X if t == 0 else BLUE_X
                    if math.dist(self.p, (x[0], x[1] + 2150, x[2])) < 2300:
                        self.p, self.state, self.car = [x[0], x[1] + 2150, x[2]], 0, None
                        self.team, self.left, self.near = t, self.keep, {}
                elif any(max(abs(w.pos[0] - a[0]), abs(w.pos[2] - a[2])) < 875 for a in AREAS):
                    self.saved[w.id] -= 1
                    if self.saved[w.id] <= 0:
                        self.state, self.won = C.WON, w.id
        elif self.state == C.LYING:
            for w in works:
                d = C.d2(w.pos, self.p) if self.team != 0xFF else math.dist(w.body, self.p)
                ok = d < 1500 and not w.dead and not self.block and (self.team == 0xFF or team_of(w.id) != self.team)
                self.near[w.id] = self.near.get(w.id, 0) + 1 if ok else 0
                if self.near[w.id] >= 8:
                    self.state, self.car, self.team = C.CARRIED, w, 0xFF
                    break
            if self.team != 0xFF:
                self.left -= 1
                if self.left <= 0:
                    self.state, self.won = C.WON, 'team %d' % self.team
        self.write()


class Ctx(TP.Ctx):
    def __init__(self, mem):
        super().__init__()
        self.m = mem

    def read(self, a, n):
        return self.m.read(a, n)

    read_big = read


def world(rule, level=7, enemy=(60000, 0, 60000), keep=20, my_team=0, his_team=1, cm=True, **kw):
    w = TP.World(enemy=enemy, wall=False, rc=False)
    b = TP._toy_brain(w, level=level, nav=Nav(w, cm))
    b.social.want = lambda *a, **k: None
    m = Mem()
    k = Kero(m, rule, keep, **kw)
    room = types_room(rule, keep)

    def snap():
        s = w.snap()
        s.rule = rule
        s.t = G.us_table()
        room.secs_left = w.secs
        s.room = room
        s.psets[0].team, s.psets[1].team = (my_team, his_team) if rule == 3 else (0, 0)
        c14 = (k.keep - k.saved[0]) // 20
        s.psets[0].round = (0,) * 14 + (c14,) + (0,) * 25
        return s
    return w, b, Ctx(m), k, snap


def types_room(rule, keep):
    class R:
        phase, real_combat, surround_indicator, tickets, secs_left = 2, False, True, 0, 300

        @staticmethod
        def rule_row(r):
            return (0, 1, keep)
    return R()


def play(w, b, ctx, k, snap, ticks, each=None):
    ev = []
    for t in range(ticks):
        s = snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        k.step(snap().works, s.team_of)
        for e in b.pending_events:
            e['t'] = t
        ev += b.pending_events
        b.pending_events = []
        if each and each(t, s):
            break
        if k.won is not None:
            break
    return ev


def kinds(ev, k):
    return [e for e in ev if e['kind'] == k]


def test_find_pointer_and_places():
    m = Mem()
    Kero(m, 3, 20)
    buf = m.read(G.RAM_LO, 0x01800000)
    assert C.find_pointer(buf) == PTR
    got = C.find_places(buf, HOME, 800, 1400)
    assert got == [ACTOR + 0x130, ACTOR + 0x8E0], [hex(x) for x in got]
    assert C.find_places(buf, (0.0, 0.0, 0.0), 800, 1400) == []         # nothing to search for at the origin
    m.put(0x08CC2000 + 0xC4, struct.pack('<I', 0x68000001))              # an emulator's marker on the code
    assert C.find_pointer(m.read(G.RAM_LO, 0x01800000)) is None


def test_actor_found_every_way():
    # by the pointer; by the copies when the pointer is not there; the classic layout 0x10 further on; and never an
    # actor whose keep time is not the room's
    for sh, ptr, classic, how in ((0, True, False, 'pointer'), (0, False, False, 'copies'), (0x10, True, True, 'pointer'),
                                  (0x10, False, True, 'copies')):
        m = Mem()
        k = Kero(m, 3, 20, shift=sh, pointer=ptr)
        kt = C.KerotanTracker(Nav(None), 3, classic=classic)
        kt.scan(Ctx(m))
        assert kt.find_actor(Ctx(m), 20) == ACTOR + sh and kt.how == how, (kt.actor, kt.how)
        assert kt.find_actor(Ctx(m), 30) is None
        k.p, k.state, k.car = [5000.0, 1700.0, 5000.0], 1, type('W', (), dict(addr=0x09001140, id=1))
        k.write()
        kt.find_actor(Ctx(m), 20)
        s = TP.World(rc=False).snap()
        kt.update(Ctx(m), s)
        assert (kt.state, kt.carrier()) == ('carried', 1)


def test_tracker_by_copies_only():
    # without the actor: carried by the player under it, on the ground after a drop (nobody carries it, however near he
    # stands), placed on an X
    m = Mem()
    k = Kero(m, 3, 20, pointer=False)
    kt = C.KerotanTracker(Nav(None), 3)
    ctx = Ctx(m)
    kt.scan(ctx)
    w = TP.World(rc=False)
    kt.update(ctx, w.snap())
    assert kt.state == 'home' and kt.carrier() is None
    w.me['pos'] = [5000.0, 0.0, 5000.0]
    k.p = [5200.0, 1700.0, 5000.0]
    k.write()
    kt.update(ctx, w.snap())
    assert (kt.state, kt.carrier()) == ('carried', 0)
    k.p = [5200.0, 0.0, 5000.0]
    k.write()
    for _ in range(5):
        kt.update(ctx, w.snap())
    assert (kt.state, kt.carrier(), kt.pos) == ('ground', None, (5200.0, 0.0, 5000.0))
    k.p = [BLUE_X[0], 2150.0, BLUE_X[2]]
    k.write()
    kt.update(ctx, w.snap())
    assert (kt.state, kt.placed_on, kt.pos) == ('placed', 1, BLUE_X)


def test_a_falling_kerotan_is_where_it_will_lie():
    # dropped 1,600 over the floor: its place is the floor under it from the first tick, not a point in the air
    m, asked = Mem(), []
    k = Kero(m, 3, 20)
    kt = C.KerotanTracker(Nav(None), 3)
    kt.nav.ask = lambda line: asked.append(line) or '0'
    ctx, w = Ctx(m), TP.World(rc=False)
    kt.scan(ctx)
    kt.find_actor(ctx, 20)
    k.p, k.state, k.car = [5000.0, 1700.0, 5000.0], 1, type('W', (), dict(addr=0x09001140, id=1))
    k.write()
    kt.update(ctx, w.snap())
    assert kt.state == 'carried' and not asked
    k.state, k.car = 0, None
    for y in (1584.0, 1100.0, 544.0, 0.0):
        k.p = [5000.0, y, 5000.0]
        k.write()
        kt.update(ctx, w.snap())
        assert (kt.state, kt.pos) == ('ground', (5000.0, 0.0, 5000.0)), (y, kt.pos)
    assert len(asked) == 1, asked


def test_cm_plus_take_bring_and_hold_to_the_end():
    # it walks to the Kerotan, takes it, goes to the nearest area and stays inside it until the keep time is out
    for ptr in (True, False):
        w, b, ctx, k, snap = world(2, keep=15, pointer=ptr)
        ev = play(w, b, ctx, k, snap, 1200)
        assert k.won == 0, (k.state, k.p, w.me['pos'], [e for e in ev if e['kind'] in ('capture', 'kerotan')])
        roles = [e['role'] for e in kinds(ev, 'capture')]
        assert roles == ['take', 'bring', 'hold'], roles
        assert kinds(ev, 'capture_area')[0]['at'] == [18000, 0, 9000] and len(kinds(ev, 'capture_area')) == 1
        assert kinds(ev, 'hold_counts') and not kinds(ev, 'area_not_counting')
        t0 = kinds(ev, 'hold_counts')[0]['t']
        assert ev[-1]['t'] - t0 <= 15 * 20 + 40, 'left the area while holding'


def test_the_owners_order_goes_before_the_capture():
    # PANEL match14 run2: DEFEND in CAPTURE MISSION did nothing, he went on capturing
    w, b, ctx, k, snap = world(2, keep=15)
    b.on_command(ctx, 'order defend')
    ev, at = play(w, b, ctx, k, snap, 400), tuple(w.me['pos'])
    assert not [e for e in kinds(ev, 'capture') if e['role'] in ('bring', 'hold')] and b.mode == 'order' and TP.math.dist(at, b.cmd_order['at']) < 3000
    b.on_command(ctx, 'order free')
    ev = play(w, b, ctx, k, snap, 1200)
    assert [e['role'] for e in kinds(ev, 'capture')][-1] == 'hold'
    # with the Kerotan in his hands he brings it first
    w, b, ctx, k, snap = world(2, keep=15)
    play(w, b, ctx, k, snap, 1200, each=lambda *a: b.on_command(ctx, 'order defend') if b.cap_state == 'carry' and b.cmd_order is None else None)
    assert b.cmd_order is not None and k.won == 0


def test_cm_plus_area_that_does_not_count_is_left():
    w, b, ctx, k, snap = world(2, keep=15)
    old = list(AREAS)
    try:
        AREAS[0] = (90000.0, 0.0, 90000.0)          # the game's area is not where the map says: no count there
        ev = play(w, b, ctx, k, snap, 500)
    finally:
        AREAS[:] = old
    bad = kinds(ev, 'area_not_counting')
    assert bad and bad[0]['at'] == [18000, 0, 9000] and len(kinds(ev, 'capture_area')) >= 2


def test_cm_hold_fight_stays_in_the_area():
    # an enemy in sight 9 m off while it holds: it fights him, never more than a step outside the area
    w, b, ctx, k, snap = world(2, level=5, keep=60, enemy=(18000, 0, 18000))
    w.en['life'] = 10 ** 6
    far, held = [], []

    def each(t, s):
        if b.cap_role == 'hold' or held:
            held.append(b.mode)
            far.append(max(abs(w.me['pos'][0] - 18000), abs(w.me['pos'][2] - 9000)))
    w.me['pos'] = [15000.0, 0.0, 9000.0]
    ev = play(w, b, ctx, k, snap, 900, each)
    assert held.count('fight') > 100, (held[-5:], [e['kind'] for e in ev][-10:])
    assert max(far) < 1300 and sum(1 for x in far if x > 875) < 0.1 * len(far), (max(far), len(far))


def test_classic_capture_mission_keeps_it_anywhere():
    # MPO classic: no area in the script: it takes it and keeps it at a cover place; hit there: another one
    w, b, ctx, k, snap = world(2, cm=False, shift=0x10)
    b.nav.cover = [(22000.0, 0.0, 9000.0, 1, 0, 0, 'full'), (12000.0, 0.0, 22000.0, 1, 0, 0, 'full')]
    old = list(AREAS)
    AREAS[:] = []
    try:
        ev = play(w, b, ctx, k, snap, 500)
        spots = kinds(ev, 'keep_place')
        assert b.cap_role == 'keep' and len(spots) == 1, (b.cap_role, spots)
        assert C.d2(w.me['pos'], spots[0]['at']) < 900
        b.hit_tick = b.ticks
        ev = play(w, b, ctx, k, snap, 200)
        assert kinds(ev, 'keep_place') and kinds(ev, 'keep_place')[0]['at'] != spots[0]['at']
    finally:
        AREAS[:] = old


def test_tcm_take_bring_place_defend():
    for team, x in ((0, RED_X), (1, BLUE_X)):
        w, b, ctx, k, snap = world(3, my_team=team, his_team=1 - team)
        ev = play(w, b, ctx, k, snap, 1500)
        assert k.won == 'team %d' % team, (k.won, [e for e in ev if e['kind'] == 'capture'])
        roles = [e['role'] for e in kinds(ev, 'capture')]
        assert roles == ['take', 'bring', 'defend'], roles
        assert 1500 < C.d2(w.me['pos'], x) < 7500, 'it guards from a few steps off'
        assert not kinds(ev, 'not_placed') and not kinds(ev, 'not_taken')


def test_tcm_takes_it_back_from_the_enemys_x():
    w, b, ctx, k, snap = world(3)
    k.p, k.team = [BLUE_X[0], 2150.0, BLUE_X[2]], 1            # the enemy has placed it, 20 s to go
    ev = play(w, b, ctx, k, snap, 390)
    roles = [e['role'] for e in kinds(ev, 'capture')]
    assert roles[-3:] == ['retake', 'bring', 'defend'] and k.team != 1 and k.won is None, (roles, k.won)


def _enemy_has_it(w, k, snap, at):
    w.en['pos'] = list(at)
    k.state, k.car = C.CARRIED, snap().works[1]


def test_after_a_drop_it_waits_beside_it():
    # blocked 3 s after a drop: no "not taken", it stays there and has it as soon as the game lets it
    for level in range(1, 11):
        w, b, ctx, k, snap = world(3, level=level)
        _enemy_has_it(w, k, snap, (3000.0, 0.0, 6000.0))
        ev = play(w, b, ctx, k, snap, 200, lambda t, s: t == 25 and w.en.update(life=0) and False)
        took = [e for e in kinds(ev, 'kerotan') if e['state'] == 'carried' and e['carrier'] == 0]
        drop = [e for e in kinds(ev, 'kerotan') if e['state'] == 'ground']
        assert drop and took and 60 <= took[0]['t'] - drop[0]['t'] <= 85 and not kinds(ev, 'not_taken'), (level, drop, took)


def _team_snap(b, snap, mates, team=0):
    """mates: {id: (place, team)}; the allies as the team radar shows them."""
    s = snap()
    for pid, (p, t) in mates.items():
        ps = G.PSet.__new__(G.PSet)
        ps.id, ps.team, ps.name, ps.round, ps.total = pid, t, 'P%d' % pid, (0,) * 40, (0,) * 40
        s.psets[pid] = ps
    b.perc.allies = {pid: p for pid, (p, t) in mates.items() if t == s.team_of(s.my_id)}
    return s


def _kt(b, state, pos, car=None, on=None, rule=3):
    kt = b.cap.kt = C.KerotanTracker(b.nav, rule)
    kt.state, kt.pos, kt.carrier_id, kt.placed_on, kt.cands = state, pos, car, on, [1]
    v = b.cap.view
    v.reset(HOME)
    v.news(kt, b.ticks)
    if car is not None:
        v._know(pos, b.ticks, 'seen')
    return kt


def test_tcm_roles_split_the_team():
    # COVERAGE C8, C9: the same sight of the radar gives each member another job
    w, b, ctx, k, snap = world(3)
    near, mid, far = (11000.0, 0.0, 8000.0), (6000.0, 0.0, 6000.0), (-15000.0, 0.0, 2000.0)

    def role(me, mates, my=None, **kw):
        w.me['pos'] = list(me)
        s = _team_snap(b, snap, mates)
        if my is not None:
            s.my_id = my
        _kt(b, **kw)
        b.cap.icept, b.cap.post, b.cap.along = (-999, None), None, {}
        return b.cap.decide(s, s.me)
    free = dict(state='home', pos=HOME)
    assert role(near, {2: (mid, 0), 3: (far, 0)}, **free).role == 'take'
    assert role(mid, {2: (near, 0), 3: (far, 0)}, **free).role == 'take'          # the second goes too ...
    assert role((9000.0, 0.0, 6000.0), {2: (HOME, 0), 3: (far, 0)}, **free).role == 'cover'     # ... and covers him there
    p = role(far, {2: (near, 0), 3: (mid, 0)}, **free)
    assert p.role == 'between' and C.d2(p.goal, BLUE_X) < C.d2(HOME, BLUE_X)
    b.overtime_t = 5                                                              # at 0:00 everybody goes for it
    assert role(far, {2: (near, 0), 3: (mid, 0)}, **free).role == 'take'
    b.overtime_t = None
    ally = dict(state='carried', car=2, pos=HOME)
    p = role(near, {2: (HOME, 0), 3: (far, 0)}, **ally)
    assert p.role == 'escort' and C.d2(p.goal, RED_X) < C.d2(HOME, RED_X)
    p = role(far, {2: (HOME, 0), 3: (near, 0)}, **ally)
    assert p.role == 'clear goal' and C.d2(p.goal, RED_X) < 7500
    foe = dict(state='carried', car=1, pos=(0.0, 0.0, 0.0))
    p = role(near, {3: (far, 0)}, **foe)
    assert p.role == 'chase' and b.cap_carrier == 1 and b.cap_state == 'enemy'
    p = role((18000.0, 0.0, -8000.0), {2: ((1000.0, 0.0, 0.0), 0)}, **foe)
    assert p.role == 'guard' and C.d2(p.goal, BLUE_X) < 7500
    assert role(near, {}, **foe).role == 'chase'                                  # alone: after him
    ours = dict(state='placed', on=0, pos=RED_X)
    one, two = (-9000.0, 0.0, 12000.0), (-9000.0, 0.0, 9000.0)
    a = role(one, {2: (two, 0)}, **ours)
    c = role(two, {0: (one, 0), 2: (two, 0)}, my=2, **ours)                                    # the other one, at the same moment
    assert a.role == c.role == 'defend' and C.d2(a.goal, c.goal) > 1500, (a.goal, c.goal)
    assert role(two, {2: (one, 0)}, **ours).goal == a.goal                        # their places changed: each keeps his post
    assert role(far, {2: (near, 0)}, state='placed', on=1, pos=BLUE_X).role == 'retake'


def test_bringing_it_only_fights_what_is_in_the_way():
    w, b, ctx, k, snap = world(3)
    w.me['pos'] = [12000.0, 0.0, 9000.0]
    s = snap()
    _kt(b, 'carried', HOME, car=0)
    b.cap.decide(s, s.me)

    class V:
        def __init__(self, x):
            self.pos = (12000.0 + x, 1000.0, 9000.0)
    a, z = V(5000), V(15000)
    assert b.cap_state == 'carry' and b.cap.targets(s.me, [a, z]) == [a]


def test_capture_rounds_reset():
    # a new round (phase 4, 5, 1, 2): found again, the areas and posts of the last one forgotten
    w, b, ctx, k, snap = world(2, keep=15)
    play(w, b, ctx, k, snap, 700)
    assert k.won == 0
    b.cap.no_count.add(AREAS[1])
    s = snap()
    s.room.phase = 4
    b._play(ctx, s)
    s.room.phase = 2
    assert not b.cap.ran and not b.cap.no_count and b.cap.area is None
    w.secs = 300
    k2 = Kero(ctx.m, 2, 15)
    w.me['pos'] = [0.0, 0.0, 0.0]
    b.clock_last = 301
    ev = play(w, b, ctx, k2, snap, 1200)
    assert k2.won == 0, [e for e in ev if e['kind'] in ('capture', 'capture_round')]


class Wall(Nav):
    """Nothing can be seen from anywhere."""

    def clear_many(self, segs, kind=0):
        return [False] * len(segs)


def _blind(rule, carrier, ring=True):
    """The doll's knowledge alone, nothing in sight: (brain, view, tracker, step(own place, true place))."""
    w = TP.World(enemy=(60000, 0, 60000), rc=False)
    b = TP._toy_brain(w, nav=Wall(w))
    kt = b.cap.kt = C.KerotanTracker(b.nav, rule)
    v = b.cap.view
    v.reset(HOME)
    sk = b.level.skill(None)

    def step(me, true, state=None):
        b.ticks += 1
        w.me['pos'] = list(me)
        s = b.snap = w.snap()
        s.rule = rule
        s.psets[1].team = 1
        s.t = G.us_table()
        s.room.surround_indicator = ring
        kt.state, kt.carrier_id = state or ('carried' if carrier is not None else 'ground'), carrier
        kt.pos, kt.raw = tuple(true), (true[0], 1700.0, true[2])
        v.news(kt, b.ticks)
        return v.update(s, s.me, kt, sk)
    return b, v, kt, step


def test_fair_nothing_seen_no_mark_nothing_known():
    # REQUIREMENTS A1: the ring switched off and nothing in sight: the last known place, whatever the truth is
    b, v, kt, step = _blind(3, None, ring=False)
    step((0, 0, 0), HOME, 'home')
    assert v.sure and v.at == HOME
    for truth in ((-30000.0, 0.0, 5000.0), (30000.0, 0.0, 5000.0)):
        b, v, kt, step = _blind(2, 1, ring=False)
        for i in range(60):
            step((0, 0, 0), truth)
        assert C.d2(v.at, HOME) < 1 and not v.sure and not v.obs, (v.at, v.err)


def test_fair_the_mark_gives_a_direction_only():
    # two places on the same line from the doll give the same knowledge; the distance comes from walking across
    got = []
    for r in (12000.0, 30000.0):
        b, v, kt, step = _blind(2, 1)
        for i in range(40):
            step((0, 0, 0), (r * 0.6, 0.0, r * 0.8))
        got.append(v.at)
        assert not v.sure
    assert got[0] == got[1], got
    # dropped far from where it was last known: walking to where the doll takes it to be, the directions cross there
    b, v, kt, step = _blind(2, 1)
    truth = (-14000.0, 0.0, 16000.0)
    for i in range(200):
        step((0, 0, 0), truth)
    far = C.d2(v.at, truth)
    me = [0.0, 0.0, 0.0]
    for i in range(200):
        step(me, truth, 'ground')
        d = C.d2(me, v.at) or 1.0
        me = [me[0] + 190 * (v.at[0] - me[0]) / d, 0.0, me[2] + 190 * (v.at[2] - me[2]) / d]
        if C.d2(me, truth) < 1500:
            break
    assert far > 5000 and i < 199, (far, v.at, v.err, me)


def test_the_mark_shows_no_height_so_the_floor_below_is_tried():
    # WARHEAD STORAGE: it lies in the basement, the mark leads to the place above it; nothing there: down
    b, v, kt, step = _blind(2, 1)
    b.nav.cover = [(0.0, -6000.0, 0.0), (0.0, 0.0, 0.0)]
    b.nav.near = lambda p: ((p[0], -6000.0 if p[1] < -3000 else 0.0, p[2]), 1, 1)
    truth, me = (-14000.0, -6000.0, 16000.0), [0.0, 0.0, 0.0]
    for i in range(400):
        step(me, truth, 'ground' if i > 60 else None)
        if v.at[1] < -3000:
            break
        d = C.d2(me, v.at) or 1.0
        me = [me[0] + 190 * (v.at[0] - me[0]) / d, 0.0, me[2] + 190 * (v.at[2] - me[2]) / d]
    assert v.at[1] == -6000.0 and C.d2(v.at, truth) < 6000, (v.at, i, me)


def test_cm_plus_goes_to_it_and_leaves_far_fights():
    w, b, ctx, k, snap = world(2)
    s = b.snap = snap()
    b.cap.plan, b.cap_carrier = C.Plan('chase', (0.0, 0.0, 0.0), reach=C.OTHERS_R), 7
    near, far, has = (types.SimpleNamespace(id=i, pos=(x, 0.0, 0.0)) for i, x in ((1, 9000.0), (2, 40000.0), (7, 40000.0)))
    me = types.SimpleNamespace(pos=(0.0, 0.0, 0.0))
    b.ticks, b.hit_tick = 500, -1
    assert b.cap.targets(me, [near, far, has]) == [near, has]
    b.hit_tick = 480
    assert b.cap.targets(me, [near, far, has]) == [near, far, has]


def test_the_carrier_of_the_last_round_is_none_in_another_rule():
    w, b, ctx, k, snap = world(2)
    s = b.snap = snap()
    b.cap_state, b.cap_role, b.cap.plan = 'carry', 'hold', C.Plan('hold', HOME)
    s.rule = 4
    b.cap.track(ctx, s)
    assert b.cap_state is None and b.cap.plan is None


def test_the_place_worked_out_can_be_reached():
    # bc2: the place worked out lay on a crate's top, a part of the mesh nobody can walk to; no path, no chase
    b, v, kt, step = _blind(3, 1)
    asked = []

    def near(p):
        asked.append(p)
        island = 4000 < p[0] < 7000                       # a strip of crates across the way
        return (p[0], 0.0, p[2]), 1, 9 if island else 1
    b.nav.near = near
    v.home = (0.0, 0.0, 0.0)
    q = v._floor((5500.0, 0.0, 8000.0))
    assert not 4000 < q[0] < 7000 and C.d2(q, (5500.0, 0.0, 8000.0)) <= 2100, q
    assert v._floor((9000.0, 0.0, 8000.0)) == (9000.0, 0.0, 8000.0)       # on the common part: as before
    b.nav.near = lambda p: ((p[0], 0.0, p[2]), 1, 9 if p != v.home else 1)
    assert v._floor((5500.0, 0.0, 8000.0)) == (5500.0, 0.0, 8000.0)       # nothing better near: the place itself
    b.nav.near = lambda p: (None, 0, -1) if 4000 < p[0] < 7000 else ((p[0], 0.0, p[2]), 1, 1)
    q = v._floor((5500.0, 0.0, 8000.0))                                   # m40: no mesh at all there: the nearest beside it
    assert not 4000 < q[0] < 7000 and C.d2(q, (5500.0, 0.0, 8000.0)) <= 2100, q


def test_the_likeliest_place_that_a_way_leads_to():
    # n18kai: along the mark's direction lay places beside the mesh or that nobody can walk to: the next likely one
    b, v, kt, step = _blind(3, 1)
    b.nav.near = lambda p: ((p[0], 0.0, p[2]), 1, 1)
    way = b.nav.path
    b.nav.path = lambda a, c: ([], 0) if c[0] > 14000 else way(a, c)
    for i in range(120):
        step((-5000.0, 0.0, 9000.0), (30000.0, 0.0, 9000.0), None if i < 60 else 'ground')
        assert v.how != 'worked out' or v.at[0] <= 14000, (i, v.at)
    assert v.how == 'worked out', v.how


def test_nothing_likely_can_be_reached_the_last_place_known_stays():
    # n14kai, w03s04n: every place on the mark's direction lay outside the map, and one of them became the goal, 50 m out
    b, v, kt, step = _blind(3, 1)
    b.nav.near = lambda p: ((p[0], 0.0, p[2]), 1, 1) if C.d2(p, HOME) < 3000 else (None, 0, -1)
    for i in range(120):
        step((-5000.0, 0.0, 9000.0), (HOME[0] + 100.0 * i, 0.0, HOME[2]), None if i < 100 else 'ground')
    assert v.how == 'worked out' and C.d2(v.at, HOME) < 6000, (v.at, v.how)


def test_the_escort_of_a_carrier_on_a_crate():
    # n14kai: the carrier stood on a crate, no way from under it: beside him, not the place no way leads to
    w, b, ctx, k, snap = world(3)
    b.snap = snap()
    b.cap.view.reset(HOME)
    way = b.nav.path
    b.nav.path = lambda a, c: ([], 0) if min(C.d2(a, (6000.0, 0, 9000.0)), C.d2(c, (6000.0, 0, 9000.0))) < 900 else way(a, c)
    b.nav.near = lambda p: ((p[0], 0.0, p[2]), 1, 9 if C.d2(p, (6000.0, 0, 9000.0)) < 900 else 1)
    p = b.cap._along('escort', (6000.0, 0.0, 9000.0), RED_X, 4000.0)
    assert 900 <= C.d2(p, (6000.0, 0.0, 9000.0)) < 2500, p


def test_a_guard_post_has_a_way_to_it():
    # c2c: the first post by the X of n17 lay on a strip of the mesh of its own behind it
    w, b, ctx, k, snap = world(3)
    b.cap.post, b.snap = None, snap()
    way = b.nav.path
    first = b.cap._post(RED_X, 0)
    b.nav.path = lambda a, c: ([], 0) if C.d2(c, first) < 500 else way(a, c)
    b.cap.post = None
    p = b.cap._post(RED_X, 0)
    assert C.d2(p, first) > 1000 and p != RED_X, (first, p)


def test_one_goal_without_a_way_is_no_island():
    # no way to the plan's goal, ways to others: left alone for 10 s, he does something else; then it is tried again
    w, b, ctx, k, snap = world(3)
    s = b.snap = snap()
    b.cap.plan = C.Plan('take', (15000.0, 0.0, 15000.0), onto=True)
    way = b.nav.path
    b.nav.path = lambda a, c: ([], 0) if C.d2(c, (15000.0, 0.0, 15000.0)) < 500 else way(a, c)
    went = []
    for i in range(300):
        b.ticks += 1
        went.append(b.cap.step(s, s.me, b.level.skill(None)) is None)
    n = [e for e in b.pending_events if e['kind'] == 'capture_no_way']
    assert not went[0] and sum(went) > 180 and 1 <= len(n) <= 2 and b.offmesh is None, (sum(went), n)


def test_enemy_carrier_on_his_way_to_his_x():
    # out of sight with it: from the last place on his way to his X at a run, checked against the mark
    b, v, kt, step = _blind(3, 1)
    d = C.d2(HOME, BLUE_X)
    for i in range(80):
        f = min(1.0, 195.0 * i / d)
        truth = tuple(HOME[k] + (BLUE_X[k] - HOME[k]) * f for k in range(3))
        step((-5000.0, 0, 0), truth)
    assert C.d2(v.at, truth) < 5000, (v.at, truth)


def test_cm_plus_countdown_names_the_area():
    # the big countdown runs: he stands in one of the 12 areas the map shows, the one in the mark's direction
    b, v, kt, step = _blind(2, 1)
    kt.saved = [800] * 10
    for i in range(360):
        kt.saved = [800, 800 - max(0, i - 300)] + [800] * 8
        step((0, 0, 0), (AREAS[1][0] + 300, 0.0, AREAS[1][2]))
        if i == 290:
            assert not v.sure
    assert v.at == AREAS[1] and v.sure, (v.at, v.err)


def test_goal_on_the_floor_above():
    # the X straight over the doll on another floor: on along the path, not "there" and off to roam
    w, b, ctx, k, snap = world(3)
    w.me['pos'] = [RED_X[0] + 500, 0.0, RED_X[2]]
    s = b.snap = snap()
    b.cap.plan = C.Plan('bring', (RED_X[0], 4000.0, RED_X[2]), onto=True)
    for i in range(3):
        b.ticks += 1
        r = b.cap.step(s, s.me, b.level.skill(None))
    assert b.goal_why == 'capture' and b.goal[1] == 4000.0 and r[1] != (0.0, 0.0), (b.goal_why, b.goal, r)


BARE = r'''
import importlib, os, sys
assert not any('site-packages' in p or 'dist-packages' in p for p in sys.path), sys.path
root = sys.argv[1]
class Block:                                    # anything that is neither the standard library nor this repo
    def find_spec(self, name, path=None, target=None):
        top = name.split('.')[0]
        if top not in sys.stdlib_module_names and not any(os.path.exists(os.path.join(d, top + e)) for e in ('', '.py')
                                                          for d in (root, os.path.join(root, 'brain', 'tests'))):
            raise ImportError('needs a package: ' + name)
        return None
sys.meta_path.insert(0, Block())
sys.path[:0] = [root, os.path.join(root, 'brain', 'tests')]
mods = sorted(f[:-3] for f in os.listdir(os.path.join(root, 'brain')) if f.endswith('.py') and f != '__init__.py')
for m in mods:
    importlib.import_module('brain.' + m)
import test_capture as T
for rule in (2, 3):
    for ptr in (True, False):
        w, b, ctx, k, snap = T.world(rule, pointer=ptr)
        ev = T.play(w, b, ctx, k, snap, 60)
        assert b.cap.plan is not None and b.cap.plan.role == 'take', ev
        assert b.cap.kt.actor, (rule, ptr)
print('ok', len(mods))
'''


def test_nothing_but_the_standard_library():
    # a server has Python and nothing else (the audit of 21/12: capture.py imported numpy, every CM+ / TCM tick raised)
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
    r = subprocess.run([sys.executable, '-I', '-S', '-B', '-c', BARE, root], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and r.stdout.startswith('ok'), r.stderr[-1500:]


if __name__ == '__main__':
    for n, f in sorted(globals().items()):
        if n.startswith('test_'):
            f()
            print('ok', n)


def test_a_guess_that_is_wrong_goes_and_he_waits_at_home():
    # MPO EU n13: it lay in the void; 18 times "not taken" in 60 s at a place nobody had seen it at
    b, v, kt, step = _blind(3, 1, ring=False)
    far = (-60000.0, -9000.0, 60000.0)                                    # nobody sees it there
    for i in range(40):
        step((HOME[0] + 6000.0, 0.0, HOME[2]), (HOME[0] + 100.0 * i, 0.0, HOME[2] + 5000.0))
    for i in range(20):
        step((HOME[0] + 6000.0, 0.0, HOME[2]), far, 'ground')
    v._know((HOME[0] - 9000.0, 0.0, HOME[2]), b.ticks, 'seen')            # the last anybody knew
    v.how, was = 'worked out', v.at
    for i in range(60):
        step((was[0] + 300.0, 0.0, was[2]), far, 'ground')
    assert [e for e in b.pending_events if e['kind'] == 'kero_not_there'] and C.d2(v.at, was) > 1500, (v.at, v.how)
    for i in range(400):                                                   # and wherever he looks next
        step((v.at[0] + 300.0, 0.0, v.at[2]), far, 'ground')
        if v.waits:
            break
    assert v.waits and C.d2(v.at, HOME) < 1500, (v.at, v.empty)
    v.last_carried = b.ticks - 1801
    step((0.0, 0.0, 0.0), HOME, 'home')
    assert v.how == '90 s' and not v.waits
