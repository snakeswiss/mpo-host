# SPDX-License-Identifier: GPL-2.0-or-later
"""Nobody is seen through a smoke cloud (brain/smoke.py)."""
import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G                    # noqa: E402
from brain import perception as P              # noqa: E402
from brain import smoke as S                   # noqa: E402
import test_play as T                          # noqa: E402

LIST = 0x09200000


def memory(t, stage_base=0x09000000, clouds=()):
    at = {'MPO': S.list_at(None, t, t.disc, 'n02') if t.classic else None}.get(t.game)
    raw = bytearray(0x40 + 8 * 0x20)
    for i, (c, r, life) in enumerate(clouds):
        struct.pack_into('<5f4xi', raw, 0x40 + 0x20 * i, *c, 0.0, r, life)

    class Ctx:
        def read(self, a, n):
            if a == at or a == stage_base + 0x1046D4:
                return struct.pack('<I', LIST)[:n]
            if a == t.a.get('stage_base'):
                return struct.pack('<I', stage_base)[:n]
            return (bytes(raw[a - LIST:]) + bytes(n))[:n] if LIST <= a < LIST + len(raw) else bytes(n)
    return Ctx()


def test_the_clouds_in_the_air():
    c = [((0.0, 1000.0, 5000.0), 2500.0, 200), ((1.0, 1.0, 1.0), 2500.0, 0), ((9.0, 9.0, 9.0), 0.0, 50)]
    us, eu = G.DiscTable('ULUS10290'), G.DiscTable('ULES00645')
    assert S.read(memory(us, clouds=c), us, 'ULUS10290', 'n02kai') == [((0.0, 1000.0, 5000.0), 2500.0, 200)]
    assert S.read(memory(us, clouds=c), us, 'ULUS10290', 'n05kai') == []             # nothing to find it by in this memory
    assert S._FOUND['ULUS10290', 'n05kai'] is None
    assert S.read(memory(eu, clouds=c), eu, 'ULES00645', 'n05') == [((0.0, 1000.0, 5000.0), 2500.0, 200)]


def test_the_word_is_found_by_the_code_of_an_unknown_map():
    code = bytes.fromhex('e0ffbd270c00b3af1109023c219880000800b2afffff03241000bfaf0400b1af0000b0afd486428c11004010'
                         '2190a00021804000218800005800028e')
    want = (0x0911 << 16) + 0x86D4 - 0x10000
    assert S.find_word(bytes(64) + code + bytes(64)) == want
    patched = bytes.fromhex('00000068') + code[4:0x38] + bytes.fromhex('00000068')
    assert S.find_word(bytes(64) + patched) == want
    assert S.find_word(bytes(256)) is None


def test_across():
    cl = [((0.0, 1000.0, 5000.0), 2000.0, 900)]
    assert S.across(cl, (0.0, 1500.0, 0.0), (0.0, 1500.0, 9000.0))
    assert not S.across(cl, (0.0, 1500.0, 0.0), (0.0, 1500.0, 2500.0))               # he stands before it
    assert not S.across(cl, (4000.0, 1500.0, 0.0), (4000.0, 1500.0, 9000.0))
    assert S.across(cl, (0.0, 1000.0, 5000.0), (0.0, 1000.0, 5000.0))                # inside it
    assert not S.across([], (0, 0, 0), (1, 1, 1))
    late = [((0.0, 1000.0, 5000.0), 2000.0, S.SEES_OUT)]          # its last second: out of it he sees, through it from outside not
    assert not S.across(late, (0.0, 1500.0, 5000.0), (0.0, 1500.0, 9000.0))
    assert S.across(late, (0.0, 1500.0, 0.0), (0.0, 1500.0, 9000.0)) and S.across(late, (0.0, 1500.0, 0.0), (0.0, 1500.0, 5000.0))


def test_an_enemy_behind_smoke_is_not_seen_until_it_clears():
    w = T.World(enemy=(0, 0, 9000))
    p = P.Perception(T.FakeNav(w), random.Random(1))
    sk = T.MB.Level(10).skill(None)
    for t in range(1, 5):
        p.update(t, w.snap(), sk, [], [((0.0, 1000.0, 5000.0), 2000.0, 900)])
    assert not p.visible()
    p.update(5, w.snap(), sk, [], [])
    assert [c.id for c in p.visible()] == [1]


def test_the_brain_plays_on_when_a_cloud_appears(monkeypatch):
    # (from efbcdd3 to the next morning the first cloud in a match raised an error here: three values a cloud, two taken)
    w = T.World(enemy=(0, 0, 9000), rc=False)
    b = T._toy_brain(w, level=8)
    air = []
    monkeypatch.setattr(S, 'read', lambda *a: list(air))
    ctx, ev = T.Ctx(), []
    for t in range(40):
        if t == 12:
            air.append(((0.0, 1000.0, 5000.0), 4500.0, 1000))
        s = w.snap()
        b.ticks += 1
        b.snap = s
        b._play(ctx, s)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    e = [e for e in ev if e['kind'] == 'smoke']
    assert e and e[0]['clouds'] == [[0, 1000, 5000, 4500, 1000]], [x['kind'] for x in ev]
    assert not b.perc.visible()
