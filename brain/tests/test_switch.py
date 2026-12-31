# SPDX-License-Identifier: GPL-2.0-or-later
"""A doll stays on its man (m31: seven changes of target in six seconds and no shot), and fires without pauses up close."""
import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import game as G, mpo_brain as MB    # noqa: E402
import test_play as T                          # noqa: E402


class Two(T.World):
    """A second enemy, as far as the first."""

    def __init__(self, enemy, other):
        super().__init__(enemy=enemy)
        self.en['life'] = 10 ** 6
        self.other = dict(pos=list(other), life=10 ** 6, act=0x29)

    def snap(self):
        s = super().snap()
        s.works.append(self._work(2, self.other))
        p = T.G.PSet.__new__(T.G.PSet)
        p.id, p.team, p.name, p.round, p.total = 2, 0, 'P2', (0,) * 40, (0,) * 40
        s.psets[2] = p
        return s


def fights(w, ticks=400, level=7, step=None):
    random.seed(2)
    ev, fired, who = [], [], []
    b = T._toy_brain(w, level=level, nav=T.FakeNav(w))
    ctx = T.Ctx()
    for t in range(ticks):
        w.secs -= t % 20 == 0
        if step:
            step(t, w)
        s = w.snap()
        b.ticks += 1
        b.snap = s
        held, st = b._play(ctx, s)
        held = b.taps.apply(set(held))
        fired.append('square' in held)
        who.append(b.fight.target.id if b.fight else None)
        ctx.pad.release()
        ctx.pad.hold(*held)
        ctx.pad.stick(*st)
        w.step(ctx.pad)
        ev += b.pending_events
        b.pending_events = []
    b.who = who
    return b, [e for e in ev if e['kind'] == 'fight'], [e for e in ev if e['kind'] == 'shot'], fired


def test_two_enemies_at_the_same_distance_are_not_swapped_all_the_time():
    def step(t, w):                                            # they pass each other, now one is nearer, now the other
        w.en['pos'][2] = 13000.0 + (400.0 if t // 5 % 2 else -400.0)
        w.other['pos'][2] = 13000.0 - (400.0 if t // 5 % 2 else -400.0)
    b, f, shots, fired = fights(Two((-2500.0, 0.0, 13000.0), (2500.0, 0.0, 13000.0)), step=step)
    turns = sum(a['target'] != c['target'] for a, c in zip(f, f[1:]))
    assert turns <= 3 and len(shots) >= 5, (turns, len(shots), [e['target'] for e in f])


def test_a_much_nearer_enemy_is_taken():
    def step(t, w):
        if t == 60:
            w.other['pos'][:] = [w.me['pos'][0] + 500.0, 0.0, w.me['pos'][2] + 3000.0]
    b, f, shots, fired = fights(Two((0.0, 0.0, 14000.0), (9000.0, 0.0, -90000.0)), step=step)
    # (the toy's lock knows the first enemy only)
    # (whom he fights, by tick: the lock may take the nearer one without a new fight)
    t2 = b.who.index(2) if 2 in b.who else None
    assert t2 is not None and t2 < 100 and 1 not in b.who[t2:t2 + 60], (t2, b.who[60:160])


def test_near_the_trigger_stays_down():
    def share(z):
        w = T.World(enemy=(0, 0, z))
        w.en['life'] = 10 ** 6
        b, ev, fired = T._toy_brain(w, level=4, nav=T.FakeNav(w)), [], 0
        ctx = T.Ctx()
        for t in range(300):
            w.secs -= t % 20 == 0
            w.me['pos'][:] = [0.0, 0.0, 0.0]
            s = w.snap()
            b.ticks += 1
            b.snap = s
            held, st = b._play(ctx, s)
            if b.fight:
                b.fight.kind = 'LOCKFIRE'
            held = b.taps.apply(set(held))
            fired += 'square' in held
            ctx.pad.release()
            ctx.pad.hold(*held)
            w.step(ctx.pad)
        return fired / 300
    # (level 4: three tenths of its pauses stay near, too, and 12 ticks of reaction)
    assert share(1500) > 0.55 and share(12000) < 0.45, (share(1500), share(12000))


class Options(T.Ctx):
    """The doll's save options and the room's bits, as the brain reads them."""

    def __init__(self, loop, original=False):
        super().__init__()
        self.loop, self.original, self.a = loop, original, G.us_table().a

    def read(self, a, n):
        u = lambda v: struct.pack('<I', v)
        return {self.a['gv']: u(0x09000000), 0x0900000C: u(0x400 if self.loop else 0),
                self.a['status'] + 0x10: u(0x6000 if self.original else 0x2000)}.get(a) or super().read(a, n)


def presses(b, slot):
    b.equip, out = None, []
    b._select(slot, 'test')
    b.weapon_tick = b.equip['read_from'] + 1              # the hand has been read
    for _ in range(40):
        b.ticks += 1
        if not b.equip or not b.equip['steps']:
            break
        held, _ = b._equip(None, None)
        out.append('+'.join(sorted(held)))
    return out


def test_the_quick_change_where_the_dolls_option_allows_it():
    b = T._toy_brain(T.World())
    b.loadout = [(0, 0x0A, 6, 30, 120), (1, 0x10, 2, 1, 2), (2, 0x05, 2, 6, 24), (3, 0, 0, 0, 0)]
    b.weapon = (0x0A, 30, 120)
    b._read_quick(Options(True))
    assert b.quick_loop
    one = ['circle'] * MB.QUICK_TAP + [''] * MB.QUICK_GAP
    assert presses(b, 1) == one                            # AK-47 -> RPG-7: one press
    b.weapon = (0x10, 0, 2)
    assert presses(b, 2) == one                            # RPG-7 -> SAA: one press
    b.weapon = (0x05, 6, 24)
    assert presses(b, 0) == one * 2                        # SAA -> empty hand -> AK-47
    b.weapon = (0x10, 1, 2)
    assert any('up' in p for p in presses(b, 0))           # three presses away: the wheel
    for ctx in (Options(False), Options(True, original=True)):
        b._read_quick(ctx)
        b.weapon = (0x0A, 30, 120)
        assert not b.quick_loop and any('right' in p for p in presses(b, 1))
