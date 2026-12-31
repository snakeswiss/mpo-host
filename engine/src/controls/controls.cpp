// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine controls, game side: button configuration hooks, message editor
// state (8.6).
#include <atomic>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>

#include "recomp_hooks.h"
#include "mpo_testenv.h"

#include "mpo_controls.h"
#include "controls_patterns.h"

namespace mpo_controls {
namespace {

using rc::Ctx;
using rc::GuestFn;
using rc::u32;

const int kEntries = 32;            // button table size (the game clears 32 words at boot)
const u32 kDefaultsCallOffset = 0x10;  // in GvInitPad: the call of the button defaults routine

std::atomic<bool> g_openRequest{false};
std::atomic<int> g_opens{0};
std::atomic<int> g_resets{0};
std::atomic<bool> g_tableFound{false};
bool g_keepGame = false;            // MPO_GAME_KEYCONFIG
bool g_decoded = false;

// The game's button table, read from its defaults routine.
u32 g_workPtr = 0;                  // address of the pointer to the game's global work area
u32 g_indexOff = 0;                 // configuration index in it (0 = default configuration)
u32 g_tableOff = 0;                 // button mask of each game action, kEntries words
u32 g_default[kEntries];
bool g_hasDefault[kEntries];
int g_padUpdateOffset = 0;          // GvPadUpdate - match of its pattern (GvInitPad)

// SetStage copies each stage name into a buffer of the main module (the same code on the six
// discs: lui a0, hi; sw s0, 0(sp); addiu a0, a0, lo; then the copy).
const char *const kSetStagePattern = "f0 ff bd 27 ?? ?? 04 3c 00 00 b0 af ?? ?? 84 24";
u32 g_stageName = 0;
std::atomic<bool> g_editor{false};
std::atomic<int> g_editorOpens{0};

#ifndef MPO_PRODUCT
void clog(const char *fmt, ...) {
	char buf[256];
	va_list args;
	va_start(args, fmt);
	vsnprintf(buf, sizeof(buf), fmt, args);
	va_end(args);
	fprintf(stderr, "controls: %s\n", buf);
}
#else
// Products write no line of this module, and no format string reaches the binary.
#define clog(...) ((void)0)
#endif

// Plain errors: printed in products too.
void cerror(const char *text) {
	fprintf(stderr, "controls: %s\n", text);
}

bool IsGameAddr(u32 a) {
	return (a & 3) == 0 && a >= 0x08800000u && a < 0x0A000000u;
}

int S16(u32 v) {
	return (int)(int16_t)(v & 0xFFFF);
}

// The defaults routine (same shape on the six discs): lui + lw of the work pointer, "sw zero" to
// the configuration index, "addiu" of the work register to the table, then one call of the
// table setter per entry, "li a0, entry" before the call and "li a1, mask" in its delay slot.
void DecodeDefaults(u32 fn) {
	u32 lui[32] = {};
	bool hasLui[32] = {};
	int workReg = -1, entry = -1, indexOff = -1, tableOff = -1;
	u32 setter = 0;
	memset(g_hasDefault, 0, sizeof(g_hasDefault));
	for (int i = 0; i < 160 && IsGameAddr(fn); i++) {
		const u32 a = fn + 4 * i;
		const u32 w = rc::rd32(a);
		const u32 op = w >> 26, rs = (w >> 21) & 31, rt = (w >> 16) & 31, imm = w & 0xFFFF;
		if (op == 0x0F) {
			lui[rt] = imm << 16;
			hasLui[rt] = true;
		} else if (op == 0x23 && hasLui[rs] && workReg < 0) {
			g_workPtr = lui[rs] + (u32)S16(imm);
			workReg = (int)rt;
		} else if (op == 0x2B && rt == 0 && (int)rs == workReg && indexOff < 0) {
			indexOff = (int)imm;
		} else if (op == 0x09 && (int)rs == workReg && (int)rt == workReg && tableOff < 0) {
			tableOff = (int)imm;
		} else if (op == 0x09 && rs == 0 && rt == 4) {
			entry = (int)imm;
		} else if (w == 0x00002021 || w == 0x00002025) {  // move a0, zero
			entry = 0;
		} else if (op == 0x03) {
			const u32 target = (a & 0xF0000000u) | ((w & 0x03FFFFFFu) << 2);
			if (!setter)
				setter = target;
			const u32 slot = rc::rd32(a + 4);
			if (target == setter && ((slot >> 16) == 0x2405 || (slot >> 16) == 0x3405) && entry >= 0 && entry < kEntries) {
				g_default[entry] = slot & 0xFFFF;
				g_hasDefault[entry] = true;
			}
		} else if (w == 0x03E00008) {  // jr ra
			break;
		}
	}
	int count = 0;
	for (bool b : g_hasDefault)
		count += b ? 1 : 0;
	const bool ok = IsGameAddr(g_workPtr) && indexOff >= 0 && tableOff == indexOff + 4 && tableOff < 0x1000 &&
		count >= 16 && g_hasDefault[0] && g_hasDefault[1];
	if (ok) {
		g_indexOff = (u32)indexOff;
		g_tableOff = (u32)tableOff;
		g_tableFound = true;
		clog("button table found (%d defaults)", count);
	} else {
		cerror("button table not found, game configuration left as is");
	}
}

// Back to the default configuration when the game holds another one (its screen, a save made with
// another configuration, an imported save). Index 0 with the default table is never touched, so
// the game keeps its own temporary assignments in missions.
void KeepDefaultConfig() {
	if (!g_tableFound)
		return;
	const u32 work = rc::rd32(g_workPtr);
	if (!IsGameAddr(work))
		return;
	const u32 index = rc::rd32(work + g_indexOff);
	if (index == 0)
		return;
	rc::wr32(work + g_indexOff, 0);
	for (int i = 0; i < kEntries; i++) {
		if (g_hasDefault[i])
			rc::wr32(work + g_tableOff + 4 * i, g_default[i]);
	}
	const int n = ++g_resets;
	clog("game button configuration %u set back to the default (%d)", index, n);
}

void FindStageName() {
	const u32 fn = rc::find_pattern(0x08804000u, 0x0A000000u, kSetStagePattern);
	if (!fn) {
		clog("stage name buffer not found: no message editor keys");
		return;
	}
	const u32 addr = ((rc::rd32(fn + 4) & 0xFFFF) << 16) + (u32)S16(rc::rd32(fn + 12));
	if (addr >= 0x08800000u && addr < 0x0A000000u - 16)
		g_stageName = addr;
	clog("stage name buffer %08x (SetStage %08x)", g_stageName, fn);
}

// The game's message editor (MPO+ stage "editmsg": the MESSAGE list and its letter grid).
void TrackMessageEditor() {
	if (!g_stageName)
		return;
	static const char kName[] = "editmsg";
	bool open = true;
	for (u32 i = 0; i < sizeof(kName) && open; i++)
		open = rc::rd8(g_stageName + i) == (rc::u8)kName[i];
	if (open != g_editor.load()) {
		g_editor = open;
		if (open)
			++g_editorOpens;
		clog("message editor %s", open ? "open" : "closed");
	}
}

// GvPadUpdate (every logic tick): the configuration is checked before the game reads the pad.
void PadUpdateHook(Ctx *c, u32 fb, GuestFn original) {
	if (!g_decoded) {
		g_decoded = true;
		const u32 call = fb - (u32)g_padUpdateOffset + kDefaultsCallOffset;
		const u32 w = rc::rd32(call);
		if ((w >> 26) == 0x03)
			DecodeDefaults((call & 0xF0000000u) | ((w & 0x03FFFFFFu) << 2));
		else
			cerror("button defaults call not found");
		FindStageName();
	}
	if (!g_keepGame)
		KeepDefaultConfig();
	TrackMessageEditor();
	original(c, fb);
}

// Opening step of the button configuration screen (a0 = screen, +0 flags, +8 step): the request
// goes out once, when the opening starts (step 0 -> 1).
void KcOpenHook(Ctx *c, u32 fb, GuestFn original) {
	const u32 screen = c->r[4];
	const bool start = !g_keepGame && IsGameAddr(screen) && rc::rd32(screen + 8) == 0;
	original(c, fb);
	if (start && rc::rd32(screen + 8) != 0) {
		g_openRequest = true;
		const int n = ++g_opens;
		clog("button configuration screen: controls screen requested (%d)", n);
	}
}

// Step 1 (configuration choice): flag bit 0 is the screen's cancel request, checked by each of its
// steps; the game plays its closing animation, clears the flags and returns to the menu that
// opened the screen.
void KcStep1Hook(Ctx *c, u32 fb, GuestFn original) {
	const u32 screen = c->r[4];
	if (!g_keepGame && IsGameAddr(screen))
		rc::wr32(screen, rc::rd32(screen) | 1u);
	original(c, fb);
}

void Hook(const char *name, rc::HookFn fn) {
	for (const HookPattern &p : kPatterns) {
		if (!strcmp(p.name, name)) {
			rc::HookDef d;
			d.name = std::string("controls_") + p.name;
			d.module = p.module;
			d.pattern = p.pattern;
			d.offset = p.offset;
			d.fn = fn;
			rc::add_hook(d);
			if (!strcmp(name, "GvPadUpdate"))
				g_padUpdateOffset = p.offset;
			return;
		}
	}
	clog("no pattern named %s", name);
}

}  // namespace

bool TakeOpenRequest() {
	return g_openRequest.exchange(false);
}

bool MessageEditorOpen() {
	return g_editor;
}

Stats GetStats() {
	Stats s;
	s.tableFound = g_tableFound;
	s.opens = g_opens;
	s.resets = g_resets;
	s.editorOpens = g_editorOpens;
	return s;
}

}  // namespace mpo_controls

void mpo_controls_init() {
	static bool done = false;
	if (done)
		return;
	done = true;
	using namespace mpo_controls;
#ifndef MPO_PRODUCT
	g_keepGame = mpo_test_flag("MPO_GAME_KEYCONFIG");
	if (g_keepGame)
		clog("game button configuration kept (test switch)");
#endif
	Hook("GvPadUpdate", PadUpdateHook);
	Hook("KcOpen", KcOpenHook);
	Hook("KcStep1", KcStep1Hook);
}
