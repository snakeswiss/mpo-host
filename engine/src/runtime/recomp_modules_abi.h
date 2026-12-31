// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine recomp: how generated code hands its module tables to the runtime.
#pragma once
#include "recomp_abi.h"

namespace rc {

struct FuncEntry {
	u32 off;      // function entry, relative to the module's first PT_LOAD segment vaddr
	u32 idx;      // slot of this function in the disc's function pointer array (ModuleRecord::fp)
	GuestFn fn;   // nullptr: use fp[idx] (the current body, hooked or not)
};

struct ModuleRecord {
	u64 key;            // FNV-1a 64 over the file bytes of the first PT_LOAD segment (p_offset, p_filesz)
	const char *name;   // module name from sceModuleInfo (e.g. "mgp_main", "mgp_stage")
	const char *file;   // file name on the disc (e.g. "n01.prx", "BOOT.BIN")
	const char *disc;   // disc id (e.g. "ULUS10290")
	u32 seg0Size;       // p_filesz of the first PT_LOAD segment, sanity check
	const FuncEntry *funcs;
	u32 numFuncs;
	GuestFn *fp;        // the disc's function pointer array: every direct call in generated code
	                    // goes through it (fp[idx](c, fb)), so the runtime can hook a function for
	                    // all its instances by replacing one slot
	u32 fpCount;
};

// Generated code calls this from a static initializer, once per disc table.
void register_modules(const ModuleRecord *mods, u32 count);

// Patch sets (tools/recomp/patchgen.py). Offsets are from the
// module's first segment; key as ModuleRecord::key.
struct PatchWord { u32 off; u32 orig; u32 word; };                 // guest word: word when on, orig when off
struct PatchFunc { u32 off; u32 idx; GuestFn fn; u32 exclusive; };  // variant of the function at off (slot idx);
                                                                    // exclusive: every instance on the disc, so fp[idx] too
struct PatchModule { u64 key; const PatchWord *words; u32 numWords; const PatchFunc *funcs; u32 numFuncs; };
struct PatchSet { const char *disc; const char *name; const PatchModule *mods; u32 numMods; };

// Generated code calls this from a static initializer, once per set.
void register_patch_set(const PatchSet *set);

}  // namespace rc
