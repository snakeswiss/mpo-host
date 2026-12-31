// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine recomp: hooks the PPSSPP core calls (CPU core RECOMP).
#pragma once
#include <cstdint>
#include <string>

class MIPSState;

namespace Recomp {

// One-time setup; reads the miss policy from the environment (RECOMP_MISS=interp|abort).
void Init();
void Shutdown();

// The CPU core entry: runs guest threads until the tick budget is spent or the core leaves
// CORE_RUNNING_CPU. Called by MIPSState::RunLoopUntil when the core is RECOMP.
int RunLoopUntil(MIPSState *mips, uint64_t globalTicks);

// Module loader hooks (sceKernelModule.cpp).
// key: FNV-1a 64 over the file bytes of the first PT_LOAD segment; base: its load address.
void OnModuleLoaded(uint64_t key, uint32_t base, uint32_t seg0Size, const std::string &name);
void OnModuleUnloaded(uint32_t textStart, uint32_t textEnd);
// Every import stub of a loaded module (resolved at call time from guest memory).
void OnImportStub(uint32_t stubAddr);
// After PPSSPP registered function replacements (MIPSAnalyst::FinalizeScan): route them.
void OnReplacementsChanged();

// Thread hooks (sceKernelThread.cpp): the context of this thread was reset (start / restart),
// or the thread object is gone. Its fiber, if any, is dropped.
void OnThreadReset(int uid);
void OnThreadDeleted(int uid);

uint64_t ModuleKey(const uint8_t *elf, size_t size);
uint32_t ModuleSeg0Size(const uint8_t *elf, size_t size);

// Stats for logs and tests.
struct Stats {
	uint64_t calls = 0;
	uint64_t misses = 0;
	uint64_t missedAddresses = 0;
	uint64_t helperCalls = 0;  // PPSSPP-written kernel helper code, interpreted
	uint64_t replacementCalls = 0;  // PPSSPP function replacements (memcpy...)
	uint64_t stubCalls = 0;
	uint64_t fiberSwitches = 0;
	uint64_t yields = 0;
	uint64_t interpretedOps = 0;
	uint64_t modulesMatched = 0;
	uint64_t modulesUnmatched = 0;
};
const Stats &GetStats();

// Observation signals for the integrity report (never enforced here): guest code that is not
// from the recompiled discs. Both counts are 0 on an unmodified game.
struct IntegritySignals {
	uint64_t modulesUnmatched = 0;   // modules loaded without recompiled code
	uint64_t missedAddresses = 0;    // game addresses run by the interpreter
	std::string unmatchedModules;    // names of the first unmatched modules, comma-separated
};
IntegritySignals GetIntegritySignals();  // thread-safe copy

}  // namespace Recomp

// Patch sets linked into this build, switchable at any time from
// any thread: a change is applied by the emulator thread before its next slice. Tests:
// MPO_PATCH_SETS=name[,name...] (or disc/name) switches sets on at startup.
extern "C" {
int mpo_patch_set_count(void);
const char *mpo_patch_set_name(int index);  // nullptr when out of range
const char *mpo_patch_set_disc(int index);  // disc id the set was generated for
int mpo_patch_set_get(int index);           // 1 on (or requested on), 0 off, -1 out of range
int mpo_patch_set_set(int index, int on);   // 1 when queued, 0 when out of range

// Hang watchdog. Any thread.
// Poll: 0 while the game runs or is paused; 1 when it made no progress (no frame, disc, storage,
// movie or network activity) for the limit: seconds without progress, and the path of the report
// file ("" when no folder was set: the report is in the log only). Back to 0 when it goes on.
int mpo_hang_poll(double *seconds, char *path, int path_size);
// Folder for the report files (UTF-8); empty or never called: log only.
void mpo_hang_set_report_dir(const char *dir);
// The same report on request (thread states, last disc read, last network event), for a game
// that still draws. 1: written, path filled; 2: queued, the emulation writes it when it runs next
// (call it from the thread that runs the emulation, with the emulation paused, to get 1).
int mpo_hang_report_now(char *path, int path_size);
}
