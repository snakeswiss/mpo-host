// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: no LAN modes. The title menu, the MATCH list and the soldier command list lose their
// PSP-to-PSP entries with the game's own list code; loads of the LAN stages are refused.
//
#pragma once
#include <cstdint>
#include <string>

// Registers the hooks (first call) and resets the per-boot state (every call). Call it from
// Recomp::Init next to mpo_onlinegate_init().
void mpo_lanoff_init();

namespace lanoff {

// False only in test builds started with MPO_TEST_LAN=1 (the game as shipped on the discs).
bool Active();

enum class Redirect { None, Title, Briefing };

struct LoadVerdict {
	Redirect to = Redirect::None;
	// Title: the title script's state variable (offset in the GCL region 0 block) and the value
	// the LAN menus store there before they load the title, so that it opens on its menu.
	uint32_t stateOff = 0;
	uint32_t stateValue = 0;
};

// The GCX `load` command is about to run `target` from `stage` with the online mode variable
// `mode`. None: run it. Title / Briefing: do not run it, run the stage's own way back instead
// (load "title" -r "r_main01" / load "briefing" -r "r_main01"). Called by the load hook of the
// online gate (one hook per function).
LoadVerdict FilterLoad(const std::string &target, const std::string &stage, uint32_t mode);

}  // namespace lanoff
