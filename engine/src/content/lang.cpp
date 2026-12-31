// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content: keeps the EU builds' language index on the launcher's choice (recomp hooks).
// The game derives the index from the PSP system language at boot, but a loaded save restores
// the language it was made with. GvTick (start of every logic tick)
// writes the wanted index back when something other than the options menu changed it; OptApply
// (the options menu handler, the only code that writes the index) reports player changes.
// The pause menu's live switch (SetWantedLanguageIndex) sets the same wanted index: GvTick writes it
// at the next logic tick, as the options menu's own change does.
#include <atomic>
#include <cstdlib>
#include <mutex>
#include <string>
#include <vector>

#include "Core/CoreTiming.h"
#include "mpo_testenv.h"
#include "recomp_hooks.h"

#include "content_internal.h"

namespace mpo {
namespace content {

namespace {

struct LangTarget {
	const char *discId;
	u32 gvTick;    // main module link addresses
	u32 optApply;
	u32 ptrVar;    // pointer to the settings struct
	u32 field;     // offset of the halfword index (0 EN 1 FR 2 DE 3 IT 4 ES)
};

// Checked: disassembly of BOOT.BIN (tools/re/mdis.py).
const LangTarget kTargets[] = {
	{"ULES00645", 0x3b294, 0x187b64, 0x1f9e14, 0x2},
	{"ULES01003", 0x4253c, 0x106e30, 0x17a6d0, 0xA},
};

// Both EU mains; unique in each.
const char *kGvTickPattern =
	"f0 ff bd 27 08 00 bf af ?? ?? 02 3c 04 00 b1 af ?? ?? 11 3c 00 00 b0 af ?? ?? 43 8c ?? ?? 02 3c ?? ?? 42 24 80 80 03 00 21 80 03 02 80 80 10 00";
const char *kOptApplyPattern =
	"68 00 85 8c 21 40 80 00 21 48 00 00 29 00 a0 18 21 38 00 00 ?? ?? 0a 3c ?? ?? 42 8d c0 18 07 00 23 18 67 00 80 18 03 00 21 18 62 00 00 00 63 8c";

std::atomic<const LangTarget *> g_target{nullptr};
std::atomic<int> g_want{-1};
std::atomic<int> g_restores{0};
std::atomic<bool> g_tickSeen{false};  // the recompiled code runs the hook (no live switch without it)

#ifndef MPO_PRODUCT
// Test runs: MPO_TEST_LANG_SWITCH="<emulated s>:<index>,..." switches like the pause menu does.
struct TestSwitch {
	double at;
	int index;
};
std::vector<TestSwitch> g_testSwitches;
std::once_flag g_testOnce;

void TestSwitchTick() {
	std::call_once(g_testOnce, [] {
		const char *v = mpo_test_env("MPO_TEST_LANG_SWITCH");
		std::string s = v ? v : "";
		size_t at = 0;
		while (at < s.size()) {
			size_t end = s.find(',', at);
			if (end == std::string::npos)
				end = s.size();
			const std::string item = s.substr(at, end - at);
			const size_t colon = item.find(':');
			if (colon != std::string::npos)
				g_testSwitches.push_back({ atof(item.substr(0, colon).c_str()), atoi(item.substr(colon + 1).c_str()) });
			at = end + 1;
		}
	});
	const double now = CoreTiming::GetGlobalTimeUs() / 1000000.0;
	while (!g_testSwitches.empty() && g_testSwitches.front().at <= now) {
		clog("test switch at %.2f s: language index %d", now, g_testSwitches.front().index);
		SetWantedLanguageIndex(g_testSwitches.front().index);
		g_testSwitches.erase(g_testSwitches.begin());
	}
}
#endif

u32 FieldAddr(const LangTarget *t, u32 base) {
	u32 p = rc::rd32(base + t->ptrVar);
	if (p < 0x08800000 || p >= 0x0A000000)
		return 0;
	return p + t->field;
}

void GvTickHook(rc::Ctx *c, rc::u32 fb, rc::GuestFn original) {
	g_tickSeen = true;
#ifndef MPO_PRODUCT
	TestSwitchTick();
#endif
	const LangTarget *t = g_target.load();
	int want = g_want.load();
	if (t && want >= 0) {
		u32 a = FieldAddr(t, fb - t->gvTick);
		if (a) {
			u16 v = rc::rd16(a);
			if (v != (u16)want && v <= 4) {
				clog("language index %d set by the game (save load) or the pause menu, now %d", v, want);
				rc::wr16(a, (u16)want);
				g_restores++;
			}
		}
	}
	original(c, fb);
}

void OptApplyHook(rc::Ctx *c, rc::u32 fb, rc::GuestFn original) {
	const LangTarget *t = g_target.load();
	u32 a = t ? FieldAddr(t, fb - t->optApply) : 0;
	int before = a ? rc::rd16(a) : -1;
	original(c, fb);
	if (a && g_want.load() >= 0) {
		int after = rc::rd16(a);
		if (after != before && after <= 4) {
			g_want = after;
			NotifyLanguageChanged(after);
		}
	}
}

}  // namespace

bool SetWantedLanguageIndex(int index) {
	if (index < 0 || index > 4 || !g_target.load() || g_want.load() < 0)
		return false;
	if (g_want.exchange(index) != index)
		NotifyLanguageChanged(index);
	return true;
}

int LiveLanguageIndex() {
	return g_target.load() && g_tickSeen.load() ? g_want.load() : -1;
}

void RegisterLanguageHooks(const std::string &discId, int wantIndex) {
	static bool registered = false;
	const LangTarget *t = nullptr;
	for (const LangTarget &k : kTargets)
		if (discId == k.discId)
			t = &k;
	g_target = t;
	g_want = t ? wantIndex : -1;
	g_tickSeen = false;
	if (!t || wantIndex < 0)
		return;
	clog("language index %d kept for %s (recomp hooks)", wantIndex, discId.c_str());
	if (registered)
		return;
	registered = true;
	rc::HookDef h;
	h.name = "content_GvTick";
	h.module = "mgp_main";
	h.pattern = kGvTickPattern;
	h.fn = GvTickHook;
	rc::add_hook(h);
	h.name = "content_OptApply";
	h.pattern = kOptApplyPattern;
	h.fn = OptApplyHook;
	rc::add_hook(h);
}

}  // namespace content
}  // namespace mpo
