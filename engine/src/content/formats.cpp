// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content: stage archives, sound packs, PSMF, slot.dat pages, GCX constants.
#include <algorithm>
#include <cstdio>
#include <cstring>

#include "Common/Crypto/md5.h"
#include "zlib.h"

#include "content_internal.h"

namespace mpo {
namespace content {

bool Inflate(const u8 *src, size_t len, size_t expected, std::vector<u8> &out) {
	out.resize(expected);
	uLongf outLen = (uLongf)expected;
	int r = uncompress(out.data(), &outLen, src, (uLong)len);
	return r == Z_OK && outLen == expected;
}

bool Deflate(const u8 *src, size_t len, int level, std::vector<u8> &out) {
	uLongf outLen = compressBound((uLong)len);
	out.resize(outLen);
	if (compress2(out.data(), &outLen, src, (uLong)len, level) != Z_OK)
		return false;
	out.resize(outLen);
	return true;
}

bool DarParse(const u8 *d, size_t len, std::vector<DarMember> &out) {
	if (len < 4)
		return false;
	u32 count = rd32(d), pos = 4;
	out.clear();
	for (u32 i = 0; i < count; i++) {
		const u8 *nul = (const u8 *)memchr(d + pos, 0, len - pos);
		if (!nul)
			return false;
		DarMember m;
		m.name.assign((const char *)d + pos, nul - (d + pos));
		pos = (u32)((nul - d) + 1 + 3) & ~3u;
		if (pos + 4 > len)
			return false;
		u32 size = rd32(d + pos);
		pos = (pos + 4 + 15) & ~15u;
		if ((size_t)pos + size > len)
			return false;
		m.data.assign(d + pos, d + pos + size);
		pos += size + 1;
		out.push_back(std::move(m));
	}
	return true;
}

void DarBuild(const std::vector<DarMember> &members, std::vector<u8> &out) {
	out.clear();
	u8 b4[4];
	wr32(b4, (u32)members.size());
	out.insert(out.end(), b4, b4 + 4);
	for (const DarMember &m : members) {
		out.insert(out.end(), m.name.begin(), m.name.end());
		out.push_back(0);
		while (out.size() % 4)
			out.push_back(0);
		wr32(b4, (u32)m.data.size());
		out.insert(out.end(), b4, b4 + 4);
		while (out.size() % 16)
			out.push_back(0);
		out.insert(out.end(), m.data.begin(), m.data.end());
		out.push_back(0);
	}
}

bool InflateHead(const u8 *src, size_t len, size_t want, std::vector<u8> &out) {
	out.resize(want);
	z_stream zs{};
	if (inflateInit(&zs) != Z_OK)
		return false;
	zs.next_in = const_cast<Bytef *>(src);
	zs.avail_in = (uInt)len;
	zs.next_out = out.data();
	zs.avail_out = (uInt)want;
	int r = inflate(&zs, Z_SYNC_FLUSH);
	size_t got = want - zs.avail_out;
	inflateEnd(&zs);
	out.resize(got);
	return r == Z_OK || r == Z_STREAM_END || (r == Z_BUF_ERROR && got > 0);
}

bool DarFirstMember(const std::vector<u8> &d, std::string *name, std::vector<u8> *data) {
	if (d.size() < 8 || rd32(d.data()) == 0)
		return false;
	const u8 *nul = (const u8 *)memchr(d.data() + 4, 0, d.size() - 4);
	if (!nul)
		return false;
	name->assign((const char *)d.data() + 4, nul - (d.data() + 4));
	size_t pos = ((size_t)(nul - d.data()) + 1 + 3) & ~(size_t)3;
	if (pos + 4 > d.size())
		return false;
	u32 size = rd32(&d[pos]);
	pos = (pos + 4 + 15) & ~(size_t)15;
	if (pos + size > d.size())
		return false;
	data->assign(d.begin() + pos, d.begin() + pos + size);
	return true;
}

// data.cnf lines: ".slot <name> <count> <total bytes>" (main 0x40c44 on ULJM05261 splits the
// total into count buffers; slot.dat pages are read whole into one of them).
bool ParseSlotPools(const std::string &cnf, std::vector<SlotPool> &out) {
	out.clear();
	size_t pos = 0;
	while (pos < cnf.size()) {
		size_t end = cnf.find_first_of("\r\n", pos);
		if (end == std::string::npos)
			end = cnf.size();
		std::string line = cnf.substr(pos, end - pos);
		pos = end + 1;
		if (line.compare(0, 6, ".slot ") != 0)
			continue;
		char name[64];
		unsigned count = 0, total = 0;
		if (sscanf(line.c_str() + 6, "%63s %u %u", name, &count, &total) == 3 && count > 0)
			out.push_back({name, count, total});
	}
	return !out.empty();
}

int PatchSlotPools(std::string &cnf, const std::map<std::string, u32> &perBuffer) {
	std::string res;
	int n = 0;
	size_t pos = 0;
	while (pos < cnf.size()) {
		size_t end = cnf.find('\n', pos);
		end = end == std::string::npos ? cnf.size() : end + 1;  // the line with its '\n'
		std::string line = cnf.substr(pos, end - pos);
		pos = end;
		size_t body = line.find_first_of("\r\n");
		std::string text = line.substr(0, body), eol = body == std::string::npos ? "" : line.substr(body);
		std::vector<SlotPool> one;
		if (ParseSlotPools(text, one)) {
			auto it = perBuffer.find(one[0].name);
			if (it != perBuffer.end() && it->second > one[0].Per()) {
				char buf[128];
				snprintf(buf, sizeof(buf), ".slot %s %u %u", one[0].name.c_str(), one[0].count, it->second * one[0].count);
				text = buf;
				n++;
			}
		}
		res += text + eol;
	}
	if (n)
		cnf = res;
	return n;
}

bool ZarUnpack(const std::vector<u8> &zar, std::vector<u8> &dar) {
	if (zar.size() < 6)
		return false;
	return Inflate(zar.data() + 4, zar.size() - 4, rd32(zar.data()), dar);
}

bool ZarPack(const std::vector<u8> &dar, int level, std::vector<u8> &zar) {
	std::vector<u8> z;
	if (!Deflate(dar.data(), dar.size(), level, z))
		return false;
	zar.resize(4);
	wr32(zar.data(), (u32)dar.size());
	zar.insert(zar.end(), z.begin(), z.end());
	return true;
}

int SepId(const u8 *p, size_t len) {
	if (len < 0x40 || p[0] != 'S' || p[1] != 'P')
		return -1;
	u32 size = rd32(p + 4);
	if (size < 0x40 || size > len || p[size - 4] != 'E' || p[size - 3] != 'P' || p[size - 2] != p[2])
		return -1;
	return p[2];
}

bool SepSetId(u8 *p, size_t len, int id) {
	if (SepId(p, len) < 0 || id < 0 || id > 0xFF)
		return false;
	u32 size = rd32(p + 4);
	p[2] = (u8)id;
	p[size - 2] = (u8)id;
	return true;
}

bool SepSameCore(const std::vector<u8> &a, const std::vector<u8> &b) {
	if (a.size() != b.size())
		return false;
	if (a.size() < 0x40)
		return a == b;
	// "SP" + bank id, then the header; build tag at 0x20..0x2F; "EP" + bank id + 0 at the end.
	if (memcmp(a.data(), b.data(), 2) || memcmp(a.data() + 3, b.data() + 3, 0x20 - 3))
		return false;
	return memcmp(a.data() + 0x30, b.data() + 0x30, a.size() - 0x30 - 4) == 0;
}

static u32 rd32be(const u8 *p) { return (u32)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

bool PmfStreamHashes(const std::vector<u8> &d, u8 video[16], u8 audio[16]) {
	if (d.size() < 0x800 || memcmp(d.data(), "PSMF", 4) != 0)
		return false;
	md5_context cv, ca;
	ppsspp_md5_starts(&cv);
	ppsspp_md5_starts(&ca);
	size_t pos = rd32be(&d[8]), end = d.size();
	while (pos + 6 <= end) {
		if (d[pos] != 0 || d[pos + 1] != 0 || d[pos + 2] != 1) {
			pos++;
			continue;
		}
		u8 sid = d[pos + 3];
		if (sid == 0xBA) {
			if (pos + 14 > end)
				break;
			pos += 14 + (d[pos + 13] & 7);
			continue;
		}
		if (sid == 0xB9)
			break;
		u32 len = d[pos + 4] << 8 | d[pos + 5];
		size_t body = pos + 6;
		pos = body + len;
		if (pos > end)
			break;
		if (sid != 0xE0 && sid != 0xBD)
			continue;
		size_t hl = d[body + 2];
		size_t p = body + 3 + hl;
		if (p > pos)
			continue;
		if (sid == 0xBD) {
			p += 4;
			if (p > pos)
				continue;
			ppsspp_md5_update(&ca, (unsigned char *)&d[p], (int)(pos - p));
		} else {
			ppsspp_md5_update(&cv, (unsigned char *)&d[p], (int)(pos - p));
		}
	}
	ppsspp_md5_finish(&cv, video);
	ppsspp_md5_finish(&ca, audio);
	return true;
}

u32 SlotPageBytes(const u8 *p, size_t len) {
	if (len < 4)
		return 0;
	u32 n = rd32(p);
	if (n == 0 || n > 4096)
		return 0;
	u32 table = (4 + 8 * n + 0x7FF) & ~0x7FFu;
	if (len < 4 + 8 * (size_t)n)
		return 0;
	for (u32 k = 0; k < n; k++) {
		if (rd32(p + 4 + 8 * k) == 0x7F000002)
			return table + (((rd32(p + 8 + 8 * k) & 0x3FFFFFFF) + 0x7FF) & ~0x7FFu);
	}
	return 0;
}

bool SlotParsePage(const u8 *p, size_t len, u32 pos, u32 index, SlotPage &pg) {
	u32 bytes = SlotPageBytes(p, len);
	if (!bytes || bytes > len)
		return false;
	u32 n = rd32(p);
	pg = SlotPage();
	pg.index = index;
	pg.pos = pos;
	pg.dataPos = pos + ((4 + 8 * n + 0x7FF) & ~0x7FFu);
	pg.next = pos + bytes;
	std::vector<u32> offs;
	for (u32 k = 0; k < n; k++) {
		u32 key = rd32(p + 4 + 8 * k), off = rd32(p + 8 + 8 * k);
		if (key == 0x7F000002) {
			pg.dataSize = off & 0x3FFFFFFF;
		} else if (key >> 24 != 0x7F && key != 0) {
			pg.members.push_back({key, off & 0x3FFFFFFF, 0, off >> 30});
			offs.push_back(off & 0x3FFFFFFF);
		}
	}
	offs.push_back(pg.dataSize);
	std::sort(offs.begin(), offs.end());
	for (SlotMember &m : pg.members) {
		auto it = std::upper_bound(offs.begin(), offs.end(), m.offset);
		m.size = (it == offs.end() ? pg.dataSize : *it) - m.offset;
		if (m.offset + m.size > pg.dataSize)
			return false;
	}
	return true;
}

std::vector<u8> SlotRebuildPage(const u8 *p, const SlotPage &page,
                                const std::map<u32, const std::vector<u8> *> &repl, u32 maxBytes) {
	u32 n = rd32(p);
	u32 table = page.dataPos - page.pos;
	const u8 *pd = p + table;
	std::vector<u8> out(p, p + table);
	std::vector<const SlotMember *> order;
	for (const SlotMember &m : page.members)
		order.push_back(&m);
	std::stable_sort(order.begin(), order.end(), [](const SlotMember *a, const SlotMember *b) { return a->offset < b->offset; });
	std::map<u32, u32> newOff;  // key -> new offset
	std::vector<u8> data;
	for (const SlotMember *m : order) {
		// Keep each member's original alignment (16 to 128 bytes): textures (0x14) are always
		// 128-byte aligned on the discs.
		u32 align = m->offset ? (m->offset & (0u - m->offset)) : 128;
		align = std::min(std::max(align, 16u), 128u);
		if ((m->key >> 24) == 0x14)
			align = 128;
		while (data.size() % align)
			data.push_back(0);
		newOff[m->key] = (u32)data.size();
		auto it = repl.find(m->key);
		if (it != repl.end())
			data.insert(data.end(), it->second->begin(), it->second->end());
		else
			data.insert(data.end(), pd + m->offset, pd + m->offset + m->size);
		while (data.size() % 16)
			data.push_back(0);
	}
	u32 size = std::max((u32)data.size(), page.dataSize);  // pages keep their sectors: never report less
	for (u32 k = 0; k < n; k++) {
		u8 *ent = &out[4 + 8 * k];
		u32 key = rd32(ent), off = rd32(ent + 4);
		if (key == 0x7F000002 || key == 0x7F000000)
			wr32(ent + 4, size | (off & 0xC0000000));
		else if (newOff.count(key))
			wr32(ent + 4, newOff[key] | (off & 0xC0000000));
	}
	data.resize(((size_t)size + 0x7FF) & ~(size_t)0x7FF, 0);
	out.insert(out.end(), data.begin(), data.end());
	if (maxBytes && out.size() > maxBytes)
		return std::vector<u8>();
	return out;
}

int GcxPatchKeys(std::vector<u8> &g, const std::map<u32, u32> &keys) {
	if (keys.empty() || g.size() < 32)
		return 0;
	// Script section: after the proc table (ends with 0xFFFFFFFF) and the header's first offset.
	size_t i = 4;
	while (i + 4 <= g.size() && rd32(&g[i]) != 0xFFFFFFFF)
		i += 4;
	size_t base = i + 4;
	if (base + 4 > g.size())
		return 0;
	size_t script = base + rd32(&g[base]);
	int n = 0;
	for (size_t p = script; p + 5 <= g.size(); p++) {
		if (g[p] != 0x0A)
			continue;
		auto it = keys.find(rd32(&g[p + 1]));
		if (it == keys.end())
			continue;
		wr32(&g[p + 1], it->second);
		n++;
		p += 4;
	}
	return n;
}

}  // namespace content
}  // namespace mpo
