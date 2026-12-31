# SPDX-License-Identifier: GPL-2.0-or-later
"""A doll knows of somebody else's trap only once it has seen it (brain/trapview.py)."""
import os
import struct
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import trapview as TV               # noqa: E402
import test_play as T                          # noqa: E402

ENTRY, MGR = 0x09700000, 0x09710000


class Chain:
    """The game's manager chain: a player's entry, then the four trap managers; `lay` puts a record down."""

    def __init__(self, disc='ULUS10290'):
        self.m = {}
        kinds = (6, 1, 2, 3, 4, 5)
        self.put(TV.CHAIN[disc], ENTRY)
        for i, k in enumerate(kinds):
            self.put(ENTRY + 0x10 * i, k, 0, MGR + 0x2000 * i, ENTRY + 0x10 * (i + 1) if i < len(kinds) - 1 else 0)
        self.at = {k: MGR + 0x2000 * i + 0xA0 for i, k in enumerate(kinds)}

    def put(self, a, *v):
        for i, x in enumerate(v):
            self.m[a + 4 * i] = struct.pack('<I', x) if isinstance(x, int) else struct.pack('<f', x)

    def lay(self, kind, i, p, used=1):
        _, size, place, use, _ = TV.KINDS[kind]
        self.put(self.at[kind] + i * size + place, *[float(v) for v in p])
        self.put(self.at[kind] + i * size + use, used)

    def read(self, a, n):
        return b''.join(self.m.get(a + i, bytes(4)) for i in range(0, n, 4))[:n]


def doll(wall=False):
    w = T.World(enemy=(90000, 0, 90000), wall=wall)
    b = T._toy_brain(w, nav=T.FakeNav(w))
    b.nav.dir = 'x'
    c = Chain()

    def look(ticks=10):
        out = []
        for _ in range(ticks):
            b.ticks += 1
            s = w.snap()
            out += b.traps.view.look(c, s, s.me, b.traps.own)
        return out
    return w, b, c, look


def wp(*pts):
    return [types.SimpleNamespace(p=p) for p in pts]


def test_seen_only_on_the_screen_near_and_in_a_clear_line():
    w, b, c, look = doll()
    c.lay(2, 0, (0, 0, 8000))                      # in front, 8 m: seen
    c.lay(3, 1, (0, 0, -5000))                     # behind the camera
    c.lay(4, 2, (0, 0, 20000))                     # too far to make out
    c.lay(5, 3, (0, 0, 5000), used=0)              # not in use
    assert look() == [('claymore', (0.0, 0.0, 8000.0))] and look() == []
    assert [at for at, _ in b.traps.view.keep_off()] == [(0.0, 0.0, 8000.0)]
    w, b, c, look = doll(wall=True)
    w.wall_half = 1e9
    w.me['yaw'] = 0.0
    c.lay(2, 0, (6000, 0, 9000))                   # behind the wall
    assert look() == []


def test_gone_only_when_it_looks_there_again():
    w, b, c, look = doll()
    c.lay(2, 0, (0, 0, 8000))
    look()
    c.lay(2, 0, (0, 0, 8000), used=0)
    w.me['pos'][2] = -20000.0                      # far away: it does not know that it went off
    look()
    assert b.traps.view.seen
    w.me['pos'][2] = 0.0
    look()
    assert not b.traps.view.seen


def test_a_path_keeps_off_a_seen_trap_but_not_on_the_way_to_an_objective():
    w, b, c, look = doll()
    c.lay(5, 0, (0, 0, 8000))
    look()
    me = w.snap().me
    way = wp((0, 0, 0), (0, 0, 15000))
    assert b.traps.crossed(me, way, 'roam') == (0.0, 0.0, 8000.0) and b.traps.crossed(me, way, 'hunt 3')
    assert b.traps.crossed(me, way, 'capture') is None and b.traps.crossed(me, way, 'program order') is None
    assert b.traps.crossed(me, wp((0, 0, 0), (6000, 0, 8000), (0, 0, 15000)), 'roam') is None


def test_its_own_claymore_is_no_news_and_other_discs_read_their_managers():
    w, b, c, look = doll()
    b.traps.own = [((0.0, 0.0, 8000.0), 1)]
    c.lay(2, 0, (100, 0, 8100))
    assert look() == [] and not b.traps.view.seen
    b.disc = 'ULES00645'
    v = TV.TrapView(b)
    for a, m in zip(TV.MANAGERS['ULES00645'], (1, 2, 3, 4)):
        c.put(a, MGR + 0x10000 * m)
    assert v._find(c) == {k: MGR + 0x10000 * m + 0xC0 for k, m in zip((2, 3, 4, 5), (1, 2, 3, 4))}


def test_no_chain_no_harm():
    w, b, c, look = doll()
    c.m.clear()
    assert look(400) == []
