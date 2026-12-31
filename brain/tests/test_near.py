# SPDX-License-Identifier: GPL-2.0-or-later
"""Close combat: the lock and the trigger, turned to with a push instead of a run past the enemy."""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

import test_play as T                          # noqa: E402
from brain import mpo_brain as MB              # noqa: E402


def fight(enemy, yaw=0.0, level=8, ticks=200, life=10 ** 6, known=False):
    """known: he has seen the enemy long enough to act (his reaction is over)."""
    random.seed(1)
    w = T.World(enemy=enemy, rc=False)
    w.en['life'], w.me['yaw'] = life, yaw
    b = T._toy_brain(w, level=level)
    b.GHOST_VOLLEYS = 10 ** 9              # (this world's man never falls)
    ctx, ev, d, off = T.Ctx(), [], [], []
    for t in range(ticks):
        w.secs -= t % 20 == 0
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        for c in b.perc.contacts.values() if known and t == 0 else ():
            c.first_seen -= 20
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
        d.append(math.dist(w.me['pos'], w.en['pos']))
        if w.en['life'] <= 0:
            break
    return b, w, ev, d


def test_near_he_locks_and_fires():
    b, w, ev, d = fight((0, 0, 1200))
    f = [e for e in ev if e['kind'] == 'fight']
    assert f and f[0]['technique'] == 'STRAFF', f[:1]
    assert not [e for e in ev if e['kind'] in ('aim_timeout', 'shot') and e['tick'] < 100], [e['kind'] for e in ev]        # (then he has room for the head)


def watched(d, level=10, ticks=60):
    """(his distance, stick used, SQUARE down) by tick against a man who stands d in front, both already fighting. The stance of the levels 1 to 3
    and of --moves off: from level 4 up he keeps moving (test_moves.py)."""
    random.seed(1)
    w = T.World(enemy=(0, 0, d), rc=False)
    w.en['life'] = 10 ** 6
    b = T._toy_brain(w, level=level)
    b.moves_on = False
    ctx, out = T.Ctx(), []
    for t in range(ticks):
        w.secs -= t % 20 == 0
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        for c in b.perc.contacts.values() if t == 0 else ():
            c.first_seen -= 20
        w.step(ctx.pad)
        b.pending_events = []
        out.append((math.dist(w.me['pos'], w.en['pos']), math.hypot(*st) > 0.1, 'square' in ctx.pad.held))
    return out


def test_near_he_stands_and_keeps_the_trigger_down():
    r = watched(1400)[10:]
    assert not any(stick for _, stick, _ in r) and sum(sq for *_, sq in r) >= 0.85 * len(r), r


def test_at_arms_length_he_goes_back_while_he_fires():
    r = watched(700)
    assert max(d for d, *_ in r) >= 1900 and r[-1][0] < 2600, [int(d) for d, *_ in r]
    still = next(t for t, (d, *_) in enumerate(r) if d >= 1900) + 3
    assert not any(stick for _, stick, _ in r[still:]) and sum(sq for *_, sq in r) >= 0.7 * len(r), r


def test_a_beginner_leaves_pauses_near_too():
    share = lambda lv: sum(sq for *_, sq in watched(1400, lv, 200)[20:]) / 180
    assert share(1) < 0.5 < 0.85 < share(10), (share(1), share(10))


def test_a_near_enemy_he_does_not_face_is_not_run_past():
    # in the camera's view, but the soldier faces the other way: outside L's cone
    b, w, ev, d = fight((0, 0, 1300), yaw=math.radians(130), life=400, ticks=120, known=True)
    assert w.en['life'] <= 0 and len(d) < 60, (w.en['life'], d[::10])
    assert w.me['pos'][2] < 1200 and min(d) > 100, d[::10]


def test_the_headshot_ends_when_he_comes_near():
    b, w, ev, d = fight((0, 0, 9000), ticks=8)
    assert b.fight and b.fight.kind == 'QHS'
    b.fight.phase = 'lock'
    w.en['pos'] = [w.me['pos'][0], 0.0, w.me['pos'][2] + 1100.0]
    ctx = T.Ctx()
    for t in range(12):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        b._play(ctx, s)
    assert b.fight.kind == 'STRAFF' and [e for e in b.pending_events if e.get('why') == 'near'], b.fight.kind


def test_shot_after_shot_the_technique_stays():
    b, w, ev, d = fight((0, 0, 12000), ticks=400, level=10)
    assert len([e for e in ev if e['kind'] == 'shot']) >= 8, [e['kind'] for e in ev][-20:]
    assert not [e for e in ev if e['kind'] == 'technique_switch' and e['why'] != 'near'], [e for e in ev if e['kind'] == 'technique_switch']


def corner(open_way, level=10, d=541, ticks=200):
    """d apart, face to face, and only the ways for which open_way(angle off straight back) holds are open. -> distances by tick, events"""
    random.seed(1)
    w = T.World(enemy=(0, 0, d), rc=False)
    w.en['life'] = 10 ** 6
    b = T._toy_brain(w, level=level)
    b.moves_on = False
    off = lambda me: math.atan2(me.pos[0] - w.en['pos'][0], me.pos[2] - w.en['pos'][2])
    b._room = lambda me, ux, uz, far: open_way(math.degrees(MB.wrap(math.atan2(ux, uz) - off(me))))
    ctx, out, ev = T.Ctx(), [], []
    for t in range(ticks):
        w.secs -= t % 20 == 0
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        for c in b.perc.contacts.values() if t == 0 else ():
            c.first_seen -= 20
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
        out.append(math.dist(w.me['pos'], w.en['pos']))
    return out, ev


def test_nearer_than_his_muzzle_with_a_drop_behind_he_goes_aside():
    for side in (lambda a: 70 < a < 130, lambda a: -130 < a < -70):       # the two men of mpoeu_n02_1222: one open side each
        r, _ = corner(side)
        assert max(r[:60]) > 1100, [int(v) for v in r[:60:5]]


def test_a_beginner_leaves_it_too_once_nothing_hits():
    r, _ = corner(lambda a: abs(a) < 100, level=1)
    assert max(r) > 1100, [int(v) for v in r[::10]]


def test_no_way_at_all_is_told_once():
    r, ev = corner(lambda a: False)
    assert len([e for e in ev if e['kind'] == 'near_no_way']) == 1 and max(r[40:]) < 900, max(r)


def dead_gun(turned=0.0, ticks=200, lock_dir=None, since=0, act=None):
    """Locked on a man 2.1 m away, the magazine full, and no round leaves (the toy gun never fires). -> what the pad held, by tick, events"""
    random.seed(1)
    w = T.World(enemy=(0, 0, 2100), rc=False)
    w.en['life'] = 10 ** 6
    b = T._toy_brain(w, level=5)            # (no quick headshot: at 2.1 m he locks)
    b.moves_on = False
    b._weapon = lambda ctx, me: None
    b.weapon = (0x0A, 1, 121)
    b._gun = lambda ctx, me: 1
    ctx, pads, ev = T.Ctx(), [], []
    for t in range(ticks):
        w.secs -= t % 20 == 0
        if turned and b.fight and t >= since:
            w.me['yaw'] = turned                      # the soldier does not turn to the enemy, as after the climb on n21
            w.me['act'] = act or w.me['act']
        s = w.snap()
        s.me.lock_dir = lock_dir
        if lock_dir and b.fight:                      # the game's own lock
            s.me.held, s.me.aim_bits = s.me.held | 0x400, (0x500, 0x8000)
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        for c in b.perc.contacts.values() if t == 0 else ():
            c.first_seen -= 20
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
        pads.append((frozenset(held), math.hypot(*st) > 0.1))
    return pads, ev


def test_a_gun_that_gives_nothing_is_let_go_and_pressed_again():
    pads, ev = dead_gun()
    idle = [e for e in ev if e['kind'] == 'gun_idle']
    assert idle and idle[0]['square'] and idle[0]['mag'] == 1, [e['kind'] for e in ev]
    n = next(i for i, (h, _) in enumerate(pads) if 'square' in h)
    gone = next(i for i in range(n + MB.IDLE_MOST - 2, len(pads)) if not pads[i][0] & {'square', 'ltrigger'})
    assert any(m for _, m in pads[gone:gone + 12]) and any('square' in h for h, _ in pads[gone + 5:gone + 70]), pads[gone:gone + 70]


def test_a_lock_that_does_not_turn_him_is_given_up_too():
    pads, ev = dead_gun(turned=math.radians(30))
    idle = [e for e in ev if e['kind'] == 'gun_idle']
    assert idle and not idle[0]['square'] and 28 <= idle[0]['face'] <= 31, ([e['kind'] for e in ev], idle)


def test_a_lock_on_somebody_else_is_let_go_at_once():
    # TEST 22/12, a19_eu_us: the man went past him, the game's lock was elsewhere, 3 s with his back to him
    pads, ev = dead_gun(turned=math.pi, lock_dir=(0.0, 0.0, -1.0), since=20, ticks=60)
    n = next(i for i, e in enumerate(pads) if i >= 20 and 'ltrigger' not in e[0])
    assert [e for e in ev if e['kind'] == 'lock_astray'] and 20 + MB.LOCK_ASTRAY - 2 <= n <= 20 + MB.LOCK_ASTRAY + 1, (n, [e['kind'] for e in ev])
    assert not [e for e in ev if e['kind'] == 'gun_idle']
    for act in (0xB8, 0x3C):                                 # a18_rare: he hung in the other's throw
        ev = dead_gun(turned=math.pi, lock_dir=(0.0, 0.0, -1.0), since=20, ticks=60, act=act)[1]
        assert not [e for e in ev if e['kind'] == 'lock_astray'], hex(act)


def test_with_the_quick_headshot_the_head_from_1_5_m_on():
    kinds = lambda lv, d: [e['technique'] for e in fight((0, 0, d), level=lv, known=True, ticks=30)[2] if e['kind'] == 'fight']
    assert kinds(10, 2200)[0] == 'QHS' and kinds(10, 1300)[0] == 'STRAFF', (kinds(10, 2200), kinds(10, 1300))
    assert kinds(2, 2200)[0] in ('LOCKFIRE', 'STRAFF'), kinds(2, 2200)


def _presses(d, weapon=None, ticks=60, level=10, moves=True):
    """(the distances at which SQUARE was down, longest run of ticks) against a man who stands d away."""
    b, w, ev, _ = fight((0, 0, d), ticks=1, level=level)
    b.moves_on = moves
    if weapon:
        b._weapon = lambda ctx, me: None
        b.weapon = weapon
    ctx, run, most, at = T.Ctx(), 0, 0, []
    for t in range(ticks):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        h, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(h)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        run = run + 1 if 'square' in ctx.pad.held else 0
        most = max(most, run)
        at += [math.dist(w.me['pos'], w.en['pos'])] if run else []
    return at, most


def test_no_shot_beyond_the_reach_of_a_round():
    at, _ = _presses(38000, ticks=120)
    assert at and max(at) <= 32100, at[:3]                    # he came nearer first
    assert max(_presses(38000, weapon=(0x0E, 5, 20), ticks=120)[0]) > 36000      # the SVD reaches 80 m


def test_an_automatic_is_held_the_longer_the_nearer_he_stands():
    # (until 22/12 a tap lay over the hold: 2 ticks down, 2 up, 2 down)
    for d, most in ((4000, MB.HOLD_TICKS), (8000, MB.BURST_STILL), (20000, MB.ONE_ROUND)):
        n = _presses(d, ticks=120, moves=False)[1]
        assert most <= n <= most + 4, (d, n)
    # on the move: three rounds at any distance
    for d in (4000, 8000, 20000):
        assert MB.moves.THREE_ROUNDS <= _presses(d, ticks=120)[1] <= (MB.moves.MORE_ROUNDS if d < MB.moves.MORE_NEAR + 1500 else MB.moves.THREE_ROUNDS) + 2, d


def test_the_look_does_not_chase_a_rounds_kick():
    # RE: a round throws the view off for one tick, the next tick it is back
    b, w, ev, _ = fight((0, 0, 9000), ticks=1)
    ctx, mag, press, kicks, out = T.Ctx(), [30], None, 0, []
    b._gun = lambda ctx, me: mag[0]
    for t in range(60):
        s = w.snap()
        b.ticks += 1
        n = None if press is None else t - press
        if n is not None and n >= 3 and (n - 3) % 4 == 0:
            mag[0] -= 1
        kicked = n is not None and n >= 4 and (n - 4) % 4 == 0
        if kicked and b.fight and b.fight.phase == 'fire':
            a = math.radians(0.6)
            f = s.me.facing
            s.me.facing = (f[0] * math.cos(a) + f[2] * math.sin(a), f[1], f[2] * math.cos(a) - f[0] * math.sin(a))
        b.snap = s
        h, st = b._play(ctx, s)
        if kicked and b.fight and b.fight.phase == 'fire' and 'square' in h:
            out.append(st)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(h)))
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        if press is None and any(e['kind'] == 'shot' for e in b.pending_events):
            press = t
        b.pending_events = []
    # (one push is his own: a press goes before the view is quite there, and the first kick falls into the rest of that turn)
    assert len(out) >= 3 and sum(abs(x) > 0.05 or abs(y) > 0.05 for x, y in out) <= 1, out


def test_the_switch_that_keeps_him_at_the_eye():
    def phases(stay):
        b, w, ev, _ = fight((3000, 0, 9000), ticks=1)         # (a man the toy never lets die)
        b.moves_on = False
        b.stay_aims, ctx, out = stay, T.Ctx(), []
        for t in range(70):
            w.en['life'], w.en['act'] = 10 ** 6, 0x29
            s = w.snap()
            b.ticks += 1
            b.snap = s
            h, st = b._play(ctx, s)
            ctx.pad.release()
            ctx.pad.hold(*b.taps.apply(set(h)))
            ctx.pad.stick(*st)
            w.step(ctx.pad)
            if b.fight and (not out or out[-1] != b.fight.phase):
                out.append(b.fight.phase)
        return out
    plain, stays = phases(0), phases(2)
    assert plain[plain.index('fire') + 1] == 'release', plain         # Snake's QHS: the gun down after every press
    assert stays.count('fire') >= 2 and stays[stays.index('fire') + 1] in ('fpv', 'aim'), stays
