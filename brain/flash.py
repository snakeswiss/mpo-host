# SPDX-License-Identifier: GPL-2.0-or-later
"""A stun grenade's flash: the doll is as blind as a player before a white screen (COVERAGE H).

The game lays a white over the picture, opacity 128 falling to 0 in a straight line: 24 s when the blast is within 45 degrees of
the soldier's heading, 2 s from any other side, weaker from 10 m on, nothing beyond 30 m (RE 22/12).
 The game decides by distance and facing itself: the doll reads the opacity of its own screen and nothing
else. How much a player makes out through it is a GUESS: nothing down to half the opacity, from there on farther and farther."""
import json
import os
import re
import struct

from . import game as G

BLIND = 64.0                    # opacity: from here up nothing is made out
SEES = 60000.0                  # what a player makes out with no white left (the level's own distance holds, too)
# the function that finds the fade actor, from its second word (an emulator may patch the first): lui + lw make the pointer's place
FIND = re.compile(re.escape(struct.pack('<I', 0xAFB00000)) + b'(..)' + re.escape(b'\x10\x3c') + b'(..)' + re.escape(b'\x03\x8e') +
                  re.escape(struct.pack('<4I', 0xAFBF0008, 0x10600027, 0xAFB10004, 0x00041602)), re.S)
_TAB, _FOUND = {}, {}


def find_word(buf):
    m = FIND.search(buf)
    return (struct.unpack('<H', m.group(1))[0] << 16) + struct.unpack('<h', m.group(2))[0] if m else None


def _table(disc):
    if disc not in _TAB:
        p = os.path.join(G.ADDR_DIR, disc + '.json')
        t = (json.load(open(p)) if os.path.exists(p) else {}).get('flash') or {}
        x = t.get('fade_ptr')
        _TAB[disc] = (int(x, 16) if x else None, {k: int(v, 16) for k, v in (t.get('fade_ptr_stage') or {}).items()}, bool(t))
    return _TAB[disc]


def pointer_at(ctx, t, disc, stage):
    """The address of the word that points to the fade actor, or None."""
    fixed, by_stage, known = _table(disc)
    if fixed or not known:
        return fixed
    if t.classic or not t.a.get('stage_base') or not stage:
        return None
    base = struct.unpack('<I', ctx.read(t.a['stage_base'], 4))[0]
    if not G.is_ram(base):
        return None
    off = by_stage.get(stage)
    if off is None:
        if (disc, stage) not in _FOUND:
            w = find_word(G.read_heap(ctx))
            _FOUND[disc, stage] = w - base if w is not None and G.is_ram(w) else None
        off = _FOUND[disc, stage]
    return base + off if off is not None else None


def white(ctx, t, disc, stage):
    """The opacity (0..128) of a white over the picture now; 0 = none (or a fade of another colour, or not to be read)."""
    try:
        at = pointer_at(ctx, t, disc, stage)
        p = struct.unpack('<I', ctx.read(at, 4))[0] if at else 0
        if not G.is_ram(p):
            return 0.0
        r, g, b, op = struct.unpack('<4f', ctx.read(p + 0x44, 16))
        left = struct.unpack('<i', ctx.read(p + 0x64, 4))[0]
        if min(r, g, b) < 200 or max(r, g, b) > 256 or not 0 < op <= 256 or not 0 < left < 2000:
            return 0.0
        return min(128.0, op)
    except Exception:  # noqa: BLE001 (a read across a stage change)
        return 0.0


def sees(opacity):
    """How far somebody is made out through the white: None = no limit, 0 = nobody at all."""
    if opacity <= 0:
        return None
    return SEES * max(0.0, 1.0 - opacity / BLIND)
