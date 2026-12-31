// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The game's lines that name START, SELECT or L/R in words (nativeui.h): the "press SELECT for
// help" lines of the menu stages (briefing bar, MATCH, SYSTEM, TRAINING) and of the pause map,
// and the MPO+ EDIT MESSAGE keyboard's "START : OK", "SELECT : SEND TO ALL", "L/R : MOVE". Listed by the hash of their bytes in
// nativeui_prompts.h (made from the discs); our own line, in the game's style and language, names
// the PC binding instead. Written in guest memory within the line's bytes (NUL padded) when the
// game's zlib returns, and again where it was written when the labels change.

#include <algorithm>
#include <atomic>
#include <cstring>
#include <functional>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

#include "Common/Log.h"

#include "recomp_hooks.h"

#include "nativeui.h"
#include "nativeui_prompts.h"

namespace nativeui {

namespace {

using rc::u32;
using rc::u8;

constexpr u32 kUserLo = 0x08800000u;
constexpr u32 kUserHi = 0x0A000000u;

std::atomic<PromptLabeler> g_labeler{nullptr};
std::mutex g_mutex;

// A line written here: where, its table entry and the bytes written last.
struct Written {
	u32 address;
	int entry;
	std::string text;
	std::string rest;  // kind 3: the game's words after the button
};
std::vector<Written> g_written;

// Our lines per kind (1 menu, 2 pause map), language and wording variant; {L} = the label. The
// first character picks the form: 'K' key, 'B' pad button, '*' both. Upper case as the game's
// lines; EU accents are the game's own escapes in these string tables (U umlaut 0x1F 0x07, O
// umlaut 0x1F 0x06, O acute 0x1F 0x6F). The first form that fits is used; none fits: the game's
// line stays.
struct Template {
	uint8_t kind, lang, variant;
	const char *text;
};
const Template kTemplates[] = {
	{1, 0, 0, "KPRESS {L} KEY FOR HELP SCREEN"}, {1, 0, 0, "BPRESS {L} BUTTON FOR HELP SCREEN"},
	{1, 0, 0, "*PRESS {L} FOR HELP SCREEN"},
	{1, 1, 0, "KAPPUYEZ SUR TOUCHE {L} POUR L'AIDE."}, {1, 1, 0, "BAPPUYEZ SUR BOUTON {L} POUR L'AIDE."},
	{1, 1, 0, "*APPUYEZ SUR {L} POUR L'AIDE."},
	{1, 2, 0, "*{L}-TASTE DR\x1F\x07" "CKEN UM HILFE ZU \x1F\x06" "FFNEN"},
	{1, 3, 0, "*PREMI IL TASTO {L} PER ACCEDERE ALLA SCHERMATA GUIDA"},
	{1, 4, 0, "KPRESIONA LA TECLA {L} PARA LA PANTALLA DE AYUDA"},
	{1, 4, 0, "BPRESIONA EL BOT\x1F\x6F" "N {L} PARA LA PANTALLA DE AYUDA"},
	{1, 5, 0, "*{L}:HELP"},
	{2, 0, 0, "KPRESS {L} KEY FOR HELP\n"}, {2, 0, 0, "BPRESS {L} BUTTON FOR HELP\n"}, {2, 0, 0, "*PRESS {L} FOR HELP\n"},
	{2, 1, 0, "KAPPUYER SUR TOUCHE {L} POUR L'AIDE\n"}, {2, 1, 0, "BAPPUYER SUR BOUTON {L} POUR L'AIDE\n"},
	{2, 1, 0, "*APPUYER SUR {L} POUR L'AIDE\n"},
	{2, 2, 0, "*{L}-TASTE DR\x1F\x07" "CKEN UM HILFE ZU \x1F\x06" "FFNEN\n"},
	{2, 2, 1, "*DR\x1F\x07" "CKE DIE {L}-TASTE F\x1F\x07" "R HILFE\n"},
	{2, 3, 0, "*PREMI IL TASTO {L} PER LA GUIDA\n"},
	{2, 4, 0, "KPRESIONA LA TECLA {L} PARA AYUDA\n"}, {2, 4, 0, "BPRESIONA EL BOT\x1F\x6F" "N {L} PARA AYUDA\n"},
	{2, 4, 1, "KPULSA LA TECLA {L} PARA LA AYUDA\n"}, {2, 4, 1, "BPULSA EL BOT\x1F\x6F" "N {L} PARA LA AYUDA\n"},
};

uint64_t Fnv(const u8 *p, size_t n) {
	uint64_t h = 0xcbf29ce484222325ULL;
	for (size_t i = 0; i < n; i++) {
		h ^= p[i];
		h *= 0x100000001b3ULL;
	}
	return h;
}

const std::unordered_map<uint64_t, int> &Index() {
	static std::unordered_map<uint64_t, int> index;
	static std::once_flag once;
	std::call_once(once, [] {
		const int n = (int)(sizeof(kPromptTexts) / sizeof(kPromptTexts[0]));
		for (int i = 0; i < n; i++)
			index[kPromptTexts[i].hash] = i;
	});
	return index;
}

// Our line for a table entry with the labels of now, or "" (the game's line stays). rest: kind 3,
// the game's words after "BUTTON : ".
std::string Render(const PromptText &t, PromptLabeler labeler, const std::string &rest) {
	bool key = false;
	if (t.kind == 3) {
		// "START : OK" -> "TAB : OK", "L/R : MOVE" -> "RMB/V:MOVE" when the spaces do not fit.
		std::string label;
		if (t.button == 3) {
			bool k2 = false;
			const std::string l = labeler(2, t.lang, &key), r = labeler(3, t.lang, &k2);
			if (!l.empty() && !r.empty())
				label = l + "/" + r;
		} else {
			label = labeler(t.button == 1 ? 0 : 1, t.lang, &key);
		}
		if (label.empty())
			return "";
		for (const char *sep : {" : ", ":"}) {
			const std::string line = label + sep + rest;
			if (line.size() <= t.size)
				return line;
		}
		return "";
	}
	const std::string label = labeler(1, t.lang, &key);
	if (label.empty())
		return "";
	for (const Template &tp : kTemplates) {
		if (tp.kind != t.kind || tp.lang != t.lang || tp.variant != t.variant)
			continue;
		if ((tp.text[0] == 'K' && !key) || (tp.text[0] == 'B' && key))
			continue;
		std::string line = tp.text + 1;
		const size_t at = line.find("{L}");
		if (at != std::string::npos)
			line.replace(at, 3, label);
		if (line.size() <= t.size)
			return line;
	}
	return "";
}

void Put(u8 *at, const std::string &text, size_t room) {
	memcpy(at, text.data(), text.size());
	memset(at + text.size(), 0, room - text.size());
}

// The game's lines in guest [lo, hi): found by their button word, widened to their string.
int PatchOriginals(u32 lo, u32 hi, PromptLabeler labeler) {
	const auto &index = Index();
	u8 *const user = const_cast<u8 *>(rc::host(kUserLo));
	u8 *const base = const_cast<u8 *>(rc::host(lo));
	u8 *const end = base + (hi - lo);
	int lines = 0;
	for (const char *word : {"SELECT", "START : ", "L/R : "}) {
	const size_t wn = strlen(word);
	const std::boyer_moore_horspool_searcher<const u8 *> searcher((const u8 *)word, (const u8 *)word + wn);
	for (u8 *p = base; p + wn < end;) {
		u8 *hit = const_cast<u8 *>(std::search((const u8 *)p, (const u8 *)end, searcher));
		if (hit == end)
			break;
		p = hit + wn;
		u8 *a = hit;
		while (a > user && a[-1] != 0 && hit - a < 120)
			a--;
		if (a > user && a[-1] != 0)
			continue;
		u8 *b = (u8 *)memchr(hit, 0, std::min<size_t>(end - hit, 120));
		if (!b)
			continue;
		auto it = index.find(Fnv(a, b - a));
		if (it == index.end() || kPromptTexts[it->second].size != (size_t)(b - a))
			continue;
		const PromptText &t = kPromptTexts[it->second];
		const std::string rest = t.kind == 3 ? std::string((const char *)a + t.prefix, t.size - t.prefix) : std::string();
		const std::string line = Render(t, labeler, rest);
		if (line.empty())
			continue;
		Put(a, line, t.size);
		std::lock_guard<std::mutex> guard(g_mutex);
		g_written.push_back({kUserLo + (u32)(a - user), it->second, line, rest});
		lines++;
		p = b;
	}
	}
	return lines;
}

// Lines written earlier, where they still hold what was written: the labels of now.
int Relabel(PromptLabeler labeler) {
	std::lock_guard<std::mutex> guard(g_mutex);
	int lines = 0;
	std::vector<Written> kept;
	for (Written &w : g_written) {
		const PromptText &t = kPromptTexts[w.entry];
		u8 *at = const_cast<u8 *>(rc::host(w.address));
		if (w.address + t.size >= kUserHi || memcmp(at, w.text.data(), w.text.size()) != 0 ||
			!std::all_of(at + w.text.size(), at + t.size + 1, [](u8 v) { return v == 0; }))
			continue;  // that memory holds something else now
		const std::string line = Render(t, labeler, w.rest);
		if (!line.empty() && line != w.text) {
			Put(at, line, t.size);
			w.text = line;
			lines++;
		}
		kept.push_back(w);
	}
	g_written.swap(kept);
	return lines;
}

}  // namespace

void SetPromptLabeler(PromptLabeler labeler) {
	g_labeler = labeler;
}

PromptLabeler CurrentPromptLabeler() {
	return g_labeler;
}

int PatchPrompts(uint32_t lo, uint32_t hi) {
	const PromptLabeler labeler = g_labeler;
	if (!labeler || lo < kUserLo || hi > kUserHi || hi <= lo)
		return 0;
	const int n = PatchOriginals(lo, hi, labeler);
	if (n > 0)
		INFO_LOG(Log::sceUtility, "nativeui: %d help lines name the PC binding", n);
	return n;
}

int RelabelPrompts() {
	const PromptLabeler labeler = g_labeler;
	if (!labeler)
		return 0;
	const int n = Relabel(labeler) + PatchOriginals(kUserLo, kUserHi, labeler);
	TestLog("TEXT labels changed: " + std::to_string(n) + " prompts");
	return n;
}

}  // namespace nativeui
