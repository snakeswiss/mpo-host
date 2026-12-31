// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Minimal cooperative fibers: one per PSP thread, plus the host thread.
#pragma once
#include <cstddef>

namespace rc {

struct Fiber;
typedef void (*FiberFn)(void *arg);

// Turns the calling OS thread into a fiber (once). Returns it.
Fiber *fiber_from_thread();
// New fiber that runs fn(arg) when first switched to. fn must never return.
Fiber *fiber_create(FiberFn fn, void *arg, size_t stackSize);
// Switch from the running fiber to `to`.
void fiber_switch(Fiber *from, Fiber *to);
// Free a fiber that is not running.
void fiber_destroy(Fiber *f);

}  // namespace rc
