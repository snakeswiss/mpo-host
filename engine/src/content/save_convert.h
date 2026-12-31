// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content: Portable Ops (MPO, not MPO+) saves between the European layout and the US /
// Japanese one. Only the standard library here (unit test: src/content/tests/save_convert_test.cpp);
// the files, the console cipher and PARAM.SFO are handled by saves.cpp.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

#include "mpo_content.h"

namespace mpo {
namespace content {

// Decoded MPO save data (after the console cipher): u32 format word, block A, block B (0x1C00
// bytes). US and JP share one layout (A = 0x8A0C bytes); the European program's A is 0x28 bytes
// longer: 8 zero bytes, the CRC-32 of A (both CRC words zero), the CRC-32 of B, 24 zero bytes. Only
// the European program fills two kinds of fields of A: the language index (u16 at A+2, 0 English to
// 4 Spanish) and a hash at +0x80 of each used unit record (0x88 bytes each: a roster of 100 at
// A+0x778, used when +0x0C bit 0 is set, and a list of up to 80 at A+0x3CA0, counted at A+0x3C98).
const size_t kMpoClassicSizeUSJP = 0xA610;
const size_t kMpoClassicSizeEU = 0xA638;

uint32_t Crc32(const uint8_t *p, size_t n);
// The European program's hash of the unit record at `r` (0x88 bytes).
uint32_t MpoClassicRecordHash(const uint8_t *r);

// Checks decoded data against the layout and the checks of its own program (`region`).
bool MpoClassicCheck(const std::vector<uint8_t> &data, Region region, std::string *why);

// The decoded data for the `to` program: the format word, the European tail (with both CRCs), the
// record hashes and the language index (English) are set for the target, everything else is kept.
// US <-> JP: unchanged. False (out untouched) with a reason when the source is not what its own
// program writes.
bool MpoClassicConvert(const std::vector<uint8_t> &data, Region from, Region to, std::vector<uint8_t> *out,
                       std::string *why);

}  // namespace content
}  // namespace mpo
