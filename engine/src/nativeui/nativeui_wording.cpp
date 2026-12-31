// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// PC wording of the game's system texts (nativeui.h PcWording). The table (nativeui_wording.h,
// made by tools/nativeui/wording_table.py) lists the texts of the six discs that mention PSP
// hardware by the hash of the original (no game text here) with the PC version in the same
// language. Inventory and sources

#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <unordered_map>

#include "nativeui.h"
#include "nativeui_wording.h"

namespace nativeui {

namespace {

// Line breaks and trailing spaces do not take part in the match.
std::string Key(const std::string &s) {
	std::string k;
	k.reserve(s.size());
	for (size_t i = 0; i < s.size(); i++) {
		const char c = s[i];
		if (c == '\n' || c == '\r') {
			if (!k.empty() && k.back() != ' ')
				k += ' ';
			continue;
		}
		if (c == ' ' && !k.empty() && k.back() == ' ')
			continue;
		k += c;
	}
	while (!k.empty() && k.back() == ' ')
		k.pop_back();
	return k;
}

struct Table {
	std::unordered_map<uint64_t, const char *> exact;
	// Original text or its PC wording -> entry (class and language).
	std::unordered_map<uint64_t, const WordingEntry *> info;
	int entries = 0;
};

const Table &GetTable() {
	static Table t;
	static std::once_flag once;
	std::call_once(once, [] {
		for (int i = 0; kWording[i].pc; i++) {
			t.exact[kWording[i].hash] = kWording[i].pc;
			t.info[kWording[i].hash] = &kWording[i];
			t.info.emplace(WordingHash(Key(kWording[i].pc)), &kWording[i]);
			t.entries++;
		}
	});
	return t;
}

// The game's "text too short" message prints the field's minimum into a sentence written for any
// number ("at least 1 characters", "caractere(s)"). Known by the hash of the text with "%d" in
// place of the number; the noun after the number gets the singular or plural that number needs.
// The German and Japanese sentences read right with any number.
struct CountNoun {
	uint64_t hash;
	const char *noun;  // as the game writes it after the number
	const char *one;
	const char *many;
};
const CountNoun kCountNouns[] = {
	{0x3b10e7a2c78b9ac2ULL, "characters", "character", "characters"},  // en
	{0x3fa7bfa2495f8073ULL, "caract\xC3\xA8re(s)", "caract\xC3\xA8re", "caract\xC3\xA8res"},  // fr
	{0x238b58983eaa6071ULL, "carattere/i", "carattere", "caratteri"},  // it
	{0x4e8deda66bdb5661ULL, "car\xC3\xA1" "cter(es)", "car\xC3\xA1" "cter", "caracteres"},  // es
};

std::string CountWording(const std::string &text) {
	static const char *const digits = "0123456789";
	const size_t a = text.find_first_of(digits);
	if (a == std::string::npos)
		return text;
	size_t b = text.find_first_not_of(digits, a);
	if (b == std::string::npos)
		b = text.size();
	if (b - a > 4)
		return text;
	const uint64_t h = WordingHash(Key(text.substr(0, a) + "%d" + text.substr(b)));
	for (const CountNoun &c : kCountNouns) {
		if (c.hash != h)
			continue;
		const size_t at = text.find(c.noun, b);
		if (at == std::string::npos)
			return text;
		const bool one = text.compare(a, b - a, "1") == 0;
		std::string out = text;
		out.replace(at, strlen(c.noun), one ? c.one : c.many);
		return out;
	}
	return text;
}

}  // namespace

uint64_t WordingHash(const std::string &key) {
	uint64_t h = 0xcbf29ce484222325ULL;
	for (unsigned char c : key) {
		h ^= c;
		h *= 0x100000001b3ULL;
	}
	return h;
}

std::string WordingKey(const std::string &text) {
	return Key(text);
}

std::string PcWording(const std::string &text) {
	static std::mutex mutex;
	static std::string lastIn, lastOut;
	std::lock_guard<std::mutex> guard(mutex);
	if (text == lastIn)
		return lastOut;
	const Table &t = GetTable();
	auto it = t.exact.find(WordingHash(Key(text)));
	lastIn = text;
	lastOut = it != t.exact.end() ? std::string(it->second) : CountWording(text);
	return lastOut;
}

int WordingEntries() {
	return GetTable().entries;
}

bool WordingInfo(const std::string &text, std::string *cls, std::string *lang) {
	const Table &t = GetTable();
	auto it = t.info.find(WordingHash(Key(text)));
	if (it == t.info.end())
		return false;
	*cls = it->second->cls;
	*lang = it->second->lang;
	return true;
}

}  // namespace nativeui
