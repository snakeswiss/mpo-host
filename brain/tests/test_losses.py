# SPDX-License-Identifier: GPL-2.0-or-later
"""The count of soldiers lost in Real Combat is decided within the round of the death (the audit of 21/12, L5)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

import test_play as T                          # noqa: E402


def end_of_round(fultons_after_death, ticks=220):
    """Two fultons counted before; a death 20 ticks before the round ends; the next round's counters start at 0."""
    w = T.World(enemy=(90000, 0, 90000), rc=True)
    b = T._toy_brain(w)
    ctx, ev = T.Ctx(), []
    for t in range(ticks):
        if t == 20:
            w.me['life'], w.me['act'] = 0, 0x44
        s = w.snap()
        rd = [0] * 40
        rd[37] = (2 + (fultons_after_death if t > 30 else 0)) << 8 if t < 60 else 0
        s.psets[0].round = tuple(rd)
        s.room.phase = 2 if t < 40 else 4 if t < 60 else 2
        b.ticks += 1
        b._play(ctx, s)
        ev += b.pending_events
        b.pending_events = []
    return b, [e['kind'] for e in ev]


def test_a_loss_at_the_end_of_a_round_is_decided_before_the_counters_start_again():
    b, kinds = end_of_round(0)
    assert b.pending_loss == 1 and 'loss_pending' in kinds
    b, kinds = end_of_round(1)
    assert b.pending_loss == 0 and 'fulton_counted' in kinds and 'loss_pending' not in kinds


def test_the_sky_over_a_living_soldier_per_game():
    from brain import mpo_brain as MB
    for disc, takes in (('ULUS10290', (31000.0,)), ('ULES00645', (31000.0, 21000.0))):
        b = MB.MpoBrain(level=7, seed=1, disc=disc)
        w = T.World()
        b.nav = T.FakeNav(w)
        for h in (3000.0, 19000.0, 21000.0, 31000.0):
            b.nav.ceiling = lambda p, h=h: h
            assert b._roof_alive(w.snap().me) == (h not in takes), (disc, h)


def test_the_white_flag_goes_by_the_soldiers_the_game_counts():
    import struct
    for flags, want in (((0x900, 0x100, 0x100, 0), False), ((0x900, 0x300, 0x100, 0), False), ((0x900, 0x300, 0x300, 0), True)):
        w = T.World(enemy=(90000, 0, 90000), rc=True)
        b = T._toy_brain(w)
        b.unit_size, b.pending_loss = 2, 1             # by the unit's size alone it would raise it at the first loss
        ctx = T.Ctx()
        gv = 0x09300000

        def read(a, n, flags=flags):
            if a == b.layout.a['gv']:
                return struct.pack('<I', gv)[:n]
            if a == gv + b.layout.t.squad_gv:
                return b''.join(bytes(8) + struct.pack('<I', f) + bytes(0x14) for f in flags)[:n]
            return bytes(n)
        ctx.read = read
        got = []
        for t in range(30):
            if t % 5 == 0:
                w.secs -= 1
            s = w.snap()
            b.ticks += 1
            b.snap = s
            b._play(ctx, s)
            got += [e['kind'] for e in b.pending_events]
            b.pending_events = []
        assert ('white_flag_start' in got) == want, (flags, got)


def test_the_soldiers_left_on_mpo_classic():
    # the same list at another place and with other values: 0x1 a member, 0x2 lost, 0x8 in play
    import struct
    from brain import mpo_brain as MB
    gv = 0x09300000
    for disc in ('ULUS10202', 'ULES00645', 'ULJM05193'):
        b = MB.MpoBrain(level=7, seed=1, disc=disc)
        for flags, want in (((9, 1, 1, 1), 4), ((9, 3, 1, 1), 3), ((9, 3, 3, 3), 1), ((9, 3, 0, 0), 1), ((0, 0, 0, 0), None)):
            ctx = T.Ctx()

            def read(a, n, flags=flags):
                if a == b.layout.a['gv']:
                    return struct.pack('<I', gv)[:n]
                if a == gv + 0x7100:
                    return b''.join(bytes(8) + struct.pack('<I', f) + bytes(0x14) for f in flags)[:n]
                return bytes(n)
            ctx.read = read
            assert b._soldiers_left(ctx) == want, (disc, flags)
        assert not b.layout.t.member_change              # (the list does not give classic a member change)
