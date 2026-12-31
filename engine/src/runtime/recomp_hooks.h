// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine recomp: game-specific hooks and patches, found by byte pattern when a module loads.
#pragma once
#include <string>
#include <vector>
#include "recomp_abi.h"

namespace rc {

// Replaces a guest function (for all its instances). `original` runs the game's own code.
typedef void (*HookFn)(Ctx *c, u32 fb, GuestFn original);

struct HookDef {
	std::string name;     // for logs
	std::string module;   // module name ("mgp_main", "mgp_stage", ...), empty = any
	std::string pattern;  // hex bytes, "?" = any byte, e.g. "f0 ff bd 27 ? ? 04 3c"
	int offset = 0;       // function entry = match + offset
	HookFn fn = nullptr;
};

// Bytes written into a module's memory when it loads (strings, tables, constants).
struct PatchDef {
	std::string name;
	std::string module;
	std::string pattern;
	int offset = 0;
	std::vector<u8> bytes;
	bool all = false;     // every match instead of the first
};

void add_hook(const HookDef &h);
void add_patch(const PatchDef &p);

// Pattern search in guest memory [start, end). Returns 0 when not found.
u32 find_pattern(u32 start, u32 end, const std::string &pattern, u32 from = 0);

}  // namespace rc
