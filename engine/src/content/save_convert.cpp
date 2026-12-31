// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content: MPO (classic) save layouts across regions (save_convert.h). Found in
// stage/title/title.prx of the three programs and proven on our own saves.
#include <array>
#include <cstring>
#include <utility>

#include "save_convert.h"

namespace mpo {
namespace content {

namespace {

const uint32_t kFormatUSJP = 0x4531E19C;
const uint32_t kFormatEU = 0x455D45CD;
const size_t kALenUSJP = 0x8A0C;
const size_t kALenEU = 0x8A34;
const size_t kBLen = 0x1C00;
const size_t kCrcA = 0x8A14;          // in block A, European layout
const size_t kCrcB = 0x8A18;
const size_t kRoster = 0x778;        // unit records in block A
const size_t kRosterCount = 100;
const size_t kListCount = 0x3C98;    // u32 count, records from kList
const size_t kList = 0x3CA0;
const uint32_t kListMax = 80;
const size_t kRecLen = 0x88;
const size_t kRecHash = 0x80;
const size_t kLang = 0x2;

uint32_t Rd32(const uint8_t *p) {
	return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24;
}

void Wr32Raw(uint8_t *p, uint32_t v) {
	p[0] = (uint8_t)v;
	p[1] = (uint8_t)(v >> 8);
	p[2] = (uint8_t)(v >> 16);
	p[3] = (uint8_t)(v >> 24);
}

bool IsEU(Region r) {
	return r == Region::EU;
}

bool AllZero(const uint8_t *p, size_t n) {
	for (size_t i = 0; i < n; i++)
		if (p[i])
			return false;
	return true;
}

// CRC-32 of the European block A: the two CRC words counted as zero.
uint32_t CrcA(const uint8_t *a) {
	std::vector<uint8_t> z(a, a + kALenEU);
	memset(&z[kCrcA], 0, 8);
	return Crc32(z.data(), z.size());
}

bool Fail(std::string *why, const char *reason) {
	if (why)
		*why = reason;
	return false;
}

// Every unit record slot of block A: offset, used. False when the list count is out of range.
bool Records(const uint8_t *a, std::vector<std::pair<size_t, bool>> *out) {
	const uint32_t n = Rd32(a + kListCount);
	if (n > kListMax)
		return false;
	out->clear();
	for (size_t i = 0; i < kRosterCount; i++) {
		const size_t r = kRoster + i * kRecLen;
		out->push_back({r, (Rd32(a + r + 0x0C) & 1) != 0});
	}
	for (size_t i = 0; i < kListMax; i++)
		out->push_back({kList + i * kRecLen, i < n});
	return true;
}

}  // namespace

uint32_t Crc32(const uint8_t *p, size_t n) {
	static const std::array<uint32_t, 256> table = [] {
		std::array<uint32_t, 256> t{};
		for (uint32_t i = 0; i < 256; i++) {
			uint32_t c = i;
			for (int k = 0; k < 8; k++)
				c = c & 1 ? 0xEDB88320u ^ (c >> 1) : c >> 1;
			t[i] = c;
		}
		return t;
	}();
	uint32_t c = 0xFFFFFFFFu;
	for (size_t i = 0; i < n; i++)
		c = table[(c ^ p[i]) & 0xFF] ^ (c >> 8);
	return c ^ 0xFFFFFFFFu;
}

uint32_t MpoClassicRecordHash(const uint8_t *r) {
	// European main program 0x3175c: 0x28 bytes taken from the record; a CRC of 0 is stored as 0x1A2B3750.
	uint8_t b[0x28] = {};
	Wr32Raw(b + 0x00, Rd32(r + 0x34));
	Wr32Raw(b + 0x04, Rd32(r + 0x04));
	Wr32Raw(b + 0x08, Rd32(r + 0x3C));
	memcpy(b + 0x0C, r + 0x40, 11);
	Wr32Raw(b + 0x18, Rd32(r + 0x74));
	Wr32Raw(b + 0x1C, Rd32(r + 0x78));
	b[0x20] = r[0x5E];
	b[0x21] = r[0x5F];
	Wr32Raw(b + 0x24, Rd32(r + 0x60));
	const uint32_t c = Crc32(b, sizeof(b));
	return c ? c : 0x1A2B3750u;
}

bool MpoClassicCheck(const std::vector<uint8_t> &data, Region region, std::string *why) {
	const bool eu = IsEU(region);
	const size_t aLen = eu ? kALenEU : kALenUSJP;
	if (data.size() != 4 + aLen + kBLen)
		return Fail(why, "the data size is not this version's");
	if (Rd32(&data[0]) != (eu ? kFormatEU : kFormatUSJP))
		return Fail(why, "the format word is not this version's");
	const uint8_t *a = &data[4];
	const uint8_t *b = a + aLen;
	const unsigned lang = a[kLang] | a[kLang + 1] << 8;
	if (eu) {
		if (Rd32(a + kCrcA) != CrcA(a) || Rd32(a + kCrcB) != Crc32(b, kBLen))
			return Fail(why, "the save fails the European version's own check");
		if (!AllZero(a + kALenUSJP, kCrcA - kALenUSJP) || !AllZero(a + kCrcB + 4, kALenEU - kCrcB - 4))
			return Fail(why, "the European tail holds unknown data");
		if (lang > 4)
			return Fail(why, "the language index is out of range");
	}
	std::vector<std::pair<size_t, bool>> recs;
	if (!Records(a, &recs))
		return Fail(why, "the unit list count is out of range");
	if (!eu) {
		bool empty = lang == 0;
		for (const auto &rec : recs)
			empty = empty && Rd32(a + rec.first + kRecHash) == 0;
		if (!empty)
			return Fail(why, "a field the European version uses is not empty");
	}
	return true;
}

bool MpoClassicConvert(const std::vector<uint8_t> &data, Region from, Region to, std::vector<uint8_t> *out,
                       std::string *why) {
	if (!MpoClassicCheck(data, from, why))
		return false;
	if (IsEU(from) == IsEU(to)) {
		*out = data;
		return true;
	}
	const size_t aFrom = IsEU(from) ? kALenEU : kALenUSJP;
	const size_t aTo = IsEU(to) ? kALenEU : kALenUSJP;
	std::vector<uint8_t> r(4 + aTo + kBLen, 0);
	Wr32Raw(&r[0], IsEU(to) ? kFormatEU : kFormatUSJP);
	uint8_t *a = &r[4];
	memcpy(a, &data[4], kALenUSJP);
	memcpy(a + aTo, &data[4 + aFrom], kBLen);
	a[kLang] = 0;
	a[kLang + 1] = 0;
	std::vector<std::pair<size_t, bool>> recs;
	Records(a, &recs);  // the count was checked with the source
	for (const auto &rec : recs) {
		if (!IsEU(to))
			Wr32Raw(a + rec.first + kRecHash, 0);
		else if (rec.second)
			Wr32Raw(a + rec.first + kRecHash, MpoClassicRecordHash(a + rec.first));
	}
	if (IsEU(to)) {
		Wr32Raw(a + kCrcB, Crc32(a + aTo, kBLen));
		Wr32Raw(a + kCrcA, CrcA(a));
	}
	if (!MpoClassicCheck(r, to, why))
		return false;
	*out = std::move(r);
	return true;
}

}  // namespace content
}  // namespace mpo
