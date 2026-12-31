// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Face button marks in the game's script text (nativeui.h, acceptance B8.4
// 3.5). The texts that name a button by its mark ("press the (circle) button", "la touche
// (circle)", Japanese "(circle)botan", ...) are listed by the hash of their bytes in
// nativeui_buttons.h, made from the discs. Their phrase becomes the PC binding of the action
// ("press [Enter]"), within the text's own bytes (NUL padded); a label that does not fit keeps
// the mark. Found in guest memory when a stage archive is inflated (the PC wording hook), and
// again when the labels change.

#include <algorithm>
#include <atomic>
#include <cstring>
#include <mutex>
#include <string>
#include <unordered_map>

#include "Common/Log.h"

#include "recomp_hooks.h"

#include "nativeui.h"
#include "nativeui_buttons.h"

namespace nativeui {

namespace {

using rc::u32;
using rc::u8;

constexpr size_t kMaxText = 3000;

std::atomic<ButtonLabeler> g_labeler{nullptr};
std::mutex g_mutex;
// The game's bytes of each text rewritten so far, by table index (host memory only, never logged).
std::unordered_map<int, std::string> g_originals;
// Hash of every text this module wrote -> table index (to find the game's copies again).
std::unordered_map<uint64_t, int> g_written;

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
		const int n = (int)(sizeof(kButtonTexts) / sizeof(kButtonTexts[0]));
		for (int i = 0; i < n; i++)
			index[kButtonTexts[i].hash] = i;
	});
	return index;
}

// The text with the labels of now. Each phrase becomes "[label]" (a line break of the phrase is
// kept before it, in place of the space before its article) while the whole text still fits in
// the original's bytes; otherwise, and when the labeler has no label, the phrase keeps the game's
// glyph. *labels: phrases rewritten.
std::string Render(const std::string &orig, const ButtonText &t, ButtonLabeler labeler, int *labels) {
	std::string out;
	size_t at = 0;
	*labels = 0;
	for (int k = 0; k < t.phrases; k++) {
		const ButtonPhrase &p = kButtonPhrases[t.first + k];
		if (p.offset < at || p.offset + p.length > orig.size())
			break;
		out.append(orig, at, p.offset - at);
		at = p.offset + p.length;
		// The label's forms, longest first, separated by tabs: the first that fits. It fits when
		// the rest of the text, kept as the game has it, still fits after it.
		const std::string forms = labeler ? labeler(p.button, p.context, t.lang) : std::string();
		bool done = false;
		for (size_t f = 0; f < forms.size() && !done;) {
			size_t e = forms.find('\t', f);
			if (e == std::string::npos)
				e = forms.size();
			const std::string rep = std::string(p.newline ? "\n[" : "[") + forms.substr(f, e - f) + "]";
			if (e > f && out.size() + rep.size() + (orig.size() - at) <= orig.size()) {
				out += rep;
				(*labels)++;
				done = true;
			}
			f = e + 1;
		}
		if (!done)
			out.append(orig, p.offset, p.length);
	}
	out.append(orig, std::min(at, orig.size()), std::string::npos);
	return out;
}

// Writes `text` at `at` and NUL pads it to `room` bytes.
void Put(u8 *at, const std::string &text, size_t room) {
	memcpy(at, text.data(), text.size());
	memset(at + text.size(), 0, room - text.size());
}

// The NUL-terminated string around p, or false.
bool StringAt(const u8 *base, const u8 *end, const u8 *p, const u8 **a, const u8 **b) {
	const u8 *s = p;
	while (s > base && s[-1] != 0 && (size_t)(p - s) < kMaxText)
		s--;
	if (s > base && s[-1] != 0)
		return false;
	const u8 *e = (const u8 *)memchr(p, 0, std::min<size_t>(end - p, kMaxText));
	if (!e)
		return false;
	*a = s;
	*b = e;
	return true;
}

// "botan" (button) after a Japanese mark, in the game's kana codes.
const u8 kJpButtonWord[] = {0x82, 0x3C, 0x82, 0x1F, 0x82, 0x51};

// A mark the table's texts use: Latin script glyph code (0x8C + index), or a Japanese font mark
// (0x83 0x02 to 0x05) before "botan".
bool MarkAt(const u8 *p, const u8 *end, u8 lead) {
	if (lead == 0x8C)
		return p[1] >= 0x01 && p[1] <= 0x1F;
	return p[1] >= 0x02 && p[1] <= 0x05 && end - p >= 8 && memcmp(p + 2, kJpButtonWord, sizeof(kJpButtonWord)) == 0;
}

// Texts as the game has them: found by their marks.
int PatchOriginalsBy(u8 *base, u8 *end, ButtonLabeler labeler, u8 lead) {
	const auto &index = Index();
	int texts = 0;
	for (u8 *p = base; p + 1 < end;) {
		p = (u8 *)memchr(p, lead, end - p - 1);
		if (!p)
			break;
		if (!MarkAt(p, end, lead)) {
			p++;
			continue;
		}
		const u8 *a, *b;
		if (!StringAt(base, end, p, &a, &b)) {
			p++;
			continue;
		}
		const size_t n = b - a;
		auto it = index.find(Fnv(a, n));
		if (it == index.end() || kButtonTexts[it->second].size != n) {
			p = (u8 *)b;
			continue;
		}
		std::string orig((const char *)a, n);
		int labels = 0;
		const std::string text = Render(orig, kButtonTexts[it->second], labeler, &labels);
		if (labels > 0) {
			Put((u8 *)a, text, n);
			std::lock_guard<std::mutex> guard(g_mutex);
			g_originals.emplace(it->second, std::move(orig));
			g_written[Fnv((const u8 *)text.data(), text.size())] = it->second;
			texts++;
		}
		p = (u8 *)b;
	}
	return texts;
}

int PatchOriginals(u8 *base, u8 *end, ButtonLabeler labeler) {
	return PatchOriginalsBy(base, end, labeler, 0x8C) + PatchOriginalsBy(base, end, labeler, 0x83);
}

// Texts this module wrote earlier: found by a label ("[" and a letter or digit), rewritten from the
// game's bytes with the labels of now. The room is the original size when the bytes after the
// text up to it are still the NUL padding written here (a whole-script copy), else the text's own.
int Relabel(u8 *base, u8 *end, ButtonLabeler labeler) {
	std::lock_guard<std::mutex> guard(g_mutex);
	if (g_written.empty())
		return 0;
	int texts = 0;
	std::unordered_map<uint64_t, int> added;
	for (u8 *p = base; p + 2 < end;) {
		p = (u8 *)memchr(p, '[', end - p - 2);
		if (!p)
			break;
		const u8 c = p[1];
		if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))) {
			p++;
			continue;
		}
		const u8 *a, *b;
		if (!StringAt(base, end, p, &a, &b)) {
			p++;
			continue;
		}
		const size_t n = b - a;
		auto it = g_written.find(Fnv(a, n));
		auto orig = it == g_written.end() ? g_originals.end() : g_originals.find(it->second);
		if (orig == g_originals.end()) {
			p = (u8 *)b;
			continue;
		}
		const ButtonText &t = kButtonTexts[it->second];
		size_t room = n;
		if (t.size > n && b + (t.size - n) <= end && std::all_of(b, b + (t.size - n), [](u8 v) { return v == 0; }))
			room = t.size;
		int labels = 0;
		const std::string text = Render(orig->second, t, labeler, &labels);
		if (text.size() <= room && memcmp(a, text.data(), std::min(n, text.size())) != 0) {
			Put((u8 *)a, text, room);
			added[Fnv((const u8 *)text.data(), text.size())] = it->second;
			texts++;
		}
		p = (u8 *)a + std::max(room, (size_t)1);
	}
	for (const auto &kv : added)
		g_written[kv.first] = kv.second;
	return texts;
}

}  // namespace

void SetButtonLabeler(ButtonLabeler labeler) {
	g_labeler = labeler;
}

int PatchButtonTexts(uint32_t lo, uint32_t hi) {
	const ButtonLabeler labeler = g_labeler;
	if (!labeler || hi <= lo)
		return 0;
	u8 *base = const_cast<u8 *>(rc::host(lo));
	const int n = PatchOriginals(base, base + (hi - lo), labeler);
	if (n > 0)
		INFO_LOG(Log::sceUtility, "nativeui: %d script texts name a button by its PC binding", n);
	return n;
}

int RelabelButtonTexts() {
	const ButtonLabeler labeler = g_labeler;
	if (!labeler)
		return 0;
	const u32 lo = 0x08800000u, hi = 0x0A000000u;
	u8 *base = const_cast<u8 *>(rc::host(lo));
	const int n = Relabel(base, base + (hi - lo), labeler) + PatchOriginals(base, base + (hi - lo), labeler);
	INFO_LOG(Log::sceUtility, "nativeui: button labels changed, %d script texts rewritten", n);
	TestLog("TEXT labels changed: " + std::to_string(n) + " button texts");
	return n;
}

}  // namespace nativeui
