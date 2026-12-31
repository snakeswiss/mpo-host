// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: when the fast loading runs (GAP 17), without the emulator, so that
// tools/timing/fastload/fastload_unit.cpp checks it alone. Evaluated once per logic tick.
#pragma once

namespace mpo {
namespace fastload_rule {

struct Inputs {
	bool enabled = false;   // the player's setting
	bool network = false;   // the game's network library is started, or a connection is up
	bool movie = false;     // a movie decoder is open
	bool dialog = false;    // a system dialog (save, keyboard, message) is up
	bool audible = false;   // an audio channel holds a sample that is not silence
	bool fileWait = false;  // a game thread waits for a file read
};

struct State {
	int sinceFileWait = 1 << 20;  // ticks since a game thread last waited for a file read
	bool networkSeen = false;     // the network library was started since boot: never again
	bool on = false;
};

// A load lasts until 10 ticks (half a second of game time) after its last file wait.
const int kHoldTicks = 10;

inline bool Update(State &s, const Inputs &in) {
	if (in.network)
		s.networkSeen = true;
	if (in.fileWait)
		s.sinceFileWait = 0;
	else if (s.sinceFileWait < (1 << 20))
		s.sinceFileWait++;
	s.on = in.enabled && !s.networkSeen && !in.movie && !in.dialog && !in.audible && s.sinceFileWait <= kHoldTicks;
	return s.on;
}

}  // namespace fastload_rule
}  // namespace mpo
