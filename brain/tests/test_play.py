# SPDX-License-Identifier: GPL-2.0-or-later
"""Smoke test of the whole play loop on a toy world (no game): a doll and an enemy on a flat floor, the game's
answers simulated crudely (the stick moves the doll, L turns it to the nearest enemy, R toggles first person, the look
ramp). Checks that every technique runs its phases without an exception, that Real Combat presses SELECT + L at a
death and raises the white flag late in the round, and that no fight starts on an enemy behind a wall.
  python3 -B brain/tests/test_play.py"""
import struct
import types
import copy
import json
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from brain import game as G                     # noqa: E402
from brain import mpo_brain as MB              # noqa: E402
from brain import perception as PC             # noqa: E402
from brain.perception import Perception        # noqa: E402
sys.path.insert(0, os.path.dirname(__file__))
from toymenu import ToyMenu                    # noqa: E402
from toylook import GameLook                   # noqa: E402


class Pad:
    def __init__(self):
        self.held, self.st = set(), (0.0, 0.0)

    def release(self, *n):
        self.held = set() if not n else self.held - set(n)

    def hold(self, *n):
        self.held |= set(n)

    def stick(self, x, y, which='left'):
        self.st = (x, y)


class Ctx:
    def __init__(self):
        self.pad = Pad()
        self.us = 300_000_000
        self.logs = []

    def read(self, a, n):
        return b'\0' * n

    def read_big(self, a, n):
        return b'\0' * n

    def log(self, m):
        self.logs.append(m)

    def align_on_change(self, *a, **k):
        return True

    def screenshot(self, path=None):
        raise RuntimeError('no picture')


class World:
    """A doll at the origin and an enemy; a wall x = 5000 between z -3000 .. 3000 when `wall`."""

    def __init__(self, enemy=(8000, 0, 6000), wall=False, rc=True):
        self.me = dict(pos=[0.0, 0.0, 0.0], yaw=0.0, pitch=0.0, fpv=False, life=200, act=0x29)
        self.en = dict(pos=list(enemy), life=200, act=0x29)
        self.wall, self.wall_half = wall, 3000
        self.rc = rc
        self.secs = 300
        self.tick = 0
        self.l_held, self.lock, self.reach, self.l_missed = False, False, 16000.0, 0
        self.look = GameLook()

    def _press_l(self, pad):
        """RE's rule: the enemy is taken at the press only, within the reach, 45 degrees of the heading,
        with a clear line; then he stays locked while L is held."""
        m, e = self.me, self.en['pos']
        if 'ltrigger' not in pad.held:
            self.l_held = self.lock = False
            return
        if not self.l_held:
            a = math.atan2(e[0] - m['pos'][0], e[2] - m['pos'][2])
            off = abs((a - m['yaw'] + math.pi) % (2 * math.pi) - math.pi)
            self.lock = math.dist(e, m['pos']) <= self.reach and off <= math.pi / 4 and not self.wall
            self.l_missed += not self.lock
        self.l_held = True

    def step(self, pad):
        m = self.me
        self.tick += 1
        self._press_l(pad)
        if self.tick % 20 == 0:
            self.secs -= 1
        sx, sy = pad.st
        if m['life'] <= 0:
            return
        if 'rtrigger' in pad.held:
            if not m['fpv']:
                m['fpv'] = True
                self.look = GameLook()
            dy, dp = self.look.play(sx, sy, 'ltrigger' in pad.held)        # (four times slower with L held)
            m['yaw'] += math.radians(dy)
            m['pitch'] += math.radians(dp)
        else:
            m['fpv'] = False
            if self.lock:
                e = self.en['pos']
                m['yaw'] = math.atan2(e[0] - m['pos'][0], e[2] - m['pos'][2])
            if math.hypot(sx, sy) > 0.5:
                # camera forward +Z, right +X: world = (sx, sy)
                a = math.atan2(sx, sy)
                x = m['pos'][0] + 190 * math.sin(a)
                if not (self.wall and self.wall_half > 1e8 and x > 4700):      # an endless wall is not walked through
                    m['pos'][0] = x
                m['pos'][2] += 190 * math.cos(a)
                if 'ltrigger' not in pad.held:
                    m['yaw'] = a
        if 'square' in pad.held and self.tick % 3 == 0:
            self.en['life'] -= 30
            if self.en['life'] <= 0:
                self.en['act'] = G.ACT_DEAD

    def snap(self):
        s = G.Snapshot()
        s.ok, s.stage, s.mode, s.my_id, s.rule = True, 'n02kai', 2, 0, 0
        s.mm_a4, s.mm_phase = 1, 2

        class R:
            pass
        r = R()
        r.phase, r.secs_left, r.real_combat, r.surround_indicator, r.tickets = 2, self.secs, self.rc, True, 0
        s.room = r
        s.set22 = bytes([3, 1, 1, 1, 3, 1]) + bytes(10)
        for p in range(2):
            ps = G.PSet.__new__(G.PSet)
            ps.id, ps.team, ps.name, ps.round, ps.total = p, 0, 'P%d' % p, (0,) * 40, (0,) * 40
            s.psets[p] = ps
        s.cam = [0.0] * 8 + [0.0, 0.0, -1.0, 0.0] + [self.me['pos'][0], 1600.0, self.me['pos'][2] - 3000, 1.0]
        s.works = [self._work(0, self.me, fpv=self.me['fpv']), self._work(1, self.en)]
        s.me = s.works[0]
        if self.lock and not self.me['fpv']:                 # the game's own words for a lock (game.Work.locked)
            s.me.held, s.me.aim_bits = 0x400, (0x500, 0x8000)
            e = self.en['pos']
            n = math.dist(e, self.me['pos']) or 1.0
            s.me.lock_dir = tuple((e[i] - self.me['pos'][i]) / n for i in range(3))
        return s

    def _work(self, slot, d, fpv=False):
        w = G.Work.__new__(G.Work)
        w.t = G.us_table()
        w.slot, w.addr, w.id = slot, 0x09000000 + slot * 0x1140, slot
        w.act = d['act'] if d['life'] > 0 or d['act'] != 0x29 else G.ACT_DEAD
        p = d['pos']
        w.feet = (p[0], p[1], p[2])
        w.body = (p[0], p[1] + 800, p[2])
        w.pos = (p[0], p[1] + (1450 if fpv else 1030), p[2])
        yaw, pitch = d.get('yaw', 0.0), d.get('pitch', 0.0)
        w.facing = (math.sin(yaw) * math.cos(pitch), math.sin(pitch), math.cos(yaw) * math.cos(pitch))
        w.held, w.view = 0, 0x83 if fpv else 3
        w.life, w.life_max, w.stamina = d['life'], 200, 0
        w.stance, w.head = 'prone' if d['act'] in (0x32, 0x3B) and not d.get('famas') else 'stand', (p[0], p[1] + 1500, p[2])
        w.head_pt, w.stick, w.heading, w.mag, w.fpv_yaw = (0, 0, 0), (0, 0), 0, 0.0, 0
        w.weapon_ptr, w.item_ptr, w.holder, w.aim_bits = 0, 0, 0, (0, 0)
        return w


class FakeNav:
    dir = 'fake'
    queries = 0

    def __init__(self, world):
        self.w = world

    def clear_many(self, segs, kind=0):
        out = []
        for a, b in segs:
            ok = True
            if self.w.wall and (a[0] - 5000) * (b[0] - 5000) < 0:
                t = (5000 - a[0]) / (b[0] - a[0])
                ok = abs(a[2] + t * (b[2] - a[2])) > self.w.wall_half
            out.append(ok)
        return out

    def path(self, a, b):
        from brain.nav import Waypoint
        return [Waypoint(tuple(a), 1, False), Waypoint(tuple(b), 1, False)], 1

    def random_goal(self, rule, rng=None, far_from=None, **k):
        return (random.uniform(-9000, 9000), 0, random.uniform(-9000, 9000))

    def ceiling(self, p):
        return 1e30

    def indoor(self, p):
        return False


def run(world, ticks, level=7, kind=None, events=None):
    b = MB.MpoBrain(level=level, seed=1)
    b.nav = FakeNav(world)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage = 'n02kai'
    b.aligned = True
    b.weapon = (0x0A, 30, 120)
    b.weapon_tick = 10 ** 9            # no reads in this toy world
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x05, 2, 6, 24), (2, 0x10, 2, 1, 2), (3, 0, 0, 0, 0)]
    b.stick.samples[1.0][2] = 99       # calibrated
    ctx = Ctx()
    kinds = set()
    for t in range(ticks):
        s = world.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        if b.fight:
            if kind:
                b.fight.kind = kind if b.fight.kind != kind else kind
            kinds.add((b.fight.kind, b.fight.phase))
        world.step(ctx.pad)
        if events is not None:
            events.extend(b.pending_events)
        b.pending_events = []
    return b, kinds, ctx


def test_fight_phases():
    for kind in ('QHS', 'STRAFF', 'LOCKFIRE', 'FPVAIM'):
        random.seed(3)
        w = World(enemy=(3000, 0, 9000))
        b, kinds, ctx = run(w, 200, kind=kind)
        phases = {p for k, p in kinds if k == kind}
        assert phases, (kind, kinds, ctx.logs[-3:])
        if kind in ('QHS', 'FPVAIM'):
            assert {'fpv', 'aim'} <= phases, (kind, phases)


def test_qhs_lands_and_kills():
    w = World(enemy=(3000, 0, 9000))
    ev = []
    b, kinds, ctx = run(w, 400, level=10, events=ev)
    shots = [e for e in ev if e['kind'] == 'shot']
    assert shots, kinds
    assert w.en['life'] <= 0 or len(shots) >= 2


def test_lock_only_where_the_game_takes_one():
    # the enemy behind the doll, or 20 m away: L is not pressed before he can be taken (RE's 45 degrees and 16 m)
    for kind, enemy in (('QHS', (-1000, 0, -9000)), ('STRAFF', (-1000, 0, -9000)), ('LOCKFIRE', (2000, 0, 20000))):
        w = World(enemy=enemy)
        b, kinds, ctx = run(w, 200, kind=kind)
        assert w.lock or w.en['life'] <= 0 or b.fight is None or b.fight.shots, (kind, w.me, kinds)
        assert w.l_missed == 0, (kind, w.l_missed)


def test_lock_range_per_game():
    class T:
        classic = True
    b = MB.MpoBrain(level=7, seed=1)
    assert b._lock_range() == 16000.0
    b.layout.t = T()
    assert b._lock_range() == 30000.0


def test_lock_takes_the_nearest_in_the_cone():
    b = MB.MpoBrain(level=7, seed=1)
    w = World(enemy=(0, 0, 9000))
    b.nav = FakeNav(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.ticks = 50
    me = w.snap().me

    def contact(pid, pos):
        c = PC.Contact(pid)
        c.pos, c.seen_tick, c.dead, c.name = pos, 50, False, 'P%d' % pid
        b.perc.contacts[pid] = c
        return c
    far, near, behind = contact(1, (0, 0, 9000)), contact(2, (2000, 0, 5000)), contact(3, (0, 0, -2000))
    f = MB.Fight('LOCKFIRE', far, 50)
    b._take_lock(me, f)
    assert f.locked and f.target is near and behind.id == 3
    # a taken lock is kept beyond the reach
    near.pos = (0, 0, 25000)
    b.ticks = 51
    b._take_lock(me, f)
    assert f.locked and f.target is near


def test_qhs_turns_and_aims_afresh_after_a_shot():
    # the turn after a shot was hidden by the facing run of the same name until 21/12
    w = World(enemy=(3000, 0, 9000))
    w.en['life'] = 10 ** 6
    ev = []
    b, kinds, ctx = run(w, 300, kind='QHS', level=8, events=ev)
    assert ('QHS', 'slip') in kinds and len([e for e in ev if e['kind'] == 'shot']) >= 2


def test_no_fight_behind_wall():
    w = World(enemy=(9000, 0, 0), wall=True)
    w.wall_half = 1e9                   # no way round it: the walk's random goals cannot bring him into sight
    ev = []
    b, kinds, ctx = run(w, 100, events=ev)
    assert not [e for e in ev if e['kind'] == 'fight'], ev


def test_fulton_and_white_flag():
    # MPO+: WHITE FLAG by its id, YES as read (brain/pausemenu.py); a dialog that cannot be read gets the CIRCLE on YES,
    # where it opens; a menu left open before is closed first
    for unread, stale in ((False, False), (True, False), (False, True)):
        menu = ToyMenu(white_flag='usable')
        menu.unread = unread
        if stale:
            menu.state, menu.cur = 3, 2
        ctx = _fulton_and_white_flag(None, menu)
        assert menu.done == [1] and menu.state == 0, (unread, stale, menu.log)


def test_white_flag_greyed_is_not_pressed():
    # the game does not allow it now: no CIRCLE, the menu closed, tried again later
    menu = ToyMenu(white_flag='greyed')
    b = _fulton_and_white_flag(None, menu, want=False)
    assert menu.done == [] and 'circle' not in menu.log and menu.state == 0, menu.log


def test_white_flag_on_mpo_classic():
    # the same by its id, in the map's stage module (brain/pausemenu.py)
    t = G.table('ULES00645')
    menu = ToyMenu(white_flag='usable', classic=t)
    _fulton_and_white_flag(t, menu)
    assert menu.done == [1] and menu.state == 0, menu.log


def _fulton_and_white_flag(table, toy, want=True):
    w = World(enemy=(9000, 0, 0), wall=True, rc=True)
    ev = []
    b = MB.MpoBrain(level=7, seed=1)
    b.nav = FakeNav(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned, b.weapon, b.weapon_tick = 'n02kai', True, (0x0A, 30, 120), 10 ** 9
    b.stick.samples[1.0][2] = 99
    ctx = Ctx()
    ctx.read = toy.read
    if table is not None:
        b.layout.t = table
    pressed = []
    for t in range(320):
        if t == 20:
            w.me['life'] = 0
            w.me['act'] = G.ACT_DEAD
        if t == 60:
            # roofed: the next death is a loss pending
            b.nav.ceiling = lambda p: 3000.0
            w.me['life'], w.me['act'] = 200, 0x29
        if t == 70:
            w.me['life'], w.me['act'] = 0, G.ACT_DEAD
        if t == 90:
            w.secs = 25
        if t % 20 == 0:
            w.secs -= 1                  # the round's clock runs
        s = w.snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        toy.tick(held if t > 60 else ())                   # (the first death's presses are the fulton's)
        pressed.append(frozenset(held))
        ev.extend(b.pending_events)
        b.pending_events = []
    kinds = [e['kind'] for e in ev]
    assert 'fulton_try' in kinds and any({'select', 'ltrigger'} <= p for p in pressed), kinds
    assert not {'select', 'ltrigger'} <= pressed[20] and 'fulton_end' in kinds, pressed[18:30]
    assert 'loss_pending' in kinds, kinds
    assert 'white_flag_start' in kinds and ('white_flag_done' in kinds) == want, kinds
    return b


LEAVE = ['start', 'up', 'circle', 'left', 'circle']        # END BATTLE, YES (brain/pausemenu.py)


def _room_world(b, w, ticks, edit, menu=None):
    """Run the brain's whole tick (_on_tick) on the toy world's snapshots; edit(t, snap) changes each one. The match
    pause menu is the toy of tests/toymenu.py (b.menu afterwards)."""
    ctx = Ctx()
    b.menu = menu = menu or ToyMenu(host=bool(b.host))
    ctx.read = ctx.read_big = menu.read
    presses = []
    prev = frozenset()
    b.layout.decode = lambda mem, read, _w=w: _w.cur
    for t in range(ticks):
        w.cur = w.snap()
        if menu.accepted:
            w.cur.mm_a4 = 6
        edit(t, w.cur)
        b._on_tick(ctx, {})
        held = frozenset(ctx.pad.held) if hasattr(ctx.pad, 'held') else frozenset()
        menu.tick(held)
        for x in held - prev:
            presses.append((t, x))
        prev = held
    return presses


def test_out_of_soldiers_leaves():
    # a doll out of the battle (team 0xFE) while the next round waits: START, UP (END BATTLE, the last row), CIRCLE, LEFT
    # (YES), CIRCLE; when the stage is the lobby, its instance ends (done)
    w = World(enemy=(9000, 0, 0), wall=True, rc=True)
    b = MB.MpoBrain(level=5, seed=1, play=False)
    b.stage, b.aligned = 'n02kai', True
    left = []

    def edit(t, s):
        s.psets[0].team = 0xFE
        s.room.secs_left = 300
        if b.menu.accepted:
            left.append(t)
            if t - left[0] > 85:                 # the lobby 4.2 s after the YES
                s.stage, s.mode = 'ntmenu2', 1
    pr = _room_world(b, w, 900, edit)
    names = [x for _, x in pr]
    assert names == LEAVE and b.menu.done == [8] and not b.menu.field, (names, b.menu.done)
    assert b.exit_req and b.done(None), b.exit_req


def test_host_ends_stalled_battle():
    # the host after a round's end, alone playing (the other member out of the battle): 45 s after the rule card,
    # its pause menu's END BATTLE, YES; never before the round has ended
    w = World(enemy=(9000, 0, 0), wall=True, rc=True)
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.stage, b.aligned = 'n02kai', True
    b.roomtools.notices_on = False      # the stall's notices are tested in test_roomtools.py (BRAIN)

    def edit(t, s):
        s.psets[1].team = 0xFE
        s.room.secs_left = 300
        if t < 50:
            s.room.phase = 4
    pr = _room_world(b, w, 1300, edit)
    names = [x for _, x in pr]
    i = names.index('start')
    assert pr[i][0] >= 50 + b.STALL_TICKS, pr[i]
    assert names[i:i + 5] == LEAVE and b.menu.done == [8], names[i:i + 10]
    assert not b.exit_req


def test_no_stall_rule_before_a_round_end():
    w = World(enemy=(9000, 0, 0), wall=True, rc=True)
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.stage, b.aligned = 'n02kai', True

    def edit(t, s):
        s.psets[1].name = ''          # alone in the room, waiting for players: not a stall
        s.room.secs_left = 300
    pr = _room_world(b, w, 900, edit)
    assert 'start' not in [x for _, x in pr]


def test_host_stall_when_a_member_left():
    # the other member left: his player set keeps name and team 0, but he has no character any more
    w = World(enemy=(9000, 0, 0), wall=True, rc=True)
    b = MB.MpoBrain(level=5, seed=1, host=True, play=False)
    b.stage, b.aligned = 'n02kai', True

    def edit(t, s):
        s.room.secs_left = 300
        s.works = [x for x in s.works if x.id == 0]
        if t < 50:
            s.room.phase = 4
    pr = _room_world(b, w, 1300, edit)
    assert 'start' in [x for _, x in pr]


def test_shooting_range_fires_at_targets_not_players():
    # rule 4: no fights; the nearest target place in sight gets a long burst (R held, SQUARE held), then the next
    w = World(enemy=(3000, 0, 9000))
    w.rule = 4
    targets = [(0.0, 0.0, 12000.0), (8000.0, 0.0, 12000.0)]

    class RangeNav(FakeNav):
        def rule_points(self, rule, role=None, team=None):
            return targets if rule == 4 else []
    ev = []
    b = MB.MpoBrain(level=7, seed=1)
    b.nav = RangeNav(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned = 'n02kai', True
    b.weapon, b.weapon_tick = (0x0A, 30, 120), 10 ** 9
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x05, 2, 6, 24), (2, 0x10, 2, 1, 2), (3, 0, 0, 0, 0)]
    b.stick.samples[1.0][2] = 99
    ctx = Ctx()
    fired = 0
    for t in range(500):
        s = w.snap()
        s.rule = 4
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        fired += 'square' in held
        w.step(ctx.pad)
        ev.extend(b.pending_events)
        b.pending_events = []
    kinds = [e['kind'] for e in ev]
    assert 'fight' not in kinds, kinds
    tg = [e['target'] for e in ev if e['kind'] == 'range_target']
    assert len(set(tg)) >= 2 and fired >= 60, (tg, fired)


def test_shooting_range_unreachable_targets_do_not_spam():
    # m13: target locators off the mesh gave 1477 no_path; out of sight, an unreachable one is left for 800 ticks
    w = World(enemy=(3000, 0, 9000), wall=True)
    w.rule = 4
    targets = [(9000.0, 0.0, 0.0), (9000.0, 0.0, 1500.0)]     # behind the wall: never in sight

    class RangeNav(FakeNav):
        def rule_points(self, rule, role=None, team=None):
            return targets if rule == 4 else []

        def near(self, p):
            return (None, None, None)

        def path(self, a, b):
            if b[0] > 5000:
                return [], 0                              # no way past the wall
            return FakeNav.path(self, a, b)
    ev = []
    b = MB.MpoBrain(level=7, seed=1)
    b.nav = RangeNav(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned = 'n02kai', True
    b.weapon, b.weapon_tick = (0x0A, 30, 120), 10 ** 9
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x05, 2, 6, 24), (2, 0x10, 2, 1, 2), (3, 0, 0, 0, 0)]
    b.stick.samples[1.0][2] = 99
    ctx = Ctx()
    for t in range(1200):
        s = w.snap()
        s.rule = 4
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev.extend(b.pending_events)
        b.pending_events = []
    kinds = [e['kind'] for e in ev]
    assert kinds.count('no_path') < 20, kinds.count('no_path')
    assert kinds.count('range_unreachable') <= 6, kinds.count('range_unreachable')


def test_seat_signal_leave_and_decline(tmp_path):
    # HOSTNET 15: a leave order makes the doll leave by END BATTLE at once (fast presses) and end its instance; while it
    # carries the Kerotan it declines in the reply file instead
    import json as _json
    seat = tmp_path / 'doll1.json'
    seat.write_text(_json.dumps({'v': 1, 'doll': 1, 'seq': 1, 'room': True, 'in_room': True, 'play': True,
                                 'leave': True, 'leave_reason': 'seat'}))
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, play=False)
    b.stage, b.aligned = 'n02kai', True
    b.seat_file = str(seat)

    def edit(t, s):
        s.room.secs_left = 300 - t // 20
        if t > 300:
            s.stage, s.mode = 'ntmenu2', 1
    pr = _room_world(b, w, 500, edit)
    names = [x for _, x in pr]
    assert names[:5] == LEAVE, names[:12]
    assert pr[0][0] < 40 and b.exit_req and 'seat' in b.exit_req, (pr[:3], b.exit_req)
    # declined while carrying
    seat.write_text(_json.dumps({'v': 1, 'doll': 1, 'seq': 2, 'room': True, 'play': True, 'leave': True,
                                 'leave_reason': 'seat'}))
    b2 = MB.MpoBrain(level=5, seed=1, play=False)
    b2.stage, b2.aligned = 'n02kai', True
    b2.seat_file = str(seat)
    b2.cap_state = 'carry'
    pr2 = _room_world(b2, World(enemy=(9000, 0, 0), wall=True), 60, lambda t, s: None)
    reply = _json.loads((tmp_path / 'doll1.reply.json').read_text())
    assert reply == {'seq': 2, 'decline': 'carries the Kerotan'} and not pr2, (reply, pr2)


def test_anti_idle_moves_before_the_idle_eject():
    # HOSTNET 16: the game ejects a player still for 300 s (EJECT FOR BEING INACTIVE), clock running or not; a doll
    # that waits (here a standing one, no play) takes a few steps every 120 s
    w = World(enemy=(9000, 0, 0), wall=True)
    b = MB.MpoBrain(level=5, seed=1, play=False)
    b.stage, b.aligned = 'n02kai', True
    moved = []
    ctx = Ctx()
    b.layout.decode = lambda mem, read: w.snap()
    for t in range(2600):
        b._on_tick(ctx, {})
        if abs(ctx.pad.st[0]) > 0.2 or abs(ctx.pad.st[1]) > 0.2:
            moved.append(t)
    assert moved and 2300 <= moved[0] <= 2450 and len(moved) <= 10, moved[:12]


def test_member_change_chord():
    # MEMORY_MAP 7: SELECT held, TRIANGLE while held, CIRCLE on the first member; only when set 22 allows
    # it, the round runs and another member is available
    w = World(enemy=(9000, 0, 0), wall=True)
    b = MB.MpoBrain(level=5, seed=1, test_member_change=True)
    b.nav = FakeNav(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned = 'n02kai', True
    b.weapon, b.weapon_tick = (0x0A, 30, 120), 10 ** 9
    b.loadout = [(0, 0x0A, 6, 30, 120)]
    b.stick.samples[1.0][2] = 99
    ctx = Ctx()
    GV = 0x09300000

    def read(a, n):
        if a == b.layout.a['gv']:
            return struct.pack('<I', GV)
        if a == GV + 0x7E4:
            out = bytearray(n)
            for i in range(3):
                struct.pack_into('<I', out, 0x20 * i + 8, 0x100)
            return bytes(out)
        return b'\0' * n
    ctx.read = read
    pressed = []
    for t in range(1200):
        s = w.snap()
        s.set22 = bytes([2]) + s.set22[1:]
        s.mm_round_ok = True
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = frozenset(b.taps.apply(set(held)))
        pressed.append(held)
        w.step(types.SimpleNamespace(held=set(held), st=st))
    i = next(k for k, h in enumerate(pressed) if 'select' in h)
    win = pressed[i:i + 22]
    assert all('select' in h for h in win[:12]) and any('triangle' in h for h in win[4:8]), win
    assert any('circle' in h for h in win[14:19]) and not any('select' in h for h in win[13:20]), win


if __name__ == '__main__':
    n = 0
    for k, v in list(globals().items()):
        if k.startswith('test_'):
            v()
            n += 1
            print('ok', k)
    print('%d tests passed' % n)


def _wheel(deaf=0, hand=0, stale=None, ticks=140):
    """The weapon wheel as measured: the weapon changes while the direction is pressed with CIRCLE held 0.5 s, the
    one in hand is put away; `deaf`: this many wheels do nothing (just after a spawn, m4b)."""
    w = World(enemy=(9000, 0, 0), wall=True)
    b = _toy_brain(w)
    ids, st = [0x0A, 0x05, 0x10, 0x15], dict(hand=hand, deaf=deaf, circle=0, done=False)
    b.loadout = [(i, k, 6, 30, 120) for i, k in enumerate(ids)]
    b.weapon = (stale if stale is not None else hand, 30, 120)

    def read(ctx, me):
        if b.ticks - b.weapon_tick >= 20:
            b.weapon_tick, b.weapon = b.ticks, (st['hand'], 30, 120)
    b._weapon = read
    ctx, ev = Ctx(), []
    b._select(1, 'test')
    for t in range(ticks):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        r = b._equip(s, s.me) if b.equip is not None else None
        b._weapon(ctx, s.me)
        held = r[0] if r else set()
        st['circle'] = st['circle'] + 1 if 'circle' in held else 0
        if not held:
            st['deaf'] -= st['done']
            st['done'] = False
        elif 'right' in held and st['circle'] >= 7 and not st['done']:         # (6 updates of CIRCLE before the direction, RE 22/12)
            st['done'] = True
            if st['deaf'] <= 0:
                st['hand'] = 0 if st['hand'] == ids[1] else ids[1]
        if b.equip is None:
            break
    ev = [e for e in b.pending_events if e['kind'].startswith('weapon_')]
    return st['hand'], ev


def test_a_weapon_is_told_selected_only_when_it_is_in_hand():
    hand, ev = _wheel()
    assert hand == 0x05 and [e['kind'] for e in ev] == ['weapon_selected'] and ev[0]['weapon'] == 0x05, ev
    # one wheel that does nothing: again; three: given up and told so
    hand, ev = _wheel(deaf=1)
    assert hand == 0x05 and [e['kind'] for e in ev] == ['weapon_not_taken', 'weapon_selected'] and ev[1]['tries'] == 2, ev
    hand, ev = _wheel(deaf=9)
    assert hand == 0 and [e['kind'] for e in ev] == ['weapon_not_taken'] * 3 and not ev[-1]['again'], ev


def test_a_weapon_already_in_hand_is_not_put_away():
    hand, ev = _wheel(hand=0x05, stale=0x0A)       # the last reading is a second old and wrong
    assert hand == 0x05 and [e['kind'] for e in ev] == ['weapon_selected'], ev


def _dying(act=0x44, taken_at=None, level=7, ticks=160, refuse=False, held_before=('ltrigger',)):
    """A death in a lock-on fight, the game's own test after it: SELECT held and L newly pressed in this update while the
    fall lasts (50 ticks) and the action allows it."""
    w = World(enemy=(0, 0, 9000), rc=True)
    b = MB.MpoBrain(level=level, seed=1)
    b.nav = FakeNav(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned, b.weapon, b.weapon_tick = 'n02kai', True, (0x0A, 30, 120), 10 ** 9
    b.stick.samples[1.0][2] = 99
    ctx = Ctx()
    prev, got, c37, ev, pads = set(held_before), None, 0, [], []
    for t in range(ticks):
        if t == 20:
            w.me['life'], w.me['act'] = 0, act
        if got is None and t == 70:
            w.me['act'] = 0x4B if act != 0x45 else 0x45           # the fall is over
        s = w.snap()
        rd = [0] * 40
        rd[37] = c37
        s.psets[0].round = tuple(rd)
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if 20 <= t < 70 and act in (0x44, 0x46, 0x47) and not refuse and got is None \
                and 'select' in held and 'ltrigger' in held and 'ltrigger' not in prev:
            got, c37, w.me['act'] = t, 0x100, 0xA9
        prev = set(held)
        pads.append(prev)
        ev.extend(b.pending_events)
        b.pending_events = []
    return got, b, ev, pads


def test_a_death_in_a_lock_on_fight_is_taken():
    for level in (1, 5, 10):
        got, b, ev, pads = _dying(level=level)
        end = [e for e in ev if e['kind'] == 'fulton_end']
        assert got is not None and got - 20 <= 12, (level, got)
        assert end and end[0]['why'] == 'taken' and end[0]['presses'] == 1, end
        assert b.pending_loss == 0 and any(e['kind'] == 'fulton_counted' for e in ev), [e['kind'] for e in ev]
    assert _dying(level=10)[0] < _dying(level=1)[0]        # a slower player presses later


def test_a_refused_fulton_is_pressed_again_until_the_fall_ends():
    got, b, ev, pads = _dying(refuse=True)
    end = [e for e in ev if e['kind'] == 'fulton_end']
    assert got is None and end[0]['why'] == 'the fall is over' and end[0]['presses'] >= 12, end
    assert b.pending_loss == 1


def test_killed_lying_is_lost_at_once():
    got, b, ev, pads = _dying(act=0x45, ticks=40)
    assert got is None and [e['why'] for e in ev if e['kind'] == 'fulton_end'] == ['killed lying']
    assert b.pending_loss == 1 and not any({'select', 'ltrigger'} <= p for p in pads[20:])


def test_extract_alive_under_open_sky_only():
    for roofed in (False, True):
        w = World(enemy=(9000, 0, 0), wall=True, rc=True)
        b = MB.MpoBrain(level=10, seed=1)
        b.nav = FakeNav(w)
        if roofed:
            b.nav.ceiling = lambda p: 3000.0
        b.perc = Perception(b.nav, random.Random(1))
        b.stage, b.aligned, b.weapon, b.weapon_tick = 'n02kai', True, (0x0A, 30, 120), 10 ** 9
        b.stick.samples[1.0][2] = 99
        ctx = Ctx()
        ev, pressed = [], []
        for t in range(60):
            if t % 20 == 0:
                w.secs -= 1
            if t == 10:
                w.me['life'] = 30            # a hit leaves it under a quarter of 200
            s = w.snap()
            b.ticks += 1
            held, st = b._play(ctx, s)
            pressed.append(frozenset(b.taps.apply(set(held))))
            ev.extend(b.pending_events)
            b.pending_events = []
        kinds = [e['kind'] for e in ev]
        if roofed:
            assert 'extract_start' not in kinds and 'extract_skipped' in kinds, kinds
        else:
            assert 'extract_start' in kinds and any({'select', 'ltrigger'} <= p for p in pressed), kinds
            i = next(i for i, p in enumerate(pressed) if 'select' in p)
            assert all(p == {'select'} for p in pressed[i:i + 5]) and pressed[i + 5] == {'select', 'ltrigger'}


def test_the_rocket_goes_to_the_floor_where_he_will_be():
    w = World(enemy=(0, 0, 14000), rc=False)
    b = _toy_brain(w, level=10)
    b.nav.dir = 'x'
    s = w.snap()
    c = PC.Contact(1)
    c.pos, c.seen_chest, c.vel = (0.0, 1030.0, 14000.0), (0.0, 1300.0, 14000.0), (1500.0, 0.0, 0.0)
    sk = b.level.skill(None)
    x, y, z = b._rocket_point(s.me, sk, c, 14000.0)
    assert 1500 <= x <= 1600 and abs(y - 30) < 1 and z == 14000.0, (x, y, z)
    b.nav.clear_many = lambda segs, kind=0: [q[1] > 1000 for _, q in segs]         # a low wall hides the floor
    assert b._rocket_point(s.me, sk, c, 14000.0)[1] == 1300.0


if __name__ == '__main__':
    test_extract_alive_under_open_sky_only()
    print('ok test_extract_alive_under_open_sky_only')


def test_unspawned_round_card_gets_its_ok():
    # m13: round 3 began (phase 2) and the host had no soldier for 50 s: after 5 s a CIRCLE every 4 s; none while
    # spawned (a standing host) and none in the first 5 s (a round's normal start, 3 s in m13)
    import types as _t
    b = MB.MpoBrain(level=5, seed=1)
    b.script = _t.SimpleNamespace(gated=[1], gate_state={'i': 1})
    room = _t.SimpleNamespace(phase=2)
    snap = _t.SimpleNamespace(ok=True, room=room, stage='n02kai', in_match=False)
    ev = []
    for t in range(400):
        b.ticks += 1
        b._menu_idle(None, snap)
        b.taps.apply(set())
        ev += [(b.ticks, e['why']) for e in b.pending_events if e['kind'] == 'confirm_screen']
        b.pending_events = []
    assert ev and ev[0][0] >= 100 and all(w == 'not spawned' for _, w in ev) and len(ev) <= 5, ev
    snap.in_match = True
    n = len(ev)
    for t in range(400):
        b.ticks += 1
        b._menu_idle(None, snap)
        ev += [e for e in b.pending_events if e['kind'] == 'confirm_screen']
        b.pending_events = []
    assert len(ev) == n


def test_off_mesh_walks_back_and_logs_little():
    # BT2 (map audit): no mesh under the doll: no path anywhere; it must move (toward the mesh found around it) and
    # log no_path at most once per 2 s, "off-mesh at" once
    w = World(enemy=(90000, 0, 90000), wall=False, rc=False)

    class NoMesh(FakeNav):
        def path(self, a, b):
            if a[0] > 1000:                       # back on the mesh: paths again
                return FakeNav.path(self, a, b)
            return [], 0

        def near(self, p):
            if p[0] > 1000:                       # the mesh begins 1.5 m east
                return (p[0], p[1], p[2]), 1, 0
            return None, 0, -1

        def rule_points(self, rule, role=None, team=None):
            return []

        def roam_goals(self, rule):
            return [(9000.0, 0.0, 9000.0)]

        def random_goal(self, rule, rng=None, far_from=None, **k):
            return (9000.0, 0.0, 9000.0)
    ev = []
    b = MB.MpoBrain(level=7, seed=1)
    b.nav = NoMesh(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned = 'n003a', True
    b.weapon, b.weapon_tick = (0x0A, 30, 120), 10 ** 9
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x05, 2, 6, 24), (2, 0x10, 2, 1, 2), (3, 0, 0, 0, 0)]
    b.stick.samples[1.0][2] = 99
    b.social.disabled = True
    ctx = Ctx()
    moved = 0
    for t in range(400):
        s = w.snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        moved += abs(st[0]) + abs(st[1]) > 0.5
        w.step(ctx.pad)
        ev.extend(b.pending_events)
        b.pending_events = []
    kinds = [e['kind'] for e in ev]
    assert kinds.count('off_mesh') == 1 and kinds.count('no_path') <= 3 and 'back_on_mesh' in kinds, kinds
    assert moved > 300, moved


def test_pad_not_taking_backs_off():
    # BT3: the stick pushed, the action standing (0x1), not a step taken for 6 s: logged, then 5 s without input
    w = World(enemy=(90000, 0, 90000), wall=False, rc=False)
    w.me['act'] = 0x1
    def step(pad):                                 # the clock runs; the game does not take the pad
        w.tick += 1
        if w.tick % 20 == 0:
            w.secs -= 1
    w.step = step
    b = MB.MpoBrain(level=7, seed=1)
    b.nav = FakeNav(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned = 'n02kai', True
    b.weapon, b.weapon_tick = (0x0A, 30, 120), 10 ** 9
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x05, 2, 6, 24), (2, 0x10, 2, 1, 2), (3, 0, 0, 0, 0)]
    b.stick.samples[1.0][2] = 99
    b.social.disabled = True
    ctx = Ctx()
    ev, quiet = [], 0
    for t in range(400):
        s = w.snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        if b._pad_not_taking(s, st):
            quiet += 1
        w.step(ctx.pad)
        ev.extend(b.pending_events)
        b.pending_events = []
    kinds = [e['kind'] for e in ev]
    assert kinds.count('pad_not_taking') >= 1 and quiet >= 100, (kinds.count('pad_not_taking'), quiet)


def test_seat_rename_leave_goes_through_end_battle(tmp_path):
    # HOSTOPS H15: a rename (or any leave the host side orders) while the seat file says in_room, the doll not spawned
    # (unspawned work): END BATTLE all the same (the rule card's OK, then START ...), never a bare exit; and when END
    # BATTLE never takes it out, the instance ends after 30 s (600 ticks)
    import json as _json
    seat = tmp_path / 'doll1.json'
    seat.write_text(_json.dumps({'v': 1, 'doll': 1, 'seq': 1, 'room': True, 'in_room': True, 'play': True,
                                 'leave': True, 'leave_reason': 'rename'}))
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, play=False)
    b.stage, b.aligned = 'n02kai', True
    b.seat_file = str(seat)

    def edit(t, s):
        s.me.act = 0xFFFF                          # in the room, no soldier yet
        s.room.secs_left = 300
    pr = _room_world(b, w, 700, edit)
    names = [x for _, x in pr]
    assert 'start' in names[:3], names[:6]
    ev = [e['kind'] for e in b.events]
    assert 'seat_leave_timeout' in ev and b.exit_req and '30 s' in b.exit_req, (ev[-5:], b.exit_req)


def test_log_on_a_classic_work(tmp_path):
    # m17: MPO classic works have no head point (+0xF20 not in the EU table): the decision log raised every tick
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, log_dir=str(tmp_path))
    b.stage, b.aligned = 'n02', True
    s = w.snap()
    s.me.head_pt = None
    s.works[1].head_pt = None
    import io
    b.log_f = io.StringIO()
    b._log(Ctx(), s)                               # raised TypeError before the fix
    assert '"head_pt":null' in b.log_f.getvalue(), b.log_f.getvalue()[:200]


def test_log_tells_every_button_since_the_record_before():
    # m27, m11d, m12b: a doll that walks in short pushes showed `held` 0 for minutes, because one tick a second is
    # logged and the push fell between: a dead pad for the judge
    w, lines = World(enemy=(9000, 0, 0), wall=True, rc=False), []
    b = MB.MpoBrain(level=5, seed=1)
    b.stage, b.aligned, b.log_f = 'n02', True, types.SimpleNamespace(write=lines.append)
    ctx = Ctx()
    for i in range(41):
        s = w.snap()
        s.me.held = 0x10000 if i % 20 in (5, 6) else 0
        b._pad_seen(ctx, s)
        ctx.pad.stick(0.0, 1.0 if i % 20 in (4, 5) else 0.0)
        ctx.us += 50_000
        b._log(ctx, s)
    r = [json.loads(x) for x in lines][1:]
    assert len(r) == 2, len(r)
    for x in r:
        assert x['me']['held'] == '0x0' and x['me']['held_any'] == '0x10000', x['me']
        assert x['pad']['stick'] == [0.0, 0.0] and x['pad']['any'] == ['stick'], x['pad']


def test_mesh_island_walks_by_sight():
    # map audit (n23 TDM, n18kai DM spawns): on the mesh, no path anywhere: it walks toward the goal by sight until a
    # path exists again
    w = World(enemy=(90000, 0, 90000), wall=False, rc=False)

    class Island(FakeNav):
        def path(self, a, b):
            if a[0] > 3000 or a[2] > 3000:
                return FakeNav.path(self, a, b)
            return [], 0

        def near(self, p):
            return (p[0], p[1], p[2]), 1, 7

        def rule_points(self, rule, role=None, team=None):
            return []

        def random_goal(self, rule, rng=None, far_from=None, **k):
            return (9000.0, 0.0, 9000.0)
    ev = []
    b = MB.MpoBrain(level=7, seed=1)
    b.nav = Island(w)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned = 'n23', True
    b.weapon, b.weapon_tick = (0x0A, 30, 120), 10 ** 9
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x05, 2, 6, 24), (2, 0x10, 2, 1, 2), (3, 0, 0, 0, 0)]
    b.stick.samples[1.0][2] = 99
    b.social.disabled = True
    ctx = Ctx()
    for t in range(400):
        s = w.snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev.extend(b.pending_events)
        b.pending_events = []
    kinds = [e['kind'] for e in ev]
    assert 'mesh_island' in kinds and 'island_left' in kinds and kinds.count('no_path') <= 4, kinds[:20]


def test_command_file_leave_is_a_seat_leave():
    # HOSTOPS H16 (1): the manager's `leave` through the command file while the doll plays: END BATTLE at once
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, play=False)
    b.stage, b.aligned = 'n02kai', True
    sent = []

    def edit(t, s):
        s.room.secs_left = 300 - t // 20
        if t == 5:
            b.snap = s
            b.on_command(Ctx(), 'leave')
            sent.append(t)
    pr = _room_world(b, w, 200, edit)
    names = [x for _, x in pr]
    assert sent and 'start' in names[:3] and pr[0][0] < 30, pr[:4]


def test_leave_on_a_loading_map_is_not_a_bare_exit():
    # pp4: `leave` on the loading screen (the stage named, mode not 2, the menu script done): the brain quit
    # at once and left a dead member; now END BATTLE as soon as the menu can be opened
    for first in ('n003a', ''):                            # the next map's name, or none yet (the last one known)
        w = World(enemy=(9000, 0, 0), wall=True, rc=False)
        b = MB.MpoBrain(level=5, seed=1, play=False)
        b.stage, b.aligned = 'n02kai', True
        menu = ToyMenu(white_flag='forbidden')

        def edit(t, s):
            s.room.secs_left = 300
            if t < 60:
                s.stage, s.mode, s.room.phase = first, 1, 0
            menu.allowed = lambda: t >= 60
            if t == 5:
                b.snap = s
                b.on_command(Ctx(), 'leave')
        pr = _room_world(b, w, 200, edit, menu)
        ev = [e['kind'] for e in b.events]
        assert menu.done == [8] and 'room_rule_accepted' in ev and b.exit_req is None, (first, ev, b.exit_req)
    # in the lobby it still exits at once
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, play=False)
    b.stage, b.aligned = 'ntmenu2', True

    def lobby(t, s):
        s.stage, s.mode = 'ntmenu2', 1
        if t == 5:
            b.snap = s
            b.on_command(Ctx(), 'leave')
    _room_world(b, w, 20, lobby)
    assert b.exit_req and 'before the room' in b.exit_req, b.exit_req


def test_leave_while_joining_cuts_the_join_short():
    # HOSTOPS H16 (2): a leave ordered during the join's last steps is acted on as soon as the doll stands on the room's
    # stage: the rest of the join script is dropped, END BATTLE starts
    import types as _t
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, play=False)
    b.stage, b.aligned = 'n02kai', True
    b.script = _t.SimpleNamespace(gated=[1, 2, 3, 4], gate_state={'i': 1, 'phase': 'pre'},
                                  on_tick=lambda ctx, mem: None, on_command=lambda ctx, line: None)

    def edit(t, s):
        s.room.secs_left = 300 - t // 20
        if t < 20:
            s.stage, s.mode = 'ntmenu2', 1             # still in the join menus
        if t == 3:
            b.snap = s
            b.on_command(Ctx(), 'leave')
    pr = _room_world(b, w, 200, edit)
    names = [x for _, x in pr]
    ev = [e['kind'] for e in b.events]
    assert 'join_cut_short' in ev and 'start' in names[:3] and b.exit_req is None, (ev[-6:], names[:4], b.exit_req)


def test_program_orders():
    # DESIGN 3.8 (the audit of 21/12): order hide -> the nearest cover place, crouched; defend -> holds where it stood;
    # loadout refused (set in the unit before the match); free clears
    w = World(enemy=(90000, 0, 90000), wall=False, rc=False)
    b = MB.MpoBrain(level=7, seed=1)
    nav = FakeNav(w)
    nav.cover = [(4000.0, 0.0, 0.0, '1', '0', '2500', 'full')]
    b.nav = nav
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned = 'n02kai', True
    b.weapon, b.weapon_tick = (0x0A, 30, 120), 10 ** 9
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x05, 2, 6, 24), (2, 0x10, 2, 1, 2), (3, 0, 0, 0, 0)]
    b.stick.samples[1.0][2] = 99
    b.social.disabled = True
    ctx = Ctx()
    b.on_command(ctx, 'order loadout rpg')
    b.on_command(ctx, 'order hide')
    for t in range(200):
        s = w.snap()
        b.snap = s
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
    kinds = [e['kind'] for e in b.events]
    assert 'order_refused' in kinds and abs(w.me['pos'][0] - 4000) < 1300, (kinds[-5:], w.me['pos'])
    b.on_command(ctx, 'order free')
    assert b.cmd_order is None


def test_grenade_arc_model():
    # MEMORY_MAP 16.1: first person level, first contact about 4.9 m from the thrower on a flat floor
    arc, t = MB.grenade_arc((0.0, 0.0, 0.0), 0.0, 0.0, 0.0)
    assert t is not None and abs(arc[-1][2] - 4900) < 300, (arc[-1], t)
    far = max(MB.math.hypot(*MB.grenade_arc((0.0, 0.0, 0.0), 0.0, float(th), 0.0)[0][-1][::2]) for th in range(0, 60))
    assert 6000 < far < 6700, far


class LowWallNav(FakeNav):
    """A wall across x = 3000 (z -3000..3000), `h` high (1e9: a full wall)."""

    def __init__(self, world, h):
        super().__init__(world)
        self.h = h

    def clear_many(self, segs, kind=0):
        out = []
        for a, b in segs:
            ok = True
            if (a[0] - 3000) * (b[0] - 3000) < 0:
                t = (3000 - a[0]) / (b[0] - a[0])
                if -3000 <= a[2] + t * (b[2] - a[2]) <= 3000 and a[1] + t * (b[1] - a[1]) < self.h:
                    ok = False
            out.append(ok)
        return out

    def near(self, p):
        return (p[0], 0, p[2]), 1, 0


def _gren_brain(nav_h, level=7, ally=None):
    from brain.perception import Contact
    w = World(enemy=(5600, 0, 0), rc=False)
    b = MB.MpoBrain(level=level, seed=2)
    b.nav = LowWallNav(w, nav_h)
    b.perc = Perception(b.nav, random.Random(1))
    if ally:
        b.perc.allies = {7: ally}
    c = Contact(1)
    c.pos, c.stance, c.source, c.tick, c.name = (5600.0, 1030.0, 0.0), 'stand', 'view', 0, 'P1'
    s = w.snap()
    return b, c, s


def test_grenade_plan_never_through_a_wall():
    b, c, s = _gren_brain(1e9)
    assert b._grenade_plan(s, s.me, c, b.level.skill(1), 7) is None
    assert any(e['kind'] == 'grenade_no_arc' for e in b.pending_events), b.pending_events
    b, c, s = _gren_brain(900)                                    # a low wall: over it
    p = b._grenade_plan(s, s.me, c, b.level.skill(1), 7)
    assert p is not None and 4000 < MB.dist2d(s.me.feet, p['rest']) < 6700, p
    b, c, s = _gren_brain(900, ally=(5400.0, 1030.0, 500.0))     # a teammate near the blast: no
    assert b._grenade_plan(s, s.me, c, b.level.skill(1), 7) is None


def test_a_faster_hand_reaches_farther_and_aims_for_the_same_place():
    # the perk Quarterback x 1.2, a throw grade of S+ or SS on MPO+ x 1.5
    r = [MB.grenade_reach(f) for f in (1.0, 1.2, 1.5, 1.8)]
    assert r == sorted(r) and r[0] == MB.GREN_MAX and 8000 < r[1] < 9000 and r[3] > 2 * r[0], r
    for f in (1.0, 1.2):                                       # (at 1.8 no arc clears this wall and lands so near)
        b, c, s = _gren_brain(900, level=10)
        b.throw_factor = f
        p = b._grenade_plan(s, s.me, c, b.level.skill(1), 10)
        assert p is not None and MB.dist2d(p['rest'], c.pos) < 500, (f, p)
    b, c, s = _gren_brain(900, level=10)
    c.pos = (8000.0, 1030.0, 0.0)
    assert b._grenade_plan(s, s.me, c, b.level.skill(1), 10) is None        # too far for the plain throw
    b.throw_factor = 1.2
    assert b._grenade_plan(s, s.me, c, b.level.skill(1), 10) is not None


def test_away_from_his_own_grenade_until_it_has_burst():
    w = World(enemy=(12000, 0, 0), wall=True, rc=False)      # nobody in sight
    w.wall_half = 1e9
    b = _toy_brain(w, level=10, nav=FakeNav(w))
    ctx, far = Ctx(), []
    for t in range(80):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        if t == 1:
            b.gren_watch = dict(release=b.ticks, target=1, rest=(0.0, 0.0, 3000.0), my_life=200, their_life=None, trace=[], grenade=0x15, lives={1: 300})
            b._set_goal((0.0, 0.0, 9000.0), 'roam')         # his way leads over it
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        far.append(math.dist(w.me['pos'], (0.0, 0.0, 3000.0)))
    burst = MB.GREN_LEAVE + MB.GREN_FUSE
    assert min(far[2:burst]) >= 2900 and far[burst] > 5500, [int(v) for v in far[:burst + 1:8]]


def test_grenade_throw_sequence():
    # test mode: the enemy 5.6 m away in sight; the doll selects the grenade (wheel), first person, aims the arc's
    # pitch, SQUARE, keeps R while it leaves the hand, steps away, then takes its gun back
    w = World(enemy=(0, 0, 5300), rc=False)
    b = MB.MpoBrain(level=10, seed=1, test_grenade=True)
    b.nav = LowWallNav(w, -1e9)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage = 'n02kai'
    b.aligned = True
    b.weapon = (0x0A, 30, 120)
    b.weapon_tick = 10 ** 9
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x05, 2, 6, 24), (2, 0x15, 2, 15, 0), (3, 0, 0, 0, 0)]
    b.stick.samples[1.0][2] = 99
    b._weapon = lambda ctx, me: None
    sel = []

    def select(slot, why):
        sel.append((slot, why))
        b.weapon = (b.loadout[slot][1], b.loadout[slot][3], 0)
        b.weapon_tick = 10 ** 9
    b._select = select
    ctx = Ctx()
    ev = []
    squares = 0
    for t in range(400):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if 'square' in held and b.gren and b.gren['phase'] == 'throw':
            squares += 1
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev.extend(b.pending_events)
        b.pending_events = []
    kinds = [e['kind'] for e in ev]
    assert 'grenade_plan' in kinds and 'grenade_thrown' in kinds, (kinds[-20:], ctx.logs[-3:])
    assert sel[0] == (2, 'grenade') and (0, 'after grenade') in sel, sel
    thrown = kinds.count('grenade_thrown')
    assert thrown and squares in (2 * thrown, 2 * thrown + 2), (squares, thrown)      # (a second one may be on its way)
    assert b.fight is None


def test_overtime_at_zero_is_live_play():
    # BT5: a tied TEAM CAPTURE MISSION round stays in phase 2 at 0:00 (the game's overtime): the dolls play on; a
    # clock that never ran (the round's start) still means frozen players
    w = World(enemy=(3000, 0, 30000), rc=False)
    w.secs = 2
    step0 = w.step

    def step(pad):
        step0(pad)
        w.secs = max(0, w.secs)
    w.step = step
    ev = []
    b, kinds, ctx = run(w, 260, events=ev)
    assert any(e['kind'] == 'overtime' for e in ev), [e['kind'] for e in ev][-10:]
    assert b.mode != 'wait', b.mode
    w = World(enemy=(3000, 0, 30000), rc=False)
    w.step = lambda pad: None                      # the clock never moves: frozen
    b, kinds, ctx = run(w, 120)
    assert b.mode == 'wait', b.mode


def test_instance_restart_ends_the_run():
    # NET soak: the runtime restarted the game instance under the brain (crash); the brain ends its run
    # (exit code 3) so that the manager starts the doll fresh, instead of sitting on the title screen
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = MB.MpoBrain(level=5, seed=1, play=False)
    b.stage, b.aligned = 'n02kai', True
    ctx = Ctx()
    b.on_start(ctx)
    b.layout.decode = lambda mem, read, _w=w: _w.snap()
    for t in range(30):
        ctx.us = 300_000_000 + t * 50_000
        b._on_tick(ctx, {})
    assert not b.done(ctx)
    ctx.us = 2_000_000                              # the new instance's clock
    b._on_tick(ctx, {})
    assert b.done(ctx) and b.exit_req.startswith('instance restarted'), b.exit_req
    assert any(e['kind'] == 'instance_restarted' for e in b.events)
    b2 = MB.MpoBrain(level=5, seed=1, play=False)
    b2.on_start(ctx)
    assert not b2.done(ctx)
    b2.on_start(ctx)                                # the runtime launched a new instance
    b2.ticks += 1
    assert b2.done(ctx), b2.exit_req


def test_rpg7_in_hand_outside_its_technique_is_put_away():
    # BT6 (MPO+ EU): with the RPG-7 in hand the view is first person and the stick only turns the look; outside the
    # RPG-7 -> SAA technique the doll takes its gun instead, and never picks the RPG-7 for an empty hand
    b = MB.MpoBrain(level=7, seed=1)
    b.loadout = [(0, 0x23, 6, 30, 120), (1, MB.RPG7, 2, 1, 2), (2, 0, 0, 0, 100), (3, 0x0E, 2, 10, 20)]
    b.weapon, b.weapon_tick = (MB.RPG7, 1, 2), 5
    sel = []
    b._select = lambda slot, why: sel.append((slot, why)) or setattr(b, 'equip', None)
    b._equip(None, None)
    assert sel and sel[0][0] == 0, sel
    sel.clear()
    b.equip_tries = 0
    b.fight = MB.Fight('RPGSAA', None, 0)
    b._equip(None, None)
    assert not sel, sel                         # its own technique: kept
    b.fight = None
    b.loadout = [(0, 0, 0, 0, 0), (1, MB.RPG7, 2, 1, 2), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    b.weapon = (0, 0, 0)
    for _ in range(8):
        b._equip(None, None)
    assert all(x[0] != 1 for x in sel), sel     # only the RPG-7: empty-handed (CQC), never the rocket
    assert b._main_gun_slot() is None


def _toy_brain(w, level=7, nav=None):
    b = MB.MpoBrain(level=level, seed=3)
    b.nav = nav or LowWallNav(w, -1e9)
    b.perc = Perception(b.nav, random.Random(1))
    b.stage, b.aligned = 'n02kai', True
    b.weapon, b.weapon_tick = (0x0A, 30, 120), 10 ** 9
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x05, 2, 6, 24), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    b.stick.samples[1.0][2] = 99
    return b


def test_the_walk_with_a_famas_is_no_knock_down():
    # a18_rare (22/12): its walk is action 0x32, "knocked down" 138 times in a room, two ticks of standing still each time
    for famas in (True, False):
        w = World(enemy=(90000, 0, 0), wall=True, rc=False)
        b = _toy_brain(w, level=8)
        ctx, ev, still = Ctx(), [], 0
        for t in range(40):
            w.me['act'], w.me['famas'] = 0x32 if t % 5 < 2 else 0x33, famas
            b.weapon = (MB.FAMAS, 25, 75)
            s = w.snap()
            s.me.stamina = 9000
            b.ticks += 1
            b.snap = s
            held, st = b._play(ctx, s)
            still += b.mode == 'down'
            ctx.pad.release()
            ctx.pad.hold(*b.taps.apply(set(held)))
            ctx.pad.stick(*st)
            w.step(ctx.pad)
            ev += [e['kind'] for e in b.pending_events]
            b.pending_events = []
        assert ('knocked_down' in ev) != famas and bool(still) != famas, (famas, ev, still)


def test_get_up_press_after_a_knock_down():
    # COVERAGE G18: lying (0x32), then able to get up (0x3B): one CROSS the level's reaction later, the stick at rest;
    # a stunned soldier (stamina 0) gets no press
    for stamina, want in ((9000, True), (0, False)):
        w = World(enemy=(9000, 0, 0), wall=True, rc=False)
        b = _toy_brain(w, level=10)
        ctx, ev, crosses = Ctx(), [], []
        for t in range(60):
            w.me['act'] = 0x32 if t < 20 else 0x3B
            s = w.snap()
            s.me.stamina = stamina
            b.ticks += 1
            held, st = b._play(ctx, s)
            held = b.taps.apply(set(held))
            if 'cross' in held:
                crosses.append((t, st))
            ev += b.pending_events
            b.pending_events = []
        assert bool(crosses) == want, (stamina, crosses)
        if want:
            assert 25 <= crosses[0][0] <= 31 and crosses[0][1] == (0.0, 0.0), crosses      # a person's reaction, at level 10 too
            assert any(e['kind'] == 'get_up_press' for e in ev)


def test_roll_out_of_a_burst():
    # COVERAGE G5: hit twice within 1 s in a fight at level 10 (forced draw): a roll sideways, stick held with CROSS
    w = World(enemy=(0, 0, 9000), rc=False)
    w.en['life'] = 10 ** 6
    b = _toy_brain(w, level=10)
    b.rng.random = lambda: 0.0
    ctx, ev, rolled, hits = Ctx(), [], [], ()
    for t in range(120):
        s = w.snap()
        b.ticks += 1
        if not hits and t >= 5 and b.fight and b.fight.phase == 'fire':
            hits = (t, t + 4)                            # he moves on after his rounds, the gun down: no roll out of first person
        if t in hits:
            w.me['life'] -= 20
            s = w.snap()
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if 'cross' in held and getattr(b, 'rolling', False):
            rolled.append(st)
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    rolls = [e for e in ev if e['kind'] == 'roll']
    assert rolls and rolls[0]['why'] == 'burst', [e['kind'] for e in ev][-15:]
    assert rolled and all(abs(x) + abs(y) > 0.5 for x, y in rolled), rolled


def test_roll_away_from_a_seen_throw():
    # an enemy in sight 6 m away throwing (action 0x13) toward the doll: a roll sideways (level 10, forced draw)
    w = World(enemy=(0, 0, 6000), rc=False)
    w.en['yaw'] = math.pi
    w.en['life'] = 10 ** 6
    b = _toy_brain(w, level=10)
    b.rng.random = lambda: 0.0
    ctx, ev = Ctx(), []
    for t in range(40):
        w.en['act'] = 0x13 if t >= 20 else 0x29
        s = w.snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        ev += b.pending_events
        b.pending_events = []
        if any(e['kind'] == 'roll' for e in ev):
            break
    rolls = [e for e in ev if e['kind'] == 'roll']
    assert rolls and rolls[0]['why'] == 'grenade throw', [e['kind'] for e in ev]
    assert abs(rolls[0]['dir'][1]) < 0.2, rolls[0]         # sideways to his line (x), not along it


def test_carrier_and_dm_leader_fought_first():
    from brain.perception import Contact
    w = World(enemy=(9000, 0, 0), rc=False)
    b = _toy_brain(w)
    b.snap = s = w.snap()
    near, far = Contact(2), Contact(1)
    near.pos, far.pos = (2000.0, 1000.0, 0.0), (15000.0, 1000.0, 0.0)
    sk = b.level.skill(None)
    b.rng.random = lambda: 0.0
    assert b._choose_target(s.me, [near, far], sk) is near
    b.cap_carrier = 1
    assert b._choose_target(s.me, [near, far], sk) is far      # the Kerotan's carrier first
    b.cap_carrier = None
    s.rule = 0
    s.psets[1].round = (5,) + (0,) * 39                         # 5 kills: the DEATHMATCH leader
    import brain.game as GG
    ps = GG.PSet.__new__(GG.PSet)
    ps.id, ps.team, ps.name, ps.round, ps.total = 2, 0, 'P2', (1,) + (0,) * 39, (0,) * 40
    s.psets[2] = ps
    near.pos = (11000.0, 1000.0, 0.0)
    assert b._dm_leader(s) == 1 and b._choose_target(s.me, [near, far], sk) is far


def test_weapon_roles():
    # COVERAGE 4.2 item 7: a shotgun closes in to 9 m before firing; the laser taps; a tranquilizer's sleeper is
    # finished with a lethal weapon; the SVD holds a sniper spot out of a fight
    w = World(enemy=(0, 0, 15000), rc=False)
    b = _toy_brain(w)
    b.weapon = (0x0C, 7, 30)
    b.loadout = [(0, 0x0C, 6, 7, 30), (1, 0x05, 2, 6, 24), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    ctx = Ctx()
    fired_far = False
    for t in range(60):
        s = w.snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if b.fight and 'square' in held and MB.dist(s.me.pos, s.works[1].pos) > 9500:
            fired_far = True
    assert b.fight is not None and not fired_far and b.goal_why.startswith('close'), (b.fight, b.goal_why)
    assert MB.LASER not in MB.AUTO_WEAPONS
    # tranquilizer: the target asleep -> the lethal gun
    w = World(enemy=(0, 0, 6000), rc=False)
    b = _toy_brain(w)
    b.weapon = (0x03, 8, 40)
    b.loadout = [(0, 0x03, 6, 8, 40), (1, 0x08, 2, 20, 140), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    sel = []
    b._select = lambda slot, why: sel.append((slot, why))
    ev = []
    for t in range(80):
        w.en['act'] = 0x32 if t > 30 else 0x29
        s = w.snap()
        b.ticks += 1
        b._play(ctx, s)
        ev += b.pending_events
        b.pending_events = []
    assert (1, 'finish the sleeper') in sel and any(e['kind'] == 'tranq_finish' for e in ev), (sel, [e['kind'] for e in ev])
    # SVD: a sniper spot
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = _toy_brain(w)
    b.nav.sniper = [(4000.0, 0.0, 4000.0, 'roof')]
    b.nav.dir = 'fake'
    b.weapon = (0x0E, 10, 50)
    b.loadout = [(0, 0x0E, 6, 10, 50), (1, 0x05, 2, 6, 24), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    b._select = lambda slot, why: setattr(b, 'weapon', (0x05, 6, 24))      # on the way with the handgun (test_shoulder.py)
    for t in range(40):
        s = w.snap()
        b.ticks += 1
        b._play(ctx, s)
    assert b.mode == 'snipe' and b.goal_why == 'sniper spot', (b.mode, b.goal_why)


def test_link_taken_is_logged():
    # COVERAGE G2: a climb link on the way: `link_taken` once its far end is reached
    from brain.nav import Waypoint, AREA_CLIMB

    class LinkNav(LowWallNav):
        def path(self, a, b):
            return [Waypoint(tuple(a), 1, False), Waypoint((0, 0, 2000), AREA_CLIMB, True),
                    Waypoint((0, 0, 4000), 1, False), Waypoint((0, 0, 30000), 1, False)], 30000
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = _toy_brain(w, nav=LinkNav(w, -1e9))
    b.nav.dir = 'fake'
    b._set_goal((0, 0, 30000), 'roam')
    ctx, ev = Ctx(), []
    for t in range(200):
        s = w.snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    links = [e for e in ev if e['kind'] == 'link_taken']
    assert links and links[0]['link'] == 'climb', [e['kind'] for e in ev][-10:]


def test_team_tactics_flank_spread_cover():
    # COVERAGE I7: a teammate nearer the hunted enemy -> a flank point 6 m off his line on the doll's side; stacked
    # on a teammate while roaming -> another way; hit by nobody in sight -> the nearest cover place
    from brain.perception import Contact
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = _toy_brain(w)
    s = w.snap()
    s.rule = 1
    for p in s.psets.values():
        p.team = 0
    b.perc.allies = {3: (0.0, 1000.0, 10000.0)}
    c = Contact(1)
    c.pos = (0.0, 1000.0, 20000.0)
    s.me.pos = (-3000.0, 1000.0, 5000.0)
    b.rng.random = lambda: 0.0
    fp = b._flank_point(s, s.me, c, b.level.skill(None))
    assert fp is not None and fp[0] < -4000, fp                      # the doll's side (-x), 6 m off the line
    # cover
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = _toy_brain(w)
    b.nav.cover = [(3000.0, 0.0, 0.0, 'crate')]
    b.rng.random = lambda: 0.0
    ctx, ev = Ctx(), []
    for t in range(30):
        if t == 10:
            w.me['life'] -= 30
        s = w.snap()
        b.ticks += 1
        b._play(ctx, s)
        ev += b.pending_events
        b.pending_events = []
    assert any(e['kind'] == 'take_cover' for e in ev) and b.mode == 'cover', (b.mode, [e['kind'] for e in ev])


def test_cover_hold_crawl_and_stalk():
    # COVERAGE G4, G6-G8: at a full cover place pressed to the wall (TRIANGLE + the stick toward it); a crawl-only
    # passage: CROSS with the stick at rest, then on, low; hunting near his last place: the stalk walk (TRIANGLE)
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = _toy_brain(w)
    s = w.snap()
    b.ticks = 7
    held, st = b._cover_hold(s, s.me, (0.0, 0.0, 0.0, '1.000', '0.000', '2500', 'full\n'))
    assert held == {'triangle'} and abs(st[0]) + abs(st[1]) > 0.5, (held, st)
    held, st = b._cover_hold(s, s.me, (0.0, 0.0, 0.0, '1.000', '0.000', '900', 'low\n'))
    assert st == (0.0, 0.0) and b.taps.busy('cross')
    # crawl area
    from brain.nav import Waypoint, AREA_CRAWL

    class CrawlNav(LowWallNav):
        def path(self, a, b_):
            return [Waypoint(tuple(a), 1, False), Waypoint((0, 0, 3000), AREA_CRAWL, False),
                    Waypoint((0, 0, 30000), 1, False)], 30000
    w = World(enemy=(9000, 0, 0), wall=True, rc=False)
    b = _toy_brain(w, nav=CrawlNav(w, -1e9))
    b.nav.dir = 'fake'
    b._set_goal((0, 0, 30000), 'roam')
    ctx, ev, crossed = Ctx(), [], False
    for t in range(30):
        s = w.snap()
        b.ticks += 1
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if 'cross' in held:
            crossed = True
            assert st == (0.0, 0.0)
        ev += b.pending_events
        b.pending_events = []
    assert crossed and any(e['kind'] == 'crawl' for e in ev), [e['kind'] for e in ev]


def test_last_unstick_suicide_vr_only():
    # D11 a: 30 s within 3 m while moving, 3 unstucks: SUICIDE from the pause menu (guest row 2); never in Real Combat
    for rc, want in ((False, True), (True, False)):
        w = World(enemy=(9000, 0, 0), wall=True, rc=rc)
        b = _toy_brain(w)
        b.mode = 'roam'
        s = w.snap()
        for t in range(700):
            b.ticks += 1
            if t in (100, 300, 500):
                b.stuck_n += 1
            b._last_unstick(s, s.me)
            if b.room_proc:
                break
        assert bool(b.room_proc) == want, (rc, b.room_proc)
        if want:
            assert b.room_proc['kind'] == 'suicide'            # its presses: test_pausemenu.py


def test_the_rocket_again_when_it_did_not_leave_and_the_saa_while_it_flies():
    w = World(enemy=(0, 0, 14000), rc=False)
    b = _toy_brain(w, level=10)
    b._weapon = lambda ctx, me: None
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x10, 2, 1, 2), (2, 0x05, 2, 6, 24), (3, 0, 0, 0, 0)]
    b.weapon = (0x0A, 30, 120)
    ctx, ev, presses, was = Ctx(), [], 0, False
    for t in range(220):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        if t == 1:
            c = b.perc.contacts[1]
            b.fight = MB.Fight('RPGSAA', c, b.ticks)
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if b.equip and not b.equip['steps']:                 # the toy game's wheel
            b.weapon, b.weapon_tick = {1: (0x10, 1, 2), 2: (0x05, 6, 24), 0: (0x0A, 30, 120)}[b.equip['slot']], b.ticks + 1
        sq, was = 'square' in held and not was, 'square' in held
        if sq and b.weapon[0] == 0x10:
            presses += 1
            if presses == 2:                                 # the first press only raised it
                b.weapon, left = (0x10, 0, 2), t
        if presses >= 2 and t == left + 14:
            w.en['act'] = b.layout.t.act_down[0]
        ctx.pad.release()
        ctx.pad.hold(*(held - {'square'}))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += [dict(e, t=t) for e in b.pending_events]
        b.pending_events = []
    k = [e['kind'] for e in ev]
    assert presses == 2 and k.count('rpg_again') == 1, k
    down = next(e for e in ev if e['kind'] == 'rpg_knockdown')
    assert down['weapon'] == 0x05, down                      # the SAA was in hand when he fell
    saa = next(e['t'] for e in ev if e['kind'] == 'shot' and e.get('weapon') == 0x05)
    assert saa - down['t'] <= 12, (down, saa)
