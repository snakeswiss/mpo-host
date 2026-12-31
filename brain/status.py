# SPDX-License-Identifier: GPL-2.0-or-later
"""What the game itself says the doll's own soldier is doing: loading, ready to fire.

The status bits of a player: char_rec + 0x70 x slot + 0x1C, id n = word n >> 5, bit n & 31 (RE).
0x27 a loading runs; 0x52 on a ladder; 0x2A ready to fire: gun raised, nothing loading, no shot running.
 A player
sees both on his own soldier."""
import json
import os
import struct

from . import game as G

LOADING, READY, SWING, LADDER = 0x27, 0x2A, 0x2D, 0x52        # SWING: the arms still swing from a round
EDGE = (0x5C, 0x5D, 0x5F, 0x60, 0x61)      # hanging at an edge
# the combat step, u8 at the own work + this: 1 held low, 3 raised, 5 firing, 6 loading, 7 the gun's way is blocked by a wall right in
# front (what 7 means is RE's inference from two runs); the soldier's grades: u8 at [work + rec] + 0x40 + class, 6 = knife
# MPO+ (False), MPO US and JP (True), MPO EU by its disc: every load and store counted on the three classic discs
STEP = {True: 0xE41, False: 0xE71, 'ULES00645': 0xE51}
GRADES = {True: 0x1018, False: 0x1060, 'ULES00645': 0x1030}
BLOCKED = 7
_AT = {}


def _addr(disc):
    if disc not in _AT:
        p = os.path.join(G.ADDR_DIR, disc + '.json')
        t = json.load(open(p)) if os.path.exists(p) else {}
        a = (t.get('globals') or {}).get('char_rec')
        _AT[disc] = int(a, 16) if a else None
    return _AT[disc]


class Own:
    __slots__ = ('loading', 'ready', 'ladder', 'swing', 'edge')

    def __init__(self, loading, ready, ladder=False, swing=False, edge=None):
        self.loading, self.ready, self.ladder, self.swing = loading, ready, ladder, swing
        self.edge = edge                 # hang.py: (hangs, cannot come up here, is being caught, pulls himself up, has let go), None = not read


def _place(table, t):
    return table.get(getattr(t, 'disc', None), table[bool(t.classic)])


def step(ctx, me):
    """The own combat step, or None."""
    try:
        return ctx.read(me.addr + _place(STEP, me.t), 1)[0]
    except Exception:  # noqa: BLE001
        return None


def knife(ctx, me):
    """The grade of the knife class (CQC), 0..5 = C, B, A, S, S+, SS; None when it cannot be read."""
    try:
        p = struct.unpack('<I', ctx.read(me.addr + _place(GRADES, me.t), 4))[0]
        g = ctx.read(p + 0x46, 1)[0] if G.is_ram(p) else 255
        return g if g <= 5 else None
    except Exception:  # noqa: BLE001
        return None


QUARTERBACK, FAST_THROW = 0x800, 4


def throw_factor(ctx, me, status_word=None):
    """How much faster than the measured throw (grade A, no such perk) his grenades fly: x 1.2 with the perk Quarterback, x 1.5 on MPO+ with a
    throw grade of S+ or SS while the room's status word says 0x2000 of 0x6000."""
    try:
        p = struct.unpack('<I', ctx.read(me.addr + _place(GRADES, me.t), 4))[0]
        if not G.is_ram(p):
            return 1.0
        f = 1.2 if struct.unpack('<I', ctx.read(p + 0x3C, 4))[0] & QUARTERBACK else 1.0
        if not me.t.classic and status_word is not None and status_word & 0x6000 == 0x2000 and FAST_THROW <= ctx.read(p + 0x47, 1)[0] <= 5:
            f *= 1.5
        return f
    except Exception:  # noqa: BLE001
        return 1.0


def read(ctx, disc, slot=0):
    """Own(...), or None when it cannot be read."""
    at = _addr(disc)
    if not at:
        return None
    try:
        f = struct.unpack('<12I', ctx.read(at + 0x70 * slot + 0x1C, 48))
    except Exception:  # noqa: BLE001 (a read across a stage change)
        return None

    def on(n):
        return bool(f[n >> 5] >> (n & 31) & 1)
    return Own(on(LOADING), on(READY), on(LADDER), on(SWING), tuple(on(i) for i in EDGE))
