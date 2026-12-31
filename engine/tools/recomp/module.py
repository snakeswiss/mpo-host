#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
"""A loaded view of one PSP module file for the recompiler: segments, code sections, stubs,
relocations (kept per relocation section, as the loader pairs HI16/LO16 per section), the
relocation map per word, and FNV-1a key of the first PT_LOAD segment."""
import os
import struct
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from prx import Prx  # noqa: E402

SHT_PSPREL = 0x700000A0
SHF_EXECINSTR = 4
PT_PSPREL1 = 0x700000A0

R_MIPS_16, R_MIPS_32, R_MIPS_26, R_MIPS_HI16, R_MIPS_LO16 = 1, 2, 4, 5, 6


def fnv1a64(data):
    h = 0xcbf29ce484222325
    for b in data:
        h ^= b
        h = (h * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


try:
    import hashlib  # noqa: F401
except ImportError:
    pass


class Reloc:
    __slots__ = ('addr', 'type', 'oseg', 'aseg', 'sec', 'idx', 'target', 'pair')

    def __init__(self, addr, typ, oseg, aseg, sec, idx):
        self.addr = addr          # link address of the patched word
        self.type = typ
        self.oseg = oseg
        self.aseg = aseg
        self.sec = sec            # relocation section index
        self.idx = idx            # index inside that section
        self.target = None        # link address the relocated field points at (when known)
        self.pair = None          # for HI16: the paired Reloc (loader rule)


class Module:
    def __init__(self, path, disc='', rel=''):
        self.path = path
        self.file = os.path.basename(path)
        self.rel = rel or self.file
        self.disc = disc
        p = self.prx = Prx(path)
        self.d = p.d
        self.name = p.name
        self.ph = p.ph
        self.loads = [(i, ph) for i, ph in enumerate(p.ph) if ph[0] == 1]
        seg0 = self.loads[0][1]
        self.seg0_vaddr = seg0[2]
        self.seg0_filesz = seg0[4]
        self.key = fnv1a64(self.d[seg0[1]:seg0[1] + seg0[4]])
        self.entry = p.entry
        # code sections
        self.code = []      # (name, addr, size) of recompiled code
        self.stubs = []     # (addr, size) of .sceStub.text
        for s in p.sh:
            if s['size'] and (s['flags'] & SHF_EXECINSTR) and s['type'] == 1:
                if s['name'] == '.sceStub.text':
                    self.stubs.append((s['addr'], s['size']))
                else:
                    self.code.append((s['name'], s['addr'], s['size']))
        if not p.sh:
            self._sectionless()
        self.code.sort(key=lambda x: x[1])
        self._build_words()
        self._load_relocs()

    def _sectionless(self):
        """Decrypted firmware-style PRX without section headers: module info at file offset
        p_paddr of the first segment (ElfReader.cpp), code from the segment start up to the
        import stubs, relocations from the PT_PSPREL1 segments."""
        p = self.prx
        mi = p.ph[0][3] & 0x7FFFFFFF
        p.mi_off = mi
        p.attr, p.version = struct.unpack_from('<HH', p.d, mi)
        p.name = self.name = p.d[mi + 4:mi + 32].split(b'\0')[0].decode('latin1')
        p.gp, p.ent, p.ent_end, p.stub, p.stub_end = struct.unpack_from('<5I', p.d, mi + 32)
        sa = [a for imp in p.imports() for _, a in imp['funcs']]
        seg = self.loads[0][1]
        end = min(sa) if sa else min(x for x in (p.ent, p.stub, mi - seg[1] + seg[2]) if x)
        self.code = [('.text', seg[2], (end - seg[2]) & ~3)]
        if sa:
            self.stubs = [(min(sa), max(sa) + 8 - min(sa))]

    # Address helpers (link addresses)
    def seg_vaddr(self, i):
        return self.ph[i][2]

    def is_code(self, a):
        for _, s, n in self.code:
            if s <= a < s + n:
                return True
        return False

    def is_stub(self, a):
        for s, n in self.stubs:
            if s <= a < s + n:
                return True
        return False

    def u32(self, a):
        return self.prx.u32(a)

    def _build_words(self):
        # One contiguous word view over each code section.
        self.cwords = {}
        for name, a, n in self.code:
            o = self.prx.off(a)
            self.cwords[name] = struct.unpack_from('<%dI' % (n // 4), self.d, o)

    def word(self, a):
        o = self.prx.off(a)
        if o is None or o + 4 > len(self.d):
            return None
        return struct.unpack_from('<I', self.d, o)[0]

    def _load_relocs(self):
        p = self.prx
        self.relsecs = []
        for si, s in enumerate(p.sh):
            if s['type'] != SHT_PSPREL:
                continue
            lst = []
            for i in range(s['size'] // 8):
                off, info = struct.unpack_from('<II', self.d, s['off'] + 8 * i)
                typ = info & 0xFF
                oseg = (info >> 8) & 0xFF
                aseg = (info >> 16) & 0xFF
                lst.append(Reloc(self.seg_vaddr(oseg) + off, typ, oseg, aseg, si, i))
            self.relsecs.append((s['name'], lst))
        if not p.sh:
            for pi, ph in enumerate(p.ph):
                if ph[0] == PT_PSPREL1:
                    lst = []
                    for i in range(ph[4] // 8):
                        off, info = struct.unpack_from('<II', self.d, ph[1] + 8 * i)
                        lst.append(Reloc(self.seg_vaddr((info >> 8) & 0xFF) + off, info & 0xFF,
                                         (info >> 8) & 0xFF, (info >> 16) & 0xFF, pi, i))
                    self.relsecs.append(('PT_PSPREL1', lst))
                elif ph[0] == PT_PSPREL1 + 1:
                    raise ValueError('%s: PT_PSPREL2 relocations not supported' % self.path)
        self.relmap = {}   # word address -> Reloc
        self.dup_relocs = 0
        for name, lst in self.relsecs:
            for r in lst:
                if r.addr in self.relmap:
                    self.dup_relocs += 1
                self.relmap[r.addr] = r
            self._resolve(lst)

    def _resolve(self, lst):
        """Link-time target of each relocation, following ElfReader::LoadRelocations."""
        for k, r in enumerate(lst):
            w = self.word(r.addr) if r.type != R_MIPS_32 or (r.addr & 3) == 0 else None
            if r.type == R_MIPS_32:
                if r.addr & 3:
                    o = self.prx.off(r.addr)
                    w = struct.unpack_from('<I', self.d, o)[0]
                r.target = (w + self.seg_vaddr(r.aseg)) & 0xFFFFFFFF
            elif r.type == R_MIPS_26:
                r.target = (((w & 0x03FFFFFF) << 2) + self.seg_vaddr(r.aseg)) & 0x0FFFFFFF
            elif r.type == R_MIPS_HI16:
                for t in range(k + 1, len(lst)):
                    q = lst[t]
                    # as LoadRelocations: the next LO16 (or R_MIPS_16), other types skipped
                    if q.type not in (R_MIPS_LO16, R_MIPS_16):
                        continue
                    lo = self.word(q.addr) & 0xFFFF
                    lo = lo - 0x10000 if lo & 0x8000 else lo
                    r.pair = q
                    r.target = (((w & 0xFFFF) << 16) + lo + self.seg_vaddr(r.aseg)) & 0xFFFFFFFF
                    break
            elif r.type == R_MIPS_LO16:
                pass


def disc_modules(disc_dir):
    """(relative path, absolute path) of every plain ELF module of an extracted disc."""
    out = []
    g = os.path.join(disc_dir, 'PSP_GAME')
    cands = [os.path.join(g, 'SYSDIR', 'BOOT.BIN')]
    md = os.path.join(g, 'USRDIR', 'modules')
    if os.path.isdir(md):
        cands += [os.path.join(md, f) for f in sorted(os.listdir(md))]
    sd = os.path.join(g, 'USRDIR', 'stage')
    if os.path.isdir(sd):
        for st in sorted(os.listdir(sd)):
            dd = os.path.join(sd, st)
            if os.path.isdir(dd):
                cands += [os.path.join(dd, f) for f in sorted(os.listdir(dd)) if f.lower().endswith('.prx')]
    skipped = []
    for c in cands:
        if not os.path.isfile(c):
            continue
        with open(c, 'rb') as fh:
            magic = fh.read(4)
        rel = os.path.relpath(c, g)
        if magic == b'\x7fELF':
            out.append((rel, c))
        else:
            skipped.append((rel, magic))
    return out, skipped
