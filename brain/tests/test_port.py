# SPDX-License-Identifier: GPL-2.0-or-later
"""A host whose game refuses its network (P519) ends its run and says why (hostnet/natstatus.py, NET 21/12)."""
import os
import struct
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from hostnet import natstatus as N             # noqa: E402
import test_play as T                          # noqa: E402

BASE, REC = 0x09000000, 0x09100000


def connect(status, host=True, ticks=200, at=100, disc='ULUS10290'):
    """`status`: what the game's test gives from tick `at` on."""
    w = T.World()
    b = T._toy_brain(w)
    b.host, b.disc = host, disc
    b.script = types.SimpleNamespace(gate_state=None, gated=[1], on_tick=lambda *a: None)
    b._script_done = lambda: False                     # the menus are at work
    ctx = T.Ctx()

    def read(a, n):
        if a == b.layout.t.a['stage_base']:
            return struct.pack('<I', BASE)[:n]
        if a == BASE + N.RECORD[disc]:
            return struct.pack('<I', REC if b.ticks >= 20 else 0)[:n]
        if a == REC + N.STATUS_AT:
            return struct.pack('<H', status if b.ticks >= at else 0)[:n]
        return bytes(n)
    ctx.read = read

    def snap(mem, r):
        s = w.snap()
        s.stage, s.mode, s.works, s.me = 'ntmenu2', 0, [], None
        return s
    b.layout.decode = snap
    for _ in range(ticks):
        b._on_tick(ctx, {})
    return b


def test_a_refused_network_ends_the_hosts_run():
    b = connect(0xB3)
    assert b.exit_code == 11 and 'P519' in b.exit_req and 'closed' in b.exit_req and b.done(T.Ctx())
    assert [e['kind'] for e in b.events if e['kind'].startswith('port_')] == ['port_test', 'port_refused']


def test_an_open_port_or_no_result_yet_goes_on():
    for st in (0x90, 0x10, 0x190, 0):
        b = connect(st, ticks=400)
        assert b.exit_req is None, hex(st)


def test_a_doll_is_not_asked():
    assert connect(0xB3, host=False).exit_req is None
