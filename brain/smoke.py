# SPDX-License-Identifier: GPL-2.0-or-later
"""Smoke clouds: a doll sees nobody through one, as a player does not (COVERAGE H).

The game keeps 8 clouds of 0x20 bytes at a list + 0x40: centre, +0x10 radius, +0x18 ticks left (0 or less: free); its own
lock-on refuses a target when a cloud lies across the line.
 MPO classic: one address per disc. MPO+: a word in the stage module, by the table for the maps on hand, else looked
up once by the start of the test function."""
import math
import re
import struct

from . import game as G

_EU = {'n01': 0x100504, 'n02': 0x104184, 'n03': 0x100C84, 'n05': 0xFF93C, 'n06': 0x1016D4, 'n09': 0xFF38C, 'n12': 0x1011E4,
       'n13': 0xFF9A4, 'n14': 0xFF09C, 'n18': 0x101094}
_EU.update({k + 'kai': v for k, v in _EU.items()}, n43=0x104184, n21=0xFDA3C, n22=0xFD8EC, n23=0xFD90C, n24=0xFD2CC,
           n25=0xFE47C)
STAGE_WORD = {'ULUS10290': dict(n01kai=0x100A70, n02kai=0x1046D4), 'ULJM05261': dict(n01kai=0x1009E0, n02kai=0x104644),
              'ULES01003': _EU}
# the test function from + 0x04 to + 0x37 (an emulator may have patched its first word and a jump target after that): the
# lui's half word at + 0x08 and the lw's at + 0x24 make the word's address
TEST_RE = re.compile(re.escape(bytes.fromhex('0c00b3af')) + b'(..)' +
                     re.escape(bytes.fromhex('023c219880000800b2afffff03241000bfaf0400b1af0000b0af')) + b'(..)' +
                     re.escape(bytes.fromhex('428c110040102190a0002180400021880000')), re.S)
CLASSIC_WORD = {'ULUS10202': 0x08AFB7B0, 'ULES00645': 0x08B05AC0, 'ULJM05193': 0x08AFB870}
CLOUDS, SIZE, MOST = 8, 0x20, 30000.0
# Radius 4,500 from the first tick to the last, life 1,100, 15 less every tick. From outside 10 to 23 % of the picture's contrast show
# through it from 0.6 to 2.6 s and 40 % at 3.5 s; from inside 81 to 86 % at a life of 290 to 215 (no picture from inside earlier):
#  who stands in one sees out from here on
SEES_OUT = 300


def find_word(buf):
    m = TEST_RE.search(buf)
    if not m:
        return None
    return (struct.unpack('<H', m.group(1))[0] << 16) + struct.unpack('<h', m.group(2))[0]


_FOUND = {}                      # (disc, stage) -> offset from the stage's base as looked up, None = not there


def list_at(ctx, t, disc, stage):
    """The address of the word that points to the list, or None."""
    if disc in CLASSIC_WORD:
        return CLASSIC_WORD[disc]
    if not t.a.get('stage_base') or t.classic or not stage:
        return None
    base = struct.unpack('<I', ctx.read(t.a['stage_base'], 4))[0]
    if not G.is_ram(base):
        return None
    off = STAGE_WORD.get(disc, {}).get(stage)
    if off is None:
        if (disc, stage) not in _FOUND:
            w = find_word(G.read_heap(ctx))
            _FOUND[disc, stage] = w - base if w is not None and G.is_ram(w) else None
        off = _FOUND[disc, stage]
    return base + off if off is not None else None


def read(ctx, t, disc, stage):
    """[(centre, radius, life)] of the clouds in the air."""
    try:
        at = list_at(ctx, t, disc, stage)
        p = struct.unpack('<I', ctx.read(at, 4))[0] if at else 0
        if not G.is_ram(p):
            return []
        b = ctx.read(p + 0x40, CLOUDS * SIZE)
        out = []
        for i in range(CLOUDS):
            x, y, z, _, r = struct.unpack_from('<5f', b, SIZE * i)
            life = struct.unpack_from('<i', b, SIZE * i + 0x18)[0]
            if 0 < life < 100000 and 0 < r < MOST and all(math.isfinite(v) and abs(v) < 1e6 for v in (x, y, z)):
                out.append(((x, y, z), r, life))
        return out
    except Exception:  # noqa: BLE001 (a read across a stage change)
        return []


def across(clouds, a, b):
    """Whether a cloud lies across the line from the eye a to b, or around one of its ends: around the eye only until SEES_OUT."""
    for c, r, life in clouds:
        if life <= SEES_OUT and math.dist(c, a) < r:
            continue
        d = [b[i] - a[i] for i in range(3)]
        n = sum(v * v for v in d)
        k = max(0.0, min(1.0, sum((c[i] - a[i]) * d[i] for i in range(3)) / n)) if n else 0.0
        if math.dist(c, [a[i] + k * d[i] for i in range(3)]) < r:
            return True
    return False
