# SPDX-License-Identifier: GPL-2.0-or-later
"""Items (brain/items.py) and what a doll may see of a hidden enemy (perception._hidden), on the toy world.
  python3 -B -m pytest brain/tests/test_items.py"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G                     # noqa: E402
from brain import items as I                    # noqa: E402
import test_play as T                           # noqa: E402


def inst(flags, k, counter):
    b = bytearray(0x2C)
    struct.pack_into('<I', b, 0, flags)
    b[0x10] = k
    struct.pack_into('<I', b, 0x1C, counter)
    return bytes(b)


class Game:
    """The wheel as measured: CIRCLE with a direction, then CIRCLE released, takes that slot's item, or puts it
    away when it is the one in hand; `deaf`: the wheel does nothing."""

    def __init__(self, slots, deaf=False):
        self.slots, self.hand, self.deaf, self.sel = slots, 0, deaf, None

    def raw(self):
        return b''.join(inst(1, k, c) if k else inst(2, 0x0A, 30) for k, c in self.slots)

    def pad(self, held):
        for i, d in enumerate(('up', 'right', 'down', 'left')):
            if 'circle' in held and d in held:
                self.sel = i
        if 'circle' not in held and self.sel is not None:
            k, self.sel = self.slots[self.sel][0], None
            if k and not self.deaf:
                self.hand = 0 if self.hand == k else k


def play(slots, ticks, enemy=(9000, 0, 0), wall=True, edit=None, deaf=False, level=7):
    w = T.World(enemy=enemy, wall=wall, rc=False)
    b = T._toy_brain(w, level=level)
    if wall:
        b.nav = T.FakeNav(w)
        b.perc.nav = b.nav
    g = Game(slots, deaf)
    ctx = T.Ctx()
    ev = []
    for t in range(ticks):
        s = w.snap()
        for x in s.works:
            x.item, x.stealth = 0, False
        s.me.item = g.hand
        b.items.read(g.raw())
        b.ticks += 1
        b.snap = s
        if edit:
            edit(t, b, s, w)
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        g.pad(held)
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    return b, g, ev


def test_the_work_carries_the_item_in_hand():
    t = G.DiscTable('ULUS10290')
    raw = bytearray(t.work_size)
    struct.pack_into('<I', raw, 0xEAC, 20 << 8)
    struct.pack_into('<I', raw, 0xBC0, 0x00200000)
    w = G.Work(0, 0x09000000, bytes(raw), t)
    assert w.item == 20 and w.stealth is True
    for disc in ('ULES01003', 'ULJM05261'):
        te = G.DiscTable(disc)
        w = G.Work(0, 0x09000000, bytes(raw[:te.work_size]), te)
        assert w.item == 20 and w.stealth is True, disc


def test_mpo_classic_has_the_item_by_its_instance():
    for disc in ('ULUS10202', 'ULES00645', 'ULJM05193'):
        t = G.DiscTable(disc)
        raw = bytearray(t.work_size)
        struct.pack_into('<I', raw, t.wf['weapon'] + 4, 0x09300000)
        struct.pack_into('<I', raw, 0xB94, 0x00200000)
        w = G.Work(0, 0x09000000, bytes(raw), t)
        assert w.item is None and w.stealth is True

        class Ctx:
            def read(self, a, n):
                return bytes([10]) if (a, n) == (0x09300010, 1) else bytes(n)
        T.MB.MpoBrain._item_in_hand(Ctx(), w)
        assert w.item == 10, disc


def test_armour_is_worn_and_weapons_are_not_items():
    b, g, ev = play([(0, 0), (10, 100), (0, 0), (0, 0)], 80)
    assert b.items.have == [(1, 10, 100)] and g.hand == 10, (b.items.have, g.hand)
    assert [e['kind'] for e in ev if 'item' in e['kind']] == ['select_item', 'item_in_hand']


def test_a_wheel_that_does_nothing_is_given_up():
    b, g, ev = play([(0, 0), (10, 100), (0, 0), (0, 0)], 500, deaf=True)
    assert len([e for e in ev if e['kind'] == 'select_item']) == 3, ev


def test_no_wheel_with_an_enemy_in_sight():
    b, g, ev = play([(0, 0), (10, 100), (0, 0), (0, 0)], 50, enemy=(0, 0, 9000), wall=False,
                   edit=lambda t, b, s, w: w.en.update(life=10 ** 6))         # (he does not die in the first burst)
    assert not [e for e in ev if e['kind'] == 'select_item'], ev


def test_goggles_when_hit_by_nobody_in_sight_and_off_again():
    # (the enemy out of every sight distance: on 2 of 30 random walks the doll came round the wall and saw him)
    def hit(t, b, s, w):
        if t in (60, 61):
            w.me['life'] -= 10
    b, g, ev = play([(0, 0), (7, 100), (0, 0), (0, 0)], 150, edit=hit, enemy=(90000, 0, 90000))
    assert g.hand == 7, [e for e in ev if 'item' in e['kind']]
    b, g, ev = play([(0, 0), (7, 100), (0, 0), (0, 0)], 400, edit=hit, enemy=(90000, 0, 90000))
    assert g.hand == 0                                        # the battery drains: put away
    b, g, ev = play([(0, 0), (7, 4), (0, 0), (0, 0)], 150, edit=hit, enemy=(90000, 0, 90000))
    assert g.hand == 0                                        # nearly empty: left alone


def test_a_hidden_enemy_is_not_seen():
    def look(**kw):
        me_item = kw.pop('me_item', 0)

        def edit(t, b, s, w):
            for k, v in kw.items():
                setattr(s.works[1], k, v)
            b.items.have = []
            s.me.item = me_item
        b, g, ev = play([(0, 0)] * 4, 60, enemy=(0, 0, 9000), wall=False, edit=edit)
        return any(e['kind'] == 'first_sight' for e in ev)
    assert look()
    assert not look(stealth=True)
    assert look(stealth=True, me_item=I.THERMAL)              # through thermal goggles
    assert not look(act=I.ACT_BOX)                            # a box standing still


def test_a_player_seen_getting_into_the_box_stays_seen():
    def edit(t, b, s, w):
        if t > 30:
            s.works[1].act = I.ACT_BOX
    b, g, ev = play([(0, 0)] * 4, 60, enemy=(0, 0, 9000), wall=False, edit=edit)
    assert b.perc.contacts[1].seen


def test_a_noise_tells_a_sector_and_a_ring_never_the_height():
    # RE 21/12: 9 degree sectors, 5 m rings up to 20 m, "further" beyond, 70 m at most
    import math
    import random
    from brain import perception as P

    class W:
        id, act, life = 1, 6, 200

        def __init__(self, pos):
            self.pos = pos
    me = W((0.0, 1000.0, 0.0))
    p = P.Perception(None, random.Random(4))
    for d, want in ((3000, 2500), (12000, 12500), (19000, 17500), (22000, P.NOISE_FAR), (55000, P.NOISE_FAR)):
        for k in range(200):
            p.contacts.clear()
            p._heard(k, W((0.0, 6000.0, float(d))), 'noise', me)
            c = p.contacts[1].pos
            assert abs(math.hypot(c[0], c[2]) - want) < 1 and c[1] == 1000.0, (d, c)
            assert abs(math.degrees(math.atan2(c[0], c[2]))) <= 4.51


def test_a_grenade_goes_toward_a_noise_of_the_second_ring():
    from brain import perception as P
    w = T.World(enemy=(0, 0, 8000), wall=False, rc=False)
    b = T._toy_brain(w, level=10)
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x15, 2, 15, 0), (2, 0, 0, 0, 0), (3, 0, 0, 0, 0)]
    b.rng.random = lambda: 0.0
    s = w.snap()
    b.ticks, b.snap = 100, s
    b.perc._heard(100, s.works[1], 'noise', s.me)
    assert b._maybe_grenade(s, s.me, b.level.skill(1)) is not None
    x, y, z = b.gren['place']
    assert b.gren['dist'] <= 6300 and abs(x) < 600 and z > 6000, b.gren['place']
    assert b.perc.contacts[1].pos[2] > 7000 and P.NOISE_RING == 5000.0      # what it knows of him is unchanged


def test_the_noise_list_gives_arcs_without_a_name():
    import random
    from brain import perception as P

    def entry(level, flags, pos, owner=5):
        return struct.pack('<III4x3f4x', level, flags, owner, *pos)
    lst = [entry(11, 1, (0.0, 4000.0, 30000.0)), entry(1, 1, (0.0, 0.0, 3000.0)), entry(76, 0x10, (0.0, 0.0, 3000.0)),
           entry(11, 0x8, (0.0, 0.0, 0.0)), entry(76, 1, (8000.0, 0.0, 0.0)), entry(11, 1, (-65000.0, 0.0, 0.0))]
    raw = b''.join(lst) + bytes(0x20 * (12 - len(lst)))

    class Ctx:
        def read(self, a, n):
            return struct.pack('<I', 0x09000000) if a == P.NOISE_LIST['ULUS10290'] else raw[a - 0x09000000:][:n]
    got = P.read_noises(Ctx(), 'ULUS10290')
    assert [lv for lv, p in got] == [11, 1, 76, 11]
    w = T.World(enemy=(90000, 0, 90000), wall=False, rc=False)
    s = w.snap()
    p = P.Perception(T.FakeNav(w), random.Random(2))
    sk = T.MB.Level(7).skill(None)
    p.update(1, s, sk, got)
    c = sorted(p.contacts.values(), key=lambda c: c.pos[0])
    assert [x.id < 0 for x in c] == [True, True] and len(c) == 2        # the step 30 m off and the shot 8 m off
    assert abs(c[0].pos[2] - P.NOISE_FAR) < 200 and c[0].pos[1] == s.me.pos[1]
    assert 7000 < c[1].pos[0] < 7600
    p.update(3, s, sk, [(11, (1000.0, 0.0, 30000.0))])                  # the same side: the same contact
    assert len(p.contacts) == 2


def _shot_at(noises, radar=True, before=None, after=(), enemy=(0.0, 0.0, -40000.0), facing=(0.0, 0.0, 1.0)):
    """A hit from behind (the camera looks along +Z), the noise list of that tick; what the doll then knows."""
    import random
    from brain import perception as P
    w = T.World(enemy=enemy, wall=False, rc=False)
    p = P.Perception(T.FakeNav(w), random.Random(2))
    sk = T.MB.Level(7).skill(None)

    def snap():
        s = w.snap()
        s.room.surround_indicator = radar
        s.works[1].facing = facing
        return s
    p.update(1, snap(), sk, before if before is not None or noises is None else [])
    w.me['life'] -= 50
    p.update(2, snap(), sk, noises)
    for i, n in enumerate(after):
        p.update(3 + i, snap(), sk, n)
    return p


def test_a_hit_is_known_by_the_shots_noise_only():
    from brain import perception as P
    shot = (76, (0.0, 3000.0, -40000.0))
    for now, before, after in (([shot], None, []), ([], [shot], []), ([], None, [[], [], [shot]])):
        p = _shot_at(now, before=before, after=after)
        c, = p.contacts.values()
        assert c.id < 0 and c.source == 'hit' and abs(-c.pos[2] - P.NOISE_FAR) < 200 and c.pos[1] < 1500, vars(p)
    c, = _shot_at([(10, (0.0, 0.0, -9000.0))]).contacts.values()                # silenced, near: its 5 m ring
    assert c.source == 'hit' and 7300 < -c.pos[2] < 7600
    assert not _shot_at([]).contacts                                              # beyond 70 m, or no noise: nothing
    assert not _shot_at([shot], radar=False).contacts                             # no radar: only the life lost
    # the impact beside the doll tells nothing when the shot is on the radar too
    c, = _shot_at([(51, (3000.0, 0.0, 0.0)), shot]).contacts.values()
    assert c.source == 'hit' and c.pos[2] < 0


def test_without_the_noise_list_the_shooter_stands_in_for_it():
    c, = _shot_at(None).contacts.values()
    assert c.source == 'hit' and c.pos[2] < 0
    assert not _shot_at(None, radar=False).contacts
    assert not _shot_at(None, enemy=(0.0, 0.0, -80000.0)).contacts               # 80 m: beyond the radar
    assert not _shot_at(None, facing=(0.0, 0.0, -1.0)).contacts                  # he looks away: it was not him


def test_camouflage_only_near_somebody_it_knows_of():
    def far(d):
        def edit(t, b, s, w):
            b.perc._heard(b.ticks, type('W', (), dict(id=1, pos=(0.0, 0.0, float(d))))(), 'noise', s.me)
            b.perc.contacts[1].pos = (0.0, 1000.0, float(d))
        b, g, ev = play([(0, 0), (20, 80), (0, 0), (0, 0)], 60, enemy=(90000, 0, 90000), edit=edit)
        return g.hand
    assert far(15000) == 20 and far(40000) == 0
