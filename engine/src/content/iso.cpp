// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content: disc images and ISO9660 directory walk.
#include <algorithm>
#include <atomic>
#include <cstdarg>
#include <cstdio>
#include <cstring>

#include "Common/Crypto/md5.h"
#include "Common/File/Path.h"
#include "Common/Log.h"
#include "Common/StringUtils.h"
#include "Core/FileSystems/BlockDevices.h"
#include "Core/Loaders.h"

#include "content_internal.h"

namespace mpo {
namespace content {

extern thread_local int g_noWrap;

#ifndef MPO_PRODUCT
void clog(const char *fmt, ...) {
	char buf[1024];
	va_list args;
	va_start(args, fmt);
	vsnprintf(buf, sizeof(buf), fmt, args);
	va_end(args);
	fprintf(stderr, "mpo-content: %s\n", buf);
	INFO_LOG(Log::FileSystem, "mpo-content: %s", buf);
}
#endif

DiscImage::~DiscImage() {
	if (owned) {
		delete device;
		delete loader;
	}
}

bool DiscImage::Open(const std::string &path, std::string *error) {
	loader = ConstructFileLoader(Path(path));
	if (!loader || !loader->Exists()) {
		if (error)
			*error = "cannot open " + ShownPath(path);
		return false;
	}
	std::string err;
	g_noWrap++;
	device = ConstructBlockDevice(loader, &err);
	g_noWrap--;
	if (!device) {
		if (error)
			*error = ShownPath(path) + ": " + err;
		return false;
	}
	return true;
}

bool DiscImage::ReadSectors(u32 lba, u32 count, u8 *out) const {
	if (count == 0)
		return true;
	return device->ReadBlocks(lba, (int)count, out);
}

u32 DiscImage::NumBlocks() const {
	return device ? device->GetNumBlocks() : 0;
}

bool IsoReader::Load(std::string *error) {
	u8 pvd[kSector];
	if (!disc_->ReadSectors(16, 1, pvd) || memcmp(pvd + 1, "CD001", 5) != 0) {
		if (error)
			*error = "not an ISO9660 volume";
		return false;
	}
	volumeBlocks_ = rd32(pvd + 80);
	metaSectors_.push_back(16);
	const u8 *root = pvd + 156;
	return Walk(rd32(root + 2), rd32(root + 10), "", 0, 16, 156);
}

bool IsoReader::Walk(u32 lba, u32 size, const std::string &prefix, int depth, u32 recSector, u32 recOffset) {
	if (depth > 16 || size > 0x100000)
		return false;
	IsoEntry self;
	self.path = prefix;
	self.lba = lba;
	self.size = size;
	self.recSector = recSector;
	self.recOffset = recOffset;
	dirs_.push_back(self);
	u32 n = (size + kSector - 1) / kSector;
	std::vector<u8> d((size_t)n * kSector);
	if (!disc_->ReadSectors(lba, n, d.data()))
		return false;
	for (u32 i = 0; i < n; i++)
		metaSectors_.push_back(lba + i);
	u32 pos = 0;
	while (pos < size) {
		u8 len = d[pos];
		if (len == 0) {
			pos = (pos / kSector + 1) * kSector;
			continue;
		}
		if (pos + len > d.size() || len < 34)
			return false;
		const u8 *rec = &d[pos];
		u32 elba = rd32(rec + 2), esize = rd32(rec + 10);
		u8 flags = rec[25], nlen = rec[32];
		std::string name((const char *)rec + 33, nlen);
		u32 recPos = pos;
		pos += len;
		if (nlen == 1 && (name[0] == 0 || name[0] == 1))
			continue;
		size_t semi = name.find(';');
		if (semi != std::string::npos)
			name.resize(semi);
		std::string full = prefix.empty() ? name : prefix + "/" + name;
		if (flags & 2) {
			if (!Walk(elba, esize, full, depth + 1, lba + recPos / kSector, recPos % kSector))
				return false;
		} else {
			IsoEntry e;
			e.path = full;
			e.lba = elba;
			e.size = esize;
			e.recSector = lba + recPos / kSector;
			e.recOffset = recPos % kSector;
			files_.push_back(e);
		}
	}
	return true;
}

const IsoEntry *IsoReader::Find(const std::string &path) const {
	for (const IsoEntry &e : files_) {
		if (equalsNoCase(e.path, path))
			return &e;
	}
	return nullptr;
}

const IsoEntry *IsoReader::FindDir(const std::string &path) const {
	for (const IsoEntry &e : dirs_) {
		if (equalsNoCase(e.path, path))
			return &e;
	}
	return nullptr;
}

bool IsoReader::Read(const IsoEntry &e, std::vector<u8> &out) const {
	u32 n = (e.size + kSector - 1) / kSector;
	out.resize((size_t)n * kSector);
	if (!disc_->ReadSectors(e.lba, n, out.data()))
		return false;
	out.resize(e.size);
	return true;
}

void IsoReader::Fingerprint(u8 out[16]) const {
	md5_context ctx;
	ppsspp_md5_starts(&ctx);
	u8 buf[kSector];
	std::vector<u32> secs = metaSectors_;
	std::sort(secs.begin(), secs.end());
	secs.erase(std::unique(secs.begin(), secs.end()), secs.end());
	for (u32 s : secs) {
		if (disc_->ReadSectors(s, 1, buf))
			ppsspp_md5_update(&ctx, buf, kSector);
	}
	u32 nb = disc_->NumBlocks();
	ppsspp_md5_update(&ctx, (unsigned char *)&nb, 4);
	ppsspp_md5_finish(&ctx, out);
}

bool ReadParamSfoDiscId(const DiscImage &disc, std::string *id) {
	IsoReader iso(&disc);
	if (!iso.Load(nullptr))
		return false;
	const IsoEntry *e = iso.Find("PSP_GAME/PARAM.SFO");
	std::vector<u8> sfo;
	if (!e || e->size > 0x10000 || !iso.Read(*e, sfo) || sfo.size() < 20 || memcmp(sfo.data(), "\0PSF", 4) != 0)
		return false;
	u32 keyTable = rd32(&sfo[8]), dataTable = rd32(&sfo[12]), count = rd32(&sfo[16]);
	for (u32 i = 0; i < count && 20 + 16 * i + 16 <= sfo.size(); i++) {
		const u8 *ent = &sfo[20 + 16 * i];
		u32 ko = ent[0] | ent[1] << 8, len = rd32(ent + 4), dofs = rd32(ent + 12);
		if (keyTable + ko >= sfo.size() || dataTable + dofs + len > sfo.size())
			continue;
		if (strcmp((const char *)&sfo[keyTable + ko], "DISC_ID") == 0) {
			*id = std::string((const char *)&sfo[dataTable + dofs], strnlen((const char *)&sfo[dataTable + dofs], len));
			return true;
		}
	}
	return false;
}

bool DiscIdInfo(const std::string &id, Game *game, Region *region) {
	static const struct { const char *id; Game g; Region r; } kDiscs[] = {
		{"ULUS10202", Game::MPO, Region::US}, {"ULES00645", Game::MPO, Region::EU}, {"ULJM05193", Game::MPO, Region::JP},
		{"ULUS10290", Game::MPOPlus, Region::US}, {"ULES01003", Game::MPOPlus, Region::EU}, {"ULJM05261", Game::MPOPlus, Region::JP},
	};
	for (const auto &d : kDiscs) {
		if (id == d.id) {
			*game = d.g;
			*region = d.r;
			return true;
		}
	}
	return false;
}

}  // namespace content
}  // namespace mpo
