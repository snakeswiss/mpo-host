#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
"""PSP ELF/PRX reader: segments, sections, module info, imports, exports, relocations.
   python3 prx.py <file> [--imports] [--relocs]"""
import struct, sys, os

SHT_PSPREL = 0x700000A0
PT_PSPREL1 = 0x700000A0
PT_PSPREL2 = 0x700000A1


class Prx:
    def __init__(self, path):
        self.path = path
        self.d = d = open(path, 'rb').read()
        assert d[:4] == b'\x7fELF', 'not an ELF'
        (self.type, self.machine, _, self.entry, self.phoff, self.shoff, self.flags,
         _, phes, phn, shes, shn, shstr) = struct.unpack_from('<HHIIIIIHHHHHH', d, 16)
        self.ph = [struct.unpack_from('<8I', d, self.phoff + i * phes) for i in range(phn)]
        self.sh = []
        if self.shoff and shn:
            raw = [struct.unpack_from('<10I', d, self.shoff + i * shes) for i in range(shn)]
            st = raw[shstr] if shstr < len(raw) else None
            for s in raw:
                name = ''
                if st:
                    o = st[4] + s[0]
                    name = d[o:d.index(b'\0', o)].decode('latin1')
                self.sh.append(dict(name=name, type=s[1], flags=s[2], addr=s[3], off=s[4], size=s[5],
                                    link=s[6], info=s[7], align=s[8], entsize=s[9]))
        self.loads = [p for p in self.ph if p[0] == 1]
        self.relocatable = self.type == 0xFFA0
        # module info: p_paddr of first segment (offset into the file when the top bit is clear)
        mi_off = None
        for s in self.sh:
            if s['name'] == '.rodata.sceModuleInfo':
                mi_off = s['off']
        if mi_off is None and self.ph:
            pa = self.ph[0][3]
            mi_off = (pa & 0x7FFFFFFF) if pa & 0x80000000 else self.ph[0][1] + pa
        self.mi_off = mi_off
        attr, ver = struct.unpack_from('<HH', d, mi_off)
        self.name = d[mi_off + 4:mi_off + 32].split(b'\0')[0].decode('latin1')
        self.gp, self.ent, self.ent_end, self.stub, self.stub_end = struct.unpack_from('<5I', d, mi_off + 32)
        self.attr, self.version = attr, ver

    # vaddr -> file offset (link addresses; PRX segments start at 0)
    def off(self, va):
        for p in self.loads:
            if p[2] <= va < p[2] + p[4]:
                return p[1] + va - p[2]
        return None

    def u32(self, va):
        o = self.off(va)
        return None if o is None else struct.unpack_from('<I', self.d, o)[0]

    def cstr(self, va):
        o = self.off(va)
        if o is None:
            return None
        return self.d[o:self.d.index(b'\0', o)].decode('latin1')

    def imports(self):
        out = []
        va = self.stub
        while va < self.stub_end:
            name_p, ver, flags, esz, nvar, nfunc, nids, funcs = struct.unpack_from('<IHHBBHII', self.d, self.off(va))
            name = self.cstr(name_p) if name_p else ''
            lst = []
            for i in range(nfunc):
                lst.append((self.u32(nids + 4 * i), funcs + 8 * i))
            out.append(dict(lib=name, flags=flags, funcs=lst, nvar=nvar, size=esz))
            va += max(esz, 5) * 4
        return out

    def exports(self):
        out = []
        va = self.ent
        while va < self.ent_end:
            name_p, ver, attr, esz, nvar, nfunc = struct.unpack_from('<IHHBBH', self.d, self.off(va))
            tab = struct.unpack_from('<I', self.d, self.off(va) + 12)[0]
            name = self.cstr(name_p) if name_p else ''
            n = nvar + nfunc
            nids = [self.u32(tab + 4 * i) for i in range(n)]
            vals = [self.u32(tab + 4 * (n + i)) for i in range(n)]
            out.append(dict(lib=name, funcs=list(zip(nids[:nfunc], vals[:nfunc])), vars=list(zip(nids[nfunc:], vals[nfunc:]))))
            va += max(esz, 4) * 4
        return out

    def relocs(self):
        """Type-1 relocations: (offset, type, ofs_seg, addr_seg)."""
        out = []
        for s in self.sh:
            if s['type'] in (SHT_PSPREL, 9):
                for i in range(s['size'] // 8):
                    off, info = struct.unpack_from('<II', self.d, s['off'] + 8 * i)
                    out.append((off, info & 0xFF, (info >> 8) & 0xFF, (info >> 16) & 0xFF))
        if not out:
            for p in self.ph:
                if p[0] == PT_PSPREL1:
                    for i in range(p[4] // 8):
                        off, info = struct.unpack_from('<II', self.d, p[1] + 8 * i)
                        out.append((off, info & 0xFF, (info >> 8) & 0xFF, (info >> 16) & 0xFF))
        return out

    def has_rel2(self):
        return any(p[0] == PT_PSPREL2 for p in self.ph)


def main():
    p = Prx(sys.argv[1])
    print(f'{os.path.basename(p.path)}: type {p.type:#x} entry {p.entry:#x} module "{p.name}" attr {p.attr:#x} ver {p.version:#x} gp {p.gp:#x}')
    for ph in p.ph:
        print('  ph type %#010x off %#x vaddr %#x paddr %#x filesz %#x memsz %#x flags %#x align %#x' % ph)
    for s in p.sh:
        if s['size']:
            print(f"  sh {s['name']:28s} type {s['type']:#010x} addr {s['addr']:#08x} off {s['off']:#08x} size {s['size']:#08x}")
    if '--imports' in sys.argv:
        for imp in p.imports():
            print(f"  import {imp['lib']} flags {imp['flags']:#x} {len(imp['funcs'])} funcs {imp['nvar']} vars")
        for ex in p.exports():
            print(f"  export {ex['lib']!r} {len(ex['funcs'])} funcs {len(ex['vars'])} vars")
    r = p.relocs()
    from collections import Counter
    print('  relocs', len(r), dict(Counter(x[1] for x in r)), 'rel2' if p.has_rel2() else '')


if __name__ == '__main__':
    main()
