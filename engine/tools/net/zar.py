#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
"""Stage _zar reader. File = u32 raw size + zlib stream. Raw blob = u32 count, then per member:
name (NUL-terminated), pad to 4, u32 size, pad to 16, data[size], one NUL byte.
(Offsets absolute in the raw blob; measured on ULUS10290 ntmenu2, all 6 members chain exactly.)
   python3 zar.py <_zar> [outdir]      list (and extract) members"""
import os
import struct
import sys
import zlib


def unpack_raw(raw):
    count = struct.unpack_from('<I', raw, 0)[0]
    o = 4
    out = []
    for _ in range(count):
        e = raw.index(b'\0', o)
        name = raw[o:e].decode('latin1')
        o = (e + 1 + 3) & ~3
        size = struct.unpack_from('<I', raw, o)[0]
        o = (o + 4 + 15) & ~15
        out.append((name, raw[o:o + size]))
        o += size + 1
    return out


def unpack(path):
    d = open(path, 'rb').read()
    raw_size = struct.unpack_from('<I', d, 0)[0]
    raw = zlib.decompress(d[4:])
    assert len(raw) == raw_size, (len(raw), raw_size)
    return unpack_raw(raw)


def main():
    members = unpack(sys.argv[1])
    outdir = sys.argv[2] if len(sys.argv) > 2 else None
    for name, data in members:
        print('%-14s %8d' % (name, len(data)))
        if outdir:
            os.makedirs(outdir, exist_ok=True)
            open(os.path.join(outdir, name), 'wb').write(data)


if __name__ == '__main__':
    main()
