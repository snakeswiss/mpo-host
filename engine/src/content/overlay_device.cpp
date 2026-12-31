// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content: OverlayBlockDevice, the program disc seen through a voice overlay cache.
// Runtime work is sector mapping only: base disc, voice disc or cache file per range.
#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <memory>
#include <mutex>

#include "Common/File/FileUtil.h"
#include "Common/File/Path.h"
#include "Core/FileSystems/BlockDevices.h"
#include "Core/Loaders.h"

#include "content_internal.h"

namespace mpo {
namespace content {

thread_local int g_noWrap = 0;

// api.cpp: the active plan when `path` is the program disc and an overlay applies.
bool OverlayPlanFor(const std::string &path, Plan *out);

namespace {

class OverlayBlockDevice : public BlockDevice {
public:
	OverlayBlockDevice(FileLoader *fl, BlockDevice *base, std::unique_ptr<DiscImage> voice, FILE *cache, OverlayFile &&f)
		: BlockDevice(fl), base_(base), voice_(std::move(voice)), cache_(cache), file_(std::move(f)) {
		baseBlocks_ = base_->GetNumBlocks();
		seen_.reset(new std::atomic<bool>[file_.names.size() + 1]);
		for (size_t i = 0; i <= file_.names.size(); i++)
			seen_[i] = false;
	}
	~OverlayBlockDevice() override {
		delete base_;
		if (cache_)
			fclose(cache_);
	}
	bool ReadBlock(int blockNumber, u8 *outPtr, bool uncached) override {
		(void)uncached;
		return ReadBlocks((u32)blockNumber, 1, outPtr);
	}
	bool ReadBlocks(u32 minBlock, int count, u8 *outPtr) override;
	u32 GetNumBlocks() const override { return file_.header.totalBlocks; }
	bool IsDisc() const override { return true; }

private:
	bool ReadFrom(const OverlayRange &r, u32 block, u32 n, u8 *out);

	BlockDevice *base_;
	std::unique_ptr<DiscImage> voice_;
	FILE *cache_;
	OverlayFile file_;
	u32 baseBlocks_ = 0;
	std::unique_ptr<std::atomic<bool>[]> seen_;  // by name offset: first read logged
	std::mutex voiceLock_, cacheLock_;
};

bool OverlayBlockDevice::ReadFrom(const OverlayRange &r, u32 block, u32 n, u8 *out) {
	if (r.nameOffset < file_.names.size() && !seen_[r.nameOffset].exchange(true))
		clog("overlay: serving %s", file_.names.c_str() + r.nameOffset);
	u64 rel = block - r.virtStart;
	switch (r.source) {
	case SrcBase:
		return base_->ReadBlocks((u32)(r.srcOffset + rel), (int)n, out);
	case SrcVoice: {
		std::lock_guard<std::mutex> lock(voiceLock_);
		return voice_ && voice_->ReadSectors((u32)(r.srcOffset + rel), n, out);
	}
	case SrcCache: {
		std::lock_guard<std::mutex> lock(cacheLock_);
		u64 pos = file_.header.dataOffset + r.srcOffset + rel * kSector;
		return File::Fseek(cache_, (int64_t)pos, SEEK_SET) == 0 && fread(out, kSector, n, cache_) == n;
	}
	}
	return false;
}

bool OverlayBlockDevice::ReadBlocks(u32 b, int count, u8 *out) {
	const std::vector<OverlayRange> &rs = file_.ranges;
	while (count > 0) {
		auto it = std::upper_bound(rs.begin(), rs.end(), b, [](u32 v, const OverlayRange &r) { return v < r.virtStart; });
		u32 next = it == rs.end() ? 0xFFFFFFFFu : it->virtStart;
		u32 n;
		bool ok;
		if (it != rs.begin() && b < std::prev(it)->virtStart + std::prev(it)->count) {
			const OverlayRange &r = *std::prev(it);
			n = std::min((u32)count, r.virtStart + r.count - b);
			ok = ReadFrom(r, b, n, out);
		} else if (b < baseBlocks_) {
			n = std::min(std::min((u32)count, next - b), baseBlocks_ - b);
			ok = base_->ReadBlocks(b, (int)n, out);
		} else {
			n = std::min((u32)count, next - b);
			memset(out, 0, (size_t)n * kSector);
			ok = b < GetNumBlocks();
		}
		if (!ok) {
			NotifyReadError();
			return false;
		}
		b += n;
		count -= (int)n;
		out += (size_t)n * kSector;
	}
	return true;
}

}  // namespace

BlockDevice *WrapBlockDevice(FileLoader *fl, BlockDevice *dev) {
	Plan plan;
	if (!OverlayPlanFor(fl->GetPath().ToString(), &plan))
		return dev;
	OverlayFile f;
	std::string why;
	const std::string cacheName = ShownPath(plan.cachePath);
	if (!ReadOverlayFile(plan.cachePath, &f, &why)) {
		clog("overlay not used (%s): %s", cacheName.c_str(), why.c_str());
		return dev;
	}
	std::unique_ptr<DiscImage> voice;
	if (plan.voice) {
		voice.reset(new DiscImage());
		if (!voice->Open(plan.voiceDisc.path, &why)) {
			clog("overlay not used, voice disc: %s", why.c_str());
			return dev;
		}
	}
	DiscImage baseView;
	baseView.Wrap(dev);
	if (!CheckOverlayFile(f, baseView, voice.get(), &why)) {
		clog("overlay not used (%s): %s", cacheName.c_str(), why.c_str());
		return dev;
	}
	FILE *cache = File::OpenCFile(Path(plan.cachePath), "rb");
	if (!cache)
		return dev;
	clog("overlay active: %s, voices from %s%s (%u ranges, %u blocks)", plan.program.id.c_str(),
	     plan.voice ? plan.voiceDisc.id.c_str() : plan.program.id.c_str(), plan.repair ? ", missing files added" : "",
	     f.header.numRanges, f.header.totalBlocks);
	return new OverlayBlockDevice(fl, dev, std::move(voice), cache, std::move(f));
}

}  // namespace content
}  // namespace mpo

// Called by ConstructBlockDevice (Core/FileSystems/BlockDevices.cpp) for every device it makes.
BlockDevice *mpo_content_wrap_block_device(FileLoader *fileLoader, BlockDevice *device) {
	if (!device || !fileLoader || mpo::content::g_noWrap > 0)
		return device;
	mpo::content::g_noWrap++;
	BlockDevice *out = mpo::content::WrapBlockDevice(fileLoader, device);
	mpo::content::g_noWrap--;
	return out;
}
