# SPDX-License-Identifier: GPL-2.0-or-later
"""The own soldier's status bits (loading, ready), what the aim does with them, and the record of a shot's way."""
import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import status                       # noqa: E402
import test_play as T                          # noqa: E402

US = 'ULUS10290'


class Bits(T.Ctx):
    """The toy game's status bits: `bits` is set by the test each tick."""

    def __init__(self):
        super().__init__()
        self.bits = set()

    def read(self, a, n):
        at = status._addr(US) + 0x1C
        if a == at and n == 48:
            f = [0] * 12
            for i in self.bits:
                f[i >> 5] |= 1 << (i & 31)
            return struct.pack('<12I', *f)
        return super().read(a, n)


def test_the_bits_as_the_game_keeps_them():
    c = Bits()
    c.bits = {status.READY}
    o = status.read(c, US)
    assert (o.loading, o.ready) == (False, True)
    c.bits = {status.LOADING}
    o = status.read(c, US)
    assert (o.loading, o.ready) == (True, False)


def fight(bits, d=9000, level=10, ticks=120, hits=(), vx=0.0, most=None, moves=False):
    """bits(tick, first person) -> the status bits; hits: ticks at which he loses life."""
    w = T.World(enemy=(0, 0, d), rc=False)
    w.en['life'], w.me['life'] = 10 ** 6, 190
    b = T._toy_brain(w, level=level)
    b.moves_on = moves                       # (off: the stance of the levels 1 to 3, one aim after the other)
    b._weapon = lambda ctx, me: None
    b.weapon, b.loadout = (0x0A, 30, 60), [(0, 0x0A, 6, 30, 60), (1, 0, 0, 0, 0), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    ctx, ev, pads, since = Bits(), [], [], 0
    for t in range(ticks):
        w.secs -= t % 20 == 0
        w.me['life'] -= 2 * (t in hits)
        w.en['pos'][0] += vx
        s = w.snap()
        since = since + 1 if s.me.fpv else 0
        ctx.bits = bits(t, since)
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        ctx.pad.release()
        ctx.pad.hold(*b.taps.apply(set(held)))
        ctx.pad.stick(*st)
        pads.append(set(ctx.pad.held))
        w.step(ctx.pad)
        ev += [dict(e, t=t) for e in b.pending_events]
        b.pending_events = []
        if most and sum(e['kind'] == 'shot' for e in ev) >= most:
            break
    return b, ev, pads


def kinds(ev, k):
    return [e for e in ev if e['kind'] == k]


def test_the_aimed_shot_waits_until_the_gun_is_ready():
    _, ev, _ = fight(lambda t, fpv: {status.READY}, most=1)
    quick = kinds(ev, 'shot')[0]['t']
    # the gun comes up only 9 ticks after the view
    _, ev, pads = fight(lambda t, fpv: {status.READY} if t < 2 or fpv >= 9 else set(), most=1)
    late = kinds(ev, 'shot')[0]['t']
    assert quick < late <= quick + 9, (quick, late)
    # never ready: not for ever
    _, ev, _ = fight(lambda t, fpv: {status.READY} if t < 2 else set(), most=1)
    assert quick + 10 <= kinds(ev, 'shot')[0]['t'] <= quick + 14


def test_the_game_says_how_long_a_loading_takes():
    _, ev, pads = fight(lambda t, fpv: {status.READY} if t < 2 or t > 45 else {status.LOADING}, most=1)
    t = kinds(ev, 'shot')[0]['t']
    assert 45 < t <= 50 and not any('square' in p for p in pads[2:45])
    assert not kinds(ev, 'aim_timeout')


def under_fire(life, hits, left, level=10, seed=None):
    """hits: (ticks before those he has had time to feel, LIFE taken), left: the turn left (units); whether he leaves the aim, and what he said about it."""
    b, _, _ = fight(lambda t, fpv: set(), level=level, ticks=1)
    if seed is not None:
        b.rng = random.Random(seed)
    b.snap.me.life, b.hit_log, b.pending_events = life, [(b.ticks - b.level.skill(None).react - t, n) for t, n in hits], []
    f = type('F', (), dict(phase='aim', left=left, locked=False, kind='QHS'))()
    c = type('C', (), dict(id=1, seen_head=(0, 1600, 9000), pos=(0, 0, 9000)))()
    return b._break_off(b.snap.me, b.level.skill(None), f, c, 9000.0), kinds(b.pending_events, 'hit_in_aim'), f


def test_hit_in_the_aim_he_finishes_when_there_is_time_for_it():
    burst = [(8, 33), (0, 33)]                                  # an automatic: 33 LIFE every 8 ticks
    out, e, _ = under_fire(184, burst, (900.0, 0.0))            # six more hits, 48 ticks: he finishes
    assert not out and e[0]['left'] == 48 and e[0]['then'] == 'goes on'
    out, e, f = under_fire(30, burst, (3000.0, 900.0))          # the next one kills him, the head is far off
    assert out and e[0]['left'] == 8 and f.kind == 'STRAFF'
    out, e, _ = under_fire(30, burst, (20.0, 20.0))             # nearly on the head: the shot comes first
    assert not out
    assert under_fire(30, burst[1:], (3000.0, 900.0))[1] == []  # one hit alone tells no rhythm


def test_a_beginner_judges_it_badly():
    n = {lv: sum(under_fire(60, [(8, 33), (0, 33)], (3000.0, 900.0), lv, s)[0] for s in range(12)) for lv in (1, 10)}
    assert n[10] in (0, 12) and 1 <= n[1] <= 11, n


def test_hits_in_play_reach_the_decision():
    b, ev, _ = fight(lambda t, fpv: {status.READY} if t < 2 else set(), hits=tuple(range(3, 60, 6)), ticks=30)
    h = kinds(ev, 'hit_in_aim')
    assert h and h[0]['gap'] == 6 and h[0]['loss'] == 2 and h[0]['then'] == 'goes on', h


def test_the_record_of_a_shot_says_on_which_side_the_bullet_passed():
    _, ev, _ = fight(lambda t, fpv: {status.READY}, ticks=60)
    tr = kinds(ev, 'shot_track')[0]
    assert tr['rows'][0][0] == 1 and all(abs(r[1]) <= 110 and abs(r[2]) <= 110 for r in tr['rows'][2:6]), tr
    # he creeps across at 0.9 m/s, one tick 45: the view stays on his head from the round's leaving to the last one; + is ahead
    b, ev, _ = fight(lambda t, fpv: {status.READY}, ticks=70, vx=45.0)
    tr = kinds(ev, 'shot_track')[0]
    assert tr['across'] > 600 and tr['rows'][0][1] > 100 and all(abs(r[1]) <= 95 for r in tr['rows'][2:]), tr


def test_the_hand_that_throws_faster():
    import struct
    from brain import game as G, status

    def factor(disc, perks, grade, word):
        t = G.DiscTable(disc)
        rec, work = 0x09500000, 0x09000000

        class Ctx:
            def read(self, a, n):
                if a == work + status._place(status.GRADES, t):
                    return struct.pack('<I', rec)
                return {rec + 0x3C: struct.pack('<I', perks), rec + 0x47: bytes([grade])}.get(a, bytes(n))[:n]

        class Me:
            addr = work
        Me.t = t
        return round(status.throw_factor(Ctx(), Me, word), 2)
    assert factor('ULUS10290', 0, 2, 0x2000) == 1.0 and factor('ULUS10290', 0x800, 3, 0x2000) == 1.2
    assert factor('ULUS10290', 0x800, 4, 0x2000) == 1.8 and factor('ULES01003', 0, 5, 0x2000) == 1.5
    assert factor('ULUS10290', 0, 5, 0x6000) == 1.0                                       # an ORIGINAL room
    assert factor('ULES00645', 0x800, 5, 0x2000) == 1.2 and factor('ULUS10202', 0, 5, 0x2000) == 1.0      # MPO classic: the perk only


def test_the_first_round_waits_for_the_arms_on_one_who_stands_far_off():
    from brain import mpo_brain as MB
    swings = lambda until: lambda t, fpv: {status.READY, status.SWING} if t < until else {status.READY}
    first = lambda **k: kinds(fight(most=1, **k)[1], 'shot')[0]
    quick, late = first(bits=lambda t, fpv: {status.READY}), first(bits=swings(40))
    assert quick['t'] < 30 and not quick['barrel'] and 40 <= late['t'] <= 42 and not late['barrel'] and late['swung'] > 5, (quick['t'], late['t'])
    # never at rest: 46 ticks and no more, and then the aim allows for the barrel
    never = first(bits=swings(10 ** 6), ticks=200)
    assert quick['t'] + 40 <= never['t'] <= quick['t'] + 52 and never['barrel'] and never['swing']
    # a weak doll does not know it
    b = fight(swings(40), level=2, ticks=1)[0]
    f = type('F', (), dict(pt=0))()
    c = type('C', (), dict(down=False, vel=(0.0, 0.0, 0.0), pos=(0.0, 1030.0, 9000.0), facing=(0.0, 0.0, 1.0)))()
    b.ticks, b.hit_tick = 100, -99
    assert b.own.swing and not b._arms_swing(b.snap.me, b.level.skill(None), f, c, 9000.0)
    # near, or hit: at once
    b = fight(swings(40), level=10, ticks=1)[0]
    b.ticks, b.hit_tick, f.pt, f.swung = 100, -99, 95, 0
    sk = b.level.skill(None)
    assert b._arms_swing(b.snap.me, sk, f, c, 9000.0) and not b._arms_swing(b.snap.me, sk, f, c, MB.HOLD_NEAR - 1)
    c.facing = (0.0, 0.0, -1.0)                              # he looks this way: at once, but not from afar
    assert not b._arms_swing(b.snap.me, sk, f, c, 9000.0) and b._arms_swing(b.snap.me, sk, f, c, 13000.0)
    c.facing = (0.0, 0.0, 1.0)
    c.vel = (2000.0, 0.0, 0.0)                               # he runs: at once
    assert not b._arms_swing(b.snap.me, sk, f, c, 9000.0)
    c.vel, b.hit_tick = (0.0, 0.0, 0.0), 90
    assert not b._arms_swing(b.snap.me, sk, f, c, 9000.0)


def test_the_trigger_stays_down_as_long_as_it_pays():
    from brain import mpo_brain as MB
    b = fight(lambda t, fpv: {status.READY}, level=8, ticks=1)[0]
    f = type('F', (), dict(pt=50))()
    b.ticks, b.hit_tick = 60, -99
    sk, weak = b.level.skill(None), MB.Level(3).skill(None)
    assert [b._hold_for(sk, f, d) for d in (3000, 8000, 15000)] == [MB.HOLD_TICKS, MB.BURST_STILL, MB.ONE_ROUND]
    assert b._hold_for(weak, f, 3000) == MB.BURST_TICKS
    b.hit_tick = 55
    assert [b._hold_for(sk, f, d) for d in (3000, 8000)] == [MB.HOLD_TICKS, MB.BURST_TICKS]


def test_an_empty_gun_is_raised_before_square_loads_it():
    from brain import mpo_brain as MB
    b = fight(lambda t, fpv: {status.READY}, ticks=1)[0]
    b.fight, b.ready_seen, b.weapon, b.taps.q = None, True, (0x0A, 0, 60), {}
    me, l_n, square = b.snap.me, 0, []
    for t in range(80):
        b.ticks += 1
        b.own = status.Own(False, l_n >= 5)                    # up 5 ticks after L
        me.act = MB.ACT_GUN_BLOW if t < 10 else 0x29            # (still in a blow at first)
        b._reload(me)
        held = b.taps.apply(set())
        if 'square' in held:
            square.append((t, 'ltrigger' in held, b.own.ready))
        l_n = l_n + 1 if 'ltrigger' in held else 0
    assert square and all(l and up for _, l, up in square[:1]) and 15 <= square[0][0] <= 17, square
    assert len({t // 10 for t, _, _ in square}) <= 3, square      # not again and again


def test_every_aim_works_out_its_own_place_beside_the_head():
    # m44: the second and third press of a fight went by the first one's offset, whatever the arms and the distance were by then
    old = T.MB.MpoBrain._muzzle_off
    T.MB.MpoBrain._muzzle_off = lambda self, eye, p: (-80.0, 80.0, 0.0) if self._barrel() else (0.0, 0.0, 0.0)
    try:
        ev = fight(lambda t, fpv: {status.READY} if t < 15 else {status.READY, status.SWING}, ticks=300, d=5000)[1]
    finally:
        T.MB.MpoBrain._muzzle_off = old
    shots = kinds(ev, 'shot')
    assert len(shots) >= 2 and shots[0]['beside'] == 0 and all(e['beside'] == 80 and e['swung'] == 0 for e in shots[1:]), [(e['t'], e['beside'], e['swung']) for e in shots]


def test_a_hosting_doll_answers_later():
    # the host's machine keeps everybody's LIFE: 3 to 4 ticks for him in every duel (RE 22/12)
    from brain import mpo_brain as MB
    first = {}
    for host, late in ((False, MB.HOST_LATE), (True, 0), (True, MB.HOST_LATE)):
        w = T.World(enemy=(0, 0, 9000), rc=False)
        b, ctx = T._toy_brain(w, level=8), T.Ctx()
        assert b.host_late == MB.HOST_LATE == 3
        b.host, b.host_late = host, late
        for t in range(40):
            s = w.snap()
            b.ticks += 1
            b.snap = s
            b._play(ctx, s)
            if b.fight:
                break
        first[host, late] = t
    assert first[True, 0] == first[False, 3] and first[True, 3] == first[True, 0] + 3, first


def test_a_lower_level_holds_the_aim_longer_before_it_presses():
    from brain import levels as L
    first = {}
    for lv in (6, 8, 10):
        sk = L._ROWS[lv]
        on = kinds(fight(lambda t, fpv: {status.READY}, level=lv, d=5000, most=1)[1], 'shot')[0]['t']
        keep, sk.steady = sk.steady, 0
        try:
            first[lv] = on - kinds(fight(lambda t, fpv: {status.READY}, level=lv, d=5000, most=1)[1], 'shot')[0]['t']
        finally:
            sk.steady = keep
    assert [first[lv] for lv in (6, 8, 10)] == [5, 2, 0], first
    prev = None
    for lv in range(1, 11):
        assert prev is None or L.skill_at(lv).steady < prev
        prev = L.skill_at(lv).steady
