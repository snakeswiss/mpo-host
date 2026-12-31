#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
"""Static analysis of one disc for the recompiler.

For every plain ELF module of the disc: relocation map (the loader's own relocations plus the
stage relocations mgp_main applies from <stage>.rlc), jump tables, function discovery and
extents, canonical function hashes, cross-module dedup and the direct-call decision per call
site. Writes work/recomp/<DISC>/analysis.pkl (input of codegen.py) and analysis.json (summary).

    python3 analyze.py ULUS10290 [--modules N] [--quiet]
"""
import argparse
import hashlib
import json
import os
import pickle
import struct
import sys
import time
import zlib
from bisect import bisect_right
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from module import Module, disc_modules, R_MIPS_32, R_MIPS_26, R_MIPS_HI16, R_MIPS_LO16  # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
GAMES = os.path.join(ROOT, 'games')
WORK = os.path.join(ROOT, 'work', 'recomp')

ANALYSIS_VERSION = 6

# Control-flow class of an instruction word (cheap bit tests, no table walk).
C_NORMAL, C_BRANCH, C_B, C_BAL, C_J, C_JAL, C_JRRA, C_JR, C_JALR = range(9)


def classify(w):
    op = w >> 26
    if op == 0:
        fn = w & 63
        if fn == 8:
            return C_JRRA if (w >> 21) & 31 == 31 else C_JR
        if fn == 9:
            return C_JALR
        return C_NORMAL
    if op == 1:
        rt = (w >> 16) & 31
        rs = (w >> 21) & 31
        if rt <= 3:
            return C_B if rs == 0 and rt in (1, 3) else C_BRANCH
        if 16 <= rt <= 19:
            return C_BAL
        return C_NORMAL
    if op == 2:
        return C_J
    if op == 3:
        return C_JAL
    if op in (4, 5, 6, 7, 20, 21, 22, 23):
        rs = (w >> 21) & 31
        rt = (w >> 16) & 31
        if op in (4, 20) and rs == rt:
            return C_B
        if op in (6, 22) and rs == 0:
            return C_B
        return C_BRANCH
    if op == 0x11 and (w >> 21) & 31 == 8 and (w >> 16) & 31 <= 3:
        return C_BRANCH
    if op == 0x12 and (w >> 21) & 31 == 8:
        return C_BRANCH
    return C_NORMAL


def btarget(a, w):
    s = w & 0xFFFF
    if s & 0x8000:
        s -= 0x10000
    return (a + 4 + (s << 2)) & 0xFFFFFFFF


def sext16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def sext28(v):
    v &= 0x0FFFFFFF
    return v - 0x10000000 if v & 0x08000000 else v


# ---------------------------------------------------------------------------------------------
# Stage relocations applied by mgp_main (records of <stage>.rlc inside the stage's _zar)

def zar_entries(raw):
    """Entries of a _zar archive: u32 unpacked size, zlib stream of
    [u32 count] then count x [name NUL, pad4, u32 size, pad16, data]."""
    u = zlib.decompress(raw[4:])
    n = struct.unpack_from('<I', u, 0)[0]
    o = 4
    out = {}
    for _ in range(n):
        nul = u.index(b'\0', o)
        name = u[o:nul].decode('latin1')
        so = (nul + 1 + 3) & ~3
        size = struct.unpack_from('<I', u, so)[0]
        do = (so + 4 + 15) & ~15
        out[name] = u[do:do + size]
        o = do + size
        while o < len(u) and u[o] == 0:
            o += 1
    return out


def load_rlc(disc, stage_rels):
    """{stage prx rel path: rlc bytes}. Reads <stage>/_zar from games/<DISC>.iso without
    extracting the image; caches the .rlc payloads in work/recomp/<DISC>/rlc/."""
    cache = os.path.join(WORK, disc, 'rlc')
    os.makedirs(cache, exist_ok=True)
    out = {}
    missing = []
    for rel in stage_rels:
        cp = os.path.join(cache, rel.replace('/', '_') + '.rlc')
        if os.path.exists(cp):
            out[rel] = open(cp, 'rb').read()
        else:
            missing.append((rel, cp))
    if missing:
        from isofs import Iso
        iso = Iso(os.path.join(GAMES, disc + '.iso'))
        for rel, cp in missing:
            zp = 'PSP_GAME/' + os.path.dirname(rel) + '/_zar'
            data = b''
            if zp in iso.files:
                ents = zar_entries(iso.read(zp))
                rl = [k for k in ents if k.endswith('.rlc')]
                if len(rl) > 1:
                    raise ValueError('%s: several .rlc entries %r' % (zp, rl))
                if rl:
                    data = ents[rl[0]]
            with open(cp, 'wb') as fh:
                fh.write(data)
            out[rel] = data
    return out


class ExtReloc:
    __slots__ = ('addr', 'type', 'oseg', 'aseg', 'target')

    def __init__(self, addr, typ, oseg, aseg):
        self.addr, self.type, self.oseg, self.aseg = addr, typ, oseg, aseg
        self.target = None    # link address in mgp_main


def parse_rlc(st, main, data):
    """Apply mgp_main's relocator rules (BOOT.BIN 0x1ea8 in ULUS10290) symbolically: which stage
    words get patched and what main address they refer to."""
    recs = [struct.unpack_from('<II', data, 8 * i) for i in range(len(data) // 8)]
    out = {}
    stats = Counter()
    k = 0
    while k < len(recs):
        off, info = recs[k]
        typ, oseg, aseg = info & 0xFF, (info >> 8) & 0xFF, (info >> 16) & 0xFF
        stats[typ] += 1
        addr = st.seg_vaddr(oseg) + off
        mbase = main.seg_vaddr(aseg)
        if typ in (R_MIPS_32, R_MIPS_26, R_MIPS_HI16, R_MIPS_LO16):
            r = ExtReloc(addr, typ, oseg, aseg)
            w = st.word(addr)
            if typ == R_MIPS_32:
                r.target = (w + mbase) & 0xFFFFFFFF
            elif typ == R_MIPS_26:
                r.target = (sext28((w & 0x03FFFFFF) << 2) + mbase) & 0xFFFFFFFF
            elif typ == R_MIPS_HI16:
                j = k + 1
                while j < len(recs) and (recs[j][1] & 0xFF) != R_MIPS_LO16:
                    j += 1
                if j == len(recs):
                    j = k
                lo = sext16(st.word(st.seg_vaddr(oseg) + recs[j][0]))
                r.target = (((w & 0xFFFF) << 16) + lo + mbase) & 0xFFFFFFFF
            if addr in out:
                stats['dup'] += 1
            out[addr] = r
        elif typ == 0xFA:
            # chain of lui sharing one value (next record's offset field); each imm16 holds the
            # word distance to the next link, 0 ends the chain
            val = (recs[k + 1][0] + mbase) & 0xFFFFFFFF if k + 1 < len(recs) else 0
            a = addr
            for _ in range(1 << 16):
                w = st.word(a)
                r = ExtReloc(a, R_MIPS_HI16, oseg, aseg)
                r.target = val
                out[a] = r
                stats['chain_link'] += 1
                step = sext16(w)
                if step == 0:
                    break
                a += step * 4
        k += 1
    return out, stats


# ---------------------------------------------------------------------------------------------

class CodeView:
    """Code words of a module by link address (flat array; None outside code sections)."""

    def __init__(self, m):
        from array import array
        lo = min(a for _, a, _ in m.code)
        hi = max(a + n for _, a, n in m.code)
        self.base = lo
        self.n = (hi - lo) // 4
        self.arr = array('I', bytes(4 * self.n))
        self.ok = bytearray(self.n)
        for name, a, n in m.code:
            ws = m.cwords[name]
            i0 = (a - lo) // 4
            self.arr[i0:i0 + len(ws)] = array('I', ws)
            self.ok[i0:i0 + len(ws)] = b'\x01' * len(ws)
        # import stubs (two words each, wherever the import table puts them) are not code
        self.stub_words = 0
        for a in m.stub_addrs:
            for x in (a, a + 4):
                i = (x - lo) >> 2
                if 0 <= i < self.n and self.ok[i]:
                    self.ok[i] = 0
                    self.stub_words += 1

    def get(self, a, default=None):
        i = (a - self.base) >> 2
        if 0 <= i < self.n and self.ok[i] and not a & 3:
            return self.arr[i]
        return default

    def __getitem__(self, a):
        v = self.get(a)
        if v is None:
            raise KeyError(a)
        return v

    def __contains__(self, a):
        i = (a - self.base) >> 2
        return 0 <= i < self.n and self.ok[i] == 1 and not a & 3

    def items(self):
        arr, ok, base = self.arr, self.ok, self.base
        for i in range(self.n):
            if ok[i]:
                yield base + 4 * i, arr[i]


class ModInfo:
    """Per module analysis result (link addresses)."""

    def __init__(self, m):
        self.m = m
        self.funcs = {}         # entry -> Func
        self.tables = {}        # jr address -> JumpTable
        self.stats = Counter()
        self.anomalies = []


class JumpTable:
    __slots__ = ('jr', 'base', 'count', 'targets', 'how')

    def __init__(self, jr, base, count, targets, how):
        self.jr, self.base, self.count, self.targets, self.how = jr, base, count, targets, how


class Func:
    __slots__ = ('entry', 'end', 'insns', 'dslots', 'labels', 'tails', 'calls', 'hash', 'kind',
                 'jrs', 'holes')

    def __init__(self, entry):
        self.entry = entry
        self.end = entry
        self.insns = set()      # addresses walked as ordinary instructions
        self.dslots = set()     # addresses walked as delay slots
        self.labels = set()     # in-function control transfer targets
        self.tails = set()      # out-of-function transfer targets (link addresses)
        self.calls = set()      # internal call targets (jal/bal)
        self.jrs = []           # indirect jr addresses
        self.hash = None
        self.kind = 'seed'
        self.holes = 0


class Analyzer:
    def __init__(self, disc, quiet=False):
        self.disc = disc
        self.quiet = quiet
        self.log_lines = []

    def log(self, *a):
        s = ' '.join(str(x) for x in a)
        self.log_lines.append(s)
        if not self.quiet:
            print(s, flush=True)

    # ---- per module helpers
    def setup_module(self, m, ext):
        """Word access and relocation lookup tables for module m."""
        m.ext = ext or {}
        m.stub_addrs = set(a for imp in m.prx.imports() for _, a in imp['funcs'])
        m.code_ranges = sorted((a, a + n) for _, a, n in m.code)
        m.code_starts = [r[0] for r in m.code_ranges]
        m.words = CodeView(m)

    @staticmethod
    def is_code(m, a):
        """A recompilable code word: inside a code section and not an import stub."""
        return a in m.words

    @staticmethod
    def code_range_of(m, a):
        i = bisect_right(m.code_starts, a) - 1
        if i >= 0 and m.code_ranges[i][0] <= a < m.code_ranges[i][1]:
            return m.code_ranges[i]
        return None

    def reloc_kind(self, m, a):
        """('int'|'ext'|None, Reloc/ExtReloc)."""
        r = m.relmap.get(a)
        if r is not None:
            return 'int', r
        r = m.ext.get(a)
        if r is not None:
            return 'ext', r
        return None, None

    # ---- jump tables
    def resolve_tables(self, mi):
        m = mi.m
        W = m.words
        rel = m.relmap
        jrs = [a for a, w in W.items() if classify(w) == C_JR]
        tables = {}

        def find_def(a, reg, limit):
            k = a - 4
            for _ in range(limit):
                w = W.get(k)
                if w is None:
                    return None, None
                if self.writes(w) == reg:
                    return k, w
                k -= 4
            return None, None

        starts = []
        pending = []
        for a in jrs:
            w = W[a]
            rx = (w >> 21) & 31
            la, lw = find_def(a, rx, 8)
            if la is None or lw >> 26 != 35:
                mi.stats['jr_indirect_no_table'] += 1
                tables[a] = JumpTable(a, None, 0, [], 'any')
                continue
            rb = (lw >> 21) & 31
            off = sext16(lw)
            T = None
            idx = None
            lrk, lr = self.reloc_kind(m, la)
            aa, aw = find_def(la, rb, 8)
            if aa is not None and aw >> 26 == 0 and aw & 63 == 0x21:
                p, q = (aw >> 21) & 31, (aw >> 16) & 31
                for x, y in ((p, q), (q, p)):
                    xa, xw = find_def(aa, x, 12)
                    if xa is None:
                        continue
                    xk, xr = self.reloc_kind(m, xa)
                    if xw >> 26 == 9 and xk == 'int' and xr.type == R_MIPS_LO16:
                        sa, sw = find_def(xa, (xw >> 21) & 31, 12)
                        sk, sr = self.reloc_kind(m, sa) if sa is not None else (None, None)
                        if sa is not None and sw >> 26 == 15 and sk == 'int' and sr.type == R_MIPS_HI16:
                            T = (((sw & 0xFFFF) << 16) + sext16(xw) + m.seg_vaddr(xr.aseg) + off) & 0xFFFFFFFF
                            ya, yw = find_def(aa, y, 12)
                            if ya is not None and yw >> 26 == 0 and yw & 63 == 0 and (yw >> 6) & 31 == 2:
                                idx = ((yw >> 16) & 31, ya)
                            break
                    if xw >> 26 == 15 and xk == 'int' and xr.type == R_MIPS_HI16 and lrk == 'int' and lr.type == R_MIPS_LO16:
                        T = (((xw & 0xFFFF) << 16) + off + m.seg_vaddr(lr.aseg)) & 0xFFFFFFFF
                        ya, yw = find_def(aa, y, 12)
                        if ya is not None and yw >> 26 == 0 and yw & 63 == 0 and (yw >> 6) & 31 == 2:
                            idx = ((yw >> 16) & 31, ya)
                        break
            if T is None:
                mi.stats['jr_indirect_no_table'] += 1
                tables[a] = JumpTable(a, None, 0, [], 'any')
                continue
            N = None
            if idx is not None:
                ireg, ia = idx
                k = ia - 4
                for _ in range(24):
                    w2 = W.get(k)
                    if w2 is None:
                        break
                    if w2 >> 26 == 11 and (w2 >> 21) & 31 == ireg:
                        N = w2 & 0xFFFF
                        break
                    if self.writes(w2) == ireg:
                        break
                    k -= 4
            Nh = None
            if N is None:
                # bound check on a copy of the index: nearest sltiu feeding a branch
                k = (aa if aa is not None else a) - 4
                for _ in range(20):
                    w2 = W.get(k)
                    if w2 is None:
                        break
                    if w2 >> 26 == 11:
                        Nh = w2 & 0xFFFF
                        break
                    k -= 4
            starts.append(T)
            pending.append((a, T, N, Nh))
        starts = sorted(set(starts))
        for a, T, N, Nh in pending:
            targets = []
            how = 'bounded' if N is not None else ('heuristic' if Nh is not None else 'scan')
            i = bisect_right(starts, T)
            limit = starts[i] if i < len(starts) else T + 4 * 4096
            n = N if N is not None else (limit - T) // 4
            for k in range(n):
                wa = T + 4 * k
                r = rel.get(wa)
                if r is None or r.type != R_MIPS_32 or not self.is_code(m, r.target):
                    if N is not None:
                        mi.anomalies.append('table %08x entry %d at %08x not a code pointer' % (T, k, wa))
                    break
                if N is None and abs(r.target - a) > 0x40000:
                    break
                targets.append(r.target)
            if Nh is not None and Nh != len(targets):
                mi.stats['jump_tables_scan_bound_mismatch'] += 1
                mi.anomalies.append('table %08x for jr %08x: scanned %d entries, nearest sltiu says %d' % (T, a, len(targets), Nh))
            tables[a] = JumpTable(a, T, len(targets), targets, how)
            mi.stats['jump_tables_' + how] += 1
        mi.tables = tables
        return tables

    @staticmethod
    def writes(w):
        """GPR written (cheap subset good enough for the jump table slice)."""
        op = w >> 26
        if op == 0:
            fn = w & 63
            if fn in (8, 12, 13, 15, 17, 19, 24, 25, 26, 27, 28, 29, 46, 47):
                return None
            return (w >> 11) & 31
        if 8 <= op <= 15 or op in (32, 33, 34, 35, 36, 37, 38, 48):
            return (w >> 16) & 31
        if op == 31:
            fn = w & 63
            return (w >> 16) & 31 if fn in (0, 4) else (w >> 11) & 31
        if op == 3:
            return 31
        return None

    # ---- code pointers
    def code_pointers(self, mi, table_words):
        m = mi.m
        ptrs = set()
        for _, lst in m.relsecs:
            for r in lst:
                if r.type == R_MIPS_32 and r.addr not in table_words:
                    if self.code_range_of(m, r.target):
                        ptrs.add(r.target)
                        mi.stats['ptr_r32'] += 1
                elif r.type == R_MIPS_HI16 and r.target is not None:
                    if self.code_range_of(m, r.target):
                        ptrs.add(r.target)
                        mi.stats['ptr_hilo'] += 1
        # lui (HI16) + addiu (LO16) through a register, for luis shared by several uses
        W = m.words
        for a, w in W.items():
            if w >> 26 == 9:
                rk, r = self.reloc_kind(m, a)
                if rk != 'int' or r.type != R_MIPS_LO16:
                    continue
                rs = (w >> 21) & 31
                k = a - 4
                for _ in range(16):
                    w2 = W.get(k)
                    if w2 is None:
                        break
                    if self.writes(w2) == rs:
                        rk2, r2 = self.reloc_kind(m, k)
                        if w2 >> 26 == 15 and rk2 == 'int' and r2.type == R_MIPS_HI16:
                            t = (((w2 & 0xFFFF) << 16) + sext16(w) + m.seg_vaddr(r.aseg)) & 0xFFFFFFFF
                            if self.code_range_of(m, t) and t not in ptrs:
                                ptrs.add(t)
                                mi.stats['ptr_hilo_flow'] += 1
                        break
                    if classify(w2) != C_NORMAL:
                        break
                    k -= 4
        return ptrs

    # ---- function extents
    def walk(self, mi, e, hi):
        m = mi.m
        W = m.words
        f = Func(e)
        work = [e]
        while work:
            a = work.pop()
            while True:
                if not (e <= a < hi):
                    f.tails.add(a)
                    break
                if a in f.insns:
                    break
                w = W.get(a)
                if w is None:
                    f.tails.add(a)
                    break
                f.insns.add(a)
                c = classify(w)
                if c == C_NORMAL:
                    a += 4
                    continue
                d = a + 4
                if d in W:
                    f.dslots.add(d)
                else:
                    mi.anomalies.append('delay slot of %08x outside code' % a)
                if c == C_BRANCH:
                    t = btarget(a, w)
                    work.append(t)
                    a += 8
                    continue
                if c == C_B:
                    a = btarget(a, w)
                    continue
                if c == C_BAL:
                    t = btarget(a, w)
                    f.calls.add(t)
                    if (w >> 21) & 31 == 0 and (w >> 16) & 31 in (17, 19):
                        pass
                    a += 8
                    continue
                if c == C_J:
                    rk, r = self.reloc_kind(m, a)
                    if rk == 'int' and r.type == R_MIPS_26:
                        t = r.target
                        if e <= t < hi:
                            a = t
                            continue
                        f.tails.add(t)
                    break
                if c == C_JAL:
                    rk, r = self.reloc_kind(m, a)
                    if rk == 'int' and r.type == R_MIPS_26 and self.code_range_of(m, r.target):
                        f.calls.add(r.target)
                    a += 8
                    continue
                if c == C_JALR:
                    a += 8
                    continue
                if c == C_JRRA:
                    break
                if c == C_JR:
                    f.jrs.append(a)
                    jt = mi.tables.get(a)
                    if jt:
                        for t in jt.targets:
                            work.append(t)
                        if jt.how == 'any':
                            # computed jump without a table: any instruction up to the bound
                            work.extend(range(e, hi, 4))
                    break
        allv = f.insns | f.dslots
        f.end = max(allv) + 4
        # labels: in-function targets of branches / jumps / tables
        for a in f.insns:
            w = W[a]
            c = classify(w)
            if c in (C_BRANCH, C_B):
                t = btarget(a, w)
                if e <= t < f.end and (t in f.insns or t in f.dslots):
                    f.labels.add(t)
            elif c == C_J:
                rk, r = self.reloc_kind(m, a)
                if rk == 'int' and r.type == R_MIPS_26 and e <= r.target < hi:
                    f.labels.add(r.target)
            elif c == C_JR:
                jt = mi.tables.get(a)
                if jt:
                    for t in jt.targets:
                        if e <= t < hi:
                            f.labels.add(t)
                    if jt.how == 'any':
                        f.labels |= f.insns
        f.holes = (f.end - e) // 4 - len(allv)
        return f

    def analyze_module(self, mi, ext_seeds):
        m = mi.m
        W = m.words
        tables = self.resolve_tables(mi)
        table_words = set()
        for jt in tables.values():
            for k in range(jt.count):
                table_words.add(jt.base + 4 * k)
        ptrs = self.code_pointers(mi, table_words)
        seeds = {}

        def seed(a, why):
            if a not in seeds and self.is_code(m, a):
                seeds[a] = why

        seed(m.entry, 'entry')
        for ex in m.prx.exports():
            for nid, a in ex['funcs']:
                seed(a, 'export')
        for a in sorted(ext_seeds):
            seed(a, 'extref')
        for a, w in W.items():
            c = classify(w)
            if c == C_JAL:
                rk, r = self.reloc_kind(m, a)
                if rk == 'int' and r.type == R_MIPS_26:
                    seed(r.target, 'call')
            elif c == C_BAL:
                seed(btarget(a, w), 'bal')
        for a in sorted(ptrs):
            seed(a, 'pointer')
        funcs = {}
        entries = sorted(seeds)
        dirty = set(entries)
        it = 0
        while True:
            it += 1
            for e in sorted(dirty):
                i = bisect_right(entries, e)
                hi = entries[i] if i < len(entries) else None
                cr = self.code_range_of(m, e)
                if hi is None or hi > cr[1]:
                    hi = cr[1]
                f = self.walk(mi, e, hi)
                f.kind = seeds[e]
                funcs[e] = f
            new = set()
            for f in funcs.values():
                for t in f.tails:
                    if t not in seeds and self.is_code(m, t):
                        new.add(t)
            why = 'tail'
            if not new:
                # gaps: code not covered by any function
                cov = []
                for e in entries:
                    f = funcs[e]
                    cov.append((e, f.end))
                cov.sort()
                for s, n in m.code_ranges:
                    a = s
                    ci = 0
                    for (cs, ce) in cov:
                        if ce <= a:
                            continue
                        if cs >= n:
                            break
                        if cs > a:
                            g = a
                            while g < cs and W.get(g, 0) == 0:
                                g += 4
                            if g < cs:
                                new.add(g)
                        a = max(a, ce)
                    if a < n:
                        g = a
                        while g < n and W.get(g, 0) == 0:
                            g += 4
                        if g < n:
                            new.add(g)
                why = 'gap'
            if not new:
                break
            for t in new:
                seeds[t] = why
            old = entries
            entries = sorted(seeds)
            dirty = set(new)
            for t in new:
                i = bisect_right(old, t) - 1
                if i >= 0 and funcs[old[i]].end > t:
                    dirty.add(old[i])
        mi.funcs = funcs
        mi.stats['iterations'] = it
        for f in funcs.values():
            mi.stats['funcs_' + f.kind] += 1
            mi.stats['holes'] += f.holes
        return funcs

    # ---- hashing
    def func_key(self, mi, f):
        """Canonical identity of a function instance."""
        m = mi.m
        W = m.words
        e = f.entry
        n = (f.end - e) // 4
        parts = [struct.pack('<I', n)]
        rel = []
        for k in range(n):
            a = e + 4 * k
            w = W.get(a, 0)
            rk, r = self.reloc_kind(m, a)
            tag = 0
            extra = 0
            if rk is not None:
                if r.type == R_MIPS_HI16:
                    tag, w = 1, w & 0xFFFF0000
                elif r.type == R_MIPS_LO16:
                    tag, w = 2, w & 0xFFFF0000
                elif r.type == R_MIPS_26:
                    if rk == 'int' and e <= r.target < f.end:
                        tag, extra = 3, r.target - e
                    else:
                        tag = 4
                    w = w & 0xFC000000
                elif r.type == R_MIPS_32:
                    tag, w = 5, 0
                if rk == 'ext':
                    tag |= 8
            parts.append(struct.pack('<IBi', w, tag, extra))
        for a in sorted(f.jrs):
            jt = mi.tables.get(a)
            if jt:
                parts.append(struct.pack('<ii', a - e, -1 if jt.how == 'any' else jt.count))
                parts.append(struct.pack('<%di' % jt.count, *[t - e for t in jt.targets]))
        # reachability is derived from the bytes above plus the region bound
        parts.append(struct.pack('<i', -1))
        return hashlib.sha1(b''.join(parts)).hexdigest()[:16]


def merge_site(a, b):
    """Two instances' values of one site: same callee at different distances stays direct with the
    target read back from the relocated instruction (delta None), anything else is dynamic."""
    if a == b:
        return a
    if a is not None and b is not None and a[0] == b[0]:
        return (a[0], None)
    return None


def site_values(A, mi, f):
    """{site key: (callee hash, callee entry - entry) or None} for one instance."""
    out = {}
    for key in transfer_sites(A, mi, f):
        t = site_target(A, mi, f, key)
        g = mi.funcs.get(t) if t is not None else None
        out[key] = (g.hash, t - f.entry) if g is not None else None
    return out


def compact(A, mi, f):
    """What codegen needs about one instance of a unique function."""
    m = mi.m
    e = f.entry
    n = (f.end - e) // 4
    words = [m.words.get(e + 4 * k, 0) for k in range(n)]
    rels = {}
    for k in range(n):
        rk, r = A.reloc_kind(m, e + 4 * k)
        if rk is not None:
            inside = r.type == R_MIPS_26 and rk == 'int' and e <= r.target < f.end
            rels[k] = (rk, r.type, (r.target - e) if inside else None)
    tables = {}
    for a in f.jrs:
        jt = mi.tables.get(a)
        if jt:
            tg = sorted(f.insns) if jt.how == 'any' else jt.targets
            tables[(a - e) // 4] = [t - e for t in tg]
    anyjr = [(a - e) // 4 for a in f.jrs if mi.tables.get(a) is not None and mi.tables[a].how == 'any']
    return dict(words=words, rels=rels, tables=tables, anyjr=anyjr,
                insns=sorted((a - e) // 4 for a in f.insns),
                dslots=sorted((a - e) // 4 for a in f.dslots),
                labels=sorted((a - e) // 4 for a in f.labels),
                where='%s:%08x' % (m.rel, e), kind=f.kind)


def transfer_sites(A, mi, f):
    """Keys of out-of-function transfer sites: ('call', off) jal/bal, ('jump', off) j/b to
    another function, ('fall', off) fall-through at the end, ('table', off, k) table entries."""
    m = mi.m
    W = m.words
    keys = []
    e = f.entry
    for a in sorted(f.insns):
        w = W[a]
        c = classify(w)
        if c == C_JAL:
            rk, r = A.reloc_kind(m, a)
            if rk == 'int' and r.type == R_MIPS_26:
                keys.append(('call', a - e))
        elif c == C_BAL:
            keys.append(('call', a - e))
        elif c == C_J:
            rk, r = A.reloc_kind(m, a)
            if rk == 'int' and r.type == R_MIPS_26 and r.target not in f.labels:
                keys.append(('jump', a - e))
        elif c in (C_BRANCH, C_B):
            if btarget(a, w) not in f.labels:
                keys.append(('jump', a - e))
        elif c == C_JR:
            jt = mi.tables.get(a)
            if jt:
                for k, t in enumerate(jt.targets):
                    if t not in f.labels:
                        keys.append(('table', a - e, k))
        if c == C_NORMAL and a + 4 not in f.insns and a + 4 not in f.dslots:
            keys.append(('fall', a - e))
        if c in (C_BRANCH, C_BAL, C_JAL, C_JALR) and a + 8 not in f.insns:
            keys.append(('fall', a + 4 - e))
    return keys


def site_target(A, mi, f, key):
    m = mi.m
    W = m.words
    a = f.entry + key[1]
    w = W.get(a)
    if key[0] == 'fall':
        return a + 4
    c = classify(w)
    if key[0] == 'call':
        if c == C_BAL:
            return btarget(a, w)
        rk, r = A.reloc_kind(m, a)
        return r.target if rk == 'int' else None
    if key[0] == 'jump':
        if c == C_J:
            rk, r = A.reloc_kind(m, a)
            return r.target if rk == 'int' else None
        return btarget(a, w)
    if key[0] == 'table':
        jt = mi.tables.get(a)
        return jt.targets[key[2]] if jt and key[2] < len(jt.targets) else None
    return None


def run(disc, max_modules=None, quiet=False):
    """Analyze every module, one at a time; returns the disc level result."""
    t0 = time.time()
    A = Analyzer(disc, quiet)
    disc_dir = os.path.join(GAMES, 'fs', disc)
    mods, skipped = disc_modules(disc_dir)
    extra = extra_modules(disc)
    mods = mods + extra
    if max_modules:
        mods = mods[:max_modules]
    A.log('%s: %d plain modules (%d decrypted), %d skipped (not plain ELF): %s' % (
        disc, len(mods), len(extra), len(skipped), ' '.join(os.path.basename(r) for r, _ in skipped)))
    paths = dict(mods)
    main = Module(paths['SYSDIR/BOOT.BIN'], disc, 'SYSDIR/BOOT.BIN') if 'SYSDIR/BOOT.BIN' in paths else None
    stage_rels = [r for r, _ in mods if r.startswith('USRDIR/stage/')]
    rlc = load_rlc(disc, stage_rels) if stage_rels else {}
    ext_seeds_main = set()
    rlc_stats = Counter()
    for rel in stage_rels:
        if rlc.get(rel):
            st = Module(paths[rel], disc, rel)
            ext, stt = parse_rlc(st, main, rlc[rel])
            rlc_stats.update(stt)
            for r in ext.values():
                if r.type in (R_MIPS_26, R_MIPS_32, R_MIPS_HI16) and r.target is not None and main.is_code(r.target):
                    ext_seeds_main.add(r.target)
    A.log('stage relocations from .rlc: %s; mgp_main entry points referenced by stages: %d' % (
        dict(rlc_stats), len(ext_seeds_main)))

    uniq = {}
    full = {}
    dec = {}
    ninst = Counter()
    modtab = []
    by_key = {}
    total = Counter()
    n_insn = 0
    code_words = 0
    covered = 0
    anomalies = []
    for rel, path in mods:
        m = main if rel == 'SYSDIR/BOOT.BIN' else Module(path, disc, rel)
        if m.key in by_key:
            by_key[m.key]['dups'].append(rel)
            continue
        ext = None
        if rlc.get(rel):
            ext, _ = parse_rlc(m, main, rlc[rel])
        A.setup_module(m, ext)
        mi = ModInfo(m)
        A.analyze_module(mi, ext_seeds_main if m is main else set())
        bad = set(mi.funcs) & m.stub_addrs
        if bad:
            raise ValueError('%s: import stubs taken as functions: %s' % (rel, sorted(bad)[:8]))
        mi.stats['stub_words_excluded'] = m.words.stub_words
        for f in mi.funcs.values():
            fk = A.func_key(mi, f)
            f.hash = fk[:16]
            if f.hash in full and full[f.hash] != fk:
                raise ValueError('64-bit function hash collision %s' % f.hash)
            full[f.hash] = fk
        for e in sorted(mi.funcs):
            f = mi.funcs[e]
            h = f.hash
            ninst[h] += 1
            n_insn += (f.end - e) // 4
            covered += len(f.insns | f.dslots)
            if h not in uniq:
                uniq[h] = compact(A, mi, f)
            sv = site_values(A, mi, f)
            d = dec.get(h)
            if d is None:
                dec[h] = sv
            else:
                for k, v in sv.items():
                    if k in d and d[k] != v:
                        d[k] = merge_site(d[k], v)
        code_words += sum(n // 4 for _, _, n in m.code)
        rec = dict(rel=rel, file=m.file, name=m.name, key=m.key, seg0_vaddr=m.seg0_vaddr,
                   seg0_filesz=m.seg0_filesz, funcs=[(e - m.seg0_vaddr, mi.funcs[e].hash, mi.funcs[e].kind)
                                                     for e in sorted(mi.funcs)],
                   ncode=sum(n for _, _, n in m.code), dups=[], stats=dict(mi.stats))
        by_key[m.key] = rec
        modtab.append(rec)
        total.update(mi.stats)
        anomalies += [(rel, x) for x in mi.anomalies]
        if not quiet:
            print('  %-44s %5d funcs %s' % (rel, len(mi.funcs), dict(mi.stats)), flush=True)
        # drop the module's working set
        mi.funcs = None
        m.words = None
        m.cwords = None
    sstats = Counter()
    for h, d in dec.items():
        for k, v in d.items():
            sstats[('direct_' if v else 'dynamic_') + k[0] + ('_readback' if v and v[1] is None else '')] += 1
    n_uinsn = sum(len(u['words']) for u in uniq.values())
    A.log('analysis %.1fs' % (time.time() - t0))
    summary = dict(
        disc=disc, version=ANALYSIS_VERSION,
        modules=len(mods), unique_modules=len(modtab),
        skipped=[r for r, _ in skipped], decrypted=[r for r, _ in extra],
        code_words=code_words, covered_words=covered,
        functions=sum(len(r['funcs']) for r in modtab), unique_functions=len(uniq),
        instructions=n_insn, unique_instructions=n_uinsn,
        stats=dict(total), rlc=dict(rlc_stats), sites=dict(sstats),
        anomalies=anomalies[:200], anomaly_count=len(anomalies),
        seconds=round(time.time() - t0, 1),
    )
    for h, u in uniq.items():
        u['sites'] = dec[h]
        u['ninst'] = ninst[h]
    return A, summary, uniq, modtab


def extra_modules(disc):
    """Encrypted disc modules decrypted by decrypt_prx (work/recomp/<DISC>/decrypted/)."""
    d = os.path.join(WORK, disc, 'decrypted')
    out = []
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.endswith('.prx'):
                out.append(('USRDIR/modules/' + f, os.path.join(d, f)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('disc')
    ap.add_argument('--modules', type=int, default=None)
    ap.add_argument('--quiet', action='store_true')
    args = ap.parse_args()
    disc = args.disc
    out_dir = os.path.join(WORK, disc)
    os.makedirs(out_dir, exist_ok=True)
    A, summary, uniq, modtab = run(disc, args.modules, args.quiet)
    A.log(json.dumps({k: v for k, v in summary.items() if k not in ('skipped', 'anomalies')}, indent=1))
    with open(os.path.join(out_dir, 'analysis.json'), 'w') as fh:
        json.dump(dict(summary=summary), fh)  # the module table is in analysis.pkl
    with open(os.path.join(out_dir, 'analysis.pkl'), 'wb') as fh:
        pickle.dump(dict(disc=disc, version=ANALYSIS_VERSION, funcs=uniq, modules=modtab, summary=summary), fh,
                    protocol=pickle.HIGHEST_PROTOCOL)
    with open(os.path.join(out_dir, 'analyze.log'), 'w') as fh:
        fh.write('\n'.join(A.log_lines) + '\n')


if __name__ == '__main__':
    main()
