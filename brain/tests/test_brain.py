# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline tests of the brain's parts that do not need the game: the perception filter (no sight through walls, at
every level), the levels and AUTO, the first person look ramp, the stick map's learning.
  python3 -B -m pytest -q brain/tests     (or: python3 -B brain/tests/test_brain.py)"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from brain import levels as L                       # noqa: E402
from brain.control import StickMap                      # noqa: E402
from brain.geometry import TURN, wrap               # noqa: E402
from brain.perception import Perception             # noqa: E402


class FakeNav:
    """A wall: the plane x = 5000 between z -3000 .. 3000 blocks every line that crosses it."""
    def clear_many(self, segs, kind=0):
        out = []
        for a, b in segs:
            crosses = (a[0] - 5000) * (b[0] - 5000) < 0
            if crosses:
                t = (5000 - a[0]) / (b[0] - a[0])
                z = a[2] + t * (b[2] - a[2])
                out.append(not (-3000 <= z <= 3000))
            else:
                out.append(True)
        return out


class W:
    def __init__(self, slot, pid, pos, stance='stand', dead=False):
        self.slot, self.id, self.pos = slot, pid, pos
        self.feet = (pos[0], pos[1] - 1030, pos[2])
        self.head = (pos[0], self.feet[1] + 1450, pos[2])
        self.body = (pos[0], self.feet[1] + 800, pos[2])
        self.stance, self.dead, self.down, self.fpv = stance, dead, False, False
        self.facing = (1.0, 0.0, 0.0)
        self.life = 0 if dead else 100

    def chest(self):
        return self.body


class Room:
    surround_indicator = True


class Snap:
    def __init__(self, me, others, rule=0):
        self.me, self.works, self.rule, self.my_id = me, [me] + others, rule, me.id
        self.room = Room()
        self.psets = {}

    def is_enemy(self, pid):
        return pid != self.my_id

    def team_of(self, pid):
        return 0xFF

    def cam_forward(self):
        return (1.0, 0.0)          # looking along +X

    def cam_eye(self):
        return (self.me.pos[0] - 3000, self.me.pos[1] + 1500, self.me.pos[2])


def test_no_sight_through_wall_any_level():
    for lv in range(1, 11):
        sk = L.skill_at(lv)
        p = Perception(FakeNav(), random.Random(1))
        me = W(0, 0, (0, 1030, 0))
        behind = W(1, 1, (9000, 1030, 0))            # in view, in range, behind the wall
        p.update(1, Snap(me, [behind]), sk)
        assert not p.visible(), 'level %d saw through the wall' % lv
        open_ = W(1, 1, (9000, 1030, 6000))           # past the wall's end: a clear line
        p.update(2, Snap(me, [open_]), sk)
        assert [c.id for c in p.visible()] == [1], 'level %d did not see an enemy in the open' % lv


def test_out_of_view_not_seen_but_near_is():
    sk = L.skill_at(10)
    p = Perception(FakeNav(), random.Random(1))
    me = W(0, 0, (0, 1030, 0))
    back = W(1, 1, (-8000, 1030, 0))                 # behind the camera
    p.update(1, Snap(me, [back]), sk)
    assert not p.visible()
    near = W(1, 1, (-2000, 1030, 0))                 # behind, but 2,000 away: noticed
    p.update(2, Snap(me, [near]), sk)
    assert p.visible()


def test_sight_distance_by_level():
    me = W(0, 0, (0, 1030, 0))
    far = W(1, 1, (30000, 1030, 18500))
    seen = {}
    for lv in (1, 4, 10):
        p = Perception(FakeNav(), random.Random(1))
        p.update(1, Snap(me, [far]), L.skill_at(lv))
        seen[lv] = bool(p.visible())
    assert seen == {1: False, 4: True, 10: True}


def test_noise_is_rough_only():
    sk = L.skill_at(10)
    p = Perception(FakeNav(), random.Random(3))
    me = W(0, 0, (0, 1030, 0))
    e = W(1, 1, (9000, 1030, 0))                     # behind the wall
    p.update(1, Snap(me, [e]), sk)
    e2 = W(1, 1, (9000, 1030, 300))                  # moved 300 in a tick: 6,000 a second (running)
    p.update(2, Snap(me, [e2]), sk)
    c = p.contacts.get(1)
    assert c is not None and not c.seen and c.source == 'noise'
    assert c.pos != e2.pos and c.head is None


def test_reaction_ticks():
    sk = L.skill_at(1)
    p = Perception(FakeNav(), random.Random(1))
    me = W(0, 0, (0, 1030, 0))
    e = W(1, 1, (4000, 1030, 0))
    for t in range(1, 30):
        p.update(t, Snap(me, [e]), sk)
        if p.reacted(p.contacts[1], t, sk.react):
            break
    assert t - 1 == sk.react


def test_stick_map_learns_mirror_and_offset():
    m = StickMap()
    rng = random.Random(2)
    true_hand, true_off = -1.0, math.radians(25)
    fwd = (0.0, -1.0)
    for _ in range(40):
        a = rng.uniform(-math.pi, math.pi)
        stick = (math.sin(a), math.cos(a))
        w = m.predicted_world(stick[0], stick[1], fwd, true_hand)
        ang = math.atan2(w[0], w[1]) + true_off
        m.observe(stick, fwd, (math.sin(ang) * 190, math.cos(ang) * 190), 190)
    assert m.hand == true_hand
    assert abs(wrap(m.offset - true_off)) < math.radians(3)
    # and the stick it now gives moves the player where it wants
    want = (1.0, 0.0)
    sx, sy = m.stick_for(want, fwd)
    w = m.predicted_world(sx, sy, fwd, true_hand)
    ang = math.atan2(w[0], w[1]) + true_off
    assert abs(wrap(ang - math.atan2(*want))) < math.radians(3)


def test_levels_monotonic():
    prev = None
    for lv in range(1, 11):
        s = L.skill_at(lv)
        if prev:
            assert s.react <= prev.react and s.err <= prev.err and s.head >= prev.head and s.sees >= prev.sees
            assert s.pause <= prev.pause and s.decide > prev.decide and s.aggr >= prev.aggr and s.lead >= prev.lead
            assert s.react < prev.react and s.err < prev.err          # every step is felt: later to answer, wider beside the head
        prev = s


def test_auto_level_moves_toward_balance():
    lv = L.Level(5, auto=True, lo=1, hi=10, number=1)
    sec = 0.0
    k_real = 0
    # a real player who keeps killing the doll: the doll's level goes up
    for i in range(60):
        sec += 5
        k_real += 1
        lv.judge(sec, 1, 0xFF, 0, True, [(1, False, 0xFF, 0, k_real), (2, True, 0xFF, k_real, 0)])
    assert lv.st.level > 6.0, lv.st
    lv2 = L.Level(5, auto=True, lo=1, hi=10, number=1)
    sec = 0.0
    for i in range(60):
        sec += 5
        lv2.judge(sec, 1, 0xFF, 0, True, [(1, False, 0xFF, i, 0), (2, True, 0xFF, 0, i)])
    assert lv2.st.level < 5.0, lv2.st


def test_auto_level_never_changes_knowledge():
    # every level keeps the same filter: sight via the line test only (A1); only distance and field grow
    for lv in range(1, 11):
        s = L.skill_at(lv)
        assert s.field <= 48 and s.sees > 0


if __name__ == '__main__':
    n = 0
    for k, v in list(globals().items()):
        if k.startswith('test_'):
            v()
            n += 1
            print('ok', k)
    print('%d tests passed' % n)


def test_disc_tables_load():
    # the RE part's per-disc tables: MPO+ US equals the values the runs used; MPO classic loads with
    # its own offsets and constants
    from brain import game as G
    us = G.DiscTable('ULUS10290')
    assert us.source.endswith('ULUS10290.json')
    for k, v in G.DISCS['ULUS10290'].items():
        assert us.a[k] == v, k
    for k, v in G.DiscTable.US_WORK.items():
        assert us.wf[k] == v, k
    assert (us.guest_end_row, us.host_end_row, us.pause_actor) == (7, 8, 0x09A57640)
    assert us.act_fulton == (0xA8, 0xA9) and us.pset_count == 10 and us.mmo['phase'] == 0x30C
    eu = G.DiscTable('ULES00645')
    assert eu.classic and 'set22' not in eu.a and eu.pset_count == 16 and eu.mmo['phase'] == 0x404
    assert eu.wf['life'] == 0xBC0 and eu.wf['weapon'] == 0x1024 and eu.act_fulton == (0xBF, 0xC0)
    assert eu.guest_end_row == 6 and eu.host_end_row == 7 and eu.team_rules == (1, 3)
    lay = G.Layout('ULES00645')
    assert lay.room[0] + lay.room[1] == lay.pset_end
    for d in ('ULES01003', 'ULJM05261', 'ULUS10202', 'ULJM05193'):
        G.Layout(d)


def test_classic_menu_anchor_walks_the_rings():
    # RE session 10: MPO EU list actors by the rings: +0x04 = u32[stage_base] + stage_m04[stage], +0x14 = +0x48
    import struct as _s
    from brain import game as G2
    from brain.menus import MenuAnchor
    t = G2.DiscTable('ULES00645')
    mem = {}

    def put(a, v):
        for i, x in enumerate(_s.pack('<I', v)):
            mem[a + i] = x
    base = 0x08CA5F00
    put(t.a['stage_base'], base)
    name = b'ntmenu2\0'
    for i, x in enumerate(name):
        mem[t.a['stage_name'] + i] = x
    m04 = base + t.stage_m04['ntmenu2']
    head = t.a['rings'] + 0x90 * 3
    nodes = [0x09A00000, 0x09A01000, 0x09A02000]
    put(head, nodes[0])
    for i, n in enumerate(nodes):
        put(n, nodes[i + 1] if i + 1 < len(nodes) else head)
        put(n + 4, m04 if i == 1 else 0x08812345)
        put(n + 0x0C, 0x78000006)
        put(n + 0x14, m04 + 0x48 if i == 1 else 0)
        put(n + 0xA0, 2)

    class C:
        def read(self, a, n):
            return bytes(mem.get(a + i, 0) for i in range(n))

        def read_big(self, a, n):
            raise AssertionError('no heap scan for a known stage')
    an = MenuAnchor(t)
    assert an.ok and an.actors(C()) == [(nodes[1], 2)]
    assert not MenuAnchor(G2.DiscTable('ULUS10290')).ok          # MPO+: the harness's gate


def test_pointers_above_32_mb():
    # the SaveMGO plugin path on stock PPSSPP (custom maps from the server): the match manager at 0x0D786E40 (maps
    # agent final3/proofs/plugin); real RAM, not a mirror: accepted as is, and the heap scans then reach past it
    from brain import game as G
    assert G.is_ram(0x0D786E40) and G.is_ram(0x08800000) and G.is_ram(0x0FFFFFFC)
    assert not G.is_ram(0x087FFFFC) and not G.is_ram(0x10000000) and not G.is_ram(0x48800000)
    old = G._HEAP_HI[0]
    try:
        G.note_ptr(0x0D786E40)
        assert G.heap_hi() == 0x0E000000

        class Ctx:
            def read_big(self, a, n):
                if a + n > 0x0C000000:
                    raise ValueError('unmapped')
                return b'\0' * n
        assert len(G.read_heap(Ctx())) == 0x0C000000 - G.RAM_LO       # an instance whose RAM ends at 64 MB
    finally:
        G._HEAP_HI[0] = old


def test_decode_match_above_32_mb():
    # the same, through the whole decode: the match manager and the doll's work above 0x0A000000 are read
    import struct as S
    from brain import game as G
    old = G._HEAP_HI[0]
    try:
        L = G.Layout('ULUS10290')
        a, t = L.a, L.t
        mm_at, w_at = 0x0D786E40, 0x0D800000
        mm = bytearray(L.mm_size)
        mm[t.mmo['rule']] = 3
        ptrs = bytearray(max(64, a['work_pool'] - a['mm'] + 28))
        S.pack_into('<I', ptrs, 0, mm_at)
        clist = S.pack('<16I', w_at, *([0] * 15))
        room = bytes(a['set22'] - a['room'] + 0x40)
        reads = []

        def read(addr, n):
            reads.append(addr)
            return bytes(mm) if addr == mm_at else bytes(n)
        mem = dict(g1=b'n16\0' + bytes(12), mode=S.pack('<I', 2), myid=b'\0', room=room, ptrs=bytes(ptrs), clist=clist)
        s = L.decode(mem, read)
        assert s.mm_addr == mm_at and s.rule == 3, (hex(s.mm_addr), s.rule)
        assert len(s.works) == 1 and s.works[0].addr == w_at and mm_at in reads and w_at in reads
        assert G.heap_hi() == 0x0E000000
    finally:
        G._HEAP_HI[0] = old


def test_menu_anchor_scan_ext_fallback():
    # RE 12 (tools/re/addr list_actor.scan_ext): an unknown stage whose list actor lies above 0x0A000000 (a larger
    # RAM): `scan` finds nothing, `scan_ext` finds it; a read past the RAM's end stops the scan quietly
    import struct as _s
    from brain import game as G2
    from brain.menus import MenuAnchor
    t = G2.DiscTable('ULES00645')
    base = 0x08CA5F00
    actor = 0x0C100040
    m04 = 0x08812345
    small = {}

    def put(d, a, v):
        for i, x in enumerate(_s.pack('<I', v)):
            d[a + i] = x
    put(small, t.a['stage_base'], base)
    for i, x in enumerate(b'newstage\0'):
        small[t.a['stage_name'] + i] = x
    actor_bytes = bytearray(0xA4)
    _s.pack_into('<I', actor_bytes, 4, m04)
    _s.pack_into('<I', actor_bytes, 0x0C, 0x78000006)
    _s.pack_into('<I', actor_bytes, 0x14, m04 + 0x48)
    reads = []

    class C:
        def read(self, a, n):
            return bytes(small.get(a + i, 0) for i in range(n))

        def read_big(self, a, n):
            reads.append(a)
            if a >= 0x0E000000:
                raise ValueError('unmapped')
            out = bytearray(n)
            if a <= actor < a + n - 0xA4:
                out[actor - a:actor - a + 0xA4] = actor_bytes
            return bytes(out)
    an = MenuAnchor(t)
    got = an.m04(C(), 'newstage')
    assert got == m04 and an.offs['newstage'] == m04 - base, (got, an.offs)
    assert any(a >= 0x09C00000 for a in reads)
