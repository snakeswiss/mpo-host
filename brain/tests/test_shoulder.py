# SPDX-License-Identifier: GPL-2.0-or-later
"""The sniper rifles and the RPG-7 hold the soldier at the eye: in hand only for a shot; stuck means the game reads the stick
and he does not move; TRIANGLE only where there is something to climb; a walk away before a SUICIDE."""
import math
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
from brain.nav import AREA_CLIMB, Waypoint     # noqa: E402
import test_play as T                          # noqa: E402

SVD, AK, GRENADE = 0x0E, 0x0A, 0x15


class Hands(T.World):
    """The toy world with the four-way wheel (the one in hand chosen again: the empty hand) and the weapons at the eye."""

    def __init__(self, b, **k):
        super().__init__(**k)
        self.b, self.wheel, self.walked, self.shots, self.dead_wheel = b, 0, 0.0, [], False

    def step(self, pad):
        b, m = self.b, self.me
        self.wheel = self.wheel + 1 if 'circle' in pad.held else 0
        for i, d in enumerate(MB.MpoBrain.WHEEL):
            if self.wheel == 7 and not self.dead_wheel:       # (6 updates of CIRCLE before the direction, RE 22/12)
                self.done = False
            if self.wheel >= 7 and d in pad.held and not self.dead_wheel and not self.done:
                self.done = True
                x = b.loadout[i]
                b.weapon = (0, 0, 0) if x[1] == b.weapon[0] else (x[1], x[3], x[4])
        life, p = self.en['life'], list(m['pos'])
        at_eye = b.weapon[0] in MB.SHOULDER
        held = set(pad.held)
        if at_eye:
            pad.held = held | {'rtrigger'}
        super().step(pad)
        pad.held = held
        if self.en['life'] < life:
            self.shots.append((b.weapon[0], round(math.dist(p, self.en['pos']))))
        self.walked += math.dist(p, m['pos'])


def play(loadout, ticks, hand=None, sniper=None, level=7, **k):
    b = T._toy_brain(T.World(**k), level=level)
    w = Hands(b, **k)
    b.nav = T.LowWallNav(w, -1e9)
    b.perc = MB.Perception(b.nav, random.Random(1))
    b._weapon = lambda ctx, me: setattr(b, 'weapon_tick', b.ticks)       # the hand is what the toy wheel gave
    b.nav.sniper = sniper or []
    if sniper:
        b.nav.dir = 'fake'
    b.loadout = [(i, x, 2, 10 if x else 0, 40 if x else 0) for i, x in enumerate(loadout)]
    b.weapon = (hand if hand is not None else loadout[0], 10, 40)
    ctx, ev = T.Ctx(), []
    hands = []
    for t in range(ticks):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        hands.append(b.weapon[0])
        ev += b.pending_events
        b.pending_events = []
    return b, w, ev, hands


def test_the_rifle_goes_away_before_a_walk():
    b, w, ev, hands = play((SVD, 0x05, 0, 0), 200, enemy=(90000, 0, 0), wall=True, rc=False)
    assert hands[60] == 0x05 and hands[-1] == 0x05 and w.walked > 10000, (hands[::20], w.walked)


def test_with_no_other_gun_he_walks_empty_handed():
    b, w, ev, hands = play((SVD, 0, 0, GRENADE), 200, enemy=(90000, 0, 0), wall=True, rc=False)
    assert hands[60] == 0 and hands[-1] == 0 and w.walked > 10000, (hands[::20], w.walked)
    assert sum(e['kind'] == 'select_weapon' for e in ev) == 1, [e for e in ev if e['kind'] == 'select_weapon']


def test_the_rpg7_alone_goes_away_too():
    b, w, ev, hands = play((MB.RPG7, 0, 0, 0), 200, enemy=(90000, 0, 0), wall=True, rc=False)
    assert hands[-1] == 0 and w.walked > 10000, (hands[::20], w.walked)


def test_the_rifle_comes_to_hand_for_a_far_enemy_and_the_handgun_near():
    b, w, ev, hands = play((SVD, 0x05, 0, 0), 240, hand=0x05, enemy=(0, 0, 25000), rc=False)
    f = [e for e in ev if e['kind'] == 'fight']
    assert f and SVD in hands, (f[:1], hands[::20])
    assert w.shots and w.shots[0][0] == SVD and w.shots[0][1] > 12000, w.shots[:3]
    b, w, ev, hands = play((SVD, 0x05, 0, 0), 240, enemy=(0, 0, 3000), rc=False)
    assert w.shots and {x[0] for x in w.shots} == {0x05}, (w.shots[:3], hands[::20])


def test_an_enemy_who_comes_near_is_not_fought_through_the_scope():
    b, w, ev, hands = play((SVD, 0x05, 0, 0), 60, hand=0x05, enemy=(0, 0, 25000), rc=False)
    assert b.fight and b.fight.scope and b.weapon[0] == SVD, (ev[-4:], b.weapon)
    b.fight.phase = 'lock'
    w.en['pos'] = [0, 0, 3500]
    assert b._scope_over(b.fight, 3500) and not b._scope_over(b.fight, 9000)
    b.fight.phase = 'aim'                               # the shot he is about to fire is fired
    assert not b._scope_over(b.fight, 3500)


def test_a_wheel_that_brings_no_rifle_ends_the_scope():
    b = None
    random.seed(1)
    b = T._toy_brain(T.World(enemy=(0, 0, 25000), rc=False))
    b.loadout = [(0, SVD, 2, 10, 40), (1, 0x05, 2, 6, 24), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    b.weapon = (0x05, 6, 24)
    f = b.fight = MB.Fight('FPVAIM', None, 0)
    f.scope, b.ticks = True, 100
    assert b._scope_over(f, 25000) and b.scope_block == 300


def test_a_sniper_spot_is_held_with_the_rifle_and_left_without():
    spot = [(0.0, 0.0, 0.0, 'roof')]
    b, w, ev, hands = play((SVD, 0x05, 0, 0), 300, sniper=spot, enemy=(90000, 0, 0), wall=True, rc=False)
    assert b.mode == 'snipe' and hands[-1] == SVD and w.walked < 1500, (b.mode, hands[::20], w.walked)
    yaws = w.me['yaw']
    assert yaws != 0.0                                  # he looks around with the look, not with steps
    b.nav.sniper = [(30000.0, 0.0, 0.0, 'far')]
    b.snipe = dict(p=(30000.0, 0.0, 0.0), t=b.ticks, at=None)
    ctx, x0 = T.Ctx(), list(w.me['pos'])
    for t in range(200):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
    assert b.weapon[0] == 0x05 and math.dist(x0, w.me['pos']) > 10000, (b.weapon, w.me['pos'])


def _against_a_wall(act, path=None, held=MB.STICK_BITS & 0x10000, fpv=False, ticks=70):
    w = T.World(enemy=(90000, 0, 0), wall=True, rc=False)
    b = T._toy_brain(w)
    b.stick_seen, w.me['fpv'] = True, fpv
    b._set_goal((0, 0, 30000), 'roam')
    if path:
        b.nav.dir = 'fake'
        b.nav.path = lambda a, g: (path, 30000)
    ev, tri, dirs = [], 0, []
    real = b._move_dir
    b._move_dir = lambda s, m, d, h=None, *a: dirs.append(d) or real(s, m, d, h if h is not None else set(), *a)
    for t in range(ticks):
        s = w.snap()
        s.me.act, s.me.held = act, held
        b.ticks += 1
        b.snap = s
        b._observe_motion(s, s.me)
        h, st = b._move_to_goal(s, s.me, b.level.skill() if hasattr(b.level, 'skill') else None, 'roam')
        tri += 'triangle' in b.taps.apply(set(h))
        ev += b.pending_events
        b.pending_events = []
    return b, ev, tri, dirs, s


def test_unstuck_presses_triangle_only_at_a_link():
    b, ev, tri, dirs, s = _against_a_wall(6)
    u = [e for e in ev if e['kind'] == 'unstuck']
    assert u and not u[0]['link'] and tri == 0, (u, tri)


def test_pressed_to_a_wall_he_walks_the_way_he_faces():
    b, ev, tri, dirs, s = _against_a_wall(0x60)
    assert any(e['kind'] == 'unstuck' for e in ev) and tri == 0
    yaw = s.me.yaw()
    assert any(abs(d[0] - math.sin(yaw)) < 1e-6 and abs(d[1] - math.cos(yaw)) < 1e-6 for d in dirs)


@pytest.mark.parametrize('held,fpv', [(0, False), (0x10000, True)])
def test_no_unstuck_while_the_game_holds_him_or_he_aims(held, fpv):
    b, ev, tri, dirs, s = _against_a_wall(1, held=held, fpv=fpv, ticks=200)
    assert not [e for e in ev if e['kind'] == 'unstuck'], ev


def test_a_long_way_round_is_no_link_taken():
    for ticks, kind in ((40, 'link_taken'), (150, 'link_round')):
        w = T.World(enemy=(90000, 0, 0), wall=True, rc=False)
        b = T._toy_brain(w)
        b.nav.dir = 'fake'
        b._set_goal((0, 0, 30000), 'roam')
        b.path = [Waypoint((0, 0, -500), AREA_CLIMB, True), Waypoint((0, 0, 100), 1, False), Waypoint((0, 0, 30000), 1, False)]
        b.wp, b.ticks, b.path_tick = 1, 1000, 1000
        b.link_try = dict(wp=1, kind='climb', frm=(0, 0, -500), t0=1000 - ticks, y0=0.0)
        s = w.snap()
        b._move_to_goal(s, s.me, None, 'roam')
        assert kind in [e['kind'] for e in b.pending_events], (ticks, b.pending_events)


def test_a_walk_away_before_the_suicide():
    # 18 s within 3 m with 3 unsticks: a way out first, whatever he hears; one who gets away is not killed
    for free in (True, False):
        w = T.World(enemy=(90000, 0, 0), wall=True, rc=False)
        b = T._toy_brain(w)
        b.mode, b.nav.random_goal = 'roam', lambda *a, **k: (0.0, 0.0, 40000.0)
        s, left = w.snap(), None
        for t in range(700):
            b.ticks += 1
            if t in (60, 160, 260):
                b.stuck_n += 1
            if left is None and b.ticks < b.leave_until:
                left = t
                assert b.goal_why == 'roam (away from here)'
            if free and left is not None and t < left + 60:
                s.me.pos = (0.0, 0.0, 100.0 * (t - left))
            b._last_unstick(s, s.me)
            if b.room_proc:
                break
        assert left is not None and 355 <= left <= 370, left
        assert bool(b.room_proc) == (not free), (free, b.room_proc)


@pytest.mark.parametrize('loadout,then', [((MB.RPG7, 0x05, 0, 0), 0x05), ((SVD, 0, 0, 0), 0)])
def test_the_living_fulton_with_free_hands(loadout, then):
    # RE 22/12: SELECT and L held 7 s with the RPG-7 in hand: the game refused the fulton
    b = T._toy_brain(T.World(enemy=(90000, 0, 0), rc=True), level=10)
    w = Hands(b, enemy=(90000, 0, 0), wall=True, rc=True)
    b.nav = T.LowWallNav(w, -1e9)
    b.nav.sniper = []
    b.nav.ceiling = lambda p: 1e30
    b.nav.indoor = lambda p: False
    b._weapon = lambda ctx, me: setattr(b, 'weapon_tick', b.ticks)
    b.loadout = [(i, x, 2, 1 if x else 0, 3 if x else 0) for i, x in enumerate(loadout)]
    b.weapon, b.equip_tries = (loadout[0], 1, 3), 99           # (nothing puts it away by itself)
    ctx, first = T.Ctx(), None
    for t in range(120):
        s = w.snap()
        s.me.life, s.me.life_max = 20, 200
        b.ticks += 1
        b.equip_try_tick = b.ticks
        b.hit_tick, b.snap = 1, s
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        if {'select', 'ltrigger'} <= held and first is None:
            first = (t, b.weapon[0])
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
    kinds = [e['kind'] for e in b.pending_events]
    assert 'extract_wait' in kinds and first is not None and first[1] == then and first[0] < 60, (first, kinds)


def _saa(ticks, loads=lambda t: False, leaves_at=None, level=10):
    """A man 9 m off, the SAA in hand (the AK-47 in its slot). -> pads by tick, events"""
    w = T.World(enemy=(0, 0, 9000), rc=False)
    w.en['life'] = 10 ** 6
    b = T._toy_brain(w, level=level)
    b.loadout, b.weapon = [(2, 0x05, 2, 6, 24), (3, 0, 0, 0, 0)], (0x05, 6, 24)
    b._weapon = lambda ctx, me: None
    clock, mag = [0], [6]
    b._loading = lambda: loads(clock[0])
    b._gun = lambda ctx, me: mag[0]
    ctx, pads, ev, press = T.Ctx(), [], [], None
    for t in range(ticks):
        clock[0] = t
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        for c in b.perc.contacts.values() if t == 0 else ():
            c.first_seen -= 20
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        pads.append(set(ctx.pad.held))
        w.step(ctx.pad)
        ev += [dict(e, t=t) for e in b.pending_events]
        b.pending_events = []
        if press is None and any(e['kind'] == 'shot' for e in ev):
            press = t
        if press is not None and leaves_at is not None and t == press + leaves_at:
            mag[0] = 5
    return b, pads, ev, press


def test_the_eye_stays_at_the_saa_until_its_round_has_left():
    b, pads, ev, press = _saa(80, leaves_at=5)
    assert press is not None and all('rtrigger' in p for p in pads[press:press + 6]), [sorted(p) for p in pads[press:press + 9]]
    assert not all('rtrigger' in p for p in pads[press:press + 12])


def test_no_wheel_while_a_gun_loads():
    w = T.World(enemy=(0, 0, 90000), rc=False)
    b = T._toy_brain(w, level=10)
    b.loadout, b.weapon = [(0, 0x0A, 6, 30, 120), (2, 0x05, 2, 6, 24)], (0x05, 6, 18)
    b._weapon = lambda ctx, me: None
    clock = [0]
    b._loading = lambda: clock[0] < 40
    ctx, wheel = T.Ctx(), []
    for t in range(60):
        clock[0] = t
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, _ = b._play(ctx, s)
        if 'circle' in b.taps.apply(set(held)):
            wheel.append(t)
        w.step(ctx.pad)
    assert wheel and wheel[0] >= 40, wheel


def _runs_dry(level, d=3000.0, saa=6, ticks=120):
    """Locked on a man d away, the AK-47's magazine at 0 from tick 20 on, the SAA in its slot. -> events, SQUARE down with the empty rifle"""
    w = T.World(enemy=(0, 0, d), rc=False)
    b = T._toy_brain(w, level=level)
    b.loadout, hand = [(0, 0x0A, 6, 30, 120), (2, 0x05, 2, saa, 24)], [0x0A]
    mag = {0x0A: 30, 0x05: saa}
    b.weapon = (0x0A, 30, 120)

    def read(ctx, me):
        b.weapon, b.weapon_tick = (hand[0], mag[hand[0]], 120), b.ticks
    b._weapon = read
    b._gun = lambda ctx, me: mag[hand[0]]
    b._loading = lambda: False
    ctx, ev, dry, was = T.Ctx(), [], 0, 0
    for t in range(ticks):
        w.en['life'], w.en['act'] = 10 ** 6, 0x29
        if t == 20:
            mag[0x0A] = 0
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        for c in b.perc.contacts.values() if t == 0 else ():
            c.first_seen -= 20
        held = b.taps.apply(set(held))
        was = was + 1 if 'circle' in held else 0
        if 'circle' in held and 'down' in held and was >= 6:
            hand[0] = 0x05                                    # the toy game's wheel
        dry += 'square' in held and hand[0] == 0x0A and mag[0x0A] == 0
        ctx.pad.release()
        ctx.pad.hold(*(held - {'square'}))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += [dict(e, t=t) for e in b.pending_events]
        b.pending_events = []
    return ev, dry


def test_the_rifle_empty_before_an_enemy_the_loaded_saa():
    ev, dry = _runs_dry(8)
    side = [e for e in ev if e['kind'] == 'sidearm']
    assert len(side) == 1 and side[0]['t'] <= 22 and dry == 0, ([e['kind'] for e in ev], dry)
    shot = [e['t'] for e in ev if e['kind'] == 'shot' and e.get('weapon') == 0x05]
    assert shot and shot[0] - side[0]['t'] <= 26, (side, shot)


def test_no_saa_no_change_and_a_weak_level_loads():
    assert not [e for e in _runs_dry(8, saa=0)[0] if e['kind'] == 'sidearm']
    ev, dry = _runs_dry(3)
    assert not [e for e in ev if e['kind'] == 'sidearm']
