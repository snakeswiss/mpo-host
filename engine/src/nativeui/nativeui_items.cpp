// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The equip window's L / R labels ("L:DROP", "R:TRANSPORT", "L/R:EQUIP" and the EU translations;
// nativeui.h). They are strings of the resident scripts, read through the
// script's string offset table and packed with no spare byte, and a PC name is longer than "L".
// When the game inflates a resident script, the entries around the labels (strings, and records on
// the scripts with the least room) are laid out again in the same bytes: empty strings share one
// NUL, an entry equal to an earlier one shares its bytes, the others move and the table follows;
// the bytes won give each label a fixed slot. The labels
// then name the bindings of lock-on (L) and first person (R) on the device of the last input, and
// are rewritten in their slots when the device or a binding changes.

#include <cstring>
#include <map>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

#include "Common/Log.h"

#include "recomp_hooks.h"

#include "nativeui.h"
#include "nativeui_items.h"

namespace nativeui {

namespace {

using rc::u32;
using rc::u8;

constexpr u32 kUserLo = 0x08800000u;
constexpr u32 kUserHi = 0x0A000000u;
// Room added to each label string: L ("RMB", "LT"), R ("RB", "R1"), L/R ("RMB/V", "LT/RB").
constexpr u32 kExtra[3] = {2, 1, 2};
// Longest stretch of the string data laid out again.
constexpr u32 kMaxWindow = 64 * 1024;

struct Slot {
	u32 offset;  // in the string data
	u32 size;
	std::string original;  // the game's string (host memory only, never logged)
	int kind;  // 0 L, 1 R, 2 L/R
	int lang;
};

struct Done {
	uint64_t tableHash;  // of the table after the layout
	u32 key[3];  // the first label group's entries after the layout
	u32 keyIndex;
	u32 count;
	std::vector<Slot> slots;
};

std::mutex g_mutex;
std::unordered_map<uint64_t, Done> g_done;  // by the script's original table hash

uint64_t Fnv(const u8 *p, size_t n) {
	uint64_t h = 0xcbf29ce484222325ULL;
	for (size_t i = 0; i < n; i++) {
		h ^= p[i];
		h *= 0x100000001b3ULL;
	}
	return h;
}

u32 Rd(const u8 *p) {
	return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24;
}

void Wr(u8 *p, u32 v) {
	p[0] = (u8)v;
	p[1] = (u8)(v >> 8);
	p[2] = (u8)(v >> 16);
	p[3] = (u8)(v >> 24);
}

struct Wanted {
	u32 key[3];
	u32 keyIndex;
	u32 count;
	uint64_t hash;
	int id;
};

// One pass over [base, end): calls f(id, table) for each wanted table found (its first label
// group's entries in a row at 4-byte alignment, the whole table matching the hash).
template <typename F>
void FindTables(u8 *base, u8 *end, const std::vector<Wanted> &wanted, F f) {
	if (wanted.empty() || end - base < 12)
		return;
	for (u8 *p = base + ((4 - ((uintptr_t)base & 3)) & 3); p + 12 <= end; p += 4) {
		const u32 w = Rd(p);
		if ((w >> 24) != 0x80)
			continue;
		for (const Wanted &t : wanted) {
			if (w != t.key[0] || Rd(p + 4) != t.key[1] || Rd(p + 8) != t.key[2])
				continue;
			// The script header right before the table: {script, 0x14 (table), 0x14 + 4 * count
			// (string data), resource, 0}, so a longer table that starts the same does not match.
			u8 *table = p - 4 * (size_t)t.keyIndex;
			if (table - 20 >= base && table + 4 * (size_t)t.count <= end && Rd(table - 16) == 0x14 &&
				Rd(table - 12) == 0x14 + 4 * t.count && Rd(table - 4) == 0 && Fnv(table, 4 * (size_t)t.count) == t.hash)
				f(t.id, table);
		}
	}
}

std::string Render(const Slot &s, PromptLabeler labeler) {
	const size_t prefix = s.kind == 2 ? 3 : 1;
	const std::string orig = s.original.substr(0, s.original.find('\0'));
	if (!labeler || orig.size() <= prefix)
		return orig;
	bool key = false;
	const std::string l = s.kind != 1 ? labeler(2, s.lang, &key) : std::string();
	const std::string r = s.kind != 0 ? labeler(3, s.lang, &key) : std::string();
	if ((s.kind != 1 && l.empty()) || (s.kind != 0 && r.empty()))
		return orig;
	const std::string out = (s.kind == 0 ? l : s.kind == 1 ? r : l + "/" + r) + orig.substr(prefix);
	return out.size() < s.size ? out : orig;
}

void PutSlot(u8 *sd, const Slot &s, const std::string &text) {
	memcpy(sd + s.offset, text.data(), text.size());
	memset(sd + s.offset + text.size(), 0, s.size - text.size());
}

class Layout {
public:
	Layout(u8 *table, const ItemScript &script) : table_(table), count_(script.count), script_(script) {
		sd_ = table + 4 * (size_t)count_;
	}

	// The entries (records, flag 0, then strings, flag 0x80) follow each other in index order, so
	// each one is the bytes up to the next; the labels are where the table says.
	bool Check() {
		for (u32 k = 0; k + 1 < count_; k++) {
			if (Off(k + 1) <= Off(k))
				return false;
		}
		for (int g = 0; g < script_.groups; g++) {
			const ItemLabelGroup &grp = kItemLabelGroups[script_.first + g];
			if (grp.index + 3u >= count_)
				return false;
			for (int i = 0; i < 3; i++) {
				const u32 k = grp.index + i;
				const u8 *s = sd_ + Off(k);
				const u8 *e = (const u8 *)memchr(s, 0, Off(k + 1) - Off(k));
				if (!e || Fnv(s, e - s) != grp.hash[i])
					return false;
				labels_[k] = {i, grp.lang};
			}
		}
		return true;
	}

	// Lays the strings [a, b] out again. Returns the bytes won (window size minus layout size).
	long Build(u32 a, u32 b) {
		buf_.clear();
		rel_.assign(b - a + 1, 0);
		slotSize_.clear();
		std::unordered_map<std::string, u32> seen;
		long lastNul = -1;
		for (u32 k = a; k <= b; k++) {
			const u32 span = Off(k + 1) - Off(k);
			const u8 *s = sd_ + Off(k);
			auto lab = labels_.find(k);
			if (lab != labels_.end()) {
				rel_[k - a] = (u32)buf_.size();
				slotSize_[k] = span + kExtra[lab->second.first];
				buf_.insert(buf_.end(), s, s + span);
				buf_.insert(buf_.end(), kExtra[lab->second.first], 0);
				continue;
			}
			if (span == 1 && s[0] == 0 && lastNul >= 0) {
				rel_[k - a] = (u32)lastNul;  // the NUL that ends an earlier string
				continue;
			}
			const std::string bytes((const char *)s, span);
			auto it = seen.find(bytes);
			if (it != seen.end()) {
				rel_[k - a] = it->second;
				continue;
			}
			rel_[k - a] = (u32)buf_.size();
			seen.emplace(bytes, (u32)buf_.size());
			buf_.insert(buf_.end(), s, s + span);
			if (s[span - 1] == 0)
				lastNul = (long)buf_.size() - 1;
		}
		return (long)(Off(b + 1) - Off(a)) - (long)buf_.size();
	}

	// Widens the window from the labels until the layout fits; writes it and the table, and gives
	// the label slots. False when there is not enough room near the labels.
	bool Apply(std::vector<Slot> *slots) {
		u32 a = kItemLabelGroups[script_.first].index;
		u32 b = kItemLabelGroups[script_.first + script_.groups - 1].index + 2;
		while (Build(a, b) < 0) {
			const bool down = a > 0, up = b + 2 < count_;
			if ((!down && !up) || Off(b + 1) - Off(a) > kMaxWindow)
				return false;
			// Toward an empty string first, else toward the smaller neighbour.
			bool goDown = down;
			if (down && up) {
				const bool ed = Off(a) - Off(a - 1) == 1, eu = Off(b + 2) - Off(b + 1) == 1;
				goDown = ed != eu ? ed : Off(a) - Off(a - 1) <= Off(b + 2) - Off(b + 1);
			}
			if (goDown)
				a--;
			else
				b++;
		}
		const u32 start = Off(a), room = Off(b + 1) - start;
		std::vector<u32> flags(b - a + 1);
		for (u32 k = a; k <= b; k++)
			flags[k - a] = Flag(k);
		memcpy(sd_ + start, buf_.data(), buf_.size());
		memset(sd_ + start + buf_.size(), 0, room - buf_.size());
		for (u32 k = a; k <= b; k++)
			Wr(table_ + 4 * (size_t)k, flags[k - a] << 24 | (start + rel_[k - a]));
		slots->clear();
		for (const auto &kv : labels_) {
			Slot s;
			s.offset = Off(kv.first);
			s.size = slotSize_.at(kv.first);
			s.original.assign((const char *)sd_ + s.offset, s.size);
			s.kind = kv.second.first;
			s.lang = kv.second.second;
			slots->push_back(std::move(s));
		}
		moved = b - a + 1;
		window = room;
		return true;
	}

	u32 moved = 0, window = 0;

private:
	u32 Off(u32 k) const { return Rd(table_ + 4 * (size_t)k) & 0xFFFFFF; }
	u32 Flag(u32 k) const { return Rd(table_ + 4 * (size_t)k) >> 24; }

	u8 *table_;
	u8 *sd_;
	u32 count_;
	const ItemScript &script_;
	std::map<u32, std::pair<int, int>> labels_;  // index -> kind, language
	std::vector<u8> buf_;
	std::vector<u32> rel_;
	std::map<u32, u32> slotSize_;
};

int PatchRange(u8 *base, u8 *end, PromptLabeler labeler) {
	std::vector<Wanted> wanted;
	const int n = (int)(sizeof(kItemScripts) / sizeof(kItemScripts[0]));
	for (int i = 0; i < n; i++) {
		const ItemScript &s = kItemScripts[i];
		wanted.push_back({{s.key[0], s.key[1], s.key[2]}, kItemLabelGroups[s.first].index, s.count, s.tableHash, i});
	}
	int scripts = 0;
	FindTables(base, end, wanted, [&](int id, u8 *table) {
		const ItemScript &s = kItemScripts[id];
		Layout layout(table, s);
		std::vector<Slot> slots;
		if (!layout.Check() || !layout.Apply(&slots))
			return;
		u8 *sd = table + 4 * (size_t)s.count;
		for (const Slot &slot : slots)
			PutSlot(sd, slot, Render(slot, labeler));
		Done d;
		d.count = s.count;
		d.keyIndex = kItemLabelGroups[s.first].index;
		for (int k = 0; k < 3; k++)
			d.key[k] = Rd(table + 4 * (size_t)(d.keyIndex + k));
		d.tableHash = Fnv(table, 4 * (size_t)s.count);
		d.slots = std::move(slots);
		{
			std::lock_guard<std::mutex> guard(g_mutex);
			g_done[s.tableHash] = std::move(d);
		}
		TestLog("TEXT item labels: " + std::to_string(layout.moved) + " strings laid out in " + std::to_string(layout.window) +
			" bytes");
		scripts++;
	});
	return scripts;
}

}  // namespace

int PatchItemLabels(uint32_t lo, uint32_t hi) {
	const PromptLabeler labeler = CurrentPromptLabeler();
	if (!labeler || lo < kUserLo || hi > kUserHi || hi <= lo)
		return 0;
	u8 *base = const_cast<u8 *>(rc::host(lo));
	const int n = PatchRange(base, base + (hi - lo), labeler);
	if (n > 0)
		INFO_LOG(Log::sceUtility, "nativeui: equip window labels name the PC bindings (%d scripts)", n);
	return n;
}

int RelabelItemLabels() {
	const PromptLabeler labeler = CurrentPromptLabeler();
	if (!labeler)
		return 0;
	u8 *base = const_cast<u8 *>(rc::host(kUserLo));
	u8 *end = base + (kUserHi - kUserLo);
	std::lock_guard<std::mutex> guard(g_mutex);
	std::vector<Wanted> wanted;
	std::vector<const Done *> done;
	for (const auto &kv : g_done) {
		const Done &d = kv.second;
		wanted.push_back({{d.key[0], d.key[1], d.key[2]}, d.keyIndex, d.count, d.tableHash, (int)done.size()});
		done.push_back(&d);
	}
	int n = 0;
	FindTables(base, end, wanted, [&](int id, u8 *table) {
		u8 *sd = table + 4 * (size_t)done[id]->count;
		for (const Slot &slot : done[id]->slots)
			PutSlot(sd, slot, Render(slot, labeler));
		n++;
	});
	TestLog("TEXT labels changed: " + std::to_string(n) + " item label scripts");
	return n;
}

}  // namespace nativeui
