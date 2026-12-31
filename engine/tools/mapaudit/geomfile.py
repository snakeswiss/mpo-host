#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
"""Reader and writer for the MPO+ stage collision file (.geom). Format

    python3 -I tools/mapaudit/geomfile.py info  <file.geom>
    python3 -I tools/mapaudit/geomfile.py tree  <file.geom>
    python3 -I tools/mapaudit/geomfile.py check <file.geom>...   read, rebuild, compare bytes

The writer rebuilds every byte it understands from the parsed fields into an empty buffer;
bytes no structure claims ("gaps") are listed and copied. "check" prints both counts.
"""
import struct
import sys

MAGIC = 0x0BF1F882
CHUNK_NAMES = {0: 'collision grid', 1: 'object group', 5: 'nav table', 6: 'locator tree',
               7: 'route table'}
NODE_BOX = 0x01042004
NODE_ZONE = 0x01802024
NODE_AUX = 0x01802044


def strcode24(name):
    """24-bit name hash of the engine (rotate left 5, add byte)."""
    h = 0
    for c in name.encode('ascii'):
        h = (((h << 5) | (h >> 19)) + c) & 0xFFFFFF
    return h or 1


class Chunk:
    def __init__(self, typ, pad, size, off):
        self.type, self.pad, self.size, self.off = typ, pad, size, off

    def __repr__(self):
        return 'type %d (%s) off 0x%x size 0x%x' % (self.type, CHUNK_NAMES.get(self.type, '?'),
                                                 self.off, self.size)


class Locator:
    """Node of the type 6 tree: u32 next, u32 child (file offsets, 0 = none), u32 name
    (strcode24), u32 layout (bits 0-9 position record, 10-19 rotation, 20-29 scale, in 8-byte
    units from the node; bit 31 marks a group)."""

    def __init__(self, d, off, depth, parent):
        self.off, self.depth, self.parent = off, depth, parent
        self.next, self.child, self.name, self.layout = struct.unpack_from('<4I', d, off)
        self.pos = self.rot = self.scale = None
        self.recs = []  # (offset, kind)
        i = self.layout & 0x3FF
        if i:
            self.pos = list(struct.unpack_from('<4f', d, off + 8 * i))
            self.recs.append((off + 8 * i, 'pos'))
        i = (self.layout >> 10) & 0x3FF
        if i:
            self.rot = list(struct.unpack_from('<4H', d, off + 8 * i))
            self.recs.append((off + 8 * i, 'rot'))
        i = (self.layout >> 20) & 0x3FF
        if i:
            self.scale = list(struct.unpack_from('<4f', d, off + 8 * i))
            self.recs.append((off + 8 * i, 'scale'))
        self.children = []

    def path(self):
        n, out = self, []
        while n is not None:
            out.append('%06x' % n.name)
            n = n.parent
        return '/'.join(reversed(out))


class Face:
    __slots__ = ('cell', 'chain', 'leaf', 'slot', 'b58_off', 'b58', 'word', 'mat', 'facehash',
                 'verts', 'normal', 'trans', 'targets')


class Node:
    __slots__ = ('off', 'flag', 'next', 'prev', 'size', 'words', 'nfaces', 'faces')


class Geom:
    def __init__(self, data):
        self.d = bytes(data)
        d = self.d
        self.magic, self.size_field, self.count, self.w0c = struct.unpack_from('<4I', d, 0)
        if self.magic != MAGIC:
            raise ValueError('bad magic %08x' % self.magic)
        self.chunks = []
        for k in range(self.count):
            typ, pad, sz, off = struct.unpack_from('<HHII', d, 0x0C + 12 * k)
            self.chunks.append(Chunk(typ, pad, sz, off))
        self.table_end = 0x0C + 12 * self.count
        self.claimed = bytearray(len(d))  # 1 where a parsed structure owns the byte
        self._claim(0, self.table_end)
        self.locs = self._parse_locators()
        self.grid = self._parse_grid()

    def _claim(self, off, n):
        for i in range(off, off + n):
            self.claimed[i] = 1

    def chunk(self, typ):
        for c in self.chunks:
            if c.type == typ:
                return c
        return None

    # ---- type 6: locator tree (BOOT.BIN 0x835e0 relocates, 0x82f74 reads a node) ----
    def _parse_locators(self):
        c = self.chunk(6)
        out = []
        if not c or c.size < 16:
            return out
        seen = set()
        d = self.d

        def walk(off, depth, parent):
            while off:
                if off in seen or not (c.off <= off < c.off + c.size):
                    raise ValueError('bad locator link 0x%x' % off)
                seen.add(off)
                n = Locator(d, off, depth, parent)
                out.append(n)
                if parent is not None:
                    parent.children.append(n)
                if n.child:
                    walk(n.child, depth + 1, n)
                off = n.next
        walk(c.off, 0, None)
        for n in out:
            self._claim(n.off, 16)
            for ro, kind in n.recs:
                self._claim(ro, 16 if kind in ('pos', 'scale') else 8)
        return out

    def leaves(self):
        """Locators that carry a position."""
        return [n for n in self.locs if n.pos is not None]

    # ---- type 0: collision grid (header at the chunk start) ----
    def _parse_grid(self):
        c = self.chunk(0)
        if not c:
            return None
        d = self.d
        o = c.off
        g = {}
        g['base'] = struct.unpack_from('<3f', d, o)
        g['sound_off'] = struct.unpack_from('<I', d, o + 0x0C)[0]
        sx, sy = struct.unpack_from('<HH', d, o + 0x10)
        sz = struct.unpack_from('<I', d, o + 0x14)[0]
        nx, ny = struct.unpack_from('<HH', d, o + 0x18)
        nz = struct.unpack_from('<I', d, o + 0x1C)[0]
        g['step'] = (sx, sy, sz)
        g['n'] = (nx, ny, nz)
        g['w20'] = struct.unpack_from('<I', d, o + 0x20)[0]
        g['rsize'], g['ntypes'] = struct.unpack_from('<HH', d, o + 0x24)[::-1]
        g['radix_off'], g['desc_off'] = struct.unpack_from('<II', d, o + 0x28)
        self._claim(o, 0x30)
        so = g['sound_off']
        g['sound'] = list(struct.unpack_from('<8I', d, so))
        self._claim(so, 32)
        ncell = nx * ny * nz
        rs = g['rsize']
        radix = []
        for k in range(ncell):
            first = struct.unpack_from('<h', d, g['radix_off'] + rs * k)[0]
            nib = d[g['radix_off'] + rs * k + 2:g['radix_off'] + rs * k + rs]
            radix.append((first, nib))
        self._claim(g['radix_off'], rs * ncell)
        g['radix'] = radix
        # descriptors reachable from the radix: first index + one per present type
        descs = {}
        cell_descs = []
        for k, (first, nib) in enumerate(radix):
            types = []
            for t in range(2 * len(nib)):
                v = (nib[t // 2] >> (4 * (t & 1))) & 0xF
                if v != 0xF:
                    types.append((t, v))
            idx = []
            if first >= 0 and first != 0x7FFF:
                for t, v in types:
                    idx.append(first + v)
            cell_descs.append((types, idx))
            for i in idx:
                descs[i] = None
        for i in sorted(descs):
            a = g['desc_off'] + 24 * i
            t, cnt, esz, tail, sep, ptr, z1, z2, ms = struct.unpack_from('<BBHHHIIII', d, a)
            descs[i] = dict(type=t, cnt=cnt, esz=esz, tail=tail, sep=sep, ptr=ptr, z1=z1, z2=z2,
                            matsig=ms)
            self._claim(a, 24)
        g['descs'] = descs
        g['cell_descs'] = cell_descs
        chains = {}
        for i, de in descs.items():
            if de['ptr'] not in chains:
                chains[de['ptr']] = self._parse_chain(de['ptr'], de['esz'])
        g['chains'] = chains
        return g

    # node length by kind, measured from the link distances of the 25 stock n* stages
    NODE_LEN = {0x042004: 0x40, 0x042005: 0x90, 0x802023: 0x80, 0x802024: 0x40,
                0x802043: 0xB0, 0x802044: 0x70}

    def _parse_node(self, o, ptr):
        d = self.d
        n = Node()
        n.off = o
        n.flag, n.next, n.prev, n.size = struct.unpack_from('<Iiii', d, o)
        n.faces = []
        n.nfaces = 0
        if n.flag & 7 == 2:  # polygon leaf: (faces << 24) | 0x2012
            n.nfaces = n.flag >> 24
            length = (0x18 + 16 * n.nfaces + 15) & ~15
        elif n.flag & 0xFFFFFF in self.NODE_LEN and (n.flag >> 24 == 1 or n.flag & 0xFFFFFF == 0x802044):
            length = self.NODE_LEN[n.flag & 0xFFFFFF] + 0x20 * ((n.flag >> 24) - 1)
        else:
            raise ValueError('unknown node flag %08x at 0x%x' % (n.flag, o))
        n.words = d[o:o + length]
        self._claim(o, length)
        if n.flag & 7 == 2:
            fh = struct.unpack_from('<I', d, o + 0x10)[0]
            for s in range(n.nfaces):
                f = Face()
                f.leaf, f.slot, f.chain = o, s, ptr
                f.b58_off = o + 0x18 + 16 * s
                f.b58 = struct.unpack_from('<Q', d, f.b58_off)[0]
                f.word, f.mat = struct.unpack_from('<II', d, f.b58_off + 8)
                f.facehash = fh
                f.targets = [f.b58_off + 8 * ((f.b58 >> (10 * i)) & 0x3FF) for i in range(6)]
                f.verts = []
                for t in f.targets[:4]:
                    f.verts.append(struct.unpack_from('<3h', d, t))
                    self._claim(t, 8)
                f.normal = struct.unpack_from('<4h', d, f.targets[4])
                self._claim(f.targets[4], 8)
                f.trans = struct.unpack_from('<4f', d, f.targets[5])
                self._claim(f.targets[5], 16)
                f.verts = [(x + f.trans[0], y + f.trans[1], z + f.trans[2]) for x, y, z in f.verts]
                n.faces.append(f)
        return n

    def _parse_chain(self, ptr, esz):
        """Chain of a descriptor: nodes linked by +4 (next, 16-byte units, 0 ends); a box or
        zone node with +0xC > 0 has its polygon leaf at node + 16 * (+0xC)."""
        nodes = []
        o = ptr
        while True:
            n = self._parse_node(o, ptr)
            nodes.append(n)
            if n.flag & 7 != 2 and n.size > 0:
                nodes.append(self._parse_node(o + 16 * n.size, ptr))
            if n.next == 0:
                break
            o += 16 * n.next
        return nodes

    def faces(self):
        """Every face instance (one per chain that holds it)."""
        out = []
        for ptr, nodes in self.grid['chains'].items():
            for n in nodes:
                out.extend(n.faces)
        return out

    def zones(self):
        """Zone nodes (type 0x21 chains): (id, half extents, centre)."""
        out = []
        for ptr, nodes in self.grid['chains'].items():
            for n in nodes:
                if n.flag & 0xFFFFFF in (0x802024, 0x802044):
                    zid = struct.unpack_from('<I', n.words, 0x10)[0]
                    half = struct.unpack_from('<3f', n.words, 0x18)
                    cen = struct.unpack_from('<3f', n.words, 0x28)
                    out.append((n.flag, zid, half, cen, n.off))
        return out

    # ---- writer ----
    def rebuild(self):
        """Bytes rebuilt from the parsed fields; unclaimed bytes copied. (bytes, gaps)"""
        d = self.d
        out = bytearray(len(d))
        struct.pack_into('<4I', out, 0, self.magic, self.size_field, self.count, self.w0c)
        for k, c in enumerate(self.chunks):
            struct.pack_into('<HHII', out, 0x0C + 12 * k, c.type, c.pad, c.size, c.off)
        for n in self.locs:
            struct.pack_into('<4I', out, n.off, n.next, n.child, n.name, n.layout)
            for ro, kind in n.recs:
                if kind == 'pos':
                    struct.pack_into('<4f', out, ro, *n.pos)
                elif kind == 'scale':
                    struct.pack_into('<4f', out, ro, *n.scale)
                else:
                    struct.pack_into('<4H', out, ro, *n.rot)
        g = self.grid
        if g:
            o = self.chunk(0).off
            struct.pack_into('<3fI', out, o, *g['base'], g['sound_off'])
            struct.pack_into('<HHI', out, o + 0x10, g['step'][0], g['step'][1], g['step'][2])
            struct.pack_into('<HHI', out, o + 0x18, g['n'][0], g['n'][1], g['n'][2])
            struct.pack_into('<IHHII', out, o + 0x20, g['w20'], g['ntypes'], g['rsize'],
                             g['radix_off'], g['desc_off'])
            struct.pack_into('<8I', out, g['sound_off'], *g['sound'])
            rs = g['rsize']
            for k, (first, nib) in enumerate(g['radix']):
                a = g['radix_off'] + rs * k
                struct.pack_into('<h', out, a, first)
                out[a + 2:a + rs] = nib
            for i, de in g['descs'].items():
                struct.pack_into('<BBHHHIIII', out, g['desc_off'] + 24 * i, de['type'], de['cnt'],
                                 de['esz'], de['tail'], de['sep'], de['ptr'], de['z1'], de['z2'],
                                 de['matsig'])
            for ptr, nodes in g['chains'].items():
                for n in nodes:
                    out[n.off:n.off + len(n.words)] = n.words  # node fields, faces below
                    struct.pack_into('<Iiii', out, n.off, n.flag, n.next, n.prev, n.size)
                    for f in n.faces:
                        struct.pack_into('<QII', out, f.b58_off, f.b58, f.word, f.mat)
                        for t, v in zip(f.targets[:4], f.verts):
                            loc = [int(round(v[i] - f.trans[i])) for i in range(3)]
                            tag = struct.unpack_from('<H', d, t + 6)[0]
                            struct.pack_into('<3hH', out, t, *loc, tag)
                        struct.pack_into('<4h', out, f.targets[4], *f.normal)
                        struct.pack_into('<4f', out, f.targets[5], *f.trans)
        gaps = 0
        for i in range(len(d)):
            if not self.claimed[i]:
                out[i] = d[i]
                gaps += 1
        return bytes(out), gaps

    def gap_report(self):
        """Unclaimed byte runs: (start, length, all zero)."""
        runs, i, n = [], 0, len(self.d)
        while i < n:
            if self.claimed[i]:
                i += 1
                continue
            j = i
            while j < n and not self.claimed[j]:
                j += 1
            runs.append((i, j - i, not any(self.d[i:j])))
            i = j
        return runs


def chunk_of(g, off):
    for c in g.chunks:
        if c.off <= off < c.off + c.size:
            return c.type
    return None


def main():
    cmd = sys.argv[1]
    if cmd == 'check':
        for p in sys.argv[2:]:
            d = open(p, 'rb').read()
            g = Geom(d)
            out, gaps = g.rebuild()
            runs = g.gap_report()
            by = {}
            for s, n, z in runs:
                k = chunk_of(g, s)
                by.setdefault(k, [0, 0])
                by[k][0] += n
                by[k][1] += 0 if z else n
            print('%s: %d bytes, rebuilt %s, parsed %d, gaps %d (%s)' % (
                p, len(d), 'EXACT' if out == d else 'DIFFERENT', len(d) - gaps, gaps,
                ', '.join('chunk %s: %d (%d non-zero)' % (k, v[0], v[1]) for k, v in sorted(by.items(), key=lambda x: str(x[0])))))
        return
    g = Geom(open(sys.argv[2], 'rb').read())
    if cmd == 'info':
        print('size field %d, file %d, count %d' % (g.size_field, len(g.d), g.count))
        for c in g.chunks:
            print('  ', c)
        gr = g.grid
        print('grid base %s step %s n %s radix 0x%x desc 0x%x sound %s' % (
            gr['base'], gr['step'], gr['n'], gr['radix_off'], gr['desc_off'],
            ' '.join('%06x' % s for s in gr['sound'])))
        print('descriptors %d, chains %d, face instances %d, zones %d, locators %d' % (
            len(gr['descs']), len(gr['chains']), len(g.faces()), len(g.zones()), len(g.locs)))
    elif cmd == 'tree':
        for n in g.locs:
            s = '%s%06x name %06x layout %08x' % ('  ' * n.depth, n.off, n.name, n.layout)
            if n.pos:
                s += ' pos (%.0f, %.0f, %.0f, %g)' % tuple(n.pos)
            if n.rot:
                s += ' rot %s' % (tuple(n.rot),)
            print(s)


if __name__ == '__main__':
    main()
