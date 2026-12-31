// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: game feature registration and settings.
#include <cstdlib>
#include <cstring>
#include <cstdio>

#include "mpo_game.h"
#include "mpo_game_internal.h"
#include "mpo_testenv.h"
#include "mpo_patterns.h"
#include "fastload.h"

namespace mpo {

static InputState g_input;
static Settings g_settings;

InputState &input() { return g_input; }
Settings &settings() { return g_settings; }

void input_add_mouse(float dx, float dy) {
	g_input.mouseDx += dx;
	g_input.mouseDy += dy;
}

void input_set_stick2(float x, float y) {
	g_input.stick2X = x;
	g_input.stick2Y = y;
	g_input.stick2Set = true;
}

#ifndef MPO_PRODUCT
void glog(const char *fmt, ...) {
	char buf[512];
	va_list args;
	va_start(args, fmt);
	vsnprintf(buf, sizeof(buf), fmt, args);
	va_end(args);
	fprintf(stderr, "mpo: %s\n", buf);
}
#endif

void hook(const char *name, rc::HookFn fn) {
	for (const HookPattern &p : kPatterns) {
		if (!strcmp(p.name, name)) {
			rc::HookDef d;
			d.name = p.name;
			d.module = p.module;
			d.pattern = p.pattern;
			d.offset = p.offset;
			d.fn = fn;
			rc::add_hook(d);
			return;
		}
	}
	glog("no pattern named %s", name);
}

// A test switch overrides a value only when set, so a frontend can fill settings() before boot.
// Product builds (MPO_PRODUCT) compile the switches out: the settings stay as the frontend set them.
static float env_float_value(const char *v, float def) {
	return v && *v ? (float)atof(v) : def;
}
#define env_float(name, def) env_float_value(mpo_test_env(name), def)

// FrameSync: end of a logic tick (the guest then waits for vblanks). The mouse is latched after
// the wait, at the start of the next tick, as the game reads the pad.
static void FrameSyncHook(rc::Ctx *c, rc::u32 fb, rc::GuestFn original) {
	// MPO_TEST_NOHOOK parts (tests): FrameSync.display, .fairness, .interp, .fastload, .camera.
	static const bool noDisplay = mpo_test_nohook("FrameSync.display");
	static const bool noFairness = mpo_test_nohook("FrameSync.fairness");
	static const bool noInterp = mpo_test_nohook("FrameSync.interp");
	static const bool noFastload = mpo_test_nohook("FrameSync.fastload");
	static const bool noCamera = mpo_test_nohook("FrameSync.camera");
	if (!noDisplay)
		display::on_tick();
	if (!noFairness)
		fairness::on_tick();
	if (!noInterp)
		interp::on_frame_sync();
	if (!noFastload)
		fastload::on_tick();
	original(c, fb);
	if (!noCamera)
		camera::on_tick_end();
}

}  // namespace mpo

void mpo_game_init() {
	static bool done = false;
	if (done)
		return;
	done = true;
	using namespace mpo;
	Settings &s = g_settings;
	s.fps = (int)env_float("MPO_FPS", (float)s.fps);
	if (s.fps != 30 && s.fps != 60)
		s.fps = 20;
	s.fovDeg = env_float("MPO_FOV", s.fovDeg);
	s.mouseDegPerCount = env_float("MPO_MOUSE_SENS", s.mouseDegPerCount);
	// First person: its own switch, else the camera switch, else the value the frontend set.
	s.fpvMouseDegPerCount = env_float("MPO_FPV_MOUSE_SENS", env_float("MPO_MOUSE_SENS", s.fpvMouseDegPerCount));
	s.invertMouseY = env_float("MPO_MOUSE_INVERT_Y", s.invertMouseY ? 1.0f : 0.0f) != 0.0f;
	s.stick2Mode = (int)env_float("MPO_STICK2_MODE", (float)s.stick2Mode);
	s.stick2AimInStages = env_float("MPO_STICK2_AIM_STAGES", s.stick2AimInStages ? 1.0f : 0.0f) != 0.0f;
	s.fastLoading = env_float("MPO_FAST_LOADING", s.fastLoading ? 1.0f : 0.0f) != 0.0f;
	glog("init: fps %d, fov %.1f, mouse %.3f deg/count", s.fps, s.fovDeg, s.mouseDegPerCount);
	fairness::init();
	hook("FrameSync", FrameSyncHook);
	interp::init();
	camera::init();
	display::init();
}
