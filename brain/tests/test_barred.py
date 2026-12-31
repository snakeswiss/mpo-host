# SPDX-License-Identifier: GPL-2.0-or-later
"""Weapons and items the room prohibits (WEAPON / ITEM LIMITS): their slots count as empty (RE 21/12)."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G                    # noqa: E402
import test_play as T                          # noqa: E402


def inst(kind, k, count):
    r = bytearray(0x2C)
    r[0], r[0x10] = kind, k
    struct.pack_into('<I', r, 0x14, 90)
    struct.pack_into('<I', r, 0x1C, count)
    return bytes(r)


HOLD = inst(2, 0x0A, 30) + inst(2, 0x05, 6) + inst(1, 10, 100) + inst(1, 20, 80)


def look(weapons, items, disc_count=None):
    w = T.World(enemy=(90000, 0, 90000))
    b = T._toy_brain(w)
    t = b.layout.t.barred
    s = w.snap()
    s.me.holder = 0
    ht = b.layout.t.holder
    mem = {t['weapon_count']: struct.pack('<I', len(weapons) if disc_count is None else disc_count),
           t['item_count']: struct.pack('<I', len(items)), t['weapons']: struct.pack('<%dI' % len(weapons), *weapons),
           t['items']: struct.pack('<%dI' % len(items), *items),
           b.layout.a['holders'] + ht['instances_ptr']: struct.pack('<I', 0x09100000), 0x09100000: HOLD}
    ctx = T.Ctx()
    ctx.read = lambda a, n: (mem.get(a, b'') + bytes(n))[:n]
    b.weapon_tick = -999
    b.ticks = 50
    b._weapon(ctx, s.me)
    return b


def test_a_prohibited_gun_is_not_chosen():
    b = look([0x0A], [20])
    assert [x[1] for x in b.loadout] == [0, 0x05, 0, 0] and [i for _, i, _ in b.items.have] == [10], (b.loadout, b.items.have)
    assert [e for e in b.pending_events if e['kind'] == 'barred'][0]['weapons'] == [0x0A]
    b.weapon = (0, 0, 0)
    b.after_extract = 0
    s = T.World().snap()
    b._equip(s, s.me)
    assert b.equip and b.equip['want'] == 0x05          # the first allowed gun, not the first slot


def test_no_limit_or_no_list_changes_nothing():
    for b in (look([], []), look([1, 2], [], disc_count=0x8000)):
        assert [x[1] for x in b.loadout][:2] == [0x0A, 0x05] and len(b.items.have) == 2


def test_every_disc_has_its_lists():
    for d in ('ULUS10290', 'ULES01003', 'ULJM05261', 'ULUS10202', 'ULES00645', 'ULJM05193'):
        assert set(G.DiscTable(d).barred) == {'weapons', 'weapon_count', 'items', 'item_count'}, d
