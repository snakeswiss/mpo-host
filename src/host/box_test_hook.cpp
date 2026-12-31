// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: where the game's box test is called (the engine's hook "display_cull_test", src/host/patches/mpo/0006) our own version answers
// (box_test.cpp), or both run and are compared: --box-test=own|game|compare, else MPO_HOST_BOX_TEST.
#include "box_test.h"
#include "host_int.h"

#include <cstring>

// src/game/display.cpp (patch mpo/0006): called instead of the game's function outside the engine's own widening of the picture
extern void (*g_mpoHostBoxTest)(rc::Ctx *c, rc::u32 fb, rc::GuestFn original);

namespace mpohost {
namespace {

bool g_compare = false, g_ready = false, g_same = false;
uint64_t g_own = 0, g_game = 0, g_different = 0, g_told = 100000;

void Tell(const char *when) {
	const std::string differ = g_compare ? ", " + std::to_string(g_different) + " DIFFERENT from the game's" : "";
	Log("box test%s: %llu answers of our own, %llu left to the game%s", when, (unsigned long long)g_own, (unsigned long long)g_game, differ.c_str());
}

void Hook(rc::Ctx *c, rc::u32 fb, rc::GuestFn original) {
	if (!g_ready) {
		g_ready = true;
		g_same = BoxTestSameCode(fb);
		if (!g_same)
			Log("box test: other code at %08x, the game's own stays", fb);
	}
	BoxTestWrite w;
	if (!g_compare) {
		if (!g_same || !BoxTestOwn(c, fb, &w)) {
			g_game++;
			original(c, fb);
			return;
		}
		g_own++;
		if (w.addr)
			rc::wr32(w.addr, w.value);
		return;
	}
	// Both: ours on a copy, the game's for real. No thread switch can fall in between: ours refuses when the time slice is short.
	static rc::Ctx own;
	own = *c;
	const rc::u32 arg[3] = {c->r[4], c->r[5], c->r[6]};
	const bool done = g_same && BoxTestOwn(&own, fb, &w);
	const rc::u32 before = done && arg[2] ? rc::rd32(arg[2]) : 0;
	original(c, fb);
	if (!done) {
		g_game++;
	} else {
		g_own++;
		const rc::u32 there = arg[2] ? rc::rd32(arg[2]) : 0, ours = w.addr ? w.value : before;
		if (memcmp(&own, c, sizeof(own)) || there != ours) {
			if (g_different++ < 20) {
				const rc::u32 *a = (const rc::u32 *)c, *b = (const rc::u32 *)&own;
				size_t k = 0;
				while (k < sizeof(own) / 4 && a[k] == b[k])
					k++;
				Log("box test: DIFFERENT, box %08x, first word %d: game %08x, own %08x; answer %x / %x; memory %08x / %08x", arg[0],
				    k < sizeof(own) / 4 ? (int)k : -1, k < sizeof(own) / 4 ? a[k] : 0, k < sizeof(own) / 4 ? b[k] : 0, c->r[2],
				    own.r[2], there, ours);
			}
		}
		if (g_own == g_told) {
			Tell("");
			g_told += 500000;
		}
	}
}

}  // namespace

void BoxTestInit(const std::string &how) {
	g_compare = how == "compare";
	g_mpoHostBoxTest = how == "game" ? nullptr : &Hook;
	Log(how == "game" ? "box test: the game's own code" : g_compare ? "box test: the game's code, ours beside it, every answer compared"
	                                                               : "box test: our own code (same bits)");
}

void BoxTestEnd() {
	if (g_mpoHostBoxTest && (g_own || g_game))
		Tell(" at the end");
	g_mpoHostBoxTest = nullptr;
}

}  // namespace mpohost
