// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// PC wording of the game's own text (nativeui.h). The stage archives (_zar) are inflated by the
// game's zlib module (module "ZLIB"); when its inflateEnd runs, the archive is in guest memory and
// its stage script (GCX) not yet copied out. Every string with PSP wording that has a PC wording
// (nativeui_wording.h) is rewritten in place: same or fewer bytes, NUL padded, so no offset of the
// script changes. Formats.1 (DAR) and 2.3 (GCX).

#include <algorithm>
#include <atomic>
#include <functional>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#include "Common/Log.h"

#include "recomp_hooks.h"

#include "nativeui.h"
#include "nativeui_wording.h"

namespace nativeui {

namespace {

using rc::u32;
using rc::u8;

std::atomic<bool> g_textOn{false};
std::atomic<int> g_patched{0};

// inflateEnd(z_streamp) of the game's zlib, the same code on the six discs (three builds).
const char *kInflateEndPattern = "f0 ff bd 27 00 00 b0 af 21 28 80 00 21 80 80 00 04 00 bf af 1c 00 83 8c 14 00 62 8c";
// inflate(z_streamp, flush), same module, the same code on the six discs.
const char *kInflatePattern = "f0 ff bd 27 00 00 b0 af 21 80 80 00 0c 00 bf af 08 00 b2 af 07 00 80 10 04 00 b1 af 1c 00 86 8c";

bool InRange(u32 a, u32 n) {
	return a >= 0x08000000u && n <= 0x02000000u && a + n <= 0x0A000000u && a + n >= a;
}

// Every text with PSP wording in user memory: found by the PSP terms the table's originals contain,
// widened to its NUL-terminated string, rewritten when the whole string is in the table. The game
// copies the script out of the inflated archive after this point, so the copy is in PC wording too;
// a string already rewritten has no PSP term left.
int PatchLoadedTexts() {
	const u32 lo = 0x08800000u, hi = 0x0A000000u;
	const u8 *base = rc::host(lo);
	const u8 *end = base + (hi - lo);
	static const char *const kTerms[] = {
		"Memory Stick", "WLAN", "PSP\xC2\xAE", "PSP\xE2\x84\xA2", "UMD von",
		"\xE3\x83\xA1\xE3\x83\xA2\xE3\x83\xAA\xE3\x83\xBC\xE3\x82\xB9\xE3\x83\x86\xE3\x82\xA3\xE3\x83\x83\xE3\x82\xAF",  // memory stick (ja)
		"\xE3\x83\xAF\xE3\x82\xA4\xE3\x83\xA4\xE3\x83\xAC\xE3\x82\xB9LAN",  // wireless LAN (ja)
		"\xE3\x83\x8D\xE3\x83\x83\xE3\x83\x88\xE3\x83\xAF\xE3\x83\xBC\xE3\x82\xAF\xE8\xA8\xAD\xE5\xAE\x9A",  // network settings (ja)
	};
	int patched = 0;
	std::string text;
	for (const char *term : kTerms) {
		const u8 *t = (const u8 *)term;
		const size_t tn = strlen(term);
		const std::boyer_moore_horspool_searcher<const u8 *> searcher(t, t + tn);
		const u8 *from = base;
		while (from < end) {
			const u8 *hit = std::search(from, end, searcher);
			if (hit == end)
				break;
			from = hit + tn;
			const u8 *a = hit;
			while (a > base && a[-1] != 0 && hit - a < 2048)
				a--;
			const u8 *b = hit;
			while (b < end && *b != 0 && b - hit < 2048)
				b++;
			if (b >= end || *b != 0 || (a > base && a[-1] != 0))
				continue;
			text.assign((const char *)a, b - a);
			const std::string pc = PcWording(text);
			if (pc == text || pc.size() > text.size())
				continue;
			u8 *w = const_cast<u8 *>(a);
			memcpy(w, pc.data(), pc.size());
			memset(w + pc.size(), 0, text.size() - pc.size());
			patched++;
			from = b;
		}
	}
	return patched;
}

// The game reads some data while an archive is still being inflated (the title's layout text is
// laid out before inflateEnd): the button texts and prompts are rewritten in each new piece of
// output as soon as inflate returns. The previous 3000 bytes are searched again for a text cut by
// the piece's start; a text cut by its end waits for the next piece.
void InflateHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const u32 strm = c->r[4];
	const bool on = g_textOn && InRange(strm, 0x20);
	const u32 before = on ? rc::rd32(strm + 0x0C) : 0;
	original(c, fb);
	if (!on)
		return;
	const u32 after = rc::rd32(strm + 0x0C);
	if (after <= before || before < 0x08800000u || !InRange(before, after - before))
		return;
	const u32 lo = before >= 0x08800000u + 3000 ? before - 3000 : 0x08800000u;
	const int buttons = PatchButtonTexts(lo, after);
	const int prompts = PatchPrompts(lo, after);
	if (buttons || prompts)
		TestLog("TEXT inflate: " + std::to_string(buttons) + " button texts, " + std::to_string(prompts) + " prompts");
}

void InflateEndHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	if (g_textOn) {
		const int n = PatchLoadedTexts();
		if (n > 0) {
			g_patched += n;
			INFO_LOG(Log::sceUtility, "nativeui: %d game texts in PC wording", n);
		}
		const int buttons = PatchButtonTexts();
		const int prompts = PatchPrompts();
		// The archive is complete in user memory here (the game assembles it from inflate's pieces).
		const int items = PatchItemLabels(0x08800000u, 0x0A000000u);
		TestLog("TEXT inflateEnd: " + std::to_string(n) + " in PC wording, " + std::to_string(buttons) + " button texts, " +
			std::to_string(prompts) + " prompts, " + std::to_string(items) + " item label scripts");
	}
	original(c, fb);
}

}  // namespace

void RegisterTextHooks() {
	static bool registered = false;
	if (registered)
		return;
	registered = true;
	rc::HookDef h;
	h.name = "nativeui_inflateEnd";
	h.module = "ZLIB";
	h.pattern = kInflateEndPattern;
	h.fn = InflateEndHook;
	rc::add_hook(h);
	rc::HookDef in;
	in.name = "nativeui_inflate";
	in.module = "ZLIB";
	in.pattern = kInflatePattern;
	in.fn = InflateHook;
	rc::add_hook(in);
}

void SetTextPatch(bool on) {
	g_textOn = on;
}

int TextsPatched() {
	return g_patched;
}

}  // namespace nativeui
