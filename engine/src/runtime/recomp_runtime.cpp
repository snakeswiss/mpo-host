// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine recomp runtime: runs statically recompiled game code on PPSSPP's HLE kernel.
//

#include "recomp_runtime.h"
#include "mpo_testenv.h"
#include "recomp_abi.h"
#include "recomp_modules_abi.h"
#include "recomp_hooks.h"

void mpo_game_init();  // src/game/mpo_game.cpp
#if __has_include("../savempo/savempo.h")
#define MPO_CUSTOM_MAPS 1        // the custom maps' part, when a package brings it (src/savempo)
void mpo_savempo_init();
#endif
void mpo_controls_init();  // src/controls/controls.cpp
void mpo_lanoff_init();  // src/lanoff/lanoff.cpp
void mpo_nativeui_init();  // src/nativeui/nativeui.cpp
#include "fiber.h"
#include "../net/net_hooks.h"

#include <atomic>
#include <cstdarg>
#include <cstddef>
#include <cstdio>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <unordered_map>
#include <tuple>
#include <unordered_set>
#include <vector>

#include "Common/Log.h"
#include "Core/Core.h"
#include "Core/CoreTiming.h"
#include "Core/HLE/HLE.h"
#include "Core/HLE/ReplaceTables.h"
#include "Core/HLE/sceKernelThread.h"
#include "Core/MIPS/Interpreter.h"
#include "Core/MIPS/MIPS.h"
#include "Core/MIPS/MIPSAnalyst.h"
#include "Core/MIPS/MIPSTables.h"
#include "Core/MemMap.h"
#include "recomp_fault.h"
#include "recomp_hang.h"

#include <algorithm>

#if defined(__GNUC__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Winvalid-offsetof"
#endif
static_assert(offsetof(MIPSState, r) == offsetof(rc::Ctx, r), "Ctx layout: r");
static_assert(offsetof(MIPSState, f) == offsetof(rc::Ctx, f), "Ctx layout: f");
static_assert(offsetof(MIPSState, v) == offsetof(rc::Ctx, v), "Ctx layout: v");
static_assert(offsetof(MIPSState, vfpuCtrl) == offsetof(rc::Ctx, vfpuCtrl), "Ctx layout: vfpuCtrl");
static_assert(offsetof(MIPSState, pc) == offsetof(rc::Ctx, pc), "Ctx layout: pc");
static_assert(offsetof(MIPSState, lo) == offsetof(rc::Ctx, lo), "Ctx layout: lo");
static_assert(offsetof(MIPSState, hi) == offsetof(rc::Ctx, hi), "Ctx layout: hi");
static_assert(offsetof(MIPSState, fcr31) == offsetof(rc::Ctx, fcr31), "Ctx layout: fcr31");
static_assert(offsetof(MIPSState, fpcond) == offsetof(rc::Ctx, fpcond), "Ctx layout: fpcond");
static_assert(offsetof(MIPSState, nextPC) == offsetof(rc::Ctx, nextPC), "Ctx layout: nextPC");
static_assert(offsetof(MIPSState, downcount) == offsetof(rc::Ctx, downcount), "Ctx layout: downcount");
static_assert(offsetof(MIPSState, inDelaySlot) == offsetof(rc::Ctx, inDelaySlot), "Ctx layout: inDelaySlot");
static_assert(offsetof(MIPSState, llBit) == offsetof(rc::Ctx, llBit), "Ctx layout: llBit");
#if defined(__GNUC__)
#pragma GCC diagnostic pop
#endif

namespace rcgen_rt {
inline bool g_fall = false;  // next entry is a fall-through (exact timing)
}

namespace {

using rc::Ctx;
using rc::GuestFn;
using rc::u32;
using rc::u64;

const u32 kJrRa = 0x03E00008;
const u32 kNever = 0xFFFFFFFF;
const size_t kFiberStack = 8 * 1024 * 1024;

inline bool IsSyscall(u32 w) { return (w & 0xFC00003F) == 0x0000000C; }

// Guest address -> host function. Covers 0x08000000-0x0BFFFFFF (all user and extra RAM).
const u32 kTableBase = 0x08000000;
const u32 kTableSize = 0x04000000;
const u32 kPageShift = 12;  // entries per page = 4096 (16 KB of guest code)
GuestFn *g_pages[(kTableSize >> 2) >> kPageShift];

inline u32 Norm(u32 a) { return a & 0x3FFFFFFF; }

GuestFn Lookup(u32 addr) {
	u32 a = Norm(addr) - kTableBase;
	if (a >= kTableSize || (a & 3))
		return nullptr;
	u32 idx = a >> 2;
	GuestFn *page = g_pages[idx >> kPageShift];
	return page ? page[idx & ((1u << kPageShift) - 1)] : nullptr;
}

void SetEntry(u32 addr, GuestFn fn) {
	u32 a = Norm(addr) - kTableBase;
	if (a >= kTableSize || (a & 3))
		return;
	u32 idx = a >> 2;
	GuestFn *&page = g_pages[idx >> kPageShift];
	if (!page) {
		if (!fn)
			return;
		page = (GuestFn *)calloc(1u << kPageShift, sizeof(GuestFn));
	}
	page[idx & ((1u << kPageShift) - 1)] = fn;
}

struct LoadedModule {
	u32 base;
	u32 size;
	std::string name;
	const rc::ModuleRecord *rec;
	u64 key = 0;
};

struct ThreadFiber {
	int uid = 0;
	rc::Fiber *fiber = nullptr;
};

MIPSState *g_mips = nullptr;
u64 g_targetTicks = 0;
rc::Fiber *g_host = nullptr;
rc::Fiber *g_curFiber = nullptr;
ThreadFiber *g_curTF = nullptr;
std::unordered_map<int, ThreadFiber *> g_threads;
// Filled by static initializers of the generated code: constructed on first use.
std::unordered_map<u64, const rc::ModuleRecord *> &Records() {
	static std::unordered_map<u64, const rc::ModuleRecord *> m;
	return m;
}
std::vector<LoadedModule> g_loaded;
std::unordered_set<u32> g_missed;
std::unordered_set<u32> g_helperSeen;
// Fibers whose thread was reset or deleted. Never resumed; freed when not running.
std::vector<rc::Fiber *> g_graveyard;

// ---- hooks ----
struct ParsedPattern {
	std::vector<rc::u8> bytes;
	std::vector<bool> mask;
};

ParsedPattern ParsePattern(const std::string &p) {
	ParsedPattern out;
	size_t i = 0;
	while (i < p.size()) {
		if (p[i] == ' ') {
			i++;
			continue;
		}
		if (p[i] == '?') {
			out.bytes.push_back(0);
			out.mask.push_back(false);
			i++;
			if (i < p.size() && p[i] == '?')
				i++;
			continue;
		}
		out.bytes.push_back((rc::u8)strtoul(p.substr(i, 2).c_str(), nullptr, 16));
		out.mask.push_back(true);
		i += 2;
	}
	return out;
}

const int kMaxHooks = 64;
struct InstalledHook {
	rc::HookDef def;
	GuestFn original = nullptr;
	bool active = false;
};
std::vector<rc::HookDef> g_hookDefs;
std::vector<rc::PatchDef> g_patchDefs;
InstalledHook g_hooks[kMaxHooks];
int g_numHooks = 0;
std::unordered_map<u32, int> g_hookByAddr;      // normalized guest address -> hook slot
std::unordered_map<const void *, int> g_hookBySlot;  // &fp[idx] -> hook slot
std::unordered_set<u32> g_replInstalled;  // addresses routed to PPSSPP function replacements

#ifndef MPO_PRODUCT
// Test-only: guest code entered from a hook runs in the guest's rounding mode.
template <int N>
void CheckedOriginal(Ctx *c, u32 fb) {
	MpoCheckRoundingMode(g_mips, MPO_FP_GUEST);
	g_hooks[N].original(c, fb);
}
#endif

template <int N>
void HookTramp(Ctx *c, u32 fb) {
#ifdef MPO_PRODUCT
	g_hooks[N].def.fn(c, fb, g_hooks[N].original);
#else
	MpoCheckRoundingMode(g_mips, MPO_FP_GUEST);
	g_hooks[N].def.fn(c, fb, &CheckedOriginal<N>);
	MpoCheckRoundingMode(g_mips, MPO_FP_GUEST);
#endif
}

typedef void (*TrampFn)(Ctx *, u32);
template <int... N>
struct TrampTable {
	static constexpr TrampFn table[sizeof...(N)] = {&HookTramp<N>...};
};
template <int... N>
constexpr TrampFn TrampTable<N...>::table[sizeof...(N)];

template <int Max, int... N>
struct MakeTramps : MakeTramps<Max - 1, Max - 1, N...> {};
template <int... N>
struct MakeTramps<0, N...> : TrampTable<N...> {};

const TrampFn *g_tramps = MakeTramps<kMaxHooks>::table;
Recomp::Stats g_stats;
bool g_abortOnMiss = false;
FILE *g_rlog = nullptr;

#ifdef MPO_PRODUCT
// A product writes no hook or patch line (names and addresses).
void RLog(const char *, ...) {}
#else
void RLog(const char *fmt, ...) {
	char buf[1024];
	va_list args;
	va_start(args, fmt);
	vsnprintf(buf, sizeof(buf), fmt, args);
	va_end(args);
	fprintf(stderr, "recomp: %s\n", buf);
	if (g_rlog) {
		fprintf(g_rlog, "%s\n", buf);
		fflush(g_rlog);
	}
}
#endif

const LoadedModule *ModuleAt(u32 addr) {
	u32 a = Norm(addr);
	for (const auto &m : g_loaded) {
		if (a >= Norm(m.base) && a < Norm(m.base) + m.size)
			return &m;
	}
	return nullptr;
}

std::string Describe(u32 addr) {
	char buf[160];
	const LoadedModule *m = ModuleAt(addr);
	if (m)
		snprintf(buf, sizeof(buf), "%08x (%s+%06x)", addr, m->name.c_str(), Norm(addr) - Norm(m->base));
	else
		snprintf(buf, sizeof(buf), "%08x", addr);
	return buf;
}

// Entry of the compiled function that holds pc (0: none in the 64 KB below it).
u32 FuncEntryAt(u32 pc) {
	u32 a = pc & ~3u;
	for (int n = 0; n < 16384; n++, a -= 4) {
		if (Lookup(a))
			return a;
	}
	return 0;
}

// ---- fibers and scheduling ----

void RunUntil(Ctx *c, u32 expected);

void FiberEntry(void *arg) {
	(void)arg;
	// A new fiber starts in host mode, like SwitchTo.
	RestoreHostRoundingMode(true);
	RunUntil((Ctx *)g_mips, kNever);
}

void SwitchTo(rc::Fiber *f, ThreadFiber *tf) {
	rc::Fiber *from = g_curFiber;
	g_curFiber = f;
	g_curTF = tf;
	g_stats.fiberSwitches++;
	if (tf)
		rchang::ThreadSwitch(tf->uid);
	// Fibers keep their own FP mode but PPSSPP tracks one flag: always switch in host mode.
	RestoreHostRoundingMode(true);
	rc::fiber_switch(from, f);
}

void Reap() {
	for (size_t i = 0; i < g_graveyard.size();) {
		if (g_graveyard[i] != g_curFiber) {
			rc::fiber_destroy(g_graveyard[i]);
			g_graveyard[i] = g_graveyard.back();
			g_graveyard.pop_back();
		} else {
			i++;
		}
	}
}

ThreadFiber *FiberFor(int uid) {
	ThreadFiber *&tf = g_threads[uid];
	if (!tf) {
		tf = new ThreadFiber();
		tf->uid = uid;
	}
	if (!tf->fiber)
		tf->fiber = rc::fiber_create(FiberEntry, tf, kFiberStack);
	return tf;
}

bool MustYield() {
	return coreState != CORE_RUNNING_CPU || CoreTiming::GetTicks(g_mips) > g_targetTicks;
}

void YieldToHost() {
	g_stats.yields++;
	RestoreHostRoundingMode();
	SwitchTo(g_host, nullptr);
}

// Make sure this fiber runs the PPSSPP current thread and the core may run; blocks otherwise.
void Sync(Ctx *c) {
	(void)c;
#ifndef MPO_PRODUCT
	bool switched = false;
#endif
	for (;;) {
		int cur = __KernelGetCurThread();
		if (cur == 0) {
			YieldToHost();
#ifndef MPO_PRODUCT
			switched = true;
#endif
			continue;
		}
		ThreadFiber *tf = FiberFor(cur);
		if (tf->fiber != g_curFiber) {
			SwitchTo(tf->fiber, tf);
#ifndef MPO_PRODUCT
			switched = true;
#endif
			continue;
		}
		if (MustYield()) {
			YieldToHost();
#ifndef MPO_PRODUCT
			switched = true;
#endif
			continue;
		}
		ApplyHostRoundingMode(g_mips);
#ifndef MPO_PRODUCT
		MpoCheckRoundingMode(g_mips, switched ? MPO_FP_RESUME : MPO_FP_GUEST);
#endif
		return;
	}
}

// Between two blocks, as in MIPSInterpret_RunUntil: host loop when due, Advance while downcount < 0.
void SyncAndAdvance(Ctx *c) {
	for (;;) {
		Sync(c);
		if (c->downcount >= 0)
			return;
		RestoreHostRoundingMode();
		CoreTiming::Advance(g_mips);
	}
}

// ---- HLE ----

void Hle(Ctx *c, u32 op, u32 syscallPC, u32 nextPC) {
	rchang::Syscall(c, op, nextPC);
	c->pc = nextPC;
	RestoreHostRoundingMode();
	const int thread = __KernelGetCurThread();
	CallSyscallWithPC(g_mips, MIPSOpcode(op), syscallPC);
	rchang::SyscallDone(c, __KernelGetCurThread() == thread);
}

int Cycles(u32 op) {
	return MIPSGetInstructionCycleEstimate(MIPSOpcode(op));
}

// A syscall reached through memory code (stubs, PPSSPP fake syscalls): charged like the
// interpreter, the instructions before it first, the syscall itself after the HLE call.
void HleCharged(Ctx *c, int before, u32 op, u32 syscallPC, u32 nextPC) {
	c->downcount -= before;
	Hle(c, op, syscallPC, nextPC);
	c->downcount -= Cycles(op);
}

// ---- interpreter fallback (dev builds; misses are logged) ----

void InterpUntil(Ctx *c, u32 stop, bool skipFirstLookup = false) {
	for (;;) {
		if (c->pc == stop && !c->inDelaySlot)
			return;
		if (skipFirstLookup) {
			skipFirstLookup = false;
		} else if (!c->inDelaySlot) {
			GuestFn fn = Lookup(c->pc);
			if (fn) {
				fn(c, c->pc);
				continue;
			}
		}
		MIPSOpcode op = Memory::Read_Instruction(c->pc);
		int cycles = MIPSGetInstructionCycleEstimate(op);
		MIPS_InterpretSingleStep(g_mips);
		ApplyHostRoundingMode(g_mips);
#ifndef MPO_PRODUCT
		MpoCheckRoundingMode(g_mips, MPO_FP_GUEST);
#endif
		c->downcount -= cycles;
		g_stats.interpretedOps++;
		// Never stop in a delay slot: the thread context does not hold inDelaySlot/nextPC.
		if (c->inDelaySlot)
			continue;
		if (c->downcount < 0 || __KernelGetCurThread() != (g_curTF ? g_curTF->uid : 0) || coreState != CORE_RUNNING_CPU)
			SyncAndAdvance(c);
	}
}

// A guest function that has no recompiled code (dev builds), as a GuestFn.
void InterpFn(Ctx *c, u32 fb) {
	c->pc = fb;
	InterpUntil(c, c->r[31], true);
}

bool ModuleMatches(const std::string &want, const std::string &name) {
	return want.empty() || want == name;
}

void ApplyPatches(const std::string &name, u32 base, u32 size) {
	for (const rc::PatchDef &p : g_patchDefs) {
		if (!ModuleMatches(p.module, name))
			continue;
		u32 from = 0;
		int count = 0;
		for (;;) {
			u32 m = rc::find_pattern(base, base + size, p.pattern, from);
			if (!m)
				break;
			memcpy(rc::host(m + p.offset), p.bytes.data(), p.bytes.size());
			count++;
			from = m + 1;
			if (!p.all)
				break;
		}
		RLog("patch %s in %s: %d applied", p.name.c_str(), name.c_str(), count);
	}
}

void ApplyHooks(const std::string &name, u32 base, u32 size, const rc::ModuleRecord *rec);

void NoteMiss(u32 target, const char *kind) {
	// Kernel memory below user space only holds code PPSSPP writes itself (HLE helper threads of
	// utility dialogs, async IO): interpreted by design, not a miss.
	u32 n = Norm(target);
	if (n >= 0x08000000 && n < 0x08800000) {
		g_stats.helperCalls++;
		if (g_helperSeen.insert(n).second)
			RLog("hle helper %s %08x interpreted", kind, n);
		return;
	}
	g_stats.misses++;
	if (g_missed.insert(Norm(target)).second) {
		g_stats.missedAddresses++;
		RLog("miss %s %s", kind, Describe(target).c_str());
#ifndef MPO_PRODUCT
		WARN_LOG(Log::CPU, "recomp: miss %s %s, interpreted", kind, Describe(target).c_str());
#endif
	}
	if (g_abortOnMiss) {
		RLog("aborting on miss (strict test mode)");
		abort();
	}
}

void StubFn(Ctx *c, u32 addr);

// Execute whatever is at c->pc: a recompiled function, a kernel stub, or a miss.
void Step(Ctx *c) {
	u32 pc = c->pc;
	GuestFn fn = Lookup(pc);
	if (fn) {
		fn(c, pc);
		return;
	}
	if (!Memory::IsValid4AlignedAddress(pc)) {
		RLog("jump to invalid address %08x (ra %s)", pc, Describe(c->r[31]).c_str());
		Core_ExecException(pc, c->r[31], ExecExceptionType::JUMP);
		return;
	}
	u32 w0 = Memory::Read_Instruction(pc).encoding;
	u32 w1 = Memory::Read_Instruction(pc + 4).encoding;
	(void)0;
	if (w0 == kJrRa && IsSyscall(w1)) {
		// PPSSPP fake syscalls (thread/callback/interrupt return) and import stubs.
		HleCharged(c, Cycles(w0), w1, pc + 4, c->r[31]);
		return;
	}
	if (w0 == 0x3C1F0800 && w1 == kJrRa) {
		// The idle thread: lui ra, 0x0800; jr ra; syscall _sceKernelIdle.
		u32 w2 = Memory::Read_Instruction(pc + 8).encoding;
		c->r[31] = 0x08000000;
		HleCharged(c, Cycles(w0) + Cycles(w1), w2, pc + 8, 0x08000000);
		return;
	}
	rcgen_rt::g_fall = false;
	NoteMiss(pc, "entry");
	InterpUntil(c, c->r[31]);
}

void RunUntil(Ctx *c, u32 expected) {
	for (;;) {
		SyncAndAdvance(c);
		if (c->pc == expected)
			return;
		Step(c);
	}
}

void StubFn(Ctx *c, u32 addr) {
	const bool fell = rcgen_rt::g_fall;
	rcgen_rt::g_fall = false;
	g_stats.stubCalls++;
	// The jump ended the caller's block: same entry check as a compiled function.
	if (!fell && c->downcount < 0)
		rc::check(c, addr);
	u32 w0 = rc::rd32(addr), w1 = rc::rd32(addr + 4);
	if (w0 == kJrRa && IsSyscall(w1)) {
		u32 ra = c->r[31];
		HleCharged(c, Cycles(w0), w1, addr + 4, ra);
		RunUntil(c, ra);
		return;
	}
	if ((w0 >> 26) == 2) {
		// Import resolved to another game module: j target; nop.
		u32 t = (addr & 0xF0000000) | ((w0 & 0x03FFFFFF) << 2);
		c->downcount -= Cycles(w0) + Cycles(w1);
		rc::tailcall(c, t);
		return;
	}
	RLog("unknown stub at %s: %08x %08x", Describe(addr).c_str(), w0, w1);
	c->pc = c->r[31];
}

// Routes calls of a function entry through a hook slot (SetEntry + the fp slot of its body).
bool InstallAt(u32 target, const rc::HookDef &d) {
	GuestFn orig = Lookup(target);
	if (!orig)
		orig = InterpFn;
	int slot = -1;
	for (int i = 0; i < g_numHooks; i++) {
		if (g_hooks[i].def.name == d.name && g_hooks[i].original == orig)
			slot = i;
		if (g_tramps[i] == orig)
			slot = i;  // already hooked through the shared slot
	}
	if (slot < 0) {
		if (g_numHooks >= kMaxHooks) {
			RLog("hook %s: too many hooks", d.name.c_str());
			return false;
		}
		slot = g_numHooks++;
		g_hooks[slot].def = d;
		g_hooks[slot].original = orig;
		g_hooks[slot].active = true;
	}
	SetEntry(target, g_tramps[slot]);
	g_hookByAddr[Norm(target)] = slot;
	for (const LoadedModule &m : g_loaded) {
		if (!m.rec || target < m.base || target >= m.base + m.size)
			continue;
		for (u32 i = 0; i < m.rec->numFuncs; i++) {
			if (m.base + m.rec->funcs[i].off == target && m.rec->funcs[i].idx < m.rec->fpCount) {
				m.rec->fp[m.rec->funcs[i].idx] = g_tramps[slot];
				break;
			}
		}
	}
	RLog("hook %s at %s (slot %d)", d.name.c_str(), Describe(target).c_str(), slot);
	return true;
}

// A PPSSPP function replacement (memcpy, memset...), run exactly like Int_CallReplacement and the
// interpreter's block rules: the CallRepl op costs its own cycle and ends the block.
void ReplacementHook(Ctx *c, u32 fb, GuestFn original) {
	for (;;) {
		MIPSOpcode op = ReadExecutedOp(fb);
		if ((op.encoding & 0xFF000000) != MIPS_CALL_REPLACEMENT_OP) {
			original(c, fb);  // dropped (code changed) or never installed for this address
			return;
		}
		const ReplacementTableEntry *entry = GetReplacementFunc(op.encoding & MIPS_REPLACEMENT_INDEX_MASK);
		if (!entry || !entry->replaceFunc || (entry->flags & (REPFLAG_DISABLED | REPFLAG_HOOKENTER | REPFLAG_HOOKEXIT))) {
			original(c, fb);
			return;
		}
		g_stats.replacementCalls++;
		c->pc = fb;
		RestoreHostRoundingMode();
		int cycles = entry->replaceFunc(g_mips);
		ApplyHostRoundingMode(g_mips);
#ifndef MPO_PRODUCT
		MpoCheckRoundingMode(g_mips, MPO_FP_GUEST);
#endif
		const int opCycles = MIPSGetInstructionCycleEstimate(op);
		if (cycles < 0) {
			// Sliced: same pc, runs again after the block end.
			c->downcount += cycles;
			c->downcount -= opCycles;
			rc::check(c, fb);
			continue;
		}
		u32 ra = c->r[31];
		c->pc = ra;
		c->downcount -= cycles + opCycles;
		if (c->downcount < 0)
			rc::check(c, ra);
		return;
	}
}

// PPSSPP's REPFLAG_HOOKENTER hooks run at one instruction X inside a function (function + hook
// offset): the interpreter calls them whenever it reaches X. Compiled code calls the hook at the
// entry E of the compiled function holding X, after the entry's own downcount check, when that
// gives the hook the same inputs: straight-line code from E to X that writes none of the registers
// the hook reads and no memory, and no branch of that function back into (E, X]. Inputs per hook,
// from Core/HLE/ReplaceTables.cpp; hooks not listed stay unsupported (logged).
struct EnterHookInputs {
	const char *name;
	u32 regs;  // guest GPRs the hook reads
};
const EnterHookInputs kEnterHookInputs[] = {
	{"openseason_data_decode", (1u << MIPS_REG_A0) | (1u << MIPS_REG_A1) | (1u << MIPS_REG_V0)},
};
struct EnterHook {
	u32 at;  // X
	const ReplacementTableEntry *entry;
	int logged = 0;
};
std::unordered_map<u32, EnterHook> g_enterHooks;  // normalized E -> hook

// The hook op still at X and enabled: what Int_CallReplacement would find there.
bool EnterHookLive(const EnterHook &h) {
	const MIPSOpcode op = ReadExecutedOp(h.at);
	return (op.encoding & 0xFF000000) == MIPS_CALL_REPLACEMENT_OP &&
		GetReplacementFunc(op.encoding & MIPS_REPLACEMENT_INDEX_MASK) == h.entry && h.entry->replaceFunc &&
		!(h.entry->flags & REPFLAG_DISABLED);
}

void EnterHookFn(Ctx *c, u32 fb, GuestFn original) {
	auto it = g_enterHooks.find(Norm(fb));
	if (it != g_enterHooks.end() && EnterHookLive(it->second) && !rcgen_rt::g_fall && c->downcount < 0) {
		rc::check(c, fb);  // the body's entry check, which the interpreter passes before X
		it = g_enterHooks.find(Norm(fb));  // other threads ran: modules may have come and gone
	}
	if (it != g_enterHooks.end() && EnterHookLive(it->second)) {
		EnterHook &h = it->second;
		if (h.logged < 4) {
			h.logged++;
			RLog("replacement hook %s at %08x: a0 %08x a1 %08x v0 %08x%s", h.entry->name, h.at, c->r[MIPS_REG_A0], c->r[MIPS_REG_A1],
				c->r[MIPS_REG_V0], Memory::IsVRAMAddress(c->r[MIPS_REG_A1]) ? " (end in VRAM)" : "");
		}
		const u32 pc = c->pc;
		c->pc = h.at;
		RestoreHostRoundingMode();
		h.entry->replaceFunc(g_mips);  // a hook's result is not used (Int_CallReplacement)
		ApplyHostRoundingMode(g_mips);
#ifndef MPO_PRODUCT
		MpoCheckRoundingMode(g_mips, MPO_FP_GUEST);
#endif
		c->pc = pc;
	}
	original(c, fb);
}

bool InstallEnterHook(u32 x, const ReplacementTableEntry *entry) {
	u32 regs = 0;
	for (const EnterHookInputs &h : kEnterHookInputs) {
		if (!strcmp(h.name, entry->name))
			regs = h.regs;
	}
	const LoadedModule *m = ModuleAt(x);
	if (!regs || !m)
		return false;
	u32 e = x;
	while (!Lookup(e)) {
		if (Norm(e) <= Norm(m->base) || x - e >= 64 * 4)
			return false;
		e -= 4;
	}
	for (u32 a = e; a < x; a += 4) {
		const MIPSOpcode op = Memory::Read_Instruction(a);
		const MIPSInfo info = MIPSGetInfo(op);
		if (info & (IS_CONDBRANCH | IS_JUMP | OUT_MEM | IS_SYSCALL))
			return false;
		const MIPSGPReg out = MIPSAnalyst::GetOutGPReg(op);
		if (out >= 0 && out < 32 && (regs & (1u << out)))
			return false;
	}
	// The rest of the function, up to the next compiled entry: no branch back into (E, X].
	for (u32 a = e; Norm(a) < Norm(m->base) + m->size && (a == e || !Lookup(a)); a += 4) {
		const MIPSOpcode op = Memory::Read_Instruction(a);
		const MIPSInfo info = MIPSGetInfo(op);
		u32 target = 0;
		if (info & IS_CONDBRANCH)
			target = a + 4 + ((u32)(int16_t)(op.encoding & 0xFFFF) << 2);
		else if ((op.encoding >> 26) == 2 || (op.encoding >> 26) == 3)
			target = (a & 0xF0000000) | ((op.encoding & 0x03FFFFFF) << 2);
		if (target && Norm(target) > Norm(e) && Norm(target) <= Norm(x))
			return false;
	}
	g_enterHooks[Norm(e)] = EnterHook{x, entry};
	static const rc::HookDef def = {"hookenter", "", "", 0, &EnterHookFn};
	rc::HookDef d = def;
	d.name = std::string("hookenter_") + entry->name;
	if (!InstallAt(e, d))
		return false;
	RLog("replacement hook %s at %08x: called at the compiled entry %s", entry->name, x, Describe(e).c_str());
	return true;
}

void ApplyHooks(const std::string &name, u32 base, u32 size, const rc::ModuleRecord *rec) {
	for (const rc::HookDef &d : g_hookDefs) {
		if (!ModuleMatches(d.module, name))
			continue;
#ifndef MPO_PRODUCT
		if (d.name != "SetStage" && mpo_test_nohook(d.name.c_str())) {
			RLog("hook %s: off (MPO_TEST_NOHOOK)", d.name.c_str());
			continue;
		}
#endif
		u32 m = rc::find_pattern(base, base + size, d.pattern);
		if (!m) {
			RLog("hook %s: pattern not found in %s", d.name.c_str(), name.c_str());
			continue;
		}
		u32 target = m + d.offset;
		GuestFn orig = Lookup(target);
		if (!orig)
			orig = InterpFn;
		int slot = -1;
		for (int i = 0; i < g_numHooks; i++) {
			if (g_hooks[i].def.name == d.name && g_hooks[i].original == orig)
				slot = i;
			if (g_tramps[i] == orig)
				slot = i;  // already hooked through the shared slot
		}
		if (slot < 0) {
			if (g_numHooks >= kMaxHooks) {
				RLog("hook %s: too many hooks", d.name.c_str());
				continue;
			}
			slot = g_numHooks++;
			g_hooks[slot].def = d;
			g_hooks[slot].original = orig;
			g_hooks[slot].active = true;
		}
		SetEntry(target, g_tramps[slot]);
		g_hookByAddr[Norm(target)] = slot;
		if (rec) {
			for (u32 i = 0; i < rec->numFuncs; i++) {
				if (base + rec->funcs[i].off == target && rec->funcs[i].idx < rec->fpCount) {
					rec->fp[rec->funcs[i].idx] = g_tramps[slot];
					break;
				}
			}
		}
		RLog("hook %s at %s (slot %d)", d.name.c_str(), Describe(target).c_str(), slot);
	}
}

// ---- patch sets ----
// Switching runs on the emulator thread only (Init, RunLoopUntil, module load and unload).

struct PatchSetState {
	const rc::PatchSet *set = nullptr;
	bool on = false;
	// While on, exclusive variants in table slots and hook originals: (where, before, variant).
	std::vector<std::tuple<GuestFn *, GuestFn, GuestFn>> slots;
	std::vector<std::tuple<int, GuestFn, GuestFn>> hookOrigs;
};

// One set applied to one loaded module.
struct PatchApplied {
	const rc::PatchSet *set = nullptr;
	u32 base = 0;
	std::vector<std::pair<u32, u32>> words;                  // address, original word
	std::vector<std::tuple<u32, GuestFn, GuestFn>> entries;  // address, entry before, variant
};

std::vector<PatchSetState> &PatchSets() {
	static std::vector<PatchSetState> v;
	return v;
}
std::vector<PatchApplied> g_patchApplied;
std::mutex g_patchMutex;  // guards g_patchWant and g_patchPending (C API from any thread)
std::vector<char> g_patchWant;
std::vector<std::pair<int, bool>> g_patchPending;
std::atomic<bool> g_patchRequested{false};  // lets every slice skip the lock

int HookSlotOf(GuestFn fn) {
	for (int i = 0; i < g_numHooks; i++) {
		if (g_tramps[i] == fn)
			return i;
	}
	return -1;
}

// Puts `before` back where `variant` is, also when a hook wrapped the variant since.
void RevertSlot(GuestFn *slot, GuestFn before, GuestFn variant) {
	if (*slot == variant) {
		*slot = before;
		return;
	}
	int k = HookSlotOf(*slot);
	if (k >= 0 && g_hooks[k].original == variant)
		g_hooks[k].original = before;
}

void RevertEntry(u32 addr, GuestFn before, GuestFn variant) {
	GuestFn cur = Lookup(addr);
	if (cur == variant) {
		SetEntry(addr, before);
		return;
	}
	int k = HookSlotOf(cur);
	if (k >= 0 && g_hooks[k].original == variant)
		g_hooks[k].original = before;
}

// Exclusive variants replace their body everywhere: table slot, or the original of the hook
// that wraps it.
void PatchSetGlobalOn(PatchSetState &st) {
	std::unordered_set<GuestFn *> seen;
	for (u32 m = 0; m < st.set->numMods; m++) {
		const rc::PatchModule &pm = st.set->mods[m];
		auto it = Records().find(pm.key);
		const rc::ModuleRecord *rec = it != Records().end() ? it->second : nullptr;
		if (!rec || !rec->fp)
			continue;
		for (u32 i = 0; i < pm.numFuncs; i++) {
			const rc::PatchFunc &f = pm.funcs[i];
			if (!f.exclusive || f.idx >= rec->fpCount)
				continue;
			GuestFn *slot = &rec->fp[f.idx];
			if (!seen.insert(slot).second)
				continue;
			int k = HookSlotOf(*slot);
			if (k >= 0) {
				if (g_hooks[k].original != f.fn) {
					st.hookOrigs.emplace_back(k, g_hooks[k].original, f.fn);
					g_hooks[k].original = f.fn;
				}
			} else if (*slot != f.fn) {
				st.slots.emplace_back(slot, *slot, f.fn);
				*slot = f.fn;
			}
		}
	}
}

void PatchSetGlobalOff(PatchSetState &st) {
	for (size_t i = st.hookOrigs.size(); i-- > 0;) {
		auto &[k, before, variant] = st.hookOrigs[i];
		if (g_hooks[k].original == variant)
			g_hooks[k].original = before;
	}
	for (size_t i = st.slots.size(); i-- > 0;) {
		auto &[slot, before, variant] = st.slots[i];
		RevertSlot(slot, before, variant);
	}
	st.hookOrigs.clear();
	st.slots.clear();
}

// Guest words and entries of one module. The module must hold the set's original words.
bool PatchSetApplyModule(const PatchSetState &st, const rc::PatchModule &pm, const LoadedModule &lm) {
	for (u32 i = 0; i < pm.numWords; i++) {
		const rc::PatchWord &w = pm.words[i];
		u32 cur = rc::rd32(lm.base + w.off);
		if (cur != w.orig && cur != w.word) {
			RLog("patch set %s: %s is %08x, %08x expected; module not patched", st.set->name, Describe(lm.base + w.off).c_str(), cur, w.orig);
			return false;
		}
	}
	PatchApplied ap;
	ap.set = st.set;
	ap.base = lm.base;
	for (u32 i = 0; i < pm.numWords; i++) {
		const rc::PatchWord &w = pm.words[i];
		if (rc::rd32(lm.base + w.off) == w.orig) {
			rc::wr32(lm.base + w.off, w.word);
			ap.words.emplace_back(lm.base + w.off, w.orig);
		}
	}
	for (u32 i = 0; i < pm.numFuncs; i++) {
		const rc::PatchFunc &f = pm.funcs[i];
		u32 addr = lm.base + f.off;
		GuestFn cur = Lookup(addr);
		if (cur == f.fn)
			continue;
		if (HookSlotOf(cur) >= 0) {
			// An exclusive variant became the hook's original with the set; a shared one would
			// change the hook for unpatched instances too.
			if (!f.exclusive)
				RLog("patch set %s: %s is hooked and shared, variant not installed", st.set->name, Describe(addr).c_str());
			continue;
		}
		ap.entries.emplace_back(addr, cur, f.fn);
		SetEntry(addr, f.fn);
	}
	g_patchApplied.push_back(std::move(ap));
	return true;
}

void PatchSetRevertModules(const rc::PatchSet *set) {
	for (size_t i = g_patchApplied.size(); i-- > 0;) {
		PatchApplied &ap = g_patchApplied[i];
		if (ap.set != set)
			continue;
		for (size_t j = ap.entries.size(); j-- > 0;) {
			auto &[addr, before, variant] = ap.entries[j];
			RevertEntry(addr, before, variant);
		}
		for (auto &[addr, orig] : ap.words)
			rc::wr32(addr, orig);
		g_patchApplied.erase(g_patchApplied.begin() + i);
	}
}

void SwitchPatchSet(int index, bool on) {
	PatchSetState &st = PatchSets()[index];
	if (st.on == on)
		return;
	if (on) {
		st.on = true;
		PatchSetGlobalOn(st);
		int mods = 0;
		for (const LoadedModule &lm : g_loaded) {
			for (u32 m = 0; m < st.set->numMods; m++) {
				if (st.set->mods[m].key == lm.key && PatchSetApplyModule(st, st.set->mods[m], lm))
					mods++;
			}
		}
		RLog("patch set %s/%s on: %zu slots, %zu hook originals, %d loaded modules patched", st.set->disc, st.set->name, st.slots.size(), st.hookOrigs.size(), mods);
	} else {
		PatchSetRevertModules(st.set);
		PatchSetGlobalOff(st);
		st.on = false;
		RLog("patch set %s/%s off", st.set->disc, st.set->name);
	}
}

void ApplyPendingPatchSets() {
	if (!g_patchRequested.load(std::memory_order_acquire))
		return;
	std::vector<std::pair<int, bool>> todo;
	{
		std::lock_guard<std::mutex> lock(g_patchMutex);
		g_patchRequested.store(false, std::memory_order_relaxed);
		todo.swap(g_patchPending);
	}
	for (auto &[index, on] : todo)
		SwitchPatchSet(index, on);
}

void PatchSetsOnModuleLoaded(u64 key, const LoadedModule &lm) {
	for (PatchSetState &st : PatchSets()) {
		if (!st.on)
			continue;
		for (u32 m = 0; m < st.set->numMods; m++) {
			if (st.set->mods[m].key == key && PatchSetApplyModule(st, st.set->mods[m], lm))
				RLog("patch set %s/%s: %s patched", st.set->disc, st.set->name, lm.name.c_str());
		}
	}
}

// The module's memory and entries are gone: forget what was applied there.
void PatchSetsOnModuleUnloaded(u32 base) {
	for (size_t i = g_patchApplied.size(); i-- > 0;) {
		if (Norm(g_patchApplied[i].base) == Norm(base))
			g_patchApplied.erase(g_patchApplied.begin() + i);
	}
}

// "name" or "disc/name"; every matching set (one per disc) is switched.
int RequestPatchSets(const char *spec, bool on) {
	std::string want(spec);
	int n = 0;
	std::lock_guard<std::mutex> lock(g_patchMutex);
	g_patchWant.resize(PatchSets().size(), 0);
	for (size_t i = 0; i < PatchSets().size(); i++) {
		const rc::PatchSet *set = PatchSets()[i].set;
		if (want != set->name && want != std::string(set->disc) + "/" + set->name)
			continue;
		g_patchWant[i] = on;
		g_patchPending.emplace_back((int)i, on);
		g_patchRequested.store(true, std::memory_order_release);
		n++;
	}
	return n;
}

// ---- bad guest memory accesses in compiled code (recomp_fault.h) ----

// Every generated body by host address, to tell compiled code from other code at a fault. Built
// at the first Init, before any module load: the tables hold no hook trampolines yet.
struct Body {
	uintptr_t addr;
	u32 idx;                      // slot in table, or index in pmod->funcs
	const GuestFn *table;         // nullptr: a patch set variant
	const rc::PatchModule *pmod;  // the variant's module
};
std::vector<Body> g_bodies;
uintptr_t g_bodiesEnd = 0;  // last body plus the largest distance between two bodies
struct MemHelper {
	uintptr_t addr;
	const char *name;
};
std::vector<MemHelper> g_memHelpers;  // memory helpers compiled code may call out of line

void IndexBodies() {
	if (!g_bodies.empty())
		return;
	std::unordered_set<const GuestFn *> tables;
	for (const auto &it : Records()) {
		const rc::ModuleRecord *rec = it.second;
		if (!rec->fp || !tables.insert(rec->fp).second)
			continue;
		for (u32 i = 0; i < rec->fpCount; i++) {
			if (rec->fp[i])
				g_bodies.push_back({(uintptr_t)rec->fp[i], i, rec->fp, nullptr});
		}
	}
	for (const PatchSetState &st : PatchSets()) {
		for (u32 m = 0; m < st.set->numMods; m++) {
			const rc::PatchModule &pm = st.set->mods[m];
			for (u32 i = 0; i < pm.numFuncs; i++)
				g_bodies.push_back({(uintptr_t)pm.funcs[i].fn, i, nullptr, &pm});
		}
	}
	std::sort(g_bodies.begin(), g_bodies.end(), [](const Body &a, const Body &b) { return a.addr < b.addr; });
	g_bodies.erase(std::unique(g_bodies.begin(), g_bodies.end(), [](const Body &a, const Body &b) { return a.addr == b.addr; }), g_bodies.end());
	uintptr_t gap = 0;
	for (size_t i = 1; i < g_bodies.size(); i++)
		gap = std::max(gap, g_bodies[i].addr - g_bodies[i - 1].addr);
	g_bodiesEnd = g_bodies.empty() ? 0 : g_bodies.back().addr + gap;
	g_memHelpers = {{(uintptr_t)&rc::rd8, "rd8"}, {(uintptr_t)&rc::rd16, "rd16"}, {(uintptr_t)&rc::rd32, "rd32"},
		{(uintptr_t)&rc::rdf, "rdf"}, {(uintptr_t)&rc::wr8, "wr8"}, {(uintptr_t)&rc::wr16, "wr16"},
		{(uintptr_t)&rc::wr32, "wr32"}, {(uintptr_t)&rc::wrf, "wrf"}};
}

const Body *BodyAt(uintptr_t pc) {
	if (g_bodies.empty() || pc < g_bodies.front().addr || pc >= g_bodiesEnd)
		return nullptr;
	auto it = std::upper_bound(g_bodies.begin(), g_bodies.end(), pc, [](uintptr_t v, const Body &b) { return v < b.addr; });
	return &*(it - 1);
}

const char *MemHelperAt(uintptr_t pc) {
	for (const MemHelper &h : g_memHelpers) {
		if (pc >= h.addr && pc < h.addr + 128)
			return h.name;
	}
	return nullptr;
}

// Guest entry addresses of the loaded instances of a body (up to max); returns how many there are.
int BodyInstances(const Body &b, u32 *out, int max) {
	int n = 0;
	for (const LoadedModule &lm : g_loaded) {
		if (!lm.rec)
			continue;
		if (b.table) {
			if (lm.rec->fp != b.table)
				continue;
			for (u32 i = 0; i < lm.rec->numFuncs; i++) {
				if (lm.rec->funcs[i].idx != b.idx)
					continue;
				if (n < max)
					out[n] = lm.base + lm.rec->funcs[i].off;
				n++;
			}
		} else if (b.pmod && lm.key == b.pmod->key) {
			if (n < max)
				out[n] = lm.base + b.pmod->funcs[b.idx].off;
			n++;
		}
	}
	return n;
}

const int kBadLogged = 256;
u32 g_badSeen[kBadLogged];
int g_numBadSeen = 0;
uint64_t g_badAccesses = 0;
bool g_faultStopTest = false;  // RECOMP_FAULTS=stop (test builds): take the stop path for holes too
struct {
	u32 guest;
	bool write;
	u32 pc;
} g_lastBad;

// Called by the fault handler (signal or exception context, on the thread running compiled
// code). A guest address in a hole of PPSSPP's map is skipped as PPSSPP's interpreter does with
// bIgnoreBadMemAccess: the store is dropped, the load reads 0. Logged once per guest address.
rcfault::Verdict OnGuestFault(const rcfault::Fault &f) {
	const uintptr_t base = (uintptr_t)Memory::base;
	if (!base || f.addr < base || f.addr - base > 0xFFFFFFFFull)
		return rcfault::kNotOurs;
	const Body *body = BodyAt(f.pc);
	const char *helper = body ? nullptr : MemHelperAt(f.pc);
	if (!body && !helper)
		return rcfault::kNotOurs;
	const u32 guest = (u32)(f.addr - base);
	const bool write = f.access == 1;
	const bool hole = !Memory::IsValidAddress(guest);
	const bool skip = hole && !g_faultStopTest;
	u32 inst[3] = {};
	const int numInst = body ? BodyInstances(*body, inst, 3) : 0;
	const u32 approxPc = numInst > 0 ? inst[0] : (g_mips ? g_mips->pc : 0);
	g_lastBad = {guest, write, approxPc};
	g_badAccesses++;
	bool first = true;
	for (int i = 0; i < g_numBadSeen && i < kBadLogged && first; i++)
		first = g_badSeen[i] != guest;
	if (first && g_numBadSeen < kBadLogged) {
		g_badSeen[g_numBadSeen++] = guest;
		std::string where;
		if (body) {
			char buf[96];
			snprintf(buf, sizeof(buf), "compiled code (%s %u, host +0x%x", body->table ? "slot" : "patch variant", body->idx, (unsigned)(f.pc - body->addr));
			where = buf;
			if (numInst == 0)
				where += ", no loaded instance)";
			else if (numInst == 1)
				where += ", function " + Describe(inst[0]) + ")";
			else
				where += ", " + std::to_string(numInst) + " instances, first " + Describe(inst[0]) + ")";
		} else {
			where = std::string("memory helper rc::") + helper + " called from compiled code";
		}
		const int tid = __KernelGetCurThread();
		RLog("bad guest memory %s %08x in %s, ra %s, thread %s: %s", write ? "write to" : "read from", guest, where.c_str(),
			g_mips ? Describe(g_mips->r[31]).c_str() : "-", tid ? __KernelGetThreadName(tid) : "-",
			skip ? "skipped (a read gives 0, as PPSSPP's interpreter)" : hole ? "stopping (test)" : "not a hole, stopping");
		WARN_LOG(Log::MemMap, "recomp: bad guest memory %s %08x in %s", write ? "write to" : "read from", guest, where.c_str());
	} else if (first && g_numBadSeen == kBadLogged) {
		g_numBadSeen++;
		RLog("bad guest memory: more than %d addresses, no more lines", kBadLogged);
	}
	// PPSSPP's interpreter reports every bad access (a debugger event, a log line).
	if (skip && g_badAccesses <= 1000)
		Core_MemoryException(guest, 4, approxPc, write ? MemoryExceptionType::WRITE_WORD : MemoryExceptionType::READ_WORD, "recompiled code", false);
	return skip ? rcfault::kSkip : rcfault::kStop;
}

// Where the thread continues when the access cannot be skipped (no scratch page): reports like
// PPSSPP's JIT and leaves guest code for good; the fiber is dropped with its thread.
void FaultStop() {
	RLog("bad guest memory %s %08x could not be skipped: emulation stopped", g_lastBad.write ? "write to" : "read from", g_lastBad.guest);
	ERROR_LOG(Log::MemMap, "recomp: bad guest memory access at %08x could not be skipped, emulation stopped", g_lastBad.guest);
	Core_MemoryException(g_lastBad.guest, 4, g_lastBad.pc, g_lastBad.write ? MemoryExceptionType::WRITE_WORD : MemoryExceptionType::READ_WORD, "recompiled code", true);
	Core_UpdateState(CORE_RUNTIME_ERROR);
	for (;;)
		YieldToHost();
}

#ifndef MPO_PRODUCT
// Test builds, RECOMP_FAULT_TEST=<kind>@<emulated seconds>[,prev]: one deliberate fault from
// runtime code on the emulation thread, to check what the handler hands on. Kinds: null (a host
// address outside guest memory), hole (a guest address in a hole, not from compiled code), trap
// (a breakpoint instruction). prev: a handler installed before ours reports the fault and exits
// with code 77.
int g_faultTestKind = 0;
int64_t g_faultTestAtUs = 0;

void FaultTestSetup() {
	static bool done = false;
	const char *t = mpo_test_env("RECOMP_FAULT_TEST");
	if (!t || done)
		return;
	done = true;
	g_faultTestKind = !strncmp(t, "null", 4) ? 1 : !strncmp(t, "hole", 4) ? 2 : !strncmp(t, "trap", 4) ? 3 : 0;
	const char *at = strchr(t, '@');
	g_faultTestAtUs = at ? (int64_t)(atof(at + 1) * 1e6) : 0;
	const bool prev = strstr(t, ",prev") != nullptr;
	if (prev)
		rcfault::TestInstallPrevious();
	RLog("fault test: %s%s", t, prev ? " (previous handler installed)" : "");
}

void FaultTestTick() {
	if (!g_faultTestKind || (int64_t)CoreTiming::GetGlobalTimeUs() < g_faultTestAtUs)
		return;
	const int kind = g_faultTestKind;
	g_faultTestKind = 0;
	RLog("fault test: %s from runtime code", kind == 1 ? "write to host address 8" : kind == 2 ? "write to guest 00008110 (a hole)" : "breakpoint instruction");
	volatile uintptr_t a = kind == 1 ? (uintptr_t)8 : (uintptr_t)Memory::base + 0x8110;
	if (kind == 3)
		rcfault::TestBreakpoint();
	else
		*(volatile u32 *)a = 1;
	RLog("fault test: execution continued after it");
}
#endif

}  // namespace

// ---- the ABI used by generated code ----

namespace rc {

u8 *g_base = nullptr;

u16 depth_mirror_read16(u32 a) { return Memory::ReadUnchecked_U16(a); }
void wr16_slow(u32 a, u16 v) { Memory::WriteUnchecked_U16(v, a); }

void call(Ctx *c, u32 target, u32 ret) {
	g_stats.calls++;
	GuestFn fn = Lookup(target);
	if (fn) {
		fn(c, target);
	} else {
		NoteMiss(target, "call");
		c->pc = target;
		InterpUntil(c, ret);
	}
	if (c->pc != ret)
		reconcile(c, ret);
}

void tailcall(Ctx *c, u32 target) {
	GuestFn fn = Lookup(target);
	if (fn) {
		fn(c, target);
	} else {
		NoteMiss(target, "tailcall");
		c->pc = target;
		InterpUntil(c, c->r[31]);
	}
}

void reconcile(Ctx *c, u32 ret) {
	static std::unordered_set<u32> seen;
	if (seen.insert(c->pc).second)
		RLog("return mismatch: expected %s, got %s", Describe(ret).c_str(), Describe(c->pc).c_str());
	InterpUntil(c, ret);
}

void check(Ctx *c, u32 pc) {
	rchang::Check(pc);
	c->pc = pc;
	RunUntil(c, pc);
}

void vfpu(Ctx *c, u32 op, u32 pc) {
	c->pc = pc;
	MIPSInterpret(g_mips, MIPSOpcode(op));
}

void interp(Ctx *c, u32 op, u32 pc) {
	static std::unordered_set<u32> seen;
	if (seen.insert(pc).second)
		RLog("interp op %08x at %s", op, Describe(pc).c_str());
	c->pc = pc;
	MIPSInterpret(g_mips, MIPSOpcode(op));
}

void syscall(Ctx *c, u32 op, u32 next_pc) {
	Hle(c, op, next_pc - 4, next_pc);
	RunUntil(c, next_pc);
}

void brk(Ctx *c, u32 op, u32 pc) {
	RLog("break %08x at %s", op, Describe(pc).c_str());
	c->pc = pc;
	MIPSInterpret(g_mips, MIPSOpcode(op));
	RunUntil(c, pc + 4);
}

void fpu_sync(Ctx *c) {
	(void)c;
	ApplyHostRoundingMode(g_mips);
#ifndef MPO_PRODUCT
	MpoCheckRoundingMode(g_mips, MPO_FP_GUEST);
#endif
}

void add_hook(const HookDef &h) {
	g_hookDefs.push_back(h);
}

void add_patch(const PatchDef &p) {
	g_patchDefs.push_back(p);
}

u32 find_pattern(u32 start, u32 end, const std::string &pattern, u32 from) {
	ParsedPattern pp = ParsePattern(pattern);
	size_t n = pp.bytes.size();
	if (n == 0 || end < start + n)
		return 0;
	u32 a = from > start ? from : start;
	const u8 *mem = host(0);
	for (; a + n <= end; a++) {
		size_t k = 0;
		for (; k < n; k++) {
			if (pp.mask[k] && mem[a + k] != pp.bytes[k])
				break;
		}
		if (k == n)
			return a;
	}
	return 0;
}

void register_modules(const ModuleRecord *mods, u32 count) {
	for (u32 i = 0; i < count; i++)
		Records()[mods[i].key] = &mods[i];
}

void register_patch_set(const PatchSet *set) {
	PatchSetState st;
	st.set = set;
	PatchSets().push_back(std::move(st));
}

}  // namespace rc

// ---- PPSSPP side ----

namespace Recomp {

void Init() {
	const char *miss = mpo_test_env("RECOMP_MISS");
	g_abortOnMiss = miss && !strcmp(miss, "abort");
	const char *logPath = mpo_test_env("RECOMP_LOG");
	if (logPath && !g_rlog)
		g_rlog = fopen(logPath, "w");
	RLog("init: %zu module records linked, miss policy %s", Records().size(), g_abortOnMiss ? "abort" : "interpret");
	// Bad guest memory accesses in compiled code. Test builds: RECOMP_FAULTS=crash leaves the
	// handler out (debuggers), RECOMP_FAULTS=stop stops at the first one (tests the stop path).
	IndexBodies();
#ifndef MPO_PRODUCT
	FaultTestSetup();
#endif
	const char *faults = mpo_test_env("RECOMP_FAULTS");
	g_faultStopTest = faults && !strcmp(faults, "stop");
	if (!(faults && !strcmp(faults, "crash")))
		rcfault::Install(OnGuestFault, FaultStop);
#if defined(_WIN32) && !defined(MPO_PRODUCT)
	// Test builds on Windows: say how the process ends, and where a host fault happened.
#if defined(RCFAULT_WINDOWS)
	rcfault::g_note = [](const char *line) { RLog("%s", line); };
#endif
	static bool exitNoted = false;
	if (!exitNoted) {
		exitNoted = true;
		atexit([] { fprintf(stderr, "recomp: process exit (exit handlers run)\n"); });
		signal(SIGABRT, [](int) { fprintf(stderr, "recomp: abort() called\n"); });
	}
#endif
	rchang::Init({[](uint32_t a) { return Describe(a); }, [](uint32_t pc) -> uint32_t { return FuncEntryAt(pc); },
		[](const char *line) { RLog("%s", line); }});
	// Endpoint override for tests (the product frontend installs endpoints itself).
	if (const char *netIni = mpo_test_env("MPO_NET_INI"))
		RLog("net: %s %s", netIni, mponet::InstallFromFile(netIni) ? "installed" : "not loaded");
	mpo_game_init();
#ifdef MPO_CUSTOM_MAPS
	mpo_savempo_init();
#endif
	mpo_controls_init();
	mpo_lanoff_init();
	mpo_nativeui_init();
	RLog("patch sets: %zu linked", PatchSets().size());
	if (const char *sets = mpo_test_env("MPO_PATCH_SETS")) {
		std::string all(sets);
		size_t from = 0;
		while (from <= all.size()) {
			size_t to = all.find(',', from);
			std::string one = all.substr(from, to == std::string::npos ? std::string::npos : to - from);
			if (!one.empty() && RequestPatchSets(one.c_str(), true) == 0)
				RLog("patch set %s: not linked", one.c_str());
			if (to == std::string::npos)
				break;
			from = to + 1;
		}
		ApplyPendingPatchSets();
	}
}

void Shutdown() {
	rchang::Shutdown();
	rcfault::Uninstall();
	for (auto &it : g_threads) {
		ThreadFiber *tf = it.second;
		if (tf->fiber && tf->fiber != g_curFiber)
			rc::fiber_destroy(tf->fiber);
		delete tf;
	}
	g_threads.clear();
	g_curTF = nullptr;
	Reap();
	g_loaded.clear();
	for (auto &p : g_pages) {
		free(p);
		p = nullptr;
	}
	RLog("shutdown: calls %llu, stub calls %llu, replacement calls %llu, misses %llu at %llu addresses, hle helper calls %llu, interpreted ops %llu, fiber switches %llu, yields %llu",
		(unsigned long long)g_stats.calls, (unsigned long long)g_stats.stubCalls, (unsigned long long)g_stats.replacementCalls, (unsigned long long)g_stats.misses,
		(unsigned long long)g_stats.missedAddresses, (unsigned long long)g_stats.helperCalls, (unsigned long long)g_stats.interpretedOps,
		(unsigned long long)g_stats.fiberSwitches, (unsigned long long)g_stats.yields);
#ifndef MPO_PRODUCT
	::u64 checks[MPO_FP_KINDS], bad[MPO_FP_KINDS];
	MpoRoundingModeCounts(checks, bad);
	RLog("fp mode checks (wrong/checked): hle %llu/%llu, coretiming %llu/%llu, resume %llu/%llu, guest %llu/%llu",
		(unsigned long long)bad[MPO_FP_HLE], (unsigned long long)checks[MPO_FP_HLE], (unsigned long long)bad[MPO_FP_EVENT],
		(unsigned long long)checks[MPO_FP_EVENT], (unsigned long long)bad[MPO_FP_RESUME], (unsigned long long)checks[MPO_FP_RESUME],
		(unsigned long long)bad[MPO_FP_GUEST], (unsigned long long)checks[MPO_FP_GUEST]);
#endif
}

int RunLoopUntil(MIPSState *mips, uint64_t globalTicks) {
	g_mips = mips;
	g_targetTicks = globalTicks;
	rc::g_base = Memory::base;
	ApplyPendingPatchSets();
#ifndef MPO_PRODUCT
	FaultTestTick();
#endif
	struct HangScope {
		HangScope() { rchang::RunEnter(); }
		~HangScope() { rchang::RunExit(); }
	} hangScope;
#ifndef MPO_PRODUCT
	if (rchang::TestClockStop())
		return 1;
#endif
	if (!g_host)
		g_host = rc::fiber_from_thread();
	g_curFiber = g_host;
	g_curTF = nullptr;
	Reap();
	// MIPSInterpret_RunUntil starts every run with an Advance.
	if (coreState == CORE_RUNNING_CPU) {
		RestoreHostRoundingMode();
		CoreTiming::Advance(mips);
	}
	int cur = __KernelGetCurThread();
	if (cur == 0)
		return 1;
	ThreadFiber *tf = FiberFor(cur);
	SwitchTo(tf->fiber, tf);
	RestoreHostRoundingMode();
	return 1;
}

static bool FirstLoad(const uint8_t *elf, size_t size, u32 *off, u32 *filesz) {
	if (size < 0x34 || memcmp(elf, "\x7f" "ELF", 4) != 0)
		return false;
	u32 phoff;
	uint16_t pn, phes;
	memcpy(&phoff, elf + 0x1C, 4);
	memcpy(&phes, elf + 0x2A, 2);
	memcpy(&pn, elf + 0x2C, 2);
	for (u32 i = 0; i < pn; i++) {
		size_t o = phoff + (size_t)i * phes;
		if (o + 32 > size)
			return false;
		u32 type;
		memcpy(&type, elf + o, 4);
		if (type != 1)
			continue;
		memcpy(off, elf + o + 4, 4);
		memcpy(filesz, elf + o + 16, 4);
		return (size_t)*off + *filesz <= size;
	}
	return false;
}

uint32_t ModuleSeg0Size(const uint8_t *elf, size_t size) {
	u32 off, filesz;
	return FirstLoad(elf, size, &off, &filesz) ? filesz : 0;
}

uint64_t ModuleKey(const uint8_t *elf, size_t size) {
	u32 off, filesz;
	if (!FirstLoad(elf, size, &off, &filesz))
		return 0;
	uint64_t h = 0xcbf29ce484222325ULL;
	for (u32 k = 0; k < filesz; k++) {
		h ^= elf[off + k];
		h *= 0x100000001b3ULL;
	}
	return h;
}

std::mutex g_signalsLock;
std::string g_unmatchedNames;
int g_unmatchedCount = 0;

void NoteUnmatchedModule(const std::string &name) {
	std::lock_guard<std::mutex> guard(g_signalsLock);
	if (g_unmatchedCount++ < 8)
		g_unmatchedNames += (g_unmatchedNames.empty() ? "" : ",") + name;
}

IntegritySignals GetIntegritySignals() {
	std::lock_guard<std::mutex> guard(g_signalsLock);
	IntegritySignals s;
	s.modulesUnmatched = g_stats.modulesUnmatched;
	s.missedAddresses = g_stats.missedAddresses;
	s.unmatchedModules = g_unmatchedNames;
	return s;
}

void OnModuleLoaded(uint64_t key, uint32_t base, uint32_t seg0Size, const std::string &name) {
	rc::g_base = Memory::base;  // patches and hooks scan memory before the first RunLoopUntil
	auto it = Records().find(key);
	const rc::ModuleRecord *rec = it != Records().end() ? it->second : nullptr;
	if (rec && rec->seg0Size != seg0Size) {
		RLog("module %s key %016llx size mismatch (%u vs %u), ignored", name.c_str(), (unsigned long long)key, rec->seg0Size, seg0Size);
		rec = nullptr;
	}
	g_loaded.push_back({base, seg0Size, name, rec, key});
	rchang::ModuleLoaded(name.c_str());
	if (!rec) {
		g_stats.modulesUnmatched++;
		NoteUnmatchedModule(name);
		RLog("module %s at %08x (%u bytes) key %016llx: no recompiled code", name.c_str(), base, seg0Size, (unsigned long long)key);
#ifndef MPO_PRODUCT
		WARN_LOG(Log::CPU, "recomp: module %s has no recompiled code, interpreted", name.c_str());
#endif
	} else {
		g_stats.modulesMatched++;
		for (u32 i = 0; i < rec->numFuncs; i++) {
			// The fp slot holds the current body (a hook trampoline if the shared body is hooked).
			const rc::FuncEntry &f = rec->funcs[i];
			SetEntry(base + f.off, f.idx < rec->fpCount && rec->fp[f.idx] ? rec->fp[f.idx] : f.fn);
		}
		RLog("module %s (%s %s) at %08x: %u functions", name.c_str(), rec->disc, rec->file, base, rec->numFuncs);
	}
	// RECOMP_NO_HOOKS=1: game-layer patches and hooks off (timing comparisons with the interpreter).
	static const bool noHooks = mpo_test_flag("RECOMP_NO_HOOKS");
	if (!noHooks) {
		ApplyPatches(name, base, seg0Size);
		ApplyHooks(name, base, seg0Size, rec);
	}
	// After the hooks: their patterns match the module's original code.
	PatchSetsOnModuleLoaded(key, g_loaded.back());
}

void OnModuleUnloaded(uint32_t textStart, uint32_t textEnd) {
	PatchSetsOnModuleUnloaded(textStart);
	for (u32 a = textStart; a <= textEnd; a += 4) {
		SetEntry(a, nullptr);
		g_replInstalled.erase(Norm(a));
		g_enterHooks.erase(Norm(a));
	}
	for (size_t i = 0; i < g_loaded.size(); i++) {
		if (Norm(g_loaded[i].base) == Norm(textStart)) {
			RLog("module %s at %08x unloaded", g_loaded[i].name.c_str(), textStart);
			g_loaded.erase(g_loaded.begin() + i);
			break;
		}
	}
}

void OnImportStub(uint32_t stubAddr) {
	SetEntry(stubAddr, StubFn);
}

void OnReplacementsChanged() {
	static const rc::HookDef replDef = {"ppsspp_replacement", "", "", 0, &ReplacementHook};
	for (const auto &[addr, origOp] : Replacement_GetHookedOps()) {
		u32 a = Norm(addr);
		if (g_replInstalled.count(a))
			continue;
		MIPSOpcode op = ReadExecutedOp(addr);
		if ((op.encoding & 0xFF000000) != MIPS_CALL_REPLACEMENT_OP)
			continue;
		const ReplacementTableEntry *entry = GetReplacementFunc(op.encoding & MIPS_REPLACEMENT_INDEX_MASK);
		if (!entry)
			continue;
		g_replInstalled.insert(a);
		if (entry->flags & (REPFLAG_HOOKENTER | REPFLAG_HOOKEXIT)) {
			// Hooks at an instruction inside a function: only where the compiled function's entry
			// gives the hook the same inputs (InstallEnterHook).
			if (!(entry->flags & REPFLAG_HOOKENTER) || !InstallEnterHook(addr, entry))
				RLog("replacement hook %s at %08x not supported in compiled code", entry->name, addr);
			continue;
		}
		if (!Lookup(addr)) {
			RLog("replacement %s at %08x: no compiled entry, interpreter fallback handles it", entry->name, addr);
			continue;
		}
		rc::HookDef d = replDef;
		d.name = std::string("repl_") + entry->name;
		InstallAt(addr, d);
	}
}

void OnThreadReset(int uid) {
	auto it = g_threads.find(uid);
	if (it == g_threads.end())
		return;
	ThreadFiber *tf = it->second;
	if (tf->fiber) {
		g_graveyard.push_back(tf->fiber);
		tf->fiber = nullptr;
	}
}

void OnThreadDeleted(int uid) {
	auto it = g_threads.find(uid);
	if (it == g_threads.end())
		return;
	ThreadFiber *tf = it->second;
	if (tf->fiber)
		g_graveyard.push_back(tf->fiber);
	if (g_curTF == tf)
		g_curTF = nullptr;
	delete tf;
	g_threads.erase(it);
}

const Stats &GetStats() {
	return g_stats;
}

}  // namespace Recomp

extern "C" {

int mpo_patch_set_count(void) {
	return (int)PatchSets().size();
}

const char *mpo_patch_set_name(int index) {
	return index >= 0 && index < (int)PatchSets().size() ? PatchSets()[index].set->name : nullptr;
}

const char *mpo_patch_set_disc(int index) {
	return index >= 0 && index < (int)PatchSets().size() ? PatchSets()[index].set->disc : nullptr;
}

int mpo_patch_set_get(int index) {
	if (index < 0 || index >= (int)PatchSets().size())
		return -1;
	std::lock_guard<std::mutex> lock(g_patchMutex);
	return index < (int)g_patchWant.size() && g_patchWant[index] ? 1 : 0;
}

int mpo_patch_set_set(int index, int on) {
	if (index < 0 || index >= (int)PatchSets().size())
		return 0;
	std::lock_guard<std::mutex> lock(g_patchMutex);
	g_patchWant.resize(PatchSets().size(), 0);
	g_patchWant[index] = on != 0;
	g_patchPending.emplace_back(index, on != 0);
	g_patchRequested.store(true, std::memory_order_release);
	return 1;
}

int mpo_hang_poll(double *seconds, char *path, int path_size) {
	return rchang::Poll(seconds, path, path_size);
}

void mpo_hang_set_report_dir(const char *dir) {
	rchang::SetReportDir(dir);
}

int mpo_hang_report_now(char *path, int path_size) {
	return rchang::ReportNow(path, path_size);
}

}  // extern "C"
