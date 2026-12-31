// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: fast loading offline (fastload.cpp).
#pragma once

namespace mpo {
namespace fastload {
// End of a logic tick: decides whether the emulator may run ahead of real time.
void on_tick();
// The fast loading runs now.
bool active();
}  // namespace fastload
}  // namespace mpo
