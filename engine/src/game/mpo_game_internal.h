// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: shared between the src/game sources.
#pragma once
#include <cstdarg>
#include "recomp_hooks.h"

namespace mpo {

#ifdef MPO_PRODUCT
// Products write no line of this module, and no format string reaches the binary.
#define glog(...) ((void)0)
#else
void glog(const char *fmt, ...);
#endif
// Registers a hook by the name of its entry in mpo_patterns.h.
void hook(const char *name, rc::HookFn fn);

namespace interp {
void on_frame_sync();
}
namespace display {
// HUD scale (display.cpp): hooks, and the end of a logic tick.
void init();
void on_tick();
}
namespace camera {
// Degrees the mouse turned the view in the logic tick that is ending (yaw and pitch together).
float tick_turn_deg();
// The first person view function ran in that tick.
bool tick_first_person();
}
namespace fairness {
void init();
// End of a logic tick, before the guest's FrameSync: test data patches and the per-tick trace.
void on_tick();
}

// Guest addresses as the GE and the CPU see them: drop the uncached / kernel bits.
inline rc::u32 phys(rc::u32 a) { return a & 0x0FFFFFFF; }

}  // namespace mpo
