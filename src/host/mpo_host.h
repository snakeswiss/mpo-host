// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: the host-only build's additions to the headless engine (the project's notes):
// roles (host, doll), the real-time pacer, and the brain channel (channel_layout.h).
// Called from three places patched by src/host/patches: headless/Headless.cpp (options, start,
// stop), Core/HW/Display.cpp (each vblank end) and src/game/mpo_game.cpp (the game's FrameSync).
#pragma once

namespace mpohost {

// Command line: returns 1 when the argument is one of ours (consumed), 0 when not, -1 on a bad value.
int ParseArg(const char *arg);
// Prints our options (for --help).
void PrintUsage();
// Before the boot: creates the channel segment, installs the vblank hook, logs the role.
bool Start();
// After the configuration is final, before the boot: the network identity (identity.cpp); false = do not start.
bool BeforeBoot();
// At exit: marks the segment as exiting and removes its name.
void Stop();

// End of a logic tick, at the entry of the game's FrameSync (before its vblank wait): publishes the tick,
// waits for the brain's answer, applies its pad so that the vblank sample during the wait carries it.
void OnFrameSync();
// After FrameSync's wait and the mouse latch, as the next tick begins (counts input no vblank sampled).
void OnFrameSyncEnd();

// Each vblank end (emulator thread): the pacer, and requests posted outside a tick.
void OnVblankEnd();

}  // namespace mpohost
