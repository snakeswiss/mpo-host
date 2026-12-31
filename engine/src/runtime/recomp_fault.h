// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Bad guest memory accesses in compiled code, platform part. Included once, by recomp_runtime.cpp
// (which decides whether a fault is a guest access from compiled code and logs it).
//
// Compiled code reads and writes guest memory at Memory::base + address. The holes between
// PPSSPP's views are not mapped, so a bad guest address faults there, where PPSSPP's interpreter
// reads 0 or drops the write (bIgnoreBadMemAccess). For such a fault the handler maps zero memory
// at the faulting host page (Windows: its 64 KB granule) and runs the instruction once more with
// the trap flag set: a load reads 0, a store lands in that memory. The trap that follows removes
// it. This works for any instruction form (moves, ALU operands, SSE). If the memory cannot be
// mapped, the thread continues in the runtime's stop function instead of the faulting instruction.
// x86-64 Linux and Windows. Elsewhere nothing is installed and such a fault crashes as before.
#pragma once

#include <cstdint>
#include <cstdio>

#if defined(__x86_64__) || defined(_M_X64)
// Windows: proven in the product program under wine.
#if defined(_WIN32)
#define RCFAULT_WINDOWS 1
#include "Common/CommonWindows.h"
#elif defined(__linux__)
#define RCFAULT_LINUX 1
#include <signal.h>
#include <sys/mman.h>
#include <ucontext.h>
#include <unistd.h>
#endif
#endif

namespace rcfault {

struct Fault {
	uintptr_t addr;  // data address that faulted
	uintptr_t pc;    // host instruction
	int access;      // 0 read, 1 write
};

enum Verdict { kNotOurs = 0, kSkip = 1, kStop = 2 };
typedef Verdict (*Filter)(const Fault &f);
typedef void (*StopFn)();

namespace {

Filter g_filter = nullptr;
StopFn g_stop = nullptr;

#if defined(RCFAULT_LINUX) || defined(RCFAULT_WINDOWS)
#if defined(RCFAULT_WINDOWS)
const uintptr_t kUnit = 0x10000;  // Windows hands out address space by 64 KB granules
#else
const uintptr_t kUnit = 4096;
#endif
const int kMaxUnits = 4;          // an instruction touches at most two; margin
uintptr_t g_units[kMaxUnits];     // scratch memory mapped for the instruction being stepped
int g_numUnits = 0;
bool g_stepping = false;

bool MapScratch(uintptr_t at);
void UnmapScratch(uintptr_t at);

bool BeginStep(uintptr_t addr) {
	const uintptr_t at = addr & ~(kUnit - 1);
	if (g_numUnits >= kMaxUnits)
		return false;
	for (int i = 0; i < g_numUnits; i++) {
		if (g_units[i] == at)
			return false;  // mapped and still faulting: not a hole
	}
	if (!MapScratch(at))
		return false;
	g_units[g_numUnits++] = at;
	g_stepping = true;
	return true;
}

void EndStep() {
	for (int i = 0; i < g_numUnits; i++)
		UnmapScratch(g_units[i]);
	g_numUnits = 0;
	g_stepping = false;
}

// Continue in the stop function as if called from the faulting point: a fresh 16-byte aligned
// frame below the red zone, return address 0, 32 bytes above it for the Windows shadow space.
template <typename Reg>
void RedirectToStop(Reg &pc, Reg &sp) {
	uintptr_t s = ((uintptr_t)sp - 512) & ~(uintptr_t)15;
	s -= 40;
	*(uintptr_t *)s = 0;
	sp = (Reg)s;
	pc = (Reg)(uintptr_t)g_stop;
}
#endif

#if defined(RCFAULT_LINUX)

struct sigaction g_prevSegv;
struct sigaction g_prevTrap;
bool g_installed = false;

bool MapScratch(uintptr_t at) {
	// NOREPLACE: never over a mapping another thread put in the hole since the fault.
	void *p = mmap((void *)at, kUnit, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
	if (p == MAP_FAILED)
		return false;
	if ((uintptr_t)p != at) {
		munmap(p, kUnit);  // kernel before 4.17: taken as a hint
		return false;
	}
	return true;
}

void UnmapScratch(uintptr_t at) {
	munmap((void *)at, kUnit);
}

void Chain(const struct sigaction &prev, int sig, siginfo_t *info, void *raw) {
	if (prev.sa_flags & SA_SIGINFO) {
		prev.sa_sigaction(sig, info, raw);
		return;
	}
	if (prev.sa_handler == SIG_IGN)
		return;
	if (prev.sa_handler == SIG_DFL) {
		signal(sig, SIG_DFL);
		if (sig == SIGTRAP)
			raise(sig);  // a trap does not repeat by itself
		return;          // the fault repeats and takes the default action
	}
	prev.sa_handler(sig);
}

void OnSegv(int sig, siginfo_t *info, void *raw) {
	ucontext_t *uc = (ucontext_t *)raw;
	greg_t *g = uc->uc_mcontext.gregs;
	Fault f{(uintptr_t)info->si_addr, (uintptr_t)g[REG_RIP], (g[REG_ERR] & 2) ? 1 : 0};
	const Verdict v = g_filter ? g_filter(f) : kNotOurs;
	if (v == kNotOurs) {
		Chain(g_prevSegv, sig, info, raw);
		return;
	}
	if (v == kSkip && BeginStep(f.addr)) {
		g[REG_EFL] |= 0x100;
		return;
	}
	RedirectToStop(g[REG_RIP], g[REG_RSP]);
}

void OnTrap(int sig, siginfo_t *info, void *raw) {
	if (!g_stepping) {
		Chain(g_prevTrap, sig, info, raw);
		return;
	}
	ucontext_t *uc = (ucontext_t *)raw;
	uc->uc_mcontext.gregs[REG_EFL] &= ~(greg_t)0x100;
	EndStep();
}

bool IsOurs(int sig, void (*fn)(int, siginfo_t *, void *)) {
	struct sigaction cur {};
	sigaction(sig, nullptr, &cur);
	return (cur.sa_flags & SA_SIGINFO) && cur.sa_sigaction == fn;
}

// The runtime installs this at boot before PPSSPP installs its own SIGSEGV handler (end of
// CPU_Init), which hands on the faults it does not handle (it handles JIT code only) and puts this
// one back when it uninstalls. While PPSSPP's handler still points here, this one stays installed:
// installing it again would make it its own predecessor.
void Install(Filter filter, StopFn stop) {
	g_filter = filter;
	g_stop = stop;
	if (g_installed)
		return;
	struct sigaction sa {};
	sa.sa_flags = SA_SIGINFO | SA_ONSTACK;
	sigemptyset(&sa.sa_mask);
	sa.sa_sigaction = OnSegv;
	sigaction(SIGSEGV, &sa, &g_prevSegv);
	sa.sa_sigaction = OnTrap;
	sigaction(SIGTRAP, &sa, &g_prevTrap);
	g_installed = true;
}

void Uninstall() {
	if (!g_installed || !IsOurs(SIGSEGV, OnSegv))
		return;
	sigaction(SIGSEGV, &g_prevSegv, nullptr);
	if (IsOurs(SIGTRAP, OnTrap))
		sigaction(SIGTRAP, &g_prevTrap, nullptr);
	g_installed = false;
}

#elif defined(RCFAULT_WINDOWS)

PVOID g_veh = nullptr;

#ifndef MPO_PRODUCT
// Test builds: a log line for a host fault that is handed on (the first 4): code, place as
// program+offset, data address, then the callers found by unwinding.
void (*g_note)(const char *line) = nullptr;
int g_noted = 0;

bool Readable(uintptr_t p) {
	MEMORY_BASIC_INFORMATION mi;
	return VirtualQuery((void *)p, &mi, sizeof(mi)) && mi.State == MEM_COMMIT && !(mi.Protect & (PAGE_NOACCESS | PAGE_GUARD))
		&& p + 8 <= (uintptr_t)mi.BaseAddress + mi.RegionSize;
}

void NoteHostFault(EXCEPTION_POINTERS *ep) {
	if (!g_note || g_noted >= 4)
		return;
	g_noted++;
	const EXCEPTION_RECORD *er = ep->ExceptionRecord;
	const uintptr_t exe = (uintptr_t)GetModuleHandleW(nullptr);
	char line[640];
	int n = snprintf(line, sizeof(line), "host fault %08lx at program+%llx (%p), data address %p, thread %lu, sp %p; callers:",
		(unsigned long)er->ExceptionCode, (unsigned long long)((uintptr_t)er->ExceptionAddress - exe), er->ExceptionAddress,
		er->NumberParameters >= 2 ? (void *)er->ExceptionInformation[1] : nullptr, (unsigned long)GetCurrentThreadId(),
		(void *)ep->ContextRecord->Rsp);
	CONTEXT c = *ep->ContextRecord;
	for (int i = 0; i < 16 && n < (int)sizeof(line) - 24; i++) {
		DWORD64 base = 0;
		PRUNTIME_FUNCTION fn = RtlLookupFunctionEntry(c.Rip, &base, nullptr);
		if (fn) {
			PVOID hd = nullptr;
			DWORD64 frame = 0;
			RtlVirtualUnwind(UNW_FLAG_NHANDLER, base, c.Rip, fn, &c, &hd, &frame, nullptr);
		} else {
			if (!Readable(c.Rsp))
				break;
			c.Rip = *(DWORD64 *)c.Rsp;
			c.Rsp += 8;
		}
		if (!c.Rip)
			break;
		n += snprintf(line + n, sizeof(line) - n, " +%llx", (unsigned long long)(c.Rip - exe));
	}
	g_note(line);
}
#endif

bool MapScratch(uintptr_t at) {
	// The whole granule: fails when a view lies in it (PPSSPP's 16 KB scratchpad views).
	void *p = VirtualAlloc((void *)at, kUnit, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
	if (p && (uintptr_t)p != at) {
		VirtualFree(p, 0, MEM_RELEASE);
		return false;
	}
	return p != nullptr;
}

void UnmapScratch(uintptr_t at) {
	VirtualFree((void *)at, 0, MEM_RELEASE);
}

LONG CALLBACK OnException(EXCEPTION_POINTERS *ep) {
	EXCEPTION_RECORD *er = ep->ExceptionRecord;
	CONTEXT *ctx = ep->ContextRecord;
	if (er->ExceptionCode == EXCEPTION_SINGLE_STEP) {
		if (!g_stepping)
			return EXCEPTION_CONTINUE_SEARCH;
		ctx->EFlags &= ~0x100u;
		EndStep();
		return EXCEPTION_CONTINUE_EXECUTION;
	}
	if (er->ExceptionCode != EXCEPTION_ACCESS_VIOLATION || er->NumberParameters < 2) {
#ifndef MPO_PRODUCT
		const DWORD code = er->ExceptionCode;
		if (code == EXCEPTION_ACCESS_VIOLATION || code == EXCEPTION_ILLEGAL_INSTRUCTION || code == EXCEPTION_STACK_OVERFLOW
			|| code == EXCEPTION_INT_DIVIDE_BY_ZERO || code == EXCEPTION_PRIV_INSTRUCTION || code == EXCEPTION_IN_PAGE_ERROR)
			NoteHostFault(ep);
#endif
		return EXCEPTION_CONTINUE_SEARCH;
	}
	const ULONG_PTR kind = er->ExceptionInformation[0];  // 0 read, 1 write, 8 execute
	Fault f{(uintptr_t)er->ExceptionInformation[1], (uintptr_t)ctx->Rip, kind == 1 ? 1 : 0};
	const Verdict v = kind != 8 && g_filter ? g_filter(f) : kNotOurs;
	if (v == kNotOurs) {
#ifndef MPO_PRODUCT
		NoteHostFault(ep);
#endif
		return EXCEPTION_CONTINUE_SEARCH;
	}
	if (v == kSkip && BeginStep(f.addr)) {
		ctx->EFlags |= 0x100;
		return EXCEPTION_CONTINUE_EXECUTION;
	}
	RedirectToStop(ctx->Rip, ctx->Rsp);
	return EXCEPTION_CONTINUE_EXECUTION;
}

void Install(Filter filter, StopFn stop) {
	g_filter = filter;
	g_stop = stop;
	if (!g_veh)
		g_veh = AddVectoredExceptionHandler(1, OnException);
}

void Uninstall() {
	if (g_veh)
		RemoveVectoredExceptionHandler(g_veh);
	g_veh = nullptr;
}

#else

void Install(Filter filter, StopFn stop) {
	g_filter = filter;
	g_stop = stop;
}

void Uninstall() {}

#endif

#ifndef MPO_PRODUCT
// Test builds (RECOMP_FAULT_TEST): a handler installed before ours that reports a fault handed on
// to it and exits with code 77, and a breakpoint instruction.
#if defined(RCFAULT_LINUX)
void TestPrevSignal(int sig, siginfo_t *info, void *raw) {
	(void)info;
	(void)raw;
	const char *m = sig == SIGTRAP ? "recomp: fault test: previous handler reached (SIGTRAP)\n"
		: "recomp: fault test: previous handler reached (SIGSEGV)\n";
	size_t n = 0;
	while (m[n])
		n++;
	if (write(2, m, n) < 0)
		_exit(78);
	_exit(77);
}

[[maybe_unused]] void TestInstallPrevious() {
	struct sigaction sa {};
	sa.sa_flags = SA_SIGINFO | SA_ONSTACK;
	sigemptyset(&sa.sa_mask);
	sa.sa_sigaction = TestPrevSignal;
	sigaction(SIGSEGV, &sa, nullptr);
	sigaction(SIGTRAP, &sa, nullptr);
}
#elif defined(RCFAULT_WINDOWS)
LONG CALLBACK TestPrevException(EXCEPTION_POINTERS *ep) {
	const DWORD code = ep->ExceptionRecord->ExceptionCode;
	if (code != EXCEPTION_ACCESS_VIOLATION && code != EXCEPTION_BREAKPOINT && code != EXCEPTION_SINGLE_STEP)
		return EXCEPTION_CONTINUE_SEARCH;
	const char *m = code == EXCEPTION_ACCESS_VIOLATION ? "recomp: fault test: previous handler reached (access violation)\n"
		: "recomp: fault test: previous handler reached (breakpoint)\n";
	DWORD n = 0, done = 0;
	while (m[n])
		n++;
	WriteFile(GetStdHandle(STD_ERROR_HANDLE), m, n, &done, nullptr);
	TerminateProcess(GetCurrentProcess(), 77);
	return EXCEPTION_CONTINUE_SEARCH;
}

[[maybe_unused]] void TestInstallPrevious() {
	AddVectoredExceptionHandler(1, TestPrevException);
}
#else
[[maybe_unused]] void TestInstallPrevious() {}
#endif

[[maybe_unused]] void TestBreakpoint() {
#if defined(RCFAULT_LINUX) || defined(RCFAULT_WINDOWS)
	__asm__ volatile("int3");
#endif
}
#endif  // !MPO_PRODUCT

}  // namespace
}  // namespace rcfault
