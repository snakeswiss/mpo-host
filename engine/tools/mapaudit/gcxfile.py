#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
"""Reader and writer for the MPO+ stage script (scenerio.gcx). Format

    python3 -I tools/mapaudit/gcxfile.py check <scenerio.gcx>...   parse, re-encode, compare
    python3 -I tools/mapaudit/gcxfile.py dump  <scenerio.gcx>      statements of every proc

File: u32 stamp, u32 proc table ended by 0xFFFFFFFF, header of 5 u32 (offsets from the header:
script section, string offsets, string data, resource, 0), string offset table, string data,
resource block, script section (u32 length, then the proc bodies), then the main body.
The re-encoder recomputes every size field from the parsed contents (smallest form).
"""
import struct
import sys

FIXED = {0x01: 2, 0x02: 1, 0x03: 1, 0x04: 1, 0x05: 0, 0x06: 3, 0x08: 2, 0x09: 4, 0x0A: 4,
         0x0D: 4, 0x0E: 2}


class Tok:
    __slots__ = ('kind', 'off', 'head', 'items', 'raw')

    def __init__(self, kind, off):
        self.kind, self.off, self.head, self.items, self.raw = kind, off, b'', [], b''


def rdsize(d, o):
    """(payload size, header length) of a size-coded token at o."""
    n = d[o] & 0xF
    if n <= 0xC:
        return n, 1
    if n == 0xD:
        return d[o + 1], 2
    if n == 0xE:
        return d[o + 1] | d[o + 2] << 8, 3
    return d[o + 1] | d[o + 2] << 8 | d[o + 3] << 16, 4


def wrsize(tag, n):
    if n <= 0xC:
        return bytes([tag | n])
    if n <= 0xFF:
        return bytes([tag | 0xD, n])
    if n <= 0xFFFF:
        return bytes([tag | 0xE, n & 0xFF, n >> 8])
    return bytes([tag | 0xF, n & 0xFF, (n >> 8) & 0xFF, n >> 16])


def parse_value(d, o):
    """One token at o -> (Tok, next offset)."""
    b = d[o]
    hi = b & 0xF0
    t = Tok(b, o)
    if b >= 0x90:  # 0x9n local reference, 0xAn-0xBn operators, 0xC0+ small integers
        t.raw = d[o:o + 1]
        return t, o + 1
    if hi == 0x00:
        if b == 0x07:
            n = d[o + 1]
            t.raw = d[o:o + 2 + n]
            return t, o + 2 + n
        n = FIXED.get(b, 0)
        t.raw = d[o:o + 1 + n]
        return t, o + 1 + n
    if hi in (0x10, 0x20):  # global reference
        t.raw = d[o:o + 4]
        return t, o + 4
    if hi == 0x40:
        n = 2 if b & 0xF == 0xF else 1
        t.raw = d[o:o + n]
        return t, o + n
    n, h = rdsize(d, o)
    body, end = o + h, o + h + n
    t.kind = hi
    if hi == 0x30:  # expression: payload kept as bytes
        t.raw = d[body:end]
    elif hi == 0x50:  # option: letter + values
        t.raw = d[body:body + 1]
        t.items = parse_seq(d, body + 1, end)
    elif hi == 0x60:  # command: hash24, arg size, args, options, 0
        a = body + 3
        if d[a] & 0x80:
            asz, ah = (d[a] & 0x7F) << 8 | d[a + 1], 2
        else:
            asz, ah = d[a], 1
        t.raw = d[body:body + 3]
        args = parse_seq(d, a + ah, a + ah + asz)
        rest = parse_seq(d, a + ah + asz, end)
        t.items = [args, rest]
    elif hi == 0x70:  # proc call: u16 id + values
        t.raw = d[body:body + 2]
        t.items = parse_seq(d, body + 2, end)
    elif hi == 0x80:  # block
        t.items = parse_seq(d, body, end)
    else:
        raise ValueError('tag %02x at 0x%x' % (b, o))
    return t, end


def parse_seq(d, o, end):
    out = []
    while o < end:
        t, o = parse_value(d, o)
        out.append(t)
    if o != end:
        raise ValueError('sequence overruns at 0x%x' % o)
    return out


def enc_seq(items):
    return b''.join(enc(t) for t in items)


def enc(t):
    if t.kind == 0x30:
        return wrsize(0x30, len(t.raw)) + t.raw
    if t.kind == 0x50:
        p = t.raw + enc_seq(t.items)
        return wrsize(0x50, len(p)) + p
    if t.kind == 0x60:
        args = enc_seq(t.items[0])
        n = len(args)
        ah = bytes([n]) if n < 0x80 else bytes([0x80 | n >> 8, n & 0xFF])
        p = t.raw + ah + args + enc_seq(t.items[1])
        return wrsize(0x60, len(p)) + p
    if t.kind == 0x70:
        p = t.raw + enc_seq(t.items)
        return wrsize(0x70, len(p)) + p
    if t.kind == 0x80:
        p = enc_seq(t.items)
        return wrsize(0x80, len(p)) + p
    return t.raw


class Gcx:
    def __init__(self, data):
        d = self.d = bytes(data)
        self.stamp = struct.unpack_from('<I', d, 0)[0]
        o, self.procs = 4, []
        while struct.unpack_from('<I', d, o)[0] != 0xFFFFFFFF:
            self.procs.append(struct.unpack_from('<I', d, o)[0])
            o += 4
        self.hbase = o + 4
        self.hdr = struct.unpack_from('<5I', d, self.hbase)
        self.script = self.hbase + self.hdr[0]
        self.script_len = struct.unpack_from('<I', d, self.script)[0]
        nstr = (self.hdr[2] - self.hdr[1]) // 4
        self.str_offs = list(struct.unpack_from('<%dI' % nstr, d, self.hbase + self.hdr[1]))
        self.str_data = self.hbase + self.hdr[2]
        self.body = parse_seq(d, self.script + 4, self.script + 4 + self.script_len)
        self.main = parse_seq(d, self.script + 4 + self.script_len, len(d))

    def string(self, k):
        """Raw bytes of string k (up to the next string or the resource block)."""
        o = self.str_offs[k]
        if o & 0x80000000:
            return None
        a = self.str_data + o
        ends = [self.str_data + x for x in self.str_offs if not x & 0x80000000 and self.str_data + x > a]
        b = min(ends + [self.hbase + self.hdr[3]])
        return self.d[a:b]

    def hash_array(self, k):
        """String k read as an array of u32 name hashes (the spawn name lists)."""
        raw = self.string(k)
        return [struct.unpack_from('<I', raw, j)[0] for j in range(0, len(raw) - 3, 4)]

    def rebuild(self):
        """File bytes from the parsed tokens. A procedure starts at a top-level token of the script
        section; when an edit changed a length, the procedure table follows (each entry keeps its
        top byte and gets the new start of its token)."""
        d = self.d
        parts = [enc(t) for t in self.body]
        script = b''.join(parts)
        main = enc_seq(self.main)
        out = bytearray(d[:self.script])
        base = self.script + 4
        new_start, pos = {}, 0
        for t, blob in zip(self.body, parts):
            new_start[t.off - base] = pos
            pos += len(blob)
        for k, v in enumerate(self.procs):
            old = v & 0xFFFFFF
            if old not in new_start:
                if len(script) != self.script_len:
                    raise ValueError('procedure %d does not start at a top-level token' % k)
                continue
            struct.pack_into('<I', out, 4 + 4 * k, (v & 0xFF000000) | new_start[old])
        out += struct.pack('<I', len(script)) + script + main
        return bytes(out)

    def proc_start(self, k):
        return self.script + 4 + (self.procs[k] & 0xFFFFFF)


def mk_int(v):
    """A number token in the smallest form the stock scripts use: -1 to 62 in one byte, 63 to 255
    as type 0x02, 16-bit as type 0x01, 32-bit as type 0x09."""
    v = int(v)
    t = Tok(0, -1)
    if -1 <= v <= 62:
        t.raw = bytes([0xC1 + v])
        t.kind = t.raw[0]
    elif 63 <= v <= 255:
        t.raw = bytes([0x02, v])
        t.kind = 0x02
    elif -32768 <= v <= 32767:
        t.raw = b'\x01' + struct.pack('<h', v)
        t.kind = 0x01
    else:
        t.raw = b'\x09' + struct.pack('<i', v)
        t.kind = 0x09
    return t


def mk_option(letter, values):
    t = Tok(0x50, -1)
    t.raw = letter.encode('latin1')
    t.items = list(values)
    return t


def walk(items, fn, depth=0):
    for t in items:
        fn(t, depth)
        if t.kind == 0x60:
            walk(t.items[0], fn, depth + 1)
            walk(t.items[1], fn, depth + 1)
        elif t.kind in (0x50, 0x70, 0x80):
            walk(t.items, fn, depth + 1)


def show(t):
    if t.kind == 0x60:
        return 'cmd %06x' % (t.raw[0] | t.raw[1] << 8 | t.raw[2] << 16)
    if t.kind == 0x50:
        return '-%s' % chr(t.raw[0])
    if t.kind == 0x70:
        return 'call %d' % struct.unpack('<H', t.raw)[0]
    if t.kind == 0x80:
        return 'block'
    if t.kind == 0x30:
        return 'expr %s' % t.raw.hex()
    b = t.raw[0]
    if b >= 0xC0:
        return str((b & 0x3F) - 1)
    if b == 0x06:
        return 'h%06x' % (t.raw[1] | t.raw[2] << 8 | t.raw[3] << 16)
    if b == 0x0E:
        return 'str#%d' % struct.unpack_from('<H', t.raw, 1)[0]
    if b == 0x01:
        return str(struct.unpack_from('<h', t.raw, 1)[0])
    if b in (0x09, 0x0A, 0x0D):
        return '0x%08x (%d)' % (struct.unpack_from('<I', t.raw, 1)[0], struct.unpack_from('<i', t.raw, 1)[0])
    if b == 0x02:       # one unsigned byte (the mini map texel values of 161, 194, 202 are this type)
        return str(t.raw[1])
    if b == 0x07:
        return repr(t.raw[2:].split(b'\0')[0].decode('latin1'))
    return t.raw.hex()


def main():
    cmd = sys.argv[1]
    if cmd == 'check':
        for p in sys.argv[2:]:
            d = open(p, 'rb').read()
            x = Gcx(d)
            out = x.rebuild()
            n = [0]
            walk(x.body + x.main, lambda t, dep: n.__setitem__(0, n[0] + 1))
            print('%s: %d bytes, %d tokens, re-encoded %s' % (p, len(d), n[0], 'EXACT' if out == d else 'DIFFERENT'))
    elif cmd == 'dump':
        x = Gcx(open(sys.argv[2], 'rb').read())
        starts = {x.proc_start(k): k + 1 for k in range(len(x.procs))}
        lines = []

        def fn(t, dep):
            if dep == 0 and t.off in starts:
                lines.append('=== proc %d' % starts[t.off])
            lines.append('%06x %s%s' % (t.off, '  ' * dep, show(t)))
        walk(x.body, fn)
        lines.append('=== main')
        walk(x.main, fn)
        print('\n'.join(lines))


if __name__ == '__main__':
    main()
