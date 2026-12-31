# SPDX-License-Identifier: GPL-2.0-or-later
"""The traps lying about that a doll may know of (MEMORY_MAP 22.3, RE 21/12 [MPO+ US: RUN, one host alone; the other
discs by the same code]).

Every machine holds every placed trap, seen or not. A player only knows the ones he put down and the ones he saw. So a
record of somebody else is used only once it was on the doll's screen, with a clear line, within SEES of it (a claymore is
30 cm high [a choice, no measure of what a player makes out]); then it is remembered until the doll looks there again and
finds it gone. Whose it is does not matter: a team mate's magazine catches the doll as well."""
import math
import struct

from .geometry import dist, dist2d

CHAIN = {'ULUS10290': 0x089C319C, 'ULES01003': 0x089C9A1C, 'ULJM05261': 0x089C385C}
MANAGERS = {'ULUS10202': (0x08A53D70, 0x08A53D58, 0x08A53D60, 0x08A53D5C),
            'ULES00645': (0x08A48C80, 0x08A48C68, 0x08A48C70, 0x08A48C6C),
            'ULJM05193': (0x08A53E30, 0x08A53E18, 0x08A53E20, 0x08A53E1C)}
# kind: (name, record size, place, in use, how far a path keeps off)
KINDS = {2: ('claymore', 0xA0, 0x40, 0x98, 2500.0), 3: ('TNT', 0x70, 0x40, 0x58, 2500.0),
         4: ('GA-KO', 0x70, 0x40, 0x5C, 2000.0), 5: ('magazine', 0x40, 0x10, 0x30, 1800.0)}
RECORDS = 16
SEES = 12000.0
FORGET = 2400                    # ticks: two minutes after it was last seen


def ram(p):
    return 0x08800000 <= p < 0x10000000


class TrapView:
    def __init__(self, brain):
        self.b = brain
        self.reset()

    def reset(self):
        self.managers, self.tried = None, -999
        self.seen = {}                    # (kind, record) -> dict(at, tick, kind)

    def _find(self, ctx):
        """{kind: the first record's address} of this stage's four trap managers."""
        u32 = lambda a: struct.unpack('<I', ctx.read(a, 4))[0]
        if self.b.disc in MANAGERS:
            got = {k: u32(a) + 0xC0 for k, a in zip((2, 3, 4, 5), MANAGERS[self.b.disc]) if ram(u32(a))}
            return got
        head = CHAIN.get(self.b.disc)
        if not head:
            return {}
        out, e = {}, u32(head)
        for _ in range(64):
            if not ram(e):
                break
            kind, _, m, nxt = struct.unpack('<4I', ctx.read(e, 16))
            if kind & 0xFF in KINDS and ram(m):
                out[kind & 0xFF] = m + 0xA0
            e = nxt
        return out

    def records(self, ctx):
        """{(kind, record): place} of every trap in the match: for `look` only."""
        if not self.managers:
            if self.b.ticks - self.tried < 200:
                return {}
            self.tried = self.b.ticks
            self.managers = self._find(ctx)
        out = {}
        for k, a in self.managers.items():
            _, size, place, used, _ = KINDS[k]
            raw = ctx.read(a, RECORDS * size)
            for i in range(RECORDS):
                p = struct.unpack_from('<3f', raw, i * size + place)
                if struct.unpack_from('<I', raw, i * size + used)[0] and all(math.isfinite(v) and abs(v) < 1e6 for v in p) \
                        and any(abs(v) > 1.0 for v in p):
                    out[k, i] = p
        return out

    def look(self, ctx, snap, me, own=()):
        """Twice a second: what of them the screen shows. Returns the traps seen for the first time."""
        b = self.b
        if b.ticks % 10 or me.dead or not b.nav or not b.nav.dir:
            return []
        try:
            recs = self.records(ctx)
        except Exception:  # noqa: BLE001 (a read across a stage change)
            self.managers = None
            return []
        eye = b.perc.eye(me)
        near = [(k, p) for k, p in recs.items() if dist(eye, p) <= SEES and b.perc.in_view(snap, me, p, 27.75)]
        gone = [k for k, s in self.seen.items() if (k not in recs or dist(recs[k], s['at']) > 300)
                and dist(eye, s['at']) <= SEES and b.perc.in_view(snap, me, s['at'], 27.75)]
        ask = [(eye, (p[0], p[1] + 200, p[2])) for _, p in near] + \
            [(eye, (self.seen[k]['at'][0], self.seen[k]['at'][1] + 200, self.seen[k]['at'][2])) for k in gone]
        clear = b.nav.clear_many(ask) if ask else []
        for k, ok in zip(gone, clear[len(near):]):
            if ok:
                del self.seen[k]                     # it looks there, and the thing is not there any more
        new = []
        for (k, p), ok in zip(near, clear):
            if not ok or any(dist2d(p, at) < 1000 for at, _t in own):
                continue
            if k not in self.seen or dist(self.seen[k]['at'], p) > 300:
                new.append((KINDS[k[0]][0], p))
            self.seen[k] = dict(at=p, tick=b.ticks, kind=k[0])
        for k in [k for k, s in self.seen.items() if b.ticks - s['tick'] > FORGET]:
            del self.seen[k]
        return new

    def keep_off(self):
        """[(place, how far to keep off)] of the traps it knows of."""
        return [(s['at'], KINDS[s['kind']][4]) for s in self.seen.values()]
