// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: game features on top of the recompiled code (frame interpolation, camera input, FOV).
#pragma once
#include <cstdint>

// Registers every game hook. Called once from Recomp::Init.
void mpo_game_init();

namespace mpo {

// Host input that the game hooks read. The frontend (or a test) feeds it.
struct InputState {
	float mouseDx = 0.0f;   // accumulated mouse counts since the last logic tick
	float mouseDy = 0.0f;   // positive = down
	float stick2X = 0.0f;   // right stick, -1..1, positive = right
	float stick2Y = 0.0f;   // positive = up
	bool stick2Set = false; // false: read PPSSPP's right analog (sceCtrl stick 1) instead
};

InputState &input();
void input_add_mouse(float dx, float dy);
void input_set_stick2(float x, float y);

struct Settings {
	int fps = 20;                 // MPO_FPS: 20 (stock), 30 or 60 presented frames per second
	float fovDeg = 0.0f;          // MPO_FOV: horizontal FOV in degrees, 0 = stock (55.5)
	float mouseDegPerCount = 0.1f;// MPO_MOUSE_SENS
	float stick2DegPerSec = 180.0f;
	bool invertMouseY = false;    // MPO_MOUSE_INVERT_Y
	// Product frontend: install the interpolation hooks whatever fps is at init, so fps can change
	// at run time (the hooks read fps at every tick and vblank). Set before the game boots.
	bool liveFps = false;
	// Right stick = the game input of RemasteredControls: 0 = off (the game as on
	// the handheld), 1 = on from the first time the stick fed by the frontend (input_set_stick2)
	// leaves its centre, 2 = on always (without a frontend: the emulator's right analog).
	int stick2Mode = 1;
	// Its aim input in MPO+ stage modules too (RemasteredControls itself reaches only the first one).
	bool stick2AimInStages = true;
	float fpvMouseDegPerCount = 0.1f;  // first person view (mouseDegPerCount: third person camera)
	// Fast loading: the emulator runs ahead of real time while the game loads, with
	// nothing heard and no movie; never after the game has started its network library.
	bool fastLoading = false;
};

Settings &settings();

namespace interp {
void init();
// For the frontend, after each vblank: true when the shown framebuffer holds a new frame at the
// MPO_FPS rate (every vblank at 20 and 60 fps, every second vblank at 30 fps).
bool frame_ready();
}
namespace camera {
void init();
// Latches the mouse counts for the logic tick that starts now (FrameSync).
void on_tick_end();
}

}  // namespace mpo
