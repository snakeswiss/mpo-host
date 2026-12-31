// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: right stick and mouse camera, field of view. The
// right stick gives the game the input of RemasteredControls.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "mpo_game.h"
#include "mpo_game_internal.h"
#include "mpo_testenv.h"

#include "Core/CoreTiming.h"
#include "Core/MemMap.h"
#include "Core/HLE/sceCtrl.h"

namespace mpo {
namespace camera {

using rc::u32;

namespace {

// Third-person camera object (a0 of the camera input function).
const u32 kCamInX = 0x2F0, kCamInY = 0x2F4, kCamRateX = 0x2F8, kCamRateY = 0x2FC;
const u32 kCamDirNew = 0x300, kCamDir = 0x304, kCamInvX = 0x48, kCamInvY = 0x4C;
const u32 kCamYaw = 0x328, kCamElev = 0x330, kCamElevMin = 0x88, kCamElevMax = 0x8C;
// First-person look object (a1 of the first-person function).
const u32 kLookPitch = 0x70, kLookYaw = 0x72, kLookPitch2 = 0x78, kLookYaw2 = 0x7A;
// Player input object (a0 of the player input function): movement channel x / y (s8).
const u32 kInMoveX = 0x732, kInMoveY = 0x733;
const float kAngleUnitsPerDeg = 65536.0f / 360.0f;
const float kStockFocal = 1.9f;           // live MPO+ US: 55.5 deg horizontal
const float kElevPerDeg = 1.0f / 60.0f;   // third-person elevation 0..1 over about 60 deg of mouse
const int kFpvPitchLimit = 12743;         // measured: stick held, MPO+ US (about 70 deg)

// Player input function, RemasteredControls' pattern (one per MPO+ stage module, one in MPO main).
const char *kAimInputPattern =
	"c0 ff bd 27 ?? ?? ?? ?? ?? ?? ?? ?? ff ff 07 24 ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? "
	"?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? 30 00 b4 e7";

// Mode 1: the stick fed by the frontend has left its centre once.
bool g_stick2Used = false;
// Test: right stick bytes read from guest memory (rx, ry, 1, 0xA5) at this address; objects seen.
u32 g_testStickMem = 0;
FILE *g_testLog = nullptr;
u32 g_lastCam = 0, g_lastPlayer = 0, g_lastLook = 0;

int g_testLogLines = 0;

void TestLog(const char *what, u32 addr, u32 fb) {
	if (++g_testLogLines > 400)
		return;
	fprintf(g_testLog, "%.4f %s %08x fn %08x\n", CoreTiming::GetGlobalTimeUs() / 1000000.0, what, addr, fb);
	fflush(g_testLog);
}

float g_tickDx = 0.0f, g_tickDy = 0.0f;
// Fractions of an angle unit left by the mouse, carried to the next tick (exact total turn).
float g_carryYaw = 0.0f, g_carryFpvYaw = 0.0f, g_carryFpvPitch = 0.0f;
// Degrees the mouse turned the view in the current tick (set by the hooks, cleared at the latch).
float g_tickTurnDeg = 0.0f;
// The first person function ran in the current tick (cleared at the latch).
bool g_tickFirstPerson = false;
struct TestMouse {
	float dx, dy, start, dur;
};
TestMouse g_test[8];
int g_numTest = 0;

inline uint8_t *ptr(u32 a) { return Memory::GetPointerWriteUnchecked(phys(a)); }
inline u32 rd(u32 a) { u32 v; memcpy(&v, ptr(a), 4); return v; }
inline void wr(u32 a, u32 v) { memcpy(ptr(a), &v, 4); }
inline float rdf(u32 a) { float v; memcpy(&v, ptr(a), 4); return v; }
inline void wrf(u32 a, float v) { memcpy(ptr(a), &v, 4); }
inline int16_t rd16s(u32 a) { int16_t v; memcpy(&v, ptr(a), 2); return v; }
inline void wr16(u32 a, int16_t v) { memcpy(ptr(a), &v, 2); }

int TakeUnits(float deg, float *carry) {
	const float u = deg * kAngleUnitsPerDeg + *carry;
	const int n = (int)lrintf(u);
	*carry = u - (float)n;
	return n;
}

inline int ClampByte(int v) { return v < 0 ? 0 : (v > 255 ? 255 : v); }

// Right stick as the handheld's second-stick bytes (0..255, 128 = centre, y down = 255), the bytes
// RemasteredControls reads. False when the right stick input is off or has no source.
bool StickBytes(int *bx, int *by) {
	const int mode = settings().stick2Mode;
	if (mode == 0)
		return false;
	if (g_testStickMem) {
		const u32 a = g_testStickMem;
		if (!Memory::IsValidRange(phys(a), 4) || *ptr(a + 3) != 0xA5 || *ptr(a + 2) != 1)
			return false;
		*bx = *ptr(a);
		*by = *ptr(a + 1);
		return true;
	}
	const InputState &in = input();
	if (in.stick2Set) {
		// Same rounding as the emulator's stick input (sceCtrl __CtrlSetAnalogXY).
		*bx = ClampByte((int)ceilf(in.stick2X * 127.5f + 127.5f));
		*by = ClampByte((int)ceilf(-in.stick2Y * 127.5f + 127.5f));
		if (mode == 1 && !g_stick2Used) {
			if (*bx == 128 && *by == 128)
				return false;
			g_stick2Used = true;
		}
		return true;
	}
	if (mode != 2)
		return false;
	float x, y;
	__CtrlPeekAnalog(CTRL_STICK_RIGHT, &x, &y);
	*bx = ClampByte((int)lrintf(x * 127.5f + 127.5f));
	*by = ClampByte((int)lrintf(-y * 127.5f + 127.5f));
	return true;
}

// Look input = stick byte - 128 on both axes, then the game's own processing (invert flags,
// direction bits against the bits before the call, rates 2 * (|v| - 64)). Same result as the
// game's code with RemasteredControls' three words: the stock paths it skips only query state.
void WriteLookInput(u32 cam, int vx, int vy, u32 oldDir) {
	if (rd(cam + kCamInvX) != 0)
		vx = -vx;
	if (rd(cam + kCamInvY) != 0)
		vy = -vy;
	u32 bits = 0;
	if (vx >= 0x60) bits |= 4;
	if (vx < -0x5F) bits |= 8;
	if (vy < -0x5F) bits |= 1;
	if (vy >= 0x60) bits |= 2;
	float rx = vx >= 0 ? (float)(vx - 64) : (float)(vx + 64);
	if (vx >= 0 ? rx < 0.0f : rx > 0.0f)
		rx = 0.0f;
	float ry = vy >= 0 ? (float)(vy - 64) : (float)(vy + 64);
	if (vy >= 0 ? ry < 0.0f : ry > 0.0f)
		ry = 0.0f;
	wr(cam + kCamInX, (u32)vx);
	wr(cam + kCamInY, (u32)vy);
	wr(cam + kCamDirNew, bits & (bits ^ oldDir));
	wr(cam + kCamDir, bits);
	wrf(cam + kCamRateX, rx + rx);
	wrf(cam + kCamRateY, ry + ry);
}

void CamInputHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const u32 cam = c->r[4];
	const bool valid = Memory::IsValidRange(phys(cam), 0x340);
	const u32 oldDir = valid ? rd(cam + kCamDir) : 0;
	original(c, fb);
	if (!valid)
		return;
	if (g_testLog && cam != g_lastCam) {
		TestLog("camera", cam, fb);
		g_lastCam = cam;
	}
	int bx, by;
	if (StickBytes(&bx, &by))
		WriteLookInput(cam, bx - 128, by - 128, oldDir);
	if (g_tickDx != 0.0f || g_tickDy != 0.0f) {
		const Settings &st = settings();
		const float yawDeg = -g_tickDx * st.mouseDegPerCount;
		g_tickTurnDeg = fmaxf(g_tickTurnDeg, hypotf(yawDeg, g_tickDy * st.mouseDegPerCount));
		u32 yaw = rd(cam + kCamYaw);
		const int dy = TakeUnits(yawDeg, &g_carryYaw);
		yaw = (yaw & 0xFFFF0000) | ((yaw + (u32)dy) & 0xFFFF);
		wr(cam + kCamYaw, yaw);
		const float sign = st.invertMouseY ? -1.0f : 1.0f;
		float elev = rdf(cam + kCamElev) + sign * g_tickDy * st.mouseDegPerCount * kElevPerDeg;
		const float lo = rdf(cam + kCamElevMin), hi = rdf(cam + kCamElevMax);
		if (lo <= hi)
			elev = fminf(fmaxf(elev, lo), hi);
		wrf(cam + kCamElev, elev);
	}
}

// After the game filled the player's input channels: the movement channel's x / y bytes take the
// stick, per axis, when it is past 64 from the centre (RemasteredControls). First person, aiming
// and the other readers of these bytes then follow the stick through the game's own code; walking
// keeps the left stick (its direction and magnitude are already computed).
void AimInput(rc::Ctx *c, u32 fb, rc::GuestFn original, bool stage) {
	const u32 player = c->r[4];
	original(c, fb);
	if ((stage && !settings().stick2AimInStages) || !Memory::IsValidRange(phys(player + kInMoveX), 2))
		return;
	if (g_testLog && player != g_lastPlayer) {
		TestLog("player", player, fb);
		g_lastPlayer = player;
	}
	int bx, by;
	if (!StickBytes(&bx, &by))
		return;
	if (bx < 64 || bx > 192)
		*ptr(player + kInMoveX) = (uint8_t)(bx - 128);
	if (by < 64 || by > 192)
		*ptr(player + kInMoveY) = (uint8_t)(by - 128);
}

void AimInputStageHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	AimInput(c, fb, original, true);
}

void AimInputMainHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	AimInput(c, fb, original, false);
}

// First person: the mouse turns the look (the stick goes through the game, AimInput).
void FpvLookHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const u32 look = c->r[5];
	original(c, fb);
	if (!Memory::IsValidRange(phys(look), 0x90))
		return;
	g_tickFirstPerson = true;
	if (g_testLog && look != g_lastLook) {
		TestLog("look", look, fb);
		g_lastLook = look;
	}
	const Settings &st = settings();
	float yawDeg = -g_tickDx * st.fpvMouseDegPerCount;
	const float sign = st.invertMouseY ? -1.0f : 1.0f;
	float pitchDeg = sign * g_tickDy * st.fpvMouseDegPerCount;
	if (yawDeg == 0.0f && pitchDeg == 0.0f)
		return;
	g_tickTurnDeg = fmaxf(g_tickTurnDeg, hypotf(yawDeg, pitchDeg));
	const int dyaw = TakeUnits(yawDeg, &g_carryFpvYaw);
	const int dpitch = TakeUnits(pitchDeg, &g_carryFpvPitch);
	const int16_t yaw = (int16_t)(rd16s(look + kLookYaw) + dyaw);
	int pitch = rd16s(look + kLookPitch) + dpitch;
	if (pitch > kFpvPitchLimit || pitch < -kFpvPitchLimit)
		g_carryFpvPitch = 0.0f;
	pitch = pitch > kFpvPitchLimit ? kFpvPitchLimit : (pitch < -kFpvPitchLimit ? -kFpvPitchLimit : pitch);
	wr16(look + kLookYaw, yaw);
	wr16(look + kLookYaw2, yaw);
	wr16(look + kLookPitch, (int16_t)pitch);
	wr16(look + kLookPitch2, (int16_t)pitch);
}

// DG_SetCamera(screen a0, camera matrix a1, focal f12).
void SetCameraHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const float fov = settings().fovDeg;
	if (fov > 10.0f && fov < 150.0f) {
		const float scale = (1.0f / kStockFocal) / tanf(fov * 0.5f * 3.14159265f / 180.0f);
		c->f[12] *= scale;
	}
	original(c, fb);
}

void AddAimHook(const char *name, const char *module, rc::HookFn fn) {
	rc::HookDef d;
	d.name = name;
	d.module = module;
	d.pattern = kAimInputPattern;
	d.offset = 0;
	d.fn = fn;
	rc::add_hook(d);
}

}  // namespace

float tick_turn_deg() {
	return g_tickTurnDeg;
}

bool tick_first_person() {
	return g_tickFirstPerson;
}

void on_tick_end() {
	InputState &in = input();
	if (g_numTest) {
		const float t = (float)(CoreTiming::GetGlobalTimeUs() / 1000000.0);
		for (int i = 0; i < g_numTest; i++) {
			if (t >= g_test[i].start && t < g_test[i].start + g_test[i].dur)
				input_add_mouse(g_test[i].dx, g_test[i].dy);
		}
	}
	g_tickDx = in.mouseDx;
	g_tickDy = in.mouseDy;
	g_tickTurnDeg = 0.0f;
	g_tickFirstPerson = false;
	in.mouseDx = 0.0f;
	in.mouseDy = 0.0f;
}

void init() {
	// "dx,dy,start_s,dur_s[;...]": mouse counts added per tick during each emulated time window.
	const char *t = mpo_test_env("MPO_TEST_MOUSE");
	while (t && *t && g_numTest < 8) {
		TestMouse &m = g_test[g_numTest];
		if (sscanf(t, "%f,%f,%f,%f", &m.dx, &m.dy, &m.start, &m.dur) != 4)
			break;
		g_numTest++;
		t = strchr(t, ';');
		if (t)
			t++;
	}
	// "ADDR" (hex): right stick bytes from guest memory, armed by the bytes 1, 0xA5 after them.
	const char *mem = mpo_test_env("MPO_TEST_STICK2_MEM");
	if (mem && *mem)
		g_testStickMem = (u32)strtoul(mem, nullptr, 16);
	const char *logPath = mpo_test_env("MPO_TEST_STICK2_LOG");
	if (logPath && *logPath)
		g_testLog = fopen(logPath, "a");
	hook("cam_input", CamInputHook);
	hook("cam_input_mpo", CamInputHook);
	hook("fpv_look", FpvLookHook);
	hook("fpv_look_mpo", FpvLookHook);
	hook("DG_SetCamera", SetCameraHook);
	AddAimHook("aim_input", "mgp_stage", AimInputStageHook);
	AddAimHook("aim_input_mpo", "mgp_main", AimInputMainHook);
}

}  // namespace camera
}  // namespace mpo
