// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine recomp: the interface between generated game code and the runtime.
// Generated files include only this header.
#pragma once
#include <cstdint>
#include <cstring>

namespace rc {

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int8_t s8;
typedef int16_t s16;
typedef int32_t s32;
typedef int64_t s64;

// Layout mirror of PPSSPP's MIPSState (Core/MIPS/MIPS.h). runtime.cpp static_asserts every offset.
struct Ctx {
	u32 r[32];
	union {
		float f[32];
		u32 fi[32];
		s32 fs[32];
	};
	union {
		float v[128];
		u32 vi[128];
	};
	u32 t[16];
	u32 vfpuCtrl[16];
	float vt[16];
	u32 padLoHi;
	union {
		struct {
			u32 pc;
			u32 lo;
			u32 hi;
			u32 fcr31;
			u32 fpcond;
		};
		u32 other[6];
	};
	u32 nextPC;
	int downcount;
	bool inDelaySlot;
	int llBit;
};

typedef void (*GuestFn)(Ctx *c, u32 fb);

// Fast memory: PPSSPP maps every PSP view (and its mirrors) at g_base + address.
extern u8 *g_base;

inline u8 *host(u32 a) { return g_base + a; }

inline u32 rd32(u32 a) { u32 v; memcpy(&v, host(a), 4); return v; }
inline u8 rd8(u32 a) { return *host(a); }
inline u16 rd16_slow(u32 a);
inline u16 rd16(u32 a) {
	if ((a & 0xBFA00000) == 0x04200000)
		return rd16_slow(a);
	u16 v; memcpy(&v, host(a), 2); return v;
}
inline float rdf(u32 a) { float v; memcpy(&v, host(a), 4); return v; }
inline void wr32(u32 a, u32 v) { memcpy(host(a), &v, 4); }
inline void wr8(u32 a, u8 v) { *host(a) = v; }
void wr16_slow(u32 a, u16 v);
inline void wr16(u32 a, u16 v) {
	if ((a & 0xBFA00000) == 0x04200000) {
		wr16_slow(a, v);
		return;
	}
	memcpy(host(a), &v, 2);
}
inline void wrf(u32 a, float v) { memcpy(host(a), &v, 4); }

u16 depth_mirror_read16(u32 a);
inline u16 rd16_slow(u32 a) { return depth_mirror_read16(a); }

// Relocated fields, read back from the (already relocated) instruction in guest memory.
inline u32 insn(u32 a) { return rd32(a); }
inline u32 imm16(u32 a) { return rd32(a) & 0xFFFF; }
inline u32 jtarget(u32 a) { return (a & 0xF0000000) | ((rd32(a) & 0x03FFFFFF) << 2); }

// Control transfer out of a function.
void call(Ctx *c, u32 target, u32 ret);      // jal/jalr: r[31] already set by the caller
void tailcall(Ctx *c, u32 target);           // j / jr to code outside this function
void reconcile(Ctx *c, u32 ret);             // after a direct call returned with c->pc != ret

// Cycle budget expired at a block head: CoreTiming, interrupts, thread switches, frame end.
void check(Ctx *c, u32 pc);

// Instructions the generator leaves to the runtime.
void vfpu(Ctx *c, u32 op, u32 pc);           // one VFPU instruction, PPSSPP semantics
void interp(Ctx *c, u32 op, u32 pc);         // any other instruction not translated natively
void syscall(Ctx *c, u32 op, u32 next_pc);   // inline syscall in game code
void brk(Ctx *c, u32 op, u32 pc);            // break

// Host floating point state for guest FPU ops (rounding mode / flush-to-zero from fcr31).
void fpu_sync(Ctx *c);                       // after ctc1 to fcr31

}  // namespace rc
