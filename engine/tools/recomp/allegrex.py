#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
"""Allegrex (PSP MIPS32 + Allegrex + FPU + VFPU) decoder.

Instruction identity comes from allegrex_tables.py, generated from PPSSPP's MIPSTables.cpp
(gen_tables.py), and is walked exactly like MIPSGetInstruction(). On top of that this module
gives operand fields, a semantic kind used by the analyzer / code generator, branch targets,
and a short disassembly.

    python3 allegrex.py <hexword> [...]
"""
import struct
import sys

from allegrex_tables import FLAGS, ENCODINGS, BITS, TABLE_OF, TABLES

F = FLAGS
IS_VFPU = F['IS_VFPU']
IS_FPU = F['IS_FPU']
IS_JUMP = F['IS_JUMP']
IS_CONDBRANCH = F['IS_CONDBRANCH']
LIKELY = F['LIKELY']
DELAYSLOT = F['DELAYSLOT']
BAD_INSTRUCTION = F['BAD_INSTRUCTION']
IN_MEM = F['IN_MEM']
OUT_MEM = F['OUT_MEM']

_ENC_INDEX = {n: i for i, n in enumerate(ENCODINGS)}
_LEVELS = []
for _n in ENCODINGS:
    _shift, _bits = BITS[_ENC_INDEX[_n]]
    _t = TABLE_OF[_n]
    _LEVELS.append((_shift, (1 << _bits) - 1, TABLES[_t] if _t else None))


def lookup(w):
    """PPSSPP's MIPSGetInstruction: ('ins', name, interp, flags, cycles) or None."""
    e = TABLES['tableImmediate'][w >> 26]
    while e is not None and e[0] == 'enc':
        shift, mask, table = _LEVELS[_ENC_INDEX[e[1]]]
        if table is None:
            return None
        e = table[(w >> shift) & mask]
    return e


def cycles(w):
    """MIPSGetInstructionCycleEstimate: table cycles, 1 for undecodable words."""
    e = lookup(w)
    return e[4] if e else 1


def info_flags(w):
    """MIPSGetInfo(op).value."""
    e = lookup(w)
    return e[3] if e else BAD_INSTRUCTION


# Semantic kinds (what the code generator emits).
K_INVALID = 'invalid'      # undecodable or no interpreter function: rc::interp
K_ALU = 'alu'
K_LOAD = 'load'
K_STORE = 'store'
K_BRANCH = 'branch'        # conditional relative branch (GPR, FPU or VFPU condition)
K_J = 'j'
K_JAL = 'jal'
K_JR = 'jr'
K_JALR = 'jalr'
K_FPU = 'fpu'
K_VFPU = 'vfpu'            # everything with IS_VFPU except the bv* branches: rc::vfpu
K_SYSCALL = 'syscall'
K_BREAK = 'break'
K_NOP = 'nop'              # sync, special3 0x18, cache, dis.int: no guest-visible effect
K_SYSTEM = 'system'        # cop0, eret, halt, me2c, mfic/mtic, ll/sc, CallRepl: rc::interp

_KIND_BY_INTERP = {
    'Int_IType': K_ALU, 'Int_RType3': K_ALU, 'Int_RType2': K_ALU, 'Int_MulDivType': K_ALU,
    'Int_ShiftType': K_ALU, 'Int_Allegrex': K_ALU, 'Int_Allegrex2': K_ALU, 'Int_Special3': K_ALU,
    'Int_ITypeMem': None, 'Int_FPULS': None,
    'Int_RelBranch': K_BRANCH, 'Int_RelBranchRI': K_BRANCH, 'Int_FPUBranch': K_BRANCH,
    'Int_VBranch': K_BRANCH,
    'Int_mxc1': K_FPU, 'Int_FPU2op': K_FPU, 'Int_FPU3op': K_FPU, 'Int_FPUComp': K_FPU,
    'Int_Syscall': K_SYSCALL, 'Int_Break': K_BREAK,
    'Int_Sync': K_NOP, 'Int_Cache': K_NOP, 'Int_Interrupt': K_NOP,
    'Int_StoreSync': K_SYSTEM, 'Int_Cop0': K_SYSTEM, 'Int_Eret': K_SYSTEM, 'Int_Halt': K_SYSTEM,
    'Int_Me2C': K_SYSTEM, 'Int_Special2': K_SYSTEM, 'Int_CallReplacement': K_SYSTEM,
}

GPR = ['zero', 'at', 'v0', 'v1', 'a0', 'a1', 'a2', 'a3', 't0', 't1', 't2', 't3', 't4', 't5', 't6', 't7',
       's0', 's1', 's2', 's3', 's4', 's5', 's6', 's7', 't8', 't9', 'k0', 'k1', 'gp', 'sp', 'fp', 'ra']


class Insn:
    __slots__ = ('w', 'name', 'interp', 'flags', 'cyc', 'kind', 'op', 'rs', 'rt', 'rd', 'sa', 'fn',
                 'imm', 'simm')

    def __init__(self, w):
        self.w = w
        self.op = w >> 26
        self.rs = (w >> 21) & 31
        self.rt = (w >> 16) & 31
        self.rd = (w >> 11) & 31
        self.sa = (w >> 6) & 31
        self.fn = w & 63
        self.imm = w & 0xFFFF
        self.simm = self.imm - 0x10000 if self.imm & 0x8000 else self.imm
        e = lookup(w)
        if e is None:
            self.name, self.interp, self.flags, self.cyc = 'unk', None, BAD_INSTRUCTION, 1
        else:
            _, self.name, self.interp, self.flags, self.cyc = e
        self.kind = self._kind()

    def _kind(self):
        it = self.interp
        if it is None:
            return K_INVALID
        if it == 'Int_JumpType':
            return K_JAL if self.op == 3 else K_J
        if it == 'Int_JumpRegType':
            return K_JALR if self.fn == 9 else K_JR
        if it in ('Int_ITypeMem', 'Int_FPULS'):
            return K_STORE if self.flags & OUT_MEM else K_LOAD
        if it == 'Int_VBranch':
            return K_BRANCH
        if self.flags & IS_VFPU:
            return K_VFPU
        k = _KIND_BY_INTERP.get(it)
        if k is None:
            raise ValueError('unclassified interpreter function %s (%08x)' % (it, self.w))
        return k

    # Control flow
    @property
    def is_branch(self):          # conditional relative branch, incl. bal forms
        return self.kind == K_BRANCH

    @property
    def is_likely(self):
        return bool(self.flags & LIKELY)

    @property
    def has_delay(self):
        return bool(self.flags & DELAYSLOT)

    @property
    def links(self):              # writes ra (jal, bltzal family) or rd (jalr)
        return self.kind in (K_JAL, K_JALR) or (self.interp == 'Int_RelBranchRI' and self.rt >= 16)

    @property
    def is_cti(self):             # any control transfer with a delay slot
        return self.kind in (K_BRANCH, K_J, K_JAL, K_JR, K_JALR)

    def branch_target(self, pc):
        return (pc + 4 + (self.simm << 2)) & 0xFFFFFFFF

    def jump_target(self, pc):
        return ((pc & 0xF0000000) | ((self.w & 0x03FFFFFF) << 2)) & 0xFFFFFFFF

    def always_taken(self):
        """Unconditional relative branch (b / bal): beq x,x, bgez/bgezal zero, blez zero."""
        if self.kind != K_BRANCH:
            return False
        if self.interp == 'Int_RelBranch':
            if self.op in (4, 20) and self.rs == self.rt:
                return True
            if self.op in (6, 22) and self.rs == 0:
                return True
            return False
        if self.interp == 'Int_RelBranchRI':
            return self.rs == 0 and (self.rt & 3) in (1, 3)
        return False

    def never_taken(self):
        if self.kind != K_BRANCH:
            return False
        if self.interp == 'Int_RelBranch':
            if self.op in (5, 21) and self.rs == self.rt:
                return True
            if self.op in (7, 23) and self.rs == 0:
                return True
            return False
        if self.interp == 'Int_RelBranchRI':
            return self.rs == 0 and (self.rt & 3) in (0, 2)
        return False

    # GPR dataflow (enough for jump table and pointer analysis)
    def gpr_written(self):
        """GPR index written by this instruction, or None (r0 writes are dropped)."""
        k = self.kind
        r = None
        if k == K_ALU:
            it = self.interp
            if it == 'Int_IType' or it == 'Int_Special3':
                r = self.rt
            elif it == 'Int_MulDivType':
                r = self.rd if self.fn in (16, 18) else None
            else:
                r = self.rd
        elif k == K_LOAD:
            r = self.rt if self.interp == 'Int_ITypeMem' else None
        elif k == K_JAL:
            r = 31
        elif k == K_JALR:
            r = self.rd
        elif k == K_BRANCH and self.links:
            r = 31
        elif k == K_FPU and self.interp == 'Int_mxc1' and self.rs in (0, 2):
            r = self.rt
        elif k == K_VFPU and self.interp == 'Int_Mftv' and not (self.rs & 4):
            r = self.rt
        elif k == K_SYSTEM:
            if self.interp == 'Int_StoreSync' or (self.interp == 'Int_Special2' and self.fn == 36):
                r = self.rt
            elif self.interp == 'Int_Cop0':
                r = self.rd if self.rs == 14 else (self.rt if self.rs in (0, 2, 10, 11) else None)
        elif k == K_SYSCALL:
            r = 2
        return r if r else None

    def dis(self, pc=0):
        n = self.name
        k = self.kind
        g = GPR
        if self.w == 0:
            return 'nop'
        if k == K_ALU:
            it = self.interp
            if it == 'Int_IType':
                if self.op == 15:
                    return '%s %s, 0x%x' % (n, g[self.rt], self.imm)
                v = self.imm if self.op >= 12 else self.simm
                return '%s %s, %s, %s' % (n, g[self.rt], g[self.rs], hex(v))
            if it == 'Int_ShiftType':
                if self.fn in (0, 2, 3):
                    nn = 'rotr' if self.fn == 2 and self.rs & 1 else n
                    return '%s %s, %s, %d' % (nn, g[self.rd], g[self.rt], self.sa)
                nn = 'rotrv' if self.fn == 6 and self.sa & 1 else n
                return '%s %s, %s, %s' % (nn, g[self.rd], g[self.rt], g[self.rs])
            if it == 'Int_MulDivType':
                if self.fn in (16, 18):
                    return '%s %s' % (n, g[self.rd])
                if self.fn in (17, 19):
                    return '%s %s' % (n, g[self.rs])
                return '%s %s, %s' % (n, g[self.rs], g[self.rt])
            if it in ('Int_Allegrex', 'Int_Allegrex2'):
                return '%s %s, %s' % (n, g[self.rd], g[self.rt])
            if it == 'Int_RType2':
                return '%s %s, %s' % (n, g[self.rd], g[self.rs])
            if it == 'Int_Special3':
                if self.fn == 0:
                    return 'ext %s, %s, %d, %d' % (g[self.rt], g[self.rs], self.sa, self.rd + 1)
                return 'ins %s, %s, %d, %d' % (g[self.rt], g[self.rs], self.sa, self.rd + 1 - self.sa)
            return '%s %s, %s, %s' % (n, g[self.rd], g[self.rs], g[self.rt])
        if k in (K_LOAD, K_STORE):
            r = ('f%d' % self.rt) if self.interp == 'Int_FPULS' else g[self.rt]
            return '%s %s, %d(%s)' % (n, r, self.simm, g[self.rs])
        if k == K_BRANCH:
            t = self.branch_target(pc)
            if self.interp == 'Int_RelBranch' and self.op in (4, 5, 20, 21):
                return '%s %s, %s, 0x%08x' % (n, g[self.rs], g[self.rt], t)
            if self.interp in ('Int_RelBranch', 'Int_RelBranchRI'):
                return '%s %s, 0x%08x' % (n, g[self.rs], t)
            if self.interp == 'Int_VBranch':
                return '%s %d, 0x%08x' % (n, (self.w >> 18) & 7, t)
            return '%s 0x%08x' % (n, t)
        if k in (K_J, K_JAL):
            return '%s 0x%08x' % (n, self.jump_target(pc))
        if k == K_JR:
            return 'jr %s' % g[self.rs]
        if k == K_JALR:
            return 'jalr %s, %s' % (g[self.rd], g[self.rs])
        if k == K_FPU:
            if self.interp == 'Int_mxc1':
                return '%s %s, %s%d' % (n, g[self.rt], 'fcr' if self.rs in (2, 6) else 'f', self.rd)
            if self.interp == 'Int_FPU3op':
                return '%s f%d, f%d, f%d' % (n, self.sa, self.rd, self.rt)
            if self.interp == 'Int_FPU2op':
                return '%s f%d, f%d' % (n, self.sa, self.rd)
            if self.interp == 'Int_FPUComp':
                return '%s f%d, f%d' % (n, self.rd, self.rt)
        if k == K_SYSCALL:
            return 'syscall 0x%x' % ((self.w >> 6) & 0xFFFFF)
        if k == K_VFPU and self.interp in ('Int_SV', 'Int_SVQ'):
            return '%s vr%d, %d(%s)' % (n, ((self.w >> 16) & 31) | ((self.w & 3) << 5), self.simm & ~3, g[self.rs])
        if k == K_VFPU:
            return '%s (%08x)' % (n, self.w)
        return '%s (%08x)' % (n, self.w)


_cache = {}


def decode(w):
    i = _cache.get(w)
    if i is None:
        i = Insn(w)
        if len(_cache) < 1 << 20:
            _cache[w] = i
    return i


def words(data, off=0, n=None):
    if n is None:
        n = (len(data) - off) // 4
    return struct.unpack_from('<%dI' % n, data, off)


if __name__ == '__main__':
    for a in sys.argv[1:]:
        w = int(a, 16)
        i = decode(w)
        print('%08x %-10s kind=%-8s interp=%-18s cyc=%d  %s' % (w, i.name, i.kind, i.interp, i.cyc, i.dis()))
