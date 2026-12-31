// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content: builds the voice overlay cache, once per (program disc, voice disc).
// Rules: only sound packs (.sep) and MPO cutscene
// audio (pmf with identical video) come from the voice disc; scripts, fonts, captions, models,
// rlc and code stay from the program disc. slot.dat pages that outgrow their sectors move to the
// end of slot.dat and their keys are patched in every stage script.
#include <algorithm>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <functional>
#include <set>

#include "Common/Crypto/md5.h"
#include "Common/Crypto/sha256.h"
#include "Common/File/DirListing.h"
#include "Common/File/FileUtil.h"
#include "Common/File/Path.h"
#include "Common/StringUtils.h"

#include "content_internal.h"

namespace mpo {
namespace content {

namespace {

const char *kSlotPath = "PSP_GAME/USRDIR/slot.dat";
const u32 kNoName = 0xFFFFFFFF;

bool EndsWith(const std::string &s, const char *suffix) {
	size_t n = strlen(suffix);
	return s.size() >= n && s.compare(s.size() - n, n, suffix) == 0;
}

bool Contains(const std::string &s, const char *part) {
	return s.find(part) != std::string::npos;
}

std::string Fmt(const char *fmt, ...) {
	char buf[1024];
	va_list args;
	va_start(args, fmt);
	vsnprintf(buf, sizeof(buf), fmt, args);
	va_end(args);
	return buf;
}

u32 Secs(u64 bytes) {
	return (u32)((bytes + kSector - 1) / kSector);
}

bool ReadBytes(const DiscImage &d, u32 lba, u32 bytes, std::vector<u8> &out) {
	out.resize((size_t)Secs(bytes) * kSector);
	if (!d.ReadSectors(lba, Secs(bytes), out.data()))
		return false;
	out.resize(bytes);
	return true;
}

// Calls fn(page, bytes) for every page of a slot.dat file; false on a read or format error.
template <typename Fn>
bool ForEachSlotPage(const DiscImage &d, const IsoEntry &e, Fn fn) {
	std::vector<u8> head, page;
	if (!ReadBytes(d, e.lba, kSector, head))
		return false;
	u32 count = rd32(&head[8]) & 0xFFFF;
	u32 pos = kSector;
	for (u32 i = 0; i < count; i++) {
		if (pos + kSector > e.size || !ReadBytes(d, e.lba + pos / kSector, kSector, page))
			return false;
		u32 n = rd32(page.data());
		u32 table = (4 + 8 * n + 0x7FF) & ~0x7FFu;
		if (n == 0 || n > 4096 || pos + table > e.size)
			return false;
		if (table > kSector && !ReadBytes(d, e.lba + pos / kSector, table, page))
			return false;
		u32 bytes = SlotPageBytes(page.data(), page.size());
		if (!bytes || pos + bytes > Secs(e.size) * kSector)
			return false;
		if (!ReadBytes(d, e.lba + pos / kSector, bytes, page))
			return false;
		SlotPage pg;
		if (!SlotParsePage(page.data(), page.size(), pos, i, pg))
			return false;
		fn(pg, page);
		pos += bytes;
	}
	return true;
}

// A file that the overlay changes. inPlace: parts are at the file's own sectors (same size);
// otherwise the file gets a new extent after the base end and its directory record is patched.
struct Extent {
	const IsoEntry *entry = nullptr;
	bool inPlace = false;
	u32 size = 0;
	u32 virtStart = 0;
	std::vector<OverlayRange> parts;  // virtStart relative to the file start
	u32 Sectors() const {
		u32 end = 0;
		for (const OverlayRange &r : parts)
			end = std::max(end, r.virtStart + r.count);
		return end;
	}
};

class Builder {
public:
	Builder(const ProgressFn &progress) : progress_(progress) {}
	~Builder() {
		if (f_)
			fclose(f_);
	}
	bool Run(const BuildInputs &in, std::string *error);
	OverlayReport rep;

private:
	bool Fail(std::string *error, const std::string &msg) {
		if (error)
			*error = msg;
		clog("overlay build failed: %s", msg.c_str());
		return false;
	}
	void Progress(float f, const std::string &what) {
		if (progress_)
			progress_(f, what);
	}
	void Note(const std::string &s) {
		report_ += s;
		report_ += '\n';
	}
	u64 AddData(const u8 *p, size_t n);
	u32 AddName(const std::string &n);
	bool ScanPools(std::string *error);
	u32 PageBudgetSecs(u32 secs, std::vector<std::string> *pools = nullptr) const;
	bool PlanSlot(std::string *error);
	bool PlanWholeFiles(std::string *error);
	bool PlanStages(std::string *error);
	bool PlanMissingFiles(std::string *error);
	bool PlanHostFiles(std::string *error);
	bool PlanHostSlotPages(std::string *error);
	bool InitSlot();
	void FinishSlot();
	void EnsureNewDir(const std::string &path);
	// A directory record to write: file or subdirectory.
	struct RecSpec {
		std::string name;
		u32 lba, size;
		bool isDir;
	};
	std::vector<u8> MakeRecord(const RecSpec &r) const;
	bool AddDirRecords(const IsoEntry &dir, const std::vector<RecSpec> &specs, std::map<u32, std::vector<u8>> &sectors,
	                   const std::function<std::vector<u8> &(u32)> &sectorRef, u32 &virt,
	                   std::vector<OverlayRange> &ranges, u32 *outLba, u32 *outSize, std::string *error);

	ProgressFn progress_;
	DiscImage base_, voice_, extra_;
	std::unique_ptr<IsoReader> bi_, vi_, xi_;
	bool hasVoice_ = false;
	std::string extraId_;
	// Files added to the program disc's directories: copied data (parts) or a link to a file.
	struct Added {
		std::string dir, name;
		u32 size = 0;
		const IsoEntry *linkTo = nullptr;
		std::vector<OverlayRange> parts;
		u32 virtStart = 0;
		bool video = false;   // missing opening video (LONG / LOOP copies are shared)
	};
	std::vector<Added> added_;
	// Directories that do not exist on the program disc (host files), by path.
	struct NewDir {
		std::string parent, name;
		u32 lba = 0, size = 0;
	};
	std::map<std::string, NewDir> newDirs_;
	std::vector<HostFile> hostFiles_;
	std::vector<std::string> hostSlotPages_;
	std::string region_;
	std::vector<u8> fileTempl_, dirTempl_;   // directory records copied for new entries
	bool recVersion_ = false;                // names carry ";1"
	// slot.dat pages: changed in place, appended (relocated voice pages, host pages)
	struct PageOut {
		u32 sector, secs;
		u64 off;
		u32 name;
	};
	const IsoEntry *slotEntry_ = nullptr;
	std::vector<PageOut> slotInPlace_, slotAppended_;
	u32 slotAppendSec_ = 0;
	u32 slotNameMod_ = 0;
	FILE *f_ = nullptr;
	bool writeError_ = false;
	u64 dataBytes_ = 0;
	std::string names_;
	std::vector<Extent> extents_;
	std::map<u32, u32> keyMap_;       // relocated slot page keys, old -> new
	// Slot page buffers (data.cnf ".slot" pools) by name: bytes of one buffer on the program
	// disc after the overlay (raised to the voice disc's size where that is larger), and the
	// raised values that rebuilt stages write into their data.cnf.
	std::map<std::string, u32> poolPer_, poolRaise_, poolBase_;
	std::map<u32, int> keyStages_;    // stages whose scripts held each old key
	// Whole files from the voice disc whose size differs: scripts pass the size of oss streams
	// (GCX constant 0x09 + u32 or 0x01 + u16 just before the name); the game reads that much.
	std::map<std::string, std::pair<u32, u32>> sizeChanges_;  // file name -> program, voice size
	int PatchFileSizes(std::vector<u8> &gcx, const std::string &stage);
	bool CheckStreamSizes(std::string *error);
	std::set<std::string> sizeMissing_;
	std::string report_;
};

u64 Builder::AddData(const u8 *p, size_t n) {
	u64 off = dataBytes_;
	size_t padded = (size_t)Secs(n) * kSector;
	if (fwrite(p, 1, n, f_) != n)
		writeError_ = true;
	static const u8 zeros[kSector] = {};
	if (padded > n && fwrite(zeros, 1, padded - n, f_) != padded - n)
		writeError_ = true;
	dataBytes_ += padded;
	return off;
}

u32 Builder::AddName(const std::string &n) {
	u32 off = (u32)names_.size();
	names_ += n;
	names_ += '\0';
	return off;
}

bool Builder::InitSlot() {
	if (slotEntry_)
		return true;
	slotEntry_ = bi_->Find(kSlotPath);
	if (!slotEntry_)
		return false;
	slotAppendSec_ = Secs(slotEntry_->size);
	slotNameMod_ = AddName(std::string(kSlotPath) + " (page with voice disc packs)");
	return true;
}

// Slot page buffers of both discs, from the data.cnf (first member) of every stage archive.
// The game reads a page whole into a buffer of its pool (count buffers of total / count bytes),
// so a page must never grow past the buffer it is loaded into.
bool Builder::ScanPools(std::string *error) {
	auto scan = [&](const DiscImage &disc, const IsoReader &iso, std::map<std::string, u32> &per) {
		std::vector<u8> head, dar, data;
		std::string name;
		for (const IsoEntry &e : iso.Files()) {
			if (!EndsWith(e.path, "/_zar") || e.size < 8)
				continue;
			if (!ReadBytes(disc, e.lba, std::min<u32>(e.size, 4 * kSector), head))
				return false;
			if (!InflateHead(head.data() + 4, head.size() - 4, 16384, dar) || !DarFirstMember(dar, &name, &data) ||
			    name != "data.cnf")
				continue;
			std::vector<SlotPool> pools;
			ParseSlotPools(std::string(data.begin(), data.end()), pools);
			for (const SlotPool &p : pools)
				per[p.name] = std::max(per[p.name], p.Per());
		}
		return true;
	};
	std::map<std::string, u32> base, voice;
	if (!scan(base_, *bi_, base) || (hasVoice_ && !scan(voice_, *vi_, voice)))
		return Fail(error, "read error (stage data.cnf)");
	poolPer_ = poolBase_ = base;
	for (const auto &p : base) {
		auto v = voice.find(p.first);
		std::string line = Fmt("slot pool %s: %u bytes per buffer (%u sectors)", p.first.c_str(), p.second, p.second / kSector);
		if (v != voice.end() && v->second > p.second) {
			poolPer_[p.first] = v->second;
			line += Fmt(", up to the voice disc's %u bytes (%u sectors) when a page needs it", v->second, v->second / kSector);
		}
		Note(line);
	}
	return true;
}

// Largest size a page of `secs` sectors may take: the buffer of the smallest program pool that
// holds the page, raised at most to the voice disc's size; pages larger than every buffer keep
// their size.
u32 Builder::PageBudgetSecs(u32 secs, std::vector<std::string> *pools) const {
	// The buffers the program disc's page can be in: the smallest program pool that holds it.
	u32 best = 0;
	for (const auto &p : poolBase_) {
		u32 s = p.second / kSector;
		if (s >= secs && (!best || s < best))
			best = s;
	}
	u32 budget = 0;
	if (pools)
		pools->clear();
	for (const auto &p : poolBase_) {
		if (!best || p.second / kSector != best)
			continue;
		u32 lim = poolPer_.at(p.first) / kSector;   // up to the voice disc's buffer
		budget = budget ? std::min(budget, lim) : lim;
		if (pools)
			pools->push_back(p.first);
	}
	return budget ? budget : secs;
}

bool Builder::PlanSlot(std::string *error) {
	const IsoEntry *be = bi_->Find(kSlotPath), *ve = vi_->Find(kSlotPath);
	if (!be || !ve || !InitSlot()) {
		Note("slot.dat: not on both discs, unchanged");
		return true;
	}
	// Voice disc sound packs by strcode.
	std::map<u32, std::vector<u8>> vsep;
	bool ok = ForEachSlotPage(voice_, *ve, [&](const SlotPage &pg, const std::vector<u8> &bytes) {
		const u8 *pd = bytes.data() + (pg.dataPos - pg.pos);
		for (const SlotMember &m : pg.members) {
			if (m.key >> 24 == 0x37 && !vsep.count(m.key & 0xFFFFFF))
				vsep[m.key & 0xFFFFFF].assign(pd + m.offset, pd + m.offset + m.size);
		}
	});
	if (!ok)
		return Fail(error, "voice disc slot.dat: unexpected layout");
	// Page keys found in the main module cannot change (the page must stay where it is).
	std::vector<u8> boot;
	const IsoEntry *bootEntry = bi_->Find("PSP_GAME/SYSDIR/BOOT.BIN");
	if (bootEntry && bootEntry->size < 0x1000000)
		bi_->Read(*bootEntry, boot);
	auto inMain = [&](u32 key) {
		u8 k[4];
		wr32(k, key);
		return boot.size() >= 4 && std::search(boot.begin(), boot.end(), k, k + 4) != boot.end();
	};

	std::vector<PageOut> &inPlace = slotInPlace_, &appended = slotAppended_;
	u32 &appendSec = slotAppendSec_;
	int packsInPlace = 0, packsMoved = 0, packsKept = 0, noVoice = 0;
	u32 basePages = 0;
	ok = ForEachSlotPage(base_, *be, [&](const SlotPage &pg, const std::vector<u8> &bytes) {
		basePages++;
		const u8 *pd = bytes.data() + (pg.dataPos - pg.pos);
		std::map<u32, const std::vector<u8> *> repl;
		std::map<u32, std::vector<u8>> withId;  // voice disc packs carrying the program's bank id
		for (const SlotMember &m : pg.members) {
			if (m.key >> 24 != 0x37)
				continue;
			auto it = vsep.find(m.key & 0xFFFFFF);
			if (it == vsep.end()) {
				noVoice++;
				continue;
			}
			std::vector<u8> cur(pd + m.offset, pd + m.offset + m.size);
			if (SepSameCore(cur, it->second))
				continue;
			std::vector<u8> &v = withId[m.key];
			v = it->second;
			if (!SepSetId(v.data(), v.size(), SepId(cur.data(), cur.size()))) {
				withId.erase(m.key);
				rep.slotPacksIdKept++;
				continue;  // unexpected layout: keep the program disc's pack
			}
			repl[m.key] = &v;
		}
		if (repl.empty())
			return;
		std::vector<u8> out = SlotRebuildPage(bytes.data(), pg, repl, pg.Bytes());
		if (!out.empty()) {
			inPlace.push_back({pg.pos / kSector, Secs(out.size()), AddData(out.data(), out.size()), slotNameMod_});
			rep.slotPagesInPlace++;
			packsInPlace += (int)repl.size();
			return;
		}
		out = SlotRebuildPage(bytes.data(), pg, repl, 0);
		std::vector<std::string> pools;
		u32 key = pg.Key(), secs = Secs(out.size()), budget = PageBudgetSecs(pg.Bytes() / kSector, &pools);
		bool used = inMain(key), big = secs > budget;
		if (used || big || secs >= 4096 || appendSec + secs >= (1u << 20)) {
			rep.slotPagesKept++;
			packsKept += (int)repl.size();
			std::string why = Fmt("slot.dat page %u (key %08x): %d voice packs kept from the program disc "
			                      "(page needs %u more bytes and %s)", pg.index, key, (int)repl.size(),
			                      (u32)out.size() - pg.Bytes(),
			                      used ? "its key is used by the main module"
			                           : Fmt("would be %u sectors, more than its slot buffer (%u sectors)", secs, budget).c_str());
			rep.kept.push_back(why);
			Note(why);
			return;
		}
		// Raise the buffer only as far as relocated pages need (heap use stays as close as possible).
		for (const std::string &name : pools)
			if (secs * kSector > poolBase_[name])
				poolRaise_[name] = std::max(poolRaise_[name], secs * kSector);
		u32 newKey = secs << 20 | appendSec;
		keyMap_[key] = newKey;
		appended.push_back({appendSec, secs, AddData(out.data(), out.size()),
		                    AddName(Fmt("%s (relocated page at sector %u)", kSlotPath, appendSec))});
		Note(Fmt("slot.dat page %u relocated: key %08x -> %08x (%u -> %u sectors, %d voice packs, buffer %u)",
		         pg.index, key, newKey, pg.Bytes() / kSector, secs, (int)repl.size(), budget));
		appendSec += secs;
		rep.slotPagesRelocated++;
		packsMoved += (int)repl.size();
	});
	if (!ok)
		return Fail(error, "program disc slot.dat: unexpected layout");
	rep.slotPacks = packsInPlace + packsMoved;
	for (const auto &r : poolRaise_)
		Note(Fmt("slot pool %s raised to %u bytes per buffer (%u sectors) for relocated pages", r.first.c_str(), r.second,
		         r.second / kSector));
	Note(Fmt("slot.dat: %u pages, %d swapped in place (%d packs), %d relocated (%d packs), %d kept (%d packs), "
	         "%d sound packs without a voice disc counterpart, %d without a bank id (kept); voice packs carry the "
	         "program's bank ids",
	         basePages, rep.slotPagesInPlace, packsInPlace, rep.slotPagesRelocated, packsMoved, rep.slotPagesKept,
	         packsKept, noVoice, rep.slotPacksIdKept));
	return true;
}

// The slot.dat extent: in place when only page contents changed, else moved to a new extent
// (program disc sectors + changed pages + appended pages, header page count raised).
void Builder::FinishSlot() {
	if (!slotEntry_ || (slotInPlace_.empty() && slotAppended_.empty()))
		return;
	const IsoEntry *be = slotEntry_;
	u32 slotSecs = Secs(be->size);
	Extent ex;
	ex.entry = be;
	ex.inPlace = slotAppended_.empty();
	ex.size = ex.inPlace ? be->size : slotAppendSec_ * kSector;
	u32 nameBase = AddName(std::string(kSlotPath) + " (program disc pages)");
	std::vector<PageOut> inPlace = slotInPlace_;
	std::sort(inPlace.begin(), inPlace.end(), [](const PageOut &a, const PageOut &b) { return a.sector < b.sector; });
	if (ex.inPlace) {
		for (const PageOut &p : inPlace)
			ex.parts.push_back({p.sector, p.secs, SrcCache, p.name, p.off});
		extents_.push_back(ex);
		return;
	}
	std::vector<u8> head;
	ReadBytes(base_, be->lba, kSector, head);
	u32 c = rd32(&head[8]);
	wr32(&head[8], (c & 0xFFFF0000) | ((c + (u32)slotAppended_.size()) & 0xFFFF));
	ex.parts.push_back({0, 1, SrcCache, AddName(std::string(kSlotPath) + " (header)"), AddData(head.data(), head.size())});
	u32 s = 1;
	size_t k = 0;
	while (s < slotSecs) {
		if (k < inPlace.size() && inPlace[k].sector == s) {
			ex.parts.push_back({s, inPlace[k].secs, SrcCache, inPlace[k].name, inPlace[k].off});
			s += inPlace[k].secs;
			k++;
			continue;
		}
		u32 end = k < inPlace.size() ? inPlace[k].sector : slotSecs;
		ex.parts.push_back({s, end - s, SrcBase, nameBase, be->lba + s});
		s = end;
	}
	for (const PageOut &p : slotAppended_)
		ex.parts.push_back({p.sector, p.secs, SrcCache, p.name, p.off});
	extents_.push_back(ex);
}

bool Builder::PlanWholeFiles(std::string *error) {
	int pmfSwapped = 0, ossSwapped = 0, ossKept = 0;
	std::vector<u8> a, b;
	const std::vector<IsoEntry> &files = bi_->Files();
	for (size_t i = 0; i < files.size(); i++) {
		const IsoEntry &e = files[i];
		bool pmf = Contains(e.path, "/mpg/") && EndsWith(e.path, ".pmf");
		bool oss = Contains(e.path, "/oss/") && EndsWith(e.path, ".sep");
		if (!pmf && !oss)
			continue;
		const IsoEntry *v = vi_->Find(e.path);
		if (!v) {
			if (oss && Contains(e.path, "/oss/oss_s")) {
				ossKept++;
				rep.kept.push_back(e.path + ": no file of that name on the voice disc, program disc voice kept");
			}
			continue;
		}
		Progress(0.15f + 0.2f * i / files.size(), e.path);
		if (!bi_->Read(e, a) || !vi_->Read(*v, b))
			return Fail(error, "read error: " + e.path);
		bool swap = false;
		if (pmf) {
			u8 va[16], aa[16], vb[16], ab[16];
			swap = PmfStreamHashes(a, va, aa) && PmfStreamHashes(b, vb, ab) && !memcmp(va, vb, 16) && memcmp(aa, ab, 16);
		} else {
			swap = !SepSameCore(a, b);
		}
		if (!swap)
			continue;
		Extent ex;
		ex.entry = &e;
		ex.size = v->size;
		if (v->size != e.size)
			sizeChanges_[e.path.substr(e.path.rfind('/') + 1)] = std::make_pair(e.size, v->size);
		u32 name = AddName(e.path + " (voice disc file)");
		int pid = pmf ? -1 : SepId(a.data(), a.size());
		std::vector<u8> fixed = b;
		if (pid >= 0 && SepId(b.data(), b.size()) != pid && SepSetId(fixed.data(), fixed.size(), pid)) {
			// Sound stream with the program's bank id: the two sectors holding the id come from
			// the cache, the rest from the voice disc.
			u32 secs = Secs(v->size), tail = (rd32(&fixed[4]) - 2) / kSector;
			u32 s0 = 0;
			for (u32 sec : {0u, tail}) {
				if (sec < s0)
					continue;
				if (sec > s0)
					ex.parts.push_back({s0, sec - s0, SrcVoice, name, v->lba + s0});
				u32 n = std::min<u32>(kSector, v->size - sec * kSector);
				ex.parts.push_back({sec, 1, SrcCache, AddName(e.path + " (bank id)"), AddData(&fixed[sec * kSector], n)});
				s0 = sec + 1;
			}
			if (s0 < secs)
				ex.parts.push_back({s0, secs - s0, SrcVoice, name, v->lba + s0});
			rep.streamIdsSet++;
		} else {
			ex.parts.push_back({0, Secs(v->size), SrcVoice, name, v->lba});
		}
		extents_.push_back(ex);
		rep.wholeFiles++;
		(pmf ? pmfSwapped : ossSwapped)++;
	}
	Note(Fmt("whole files from the voice disc (before the stream size check): %d videos (same video, other audio), %d oss sound streams; "
	         "%d oss scene streams have no counterpart (program disc voice kept); %d streams given the program's bank id",
	         pmfSwapped, ossSwapped, ossKept, rep.streamIdsSet));
	return true;
}

// Size constant before a stream name: int (0x09 + u32) or short (0x01 + u16) equal to the
// program disc file's size, within 48 bytes before the pascal string. Returns its offset or 0.
static size_t FindSizeConst(const std::vector<u8> &g, size_t name, u32 size, int *tag) {
	for (size_t q = name - 2; q >= 5 && q + 48 >= name; q--) {
		if (g[q - 5] == 0x09 && rd32(&g[q - 4]) == size) {
			*tag = 0x09;
			return q - 5;
		}
		if (size <= 0xFFFF && g[q - 3] == 0x01 && (u32)(g[q - 2] | g[q - 1] << 8) == size) {
			*tag = 0x01;
			return q - 3;
		}
	}
	return 0;
}

// Calls fn(offset of the name) for every pascal string constant equal to `name` in a script.
template <typename Fn>
static void ForEachNameRef(const std::vector<u8> &g, const std::string &name, Fn fn) {
	size_t len = name.size();
	for (size_t p = 2; p + len < g.size(); p++) {
		// 0x07, length with the NUL, name, NUL.
		if (g[p - 2] == 0x07 && g[p - 1] == len + 1 && g[p + len] == 0 && !memcmp(&g[p], name.data(), len))
			fn(p);
	}
}

int Builder::PatchFileSizes(std::vector<u8> &g, const std::string &stage) {
	int n = 0;
	for (const auto &it : sizeChanges_) {
		ForEachNameRef(g, it.first, [&](size_t p) {
			int tag = 0;
			size_t c = FindSizeConst(g, p, it.second.first, &tag);
			if (c && tag == 0x09) {
				wr32(&g[c + 1], it.second.second);
				n++;
			} else if (c && tag == 0x01 && it.second.second <= 0x7FFF) {
				g[c + 1] = (u8)it.second.second;
				g[c + 2] = (u8)(it.second.second >> 8);
				n++;
			} else {
				sizeMissing_.insert(stage + ": " + it.first);
			}
		});
	}
	return n;
}

// Stream files whose new size cannot be written in some script (16-bit constant too small, or
// no constant) and that are longer than the program disc's: the game would cut them, so the
// program disc's file is kept.
bool Builder::CheckStreamSizes(std::string *error) {
	if (sizeChanges_.empty())
		return true;
	std::map<std::string, std::string> bad;  // file name -> where
	std::vector<u8> zar, dar;
	for (const IsoEntry &e : bi_->Files()) {
		if (!EndsWith(e.path, "/_zar"))
			continue;
		std::vector<DarMember> top;
		if (!bi_->Read(e, zar) || !ZarUnpack(zar, dar) || !DarParse(dar.data(), dar.size(), top))
			return Fail(error, "cannot unpack " + e.path);
		for (const DarMember &m : top) {
			if (!EndsWith(m.name, ".gcx"))
				continue;
			for (const auto &it : sizeChanges_) {
				ForEachNameRef(m.data, it.first, [&](size_t p) {
					int tag = 0;
					size_t c = FindSizeConst(m.data, p, it.second.first, &tag);
					bool ok = (c && tag == 0x09) || (c && tag == 0x01 && it.second.second <= 0x7FFF) ||
					          it.second.second <= it.second.first;
					if (!ok)
						bad[it.first] = e.path;
				});
			}
		}
	}
	for (const auto &b : bad) {
		for (size_t i = 0; i < extents_.size(); i++) {
			const IsoEntry *x = extents_[i].entry;
			if (x && EndsWith(x->path, ("/" + b.first).c_str()) && extents_[i].parts.size() == 1 &&
			    extents_[i].parts[0].source == SrcVoice) {
				extents_.erase(extents_.begin() + i);
				rep.wholeFiles--;
				break;
			}
		}
		sizeChanges_.erase(b.first);
		std::string why = b.first + ": program disc stream kept (a script in " + b.second +
		                  " gives its size in a form that cannot hold the longer voice disc stream)";
		rep.kept.push_back(why);
		Note(why);
	}
	return true;
}

bool Builder::PlanStages(std::string *error) {
	std::vector<u8> zar, dar, vzar, vdar, out, packed;
	std::vector<u32> keys;
	for (const auto &k : keyMap_)
		keys.push_back(k.first);
	int stages = 0, sepKept = 0;
	std::set<std::string> rawHits;
	const std::vector<IsoEntry> &files = bi_->Files();
	for (size_t i = 0; i < files.size(); i++) {
		const IsoEntry &e = files[i];
		if (!EndsWith(e.path, "/_zar"))
			continue;
		stages++;
		Progress(0.35f + 0.65f * i / files.size(), e.path);
		std::vector<DarMember> top, vtop;
		if (!bi_->Read(e, zar) || !ZarUnpack(zar, dar) || !DarParse(dar.data(), dar.size(), top))
			return Fail(error, "cannot unpack " + e.path);
		int swaps = 0, patched = 0, sizes = 0;
		const IsoEntry *v = vi_->Find(e.path);
		if (v) {
			if (!vi_->Read(*v, vzar) || !ZarUnpack(vzar, vdar) || !DarParse(vdar.data(), vdar.size(), vtop))
				return Fail(error, "cannot unpack the voice disc's " + e.path);
			DarMember *cache = nullptr;
			const DarMember *vcache = nullptr;
			for (DarMember &m : top)
				if (m.name == "cache.dar")
					cache = &m;
			for (const DarMember &m : vtop)
				if (m.name == "cache.dar")
					vcache = &m;
			if (cache && vcache) {
				std::vector<DarMember> inner, vinner;
				if (!DarParse(cache->data.data(), cache->data.size(), inner) ||
				    !DarParse(vcache->data.data(), vcache->data.size(), vinner))
					return Fail(error, "bad cache.dar in " + e.path);
				std::map<std::string, const DarMember *> vmap;
				for (const DarMember &m : vinner)
					vmap[m.name] = &m;
				for (DarMember &m : inner) {
					if (!EndsWith(m.name, ".sep"))
						continue;
					auto it = vmap.find(m.name);
					if (it == vmap.end()) {
						sepKept++;
						continue;
					}
					if (!SepSameCore(m.data, it->second->data)) {
						int id = SepId(m.data.data(), m.data.size());
						std::vector<u8> v = it->second->data;
						if (!SepSetId(v.data(), v.size(), id)) {
							sepKept++;
							continue;
						}
						m.data = std::move(v);
						swaps++;
					}
				}
				if (swaps)
					DarBuild(inner, cache->data);
			}
		}
		if (!keyMap_.empty()) {
			for (DarMember &m : top) {
				if (EndsWith(m.name, ".gcx")) {
					std::map<u32, int> before;
					for (u32 k : keys) {
						u8 b[5] = {0x0A};
						wr32(b + 1, k);
						if (std::search(m.data.begin(), m.data.end(), b, b + 5) != m.data.end())
							keyStages_[k]++;
					}
					patched += GcxPatchKeys(m.data, keyMap_);
				} else if (m.name != "cache.dar") {
					// Diagnostic: a relocated key stored raw (aligned) in another member would be missed.
					for (size_t p = 0; p + 4 <= m.data.size(); p += 4) {
						u32 w = rd32(&m.data[p]);
						if (keyMap_.count(w))
							rawHits.insert(Fmt("%s/%s key %08x", e.path.c_str(), m.name.c_str(), w));
					}
				}
			}
		}
		if (!sizeChanges_.empty()) {
			for (DarMember &m : top)
				if (EndsWith(m.name, ".gcx"))
					sizes += PatchFileSizes(m.data, e.path.substr(0, e.path.size() - 5));
		}
		int pools = 0;
		if (!poolRaise_.empty()) {
			for (DarMember &m : top) {
				if (m.name != "data.cnf")
					continue;
				std::string cnf(m.data.begin(), m.data.end());
				pools += PatchSlotPools(cnf, poolRaise_);
				m.data.assign(cnf.begin(), cnf.end());
			}
		}
		if (!swaps && !patched && !sizes && !pools)
			continue;
		DarBuild(top, out);
		if (!ZarPack(out, 6, packed))
			return Fail(error, "deflate failed: " + e.path);
		Extent ex;
		ex.entry = &e;
		ex.size = (u32)packed.size();
		ex.parts.push_back({0, Secs(packed.size()), SrcCache,
		                    AddName(Fmt("%s (rebuilt: %d voice packs, %d slot keys, %d stream sizes, %d pools)", e.path.c_str(), swaps, patched, sizes, pools)),
		                    AddData(packed.data(), packed.size())});
		extents_.push_back(ex);
		rep.stagesRebuilt++;
		rep.stageMembers += swaps;
		rep.gcxKeysPatched += patched;
		rep.sizesPatched += sizes;
		rep.poolsRaised += pools;
	}
	Note(Fmt("stages: %d, rebuilt %d, %d sound packs from the voice disc, %d sound packs without a counterpart "
	         "(program disc kept), %d slot keys patched in scripts", stages, rep.stagesRebuilt, rep.stageMembers, sepKept,
	         rep.gcxKeysPatched));
	for (const auto &k : keyMap_)
		Note(Fmt("slot key %08x -> %08x: found in the scripts of %d of %d stages", k.first, k.second, keyStages_[k.first], stages));
	Note(Fmt("stream sizes patched in scripts: %d (%zu files from the voice disc have another size)", rep.sizesPatched,
	         sizeChanges_.size()));
	Note(Fmt("slot pools raised in data.cnf: %d lines", rep.poolsRaised));
	for (const std::string &m : sizeMissing_)
		Note("no size constant before the reference to " + m + " (left as is)");
	for (const std::string &h : rawHits) {
		Note("warning: relocated key also stored outside scripts (not patched): " + h);
		rep.kept.push_back("unpatched key: " + h);
	}
	return true;
}

bool Builder::PlanMissingFiles(std::string *error) {
	std::vector<std::string> missing = MissingOpeningVideos(*bi_);
	if (missing.empty())
		return true;
	const std::string mpg = "PSP_GAME/USRDIR/mpg";
	std::set<std::string> copied;  // kinds whose English video is already in the cache
	for (const std::string &path : missing) {
		std::string name = path.substr(path.rfind('/') + 1);
		std::string kind = Contains(name, "_LONG") ? "MPO_OP_LONG" : "MPO_OP_LOOP";
		Added a;
		a.dir = mpg;
		a.name = name;
		a.video = true;
		const IsoEntry *src = xi_ ? xi_->Find(mpg + "/" + kind + ".pmf") : nullptr;
		if (src && !copied.count(kind)) {
			// English video from the extra (US) disc, copied once per kind.
			std::vector<u8> data;
			if (!xi_->Read(*src, data))
				return Fail(error, "read error on " + extraId_);
			a.size = src->size;
			a.parts.push_back({0, Secs(data.size()), SrcCache,
			                   AddName(mpg + "/" + name + " (added: " + kind + ".pmf of " + extraId_ + ")"),
			                   AddData(data.data(), data.size())});
			copied.insert(kind);
			Note(Fmt("added %s: copy of %s.pmf from %s (English opening)", path.c_str(), kind.c_str(), extraId_.c_str()));
		} else if (src) {
			a.size = src->size;
			a.virtStart = 0xFFFFFFFF;  // same extent as the copy of this kind, resolved in Run
			Note(Fmt("added %s: same extent as the added %s.pmf", path.c_str(), kind.c_str()));
		} else {
			// No disc with the English video: link to a language version the program disc has.
			for (const char *suffix : {"_frc", "_gmn", "_spn", "_itl", ""}) {
				const IsoEntry *e = bi_->Find(mpg + "/" + kind + suffix + ".pmf");
				if (e) {
					a.linkTo = e;
					a.size = e->size;
					Note(Fmt("added %s: same extent as %s (no US disc for the English video)", path.c_str(), e->path.c_str()));
					break;
				}
			}
			if (!a.linkTo) {
				Note("cannot add " + path + ": no version of it on the discs");
				continue;
			}
		}
		added_.push_back(a);
		rep.filesAdded++;
	}
	return true;
}

// Directory records laid out in sectors (a record never crosses a sector boundary).
static std::vector<u8> LayoutRecords(const std::vector<std::vector<u8>> &recs) {
	std::vector<u8> out;
	for (const std::vector<u8> &r : recs) {
		if (out.size() % kSector + r.size() > kSector)
			out.resize(Secs(out.size()) * kSector, 0);
		out.insert(out.end(), r.begin(), r.end());
	}
	out.resize((size_t)Secs(out.size()) * kSector, 0);
	return out;
}

static std::string RecName(const std::vector<u8> &r) {
	return std::string((const char *)&r[33], r[32]);
}

// A record copied from the disc's own file or directory record (dates, XA attributes kept).
std::vector<u8> Builder::MakeRecord(const RecSpec &spec) const {
	const std::vector<u8> &t = spec.isDir ? dirTempl_ : fileTempl_;
	u32 tnl = t[32], tsys = 33 + tnl + ((tnl + 1) % 2);
	std::string n = spec.name;
	if (!spec.isDir && recVersion_ && n.size() > 1)
		n += ";1";
	u32 nl = (u32)n.size();
	std::vector<u8> r(t.begin(), t.begin() + 33);
	r.insert(r.end(), n.begin(), n.end());
	if (nl % 2 == 0)
		r.push_back(0);
	r.insert(r.end(), t.begin() + std::min<size_t>(tsys, t.size()), t.end());
	r[0] = (u8)r.size();
	r[32] = (u8)nl;
	wr32(&r[2], spec.lba);
	wr32be(&r[6], spec.lba);
	wr32(&r[10], spec.size);
	wr32be(&r[14], spec.size);
	return r;
}

// Rebuilds a directory with added records; moves it to a new extent when it outgrows its
// sectors (its record in the parent and its "." record then point there).
bool Builder::AddDirRecords(const IsoEntry &dir, const std::vector<RecSpec> &specs, std::map<u32, std::vector<u8>> &sectors,
                            const std::function<std::vector<u8> &(u32)> &sectorRef, u32 &virt,
                            std::vector<OverlayRange> &ranges, u32 *outLba, u32 *outSize, std::string *error) {
	u32 secs = Secs(dir.size);
	std::vector<std::vector<u8>> recs;
	for (u32 i = 0; i < secs; i++) {
		const std::vector<u8> &d = sectorRef(dir.lba + i);
		if (d.size() != kSector)
			return Fail(error, "read error");
		u32 pos = 0;
		while (pos < kSector && d[pos] != 0) {
			u8 len = d[pos];
			if (len < 34 || pos + len > kSector)
				return Fail(error, "bad directory record in " + dir.path);
			recs.emplace_back(d.begin() + pos, d.begin() + pos + len);
			pos += len;
		}
	}
	if (recs.size() < 2)
		return Fail(error, "directory too small: " + dir.path);
	for (const RecSpec &r : specs)
		recs.push_back(MakeRecord(r));
	std::stable_sort(recs.begin() + 2, recs.end(), [](const std::vector<u8> &x, const std::vector<u8> &y) { return RecName(x) < RecName(y); });
	std::vector<u8> out = LayoutRecords(recs);
	u32 newSecs = Secs(out.size());
	*outLba = dir.lba;
	*outSize = dir.size;
	if (newSecs <= secs) {
		out.resize((size_t)secs * kSector, 0);
		for (u32 i = 0; i < secs; i++)
			sectors[dir.lba + i].assign(out.begin() + i * kSector, out.begin() + (i + 1) * kSector);
		return true;
	}
	u32 at = virt;
	virt += newSecs;
	u32 size = newSecs * kSector;
	wr32(&out[2], at);
	wr32be(&out[6], at);
	wr32(&out[10], size);
	wr32be(&out[14], size);
	std::vector<u8> &parent = sectorRef(dir.recSector);
	if (parent.size() != kSector)
		return Fail(error, "read error");
	wr32(&parent[dir.recOffset + 2], at);
	wr32be(&parent[dir.recOffset + 6], at);
	wr32(&parent[dir.recOffset + 10], size);
	wr32be(&parent[dir.recOffset + 14], size);
	ranges.push_back({at, newSecs, SrcCache, AddName(dir.path + " (directory with added entries)"), AddData(out.data(), out.size())});
	Note(Fmt("directory %s rebuilt with %zu added entries (%u -> %u sectors, moved)", dir.path.c_str(), specs.size(), secs, newSecs));
	*outLba = at;
	*outSize = size;
	return true;
}

void Builder::EnsureNewDir(const std::string &path) {
	if (path.empty() || bi_->FindDir(path) || newDirs_.count(path))
		return;
	size_t slash = path.rfind('/');
	NewDir d;
	d.parent = slash == std::string::npos ? "" : path.substr(0, slash);
	d.name = slash == std::string::npos ? path : path.substr(slash + 1);
	newDirs_[path] = d;
	EnsureNewDir(d.parent);
}

bool Builder::PlanHostFiles(std::string *error) {
	for (const HostFile &hf : hostFiles_) {
		std::string disc = NormalizeDiscPath(hf.discPath);
		std::string data;
		if (hf.stageFolder) {
			std::vector<u8> zar;
			std::vector<std::string> members;
			if (disc.empty() || !PackStageFolder(hf.hostPath, region_, zar, &members, error))
				return Fail(error, "cannot pack stage folder " + ShownPath(hf.hostPath) + (error ? ": " + *error : std::string()));
			data.assign(zar.begin(), zar.end());
			std::string list;
			for (const std::string &m : members)
				list += (list.empty() ? "" : ",") + m;
			Note(Fmt("host stage %s from %s (region %s): %s", disc.c_str(), ShownPath(hf.hostPath).c_str(), region_.c_str(), list.c_str()));
		} else if (disc.empty() || !File::ReadBinaryFileToString(Path(hf.hostPath), &data)) {
			return Fail(error, "cannot read host file " + ShownPath(hf.hostPath));
		}
		if (bi_->FindDir(disc))
			return Fail(error, "host file target is a directory: " + disc);
		u8 md5[16];
		md5_context ctx;
		ppsspp_md5_starts(&ctx);
		ppsspp_md5_update(&ctx, (unsigned char *)data.data(), (int)data.size());
		ppsspp_md5_finish(&ctx, md5);
		std::string hex;
		for (u8 b : md5)
			hex += Fmt("%02x", b);
		std::vector<OverlayRange> parts;
		if (!data.empty())
			parts.push_back({0, Secs(data.size()), SrcCache, AddName(disc + " (host file)"), AddData((const u8 *)data.data(), data.size())});
		const IsoEntry *e = bi_->Find(disc);
		if (e) {
			for (size_t i = 0; i < extents_.size(); i++) {
				if (extents_[i].entry == e) {
					Note("host file " + disc + " replaces the overlay's own version of it");
					extents_.erase(extents_.begin() + i);
					break;
				}
			}
			Extent ex;
			ex.entry = e;
			ex.size = (u32)data.size();
			ex.parts = parts;
			extents_.push_back(ex);
			rep.hostReplaced++;
		} else {
			size_t slash = disc.rfind('/');
			Added a;
			a.dir = slash == std::string::npos ? "" : disc.substr(0, slash);
			a.name = disc.substr(slash == std::string::npos ? 0 : slash + 1);
			a.size = (u32)data.size();
			a.parts = parts;
			added_.push_back(a);
			EnsureNewDir(a.dir);
			rep.hostAdded++;
		}
		Note(Fmt("host file %s %s %s (%zu bytes, md5 %s)", e ? "replaced" : "added", disc.c_str(), ShownPath(hf.hostPath).c_str(),
		         data.size(), hex.c_str()));
	}
	return true;
}

bool Builder::PlanHostSlotPages(std::string *error) {
	if (hostSlotPages_.empty())
		return true;
	if (!InitSlot())
		return Fail(error, "host slot pages given but the program disc has no slot.dat");
	for (size_t i = 0; i < hostSlotPages_.size(); i++) {
		const std::string &p = hostSlotPages_[i];
		std::string data;
		if (!File::ReadBinaryFileToString(Path(p), &data))
			return Fail(error, "cannot read host slot page " + ShownPath(p));
		u32 bytes = SlotPageBytes((const u8 *)data.data(), data.size());
		std::vector<u8> page(data.begin(), data.end());
		SlotPage pg;
		if (!bytes || data.size() > bytes || bytes - data.size() >= kSector)
			return Fail(error, "not a slot.dat page: " + ShownPath(p));
		page.resize(bytes, 0);
		if (!SlotParsePage(page.data(), page.size(), 0, 0, pg))
			return Fail(error, "not a slot.dat page: " + ShownPath(p));
		u32 secs = bytes / kSector;
		if (secs >= 4096 || slotAppendSec_ + secs >= (1u << 20))
			return Fail(error, "slot.dat page too large or slot.dat full: " + ShownPath(p));
		u32 key = secs << 20 | slotAppendSec_;
		slotAppended_.push_back({slotAppendSec_, secs, AddData(page.data(), page.size()),
		                         AddName(Fmt("%s (host page %s)", kSlotPath, ShownPath(p).c_str()))});
		Note(Fmt("host slot page %zu %s: key %08x (%u sectors, %zu members)", i, ShownPath(p).c_str(), key, secs, pg.members.size()));
		u32 largest = 0;
		for (const auto &pl : poolPer_)
			largest = std::max(largest, pl.second / kSector);
		if (largest && secs > largest)
			Note(Fmt("warning: host slot page %zu is larger than every slot buffer of the disc (%u sectors)", i, largest));
		slotAppendSec_ += secs;
		rep.hostSlotPages++;
	}
	return true;
}

bool Builder::Run(const BuildInputs &in, std::string *error) {
	const std::string &basePath = in.basePath, &voicePath = in.voicePath, &extraPath = in.extraPath, &outPath = in.outPath;
	hostFiles_ = in.hostFiles;
	hostSlotPages_ = in.hostSlotPages;
	region_ = in.region;
	std::string err, baseId, voiceId;
	hasVoice_ = !voicePath.empty();
	if (!base_.Open(basePath, &err) || (hasVoice_ && !voice_.Open(voicePath, &err)))
		return Fail(error, err);
	bi_.reset(new IsoReader(&base_));
	if (!bi_->Load(&err))
		return Fail(error, err);
	if (!ReadParamSfoDiscId(base_, &baseId))
		return Fail(error, "no PARAM.SFO disc id");
	Game gb, gv;
	Region rb, rv;
	if (!DiscIdInfo(baseId, &gb, &rb))
		return Fail(error, "not a supported disc: " + baseId);
	if (hasVoice_) {
		vi_.reset(new IsoReader(&voice_));
		if (!vi_->Load(&err))
			return Fail(error, err);
		if (!ReadParamSfoDiscId(voice_, &voiceId) || !DiscIdInfo(voiceId, &gv, &rv) || gb != gv)
			return Fail(error, "discs are not the same game: " + baseId + " / " + voiceId);
	}
	if (!extraPath.empty() && extra_.Open(extraPath, &err)) {
		xi_.reset(new IsoReader(&extra_));
		if (!xi_->Load(&err) || !ReadParamSfoDiscId(extra_, &extraId_))
			xi_.reset();
	}
	const std::string outName = ShownPath(outPath);
	clog("building overlay %s + voices of %s -> %s", baseId.c_str(), hasVoice_ ? voiceId.c_str() : "(none)", outName.c_str());

	Path tmp(outPath + ".tmp");
	File::CreateFullPath(Path(outPath).NavigateUp());
	f_ = File::OpenCFile(tmp, "wb");
	if (!f_)
		return Fail(error, "cannot write " + ShownPath(tmp.ToString()));
	OverlayHeader h{};
	static const u8 zeros[kSector] = {};
	fwrite(zeros, 1, kSector, f_);

	Note(Fmt("program disc %s, voice disc %s", baseId.c_str(), hasVoice_ ? voiceId.c_str() : "(none)"));
	Progress(0.0f, "slot.dat");
	if (!ScanPools(error))
		return false;
	if (hasVoice_) {
		if (!PlanSlot(error) || !PlanWholeFiles(error) || !CheckStreamSizes(error) || !PlanStages(error))
			return false;
	}
	if (!PlanMissingFiles(error) || !PlanHostSlotPages(error))
		return false;
	FinishSlot();
	// Record templates for new directory entries: the disc's own records.
	{
		std::vector<u8> d;
		const IsoEntry &f0 = bi_->Files().front();
		if (ReadBytes(base_, f0.recSector, kSector, d))
			fileTempl_.assign(d.begin() + f0.recOffset, d.begin() + f0.recOffset + d[f0.recOffset]);
		const IsoEntry &d1 = bi_->Dirs().size() > 1 ? bi_->Dirs()[1] : bi_->Dirs()[0];
		if (ReadBytes(base_, d1.recSector, kSector, d))
			dirTempl_.assign(d.begin() + d1.recOffset, d.begin() + d1.recOffset + d[d1.recOffset]);
		if (fileTempl_.size() < 34 || dirTempl_.size() < 34)
			return Fail(error, "no directory record to copy");
		recVersion_ = RecName(fileTempl_).find(';') != std::string::npos;
	}
	if (!PlanHostFiles(error))
		return false;

	// Place new extents after the base end and patch their directory records.
	u32 baseBlocks = base_.NumBlocks();
	u32 virt = std::max(baseBlocks, bi_->VolumeBlocks());
	std::map<u32, std::vector<u8>> sectors;  // patched base sectors (directories, volume descriptor)
	std::function<std::vector<u8> &(u32)> sectorRef = [&](u32 s) -> std::vector<u8> & {
		auto it = sectors.find(s);
		if (it != sectors.end())
			return it->second;
		std::vector<u8> &d = sectors[s];
		ReadBytes(base_, s, kSector, d);
		return d;
	};
	std::vector<OverlayRange> ranges;
	for (Extent &ex : extents_) {
		ex.virtStart = ex.inPlace ? ex.entry->lba : virt;
		if (!ex.inPlace) {
			virt += ex.Sectors();
			std::vector<u8> &d = sectorRef(ex.entry->recSector);
			if (d.size() != kSector)
				return Fail(error, "read error");
			u8 *rec = &d[ex.entry->recOffset];
			wr32(rec + 2, ex.virtStart);
			wr32be(rec + 6, ex.virtStart);
			wr32(rec + 10, ex.size);
			wr32be(rec + 14, ex.size);
		}
		for (OverlayRange r : ex.parts) {
			r.virtStart += ex.virtStart;
			ranges.push_back(r);
		}
	}
	// Added files: copies get sectors, links take their target's final location.
	std::map<std::string, u32> firstCopy;  // kind (LONG / LOOP) -> sectors of its copy
	for (Added &a : added_) {
		if (a.linkTo) {
			a.virtStart = a.linkTo->lba;
			for (const Extent &ex : extents_)
				if (ex.entry == a.linkTo && !ex.inPlace)
					a.virtStart = ex.virtStart;
		} else if (a.virtStart != 0xFFFFFFFF) {
			a.virtStart = virt;
			for (OverlayRange r : a.parts) {
				r.virtStart += virt;
				ranges.push_back(r);
			}
			virt += Secs(a.size);
			if (a.video)
				firstCopy[Contains(a.name, "_LONG") ? "LONG" : "LOOP"] = a.virtStart;
		}
	}
	for (Added &a : added_) {
		if (a.virtStart == 0xFFFFFFFF)
			a.virtStart = firstCopy[Contains(a.name, "_LONG") ? "LONG" : "LOOP"];
	}
	// Directories: entries of each directory, new ones get sectors first.
	std::map<std::string, std::vector<RecSpec>> entries;
	for (const Added &a : added_)
		entries[a.dir].push_back({a.name, a.virtStart, a.size, false});
	for (const auto &nd : newDirs_)
		entries[nd.second.parent].push_back({nd.second.name, 0, 0, true});
	for (auto &nd : newDirs_) {
		std::vector<std::vector<u8>> recs(2, MakeRecord({std::string(1, '\0'), 0, 0, true}));
		for (const RecSpec &r : entries[nd.first])
			recs.push_back(MakeRecord(r));
		nd.second.size = (u32)LayoutRecords(recs).size();
		nd.second.lba = virt;
		virt += Secs(nd.second.size);
	}
	auto fillDirs = [&](std::vector<RecSpec> &list, const std::string &parent) {
		for (RecSpec &r : list) {
			std::string path = parent.empty() ? r.name : parent + "/" + r.name;
			if (r.isDir && newDirs_.count(path)) {
				r.lba = newDirs_[path].lba;
				r.size = newDirs_[path].size;
			}
		}
	};
	std::map<std::string, std::pair<u32, u32>> dirLoc;  // existing directories: final lba, size
	for (auto &it : entries) {
		if (newDirs_.count(it.first))
			continue;
		const IsoEntry *dir = bi_->FindDir(it.first);
		fillDirs(it.second, it.first);
		u32 lba, size;
		if (!dir || !AddDirRecords(*dir, it.second, sectors, sectorRef, virt, ranges, &lba, &size, error))
			return Fail(error, "cannot add entries to " + it.first);
		dirLoc[it.first] = std::make_pair(lba, size);
	}
	for (auto &nd : newDirs_) {
		std::vector<RecSpec> list = entries[nd.first];
		fillDirs(list, nd.first);
		std::pair<u32, u32> parent = newDirs_.count(nd.second.parent)
		                                 ? std::make_pair(newDirs_[nd.second.parent].lba, newDirs_[nd.second.parent].size)
		                                 : dirLoc[nd.second.parent];
		std::vector<std::vector<u8>> recs;
		recs.push_back(MakeRecord({std::string(1, '\0'), nd.second.lba, nd.second.size, true}));
		recs.push_back(MakeRecord({std::string(1, '\1'), parent.first, parent.second, true}));
		for (const RecSpec &r : list)
			recs.push_back(MakeRecord(r));
		std::stable_sort(recs.begin() + 2, recs.end(), [](const std::vector<u8> &x, const std::vector<u8> &y) { return RecName(x) < RecName(y); });
		std::vector<u8> out = LayoutRecords(recs);
		ranges.push_back({nd.second.lba, Secs(out.size()), SrcCache, AddName(nd.first + " (new directory)"), AddData(out.data(), out.size())});
		Note(Fmt("new directory %s (%zu entries)", nd.first.c_str(), list.size()));
	}
	u32 totalBlocks = virt;
	{
		std::vector<u8> &pvd = sectorRef(16);
		if (pvd.size() != kSector)
			return Fail(error, "read error");
		wr32(&pvd[80], totalBlocks);
		wr32be(&pvd[84], totalBlocks);
	}
	u32 nameDir = AddName("directory records / volume descriptor (patched)");
	for (auto &it : sectors)
		ranges.push_back({it.first, 1, SrcCache, nameDir, AddData(it.second.data(), kSector)});
	std::sort(ranges.begin(), ranges.end(), [](const OverlayRange &a, const OverlayRange &b) { return a.virtStart < b.virtStart; });
	for (size_t i = 1; i < ranges.size(); i++) {
		if (ranges[i - 1].virtStart + ranges[i - 1].count > ranges[i].virtStart)
			return Fail(error, Fmt("internal error: overlapping ranges at sector %u", ranges[i].virtStart));
	}
	Note(Fmt("virtual disc: %u blocks (program disc %u), %zu ranges, cache data %llu bytes", totalBlocks, baseBlocks,
	         ranges.size(), (unsigned long long)dataBytes_));

	memcpy(h.magic, kOverlayMagic, 8);
	h.version = kOverlayVersion;
	h.builderVersion = kBuilderVersion;
	strncpy(h.baseId, baseId.c_str(), sizeof(h.baseId) - 1);
	strncpy(h.voiceId, voiceId.c_str(), sizeof(h.voiceId) - 1);
	bi_->Fingerprint(h.baseFingerprint);
	if (hasVoice_)
		vi_->Fingerprint(h.voiceFingerprint);
	h.baseBlocks = baseBlocks;
	h.voiceBlocks = hasVoice_ ? voice_.NumBlocks() : 0;
	strncpy(h.extraId, extraId_.c_str(), sizeof(h.extraId) - 1);
	HostInputsHash(hostFiles_, hostSlotPages_, h.hostHash);
	h.totalBlocks = totalBlocks;
	h.numRanges = (u32)ranges.size();
	h.dataOffset = kSector;
	h.tableOffset = kSector + dataBytes_;
	h.namesBytes = (u32)names_.size();
	h.reportBytes = (u32)report_.size();
	h.fileBytes = h.tableOffset + ranges.size() * sizeof(OverlayRange) + names_.size() + report_.size();
	h.complete = 1;
	if (!ranges.empty() && fwrite(ranges.data(), sizeof(OverlayRange), ranges.size(), f_) != ranges.size())
		writeError_ = true;
	if (fwrite(names_.data(), 1, names_.size(), f_) != names_.size() || fwrite(report_.data(), 1, report_.size(), f_) != report_.size())
		writeError_ = true;
	if (File::Fseek(f_, 0, SEEK_SET) != 0 || fwrite(&h, sizeof(h), 1, f_) != 1)
		writeError_ = true;
	if (fclose(f_) != 0)
		writeError_ = true;
	f_ = nullptr;
	if (writeError_) {
		File::Delete(tmp, true);
		return Fail(error, "write error (disk full?) on " + ShownPath(tmp.ToString()));
	}
	File::Delete(Path(outPath), true);
	if (!File::Rename(tmp, Path(outPath)))
		return Fail(error, "cannot rename " + ShownPath(tmp.ToString()));
	Progress(1.0f, "done");
	clog("overlay built: %s", outName.c_str());
	for (size_t p = 0, q; p < report_.size(); p = q + 1) {
		q = report_.find('\n', p);
		if (q == std::string::npos)
			q = report_.size();
		clog("  %s", report_.substr(p, q - p).c_str());
	}
	return true;
}

}  // namespace

std::string NormalizeDiscPath(const std::string &p) {
	std::string s = p;
	size_t colon = s.find(':');
	if (colon != std::string::npos)
		s = s.substr(colon + 1);
	for (char &c : s)
		if (c == '\\')
			c = '/';
	while (!s.empty() && s[0] == '/')
		s.erase(0, 1);
	while (!s.empty() && s.back() == '/')
		s.pop_back();
	return s;
}

void HostInputsHash(const std::vector<HostFile> &files, const std::vector<std::string> &pages, u8 out[16]) {
	memset(out, 0, 16);
	if (files.empty() && pages.empty())
		return;
	md5_context ctx;
	ppsspp_md5_starts(&ctx);
	auto add = [&](const std::string &tag, const std::string &disc, const std::string &host) {
		File::FileInfo info;
		std::string line = tag + "|" + disc + "|" + host;
		if (File::GetFileInfo(Path(host), &info))
			line += Fmt("|%llu|%llu", (unsigned long long)info.size, (unsigned long long)info.mtime);
		line += "\n";
		ppsspp_md5_update(&ctx, (unsigned char *)line.data(), (int)line.size());
	};
	for (const HostFile &f : files) {
		if (!f.stageFolder) {
			add("file", NormalizeDiscPath(f.discPath), f.hostPath);
			continue;
		}
		std::vector<File::FileInfo> list;
		File::GetFilesInDir(Path(f.hostPath), &list);
		std::sort(list.begin(), list.end(), [](const File::FileInfo &a, const File::FileInfo &b) { return a.name < b.name; });
		for (const File::FileInfo &i : list)
			add("stage", NormalizeDiscPath(f.discPath), i.fullName.ToString());
	}
	for (const std::string &p : pages)
		add("page", "", p);
	ppsspp_md5_finish(&ctx, out);
}

bool PackStageFolder(const std::string &folder, const std::string &region, std::vector<u8> &zar,
                     std::vector<std::string> *members, std::string *error) {
	std::vector<File::FileInfo> list;
	if (!File::GetFilesInDir(Path(folder), &list)) {
		if (error)
			*error = "cannot list " + ShownPath(folder);
		return false;
	}
	// name -> data; a region suffix (_us, _eu, _jp) wins over the unsuffixed name.
	std::map<std::string, std::pair<bool, std::string>> pick;
	for (const File::FileInfo &f : list) {
		if (f.isDirectory)
			continue;
		std::string name = f.name;
		bool suffixed = false;
		size_t us = name.rfind('_');
		if (us != std::string::npos && name.size() - us == 3) {
			std::string suf = name.substr(us + 1);
			if (suf == "us" || suf == "eu" || suf == "jp") {
				if (suf != region)
					continue;
				name = name.substr(0, us);
				suffixed = true;
			}
		}
		if (pick.count(name) && pick[name].first && !suffixed)
			continue;
		std::string data;
		if (!File::ReadBinaryFileToString(f.fullName, &data)) {
			if (error)
				*error = "cannot read " + ShownPath(f.fullName.ToString());
			return false;
		}
		pick[name] = std::make_pair(suffixed, data);
	}
	if (pick.empty()) {
		if (error)
			*error = "empty stage folder " + ShownPath(folder);
		return false;
	}
	// Member order of the disc's stage archives: data.cnf, cache.qar, cache.dar, geom, font, script, rlc.
	auto rank = [](const std::string &n) {
		if (n == "data.cnf") return 0;
		if (n == "cache.qar") return 1;
		if (n == "cache.dar") return 2;
		if (EndsWith(n, ".geom")) return 3;
		if (n == "minifont.fcx") return 4;
		if (n == "scenerio.gcx") return 5;
		if (EndsWith(n, ".rlc")) return 6;
		return 7;
	};
	std::vector<DarMember> dm;
	for (auto &it : pick)
		dm.push_back({it.first, std::vector<u8>(it.second.second.begin(), it.second.second.end())});
	std::stable_sort(dm.begin(), dm.end(), [&](const DarMember &a, const DarMember &b) {
		return rank(a.name) != rank(b.name) ? rank(a.name) < rank(b.name) : a.name < b.name;
	});
	std::vector<u8> dar;
	DarBuild(dm, dar);
	if (members) {
		members->clear();
		for (const DarMember &m : dm)
			members->push_back(m.name);
	}
	return ZarPack(dar, 6, zar);
}

bool BuildOverlayFile(const BuildInputs &in, const ProgressFn &progress, OverlayReport *report, std::string *error) {
	Builder b(progress);
	bool ok = b.Run(in, error);
	if (report)
		*report = b.rep;
	return ok;
}

bool ReadOverlayFile(const std::string &cachePath, OverlayFile *out, std::string *why) {
	auto fail = [&](const std::string &m) {
		if (why)
			*why = m;
		return false;
	};
	FILE *f = File::OpenCFile(Path(cachePath), "rb");
	if (!f)
		return fail("no cache file " + ShownPath(cachePath));
	std::unique_ptr<FILE, int (*)(FILE *)> guard(f, fclose);
	OverlayHeader &h = out->header;
	if (fread(&h, sizeof(h), 1, f) != 1 || memcmp(h.magic, kOverlayMagic, 8) != 0)
		return fail("not an overlay cache");
	if (h.version != kOverlayVersion || h.builderVersion != kBuilderVersion)
		return fail("cache from another version");
	if (!h.complete || File::GetFileSize(f) != h.fileBytes || h.numRanges > 1000000)
		return fail("incomplete cache");
	out->ranges.resize(h.numRanges);
	out->names.resize(h.namesBytes);
	out->report.resize(h.reportBytes);
	if (File::Fseek(f, (int64_t)h.tableOffset, SEEK_SET) != 0 ||
	    (h.numRanges && fread(out->ranges.data(), sizeof(OverlayRange), h.numRanges, f) != h.numRanges) ||
	    (h.namesBytes && fread(&out->names[0], 1, h.namesBytes, f) != h.namesBytes) ||
	    (h.reportBytes && fread(&out->report[0], 1, h.reportBytes, f) != h.reportBytes))
		return fail("truncated cache");
	return true;
}

bool OverlayDigest(const Plan &plan, std::string *hex, std::string *why) {
	OverlayFile f;
	if (!plan.overlay || !ReadOverlayFile(plan.cachePath, &f, why))
		return false;
	// Fields that only depend on the log names and report are zeroed (host file names hold paths).
	OverlayHeader h = f.header;
	h.namesBytes = 0;
	h.reportBytes = 0;
	h.fileBytes = 0;
	memset(h.reserved, 0, sizeof(h.reserved));
	sha256_context ctx;
	sha256_starts(&ctx);
	sha256_update(&ctx, (const uint8_t *)&h, sizeof(h));
	for (OverlayRange r : f.ranges) {
		r.nameOffset = 0;
		sha256_update(&ctx, (const uint8_t *)&r, sizeof(r));
	}
	FILE *fp = File::OpenCFile(Path(plan.cachePath), "rb");
	if (!fp) {
		if (why)
			*why = "cannot open the cache";
		return false;
	}
	std::unique_ptr<FILE, int (*)(FILE *)> guard(fp, fclose);
	if (File::Fseek(fp, (int64_t)h.dataOffset, SEEK_SET) != 0) {
		if (why)
			*why = "cannot read the cache";
		return false;
	}
	std::vector<u8> buf(1 << 20);
	u64 left = h.tableOffset - h.dataOffset;
	while (left > 0) {
		size_t n = (size_t)std::min<u64>(left, buf.size());
		if (fread(buf.data(), 1, n, fp) != n) {
			if (why)
				*why = "cannot read the cache";
			return false;
		}
		sha256_update(&ctx, buf.data(), (uint32_t)n);
		left -= n;
	}
	u8 d[32];
	sha256_finish(&ctx, d);
	static const char *x = "0123456789abcdef";
	hex->clear();
	for (u8 b : d) {
		hex->push_back(x[b >> 4]);
		hex->push_back(x[b & 15]);
	}
	return true;
}

bool CheckOverlayFile(const OverlayFile &f, const DiscImage &base, const DiscImage *voice, std::string *why) {
	auto fail = [&](const std::string &m) {
		if (why)
			*why = m;
		return false;
	};
	const OverlayHeader &h = f.header;
	bool wantVoice = h.voiceId[0] != 0;
	if (wantVoice != (voice != nullptr))
		return fail("voice disc choice changed");
	if (base.NumBlocks() != h.baseBlocks || (voice && voice->NumBlocks() != h.voiceBlocks))
		return fail("disc size changed");
	std::string bid, vid;
	if (!ReadParamSfoDiscId(base, &bid) || bid != h.baseId || (voice && (!ReadParamSfoDiscId(*voice, &vid) || vid != h.voiceId)))
		return fail("disc ids differ");
	IsoReader bi(&base);
	if (!bi.Load(nullptr))
		return fail("cannot read the program disc");
	u8 fp[16];
	bi.Fingerprint(fp);
	if (memcmp(fp, h.baseFingerprint, 16))
		return fail("program disc contents differ from the one the cache was built from");
	if (voice) {
		IsoReader vi(voice);
		if (!vi.Load(nullptr))
			return fail("cannot read the voice disc");
		vi.Fingerprint(fp);
		if (memcmp(fp, h.voiceFingerprint, 16))
			return fail("voice disc contents differ from the one the cache was built from");
	}
	return true;
}

std::vector<std::string> MissingOpeningVideos(const IsoReader &iso) {
	std::vector<std::string> out;
	const IsoEntry *title = iso.Find("PSP_GAME/USRDIR/stage/title/_zar");
	std::vector<u8> zar, dar;
	std::vector<DarMember> top;
	if (!title || !iso.Read(*title, zar) || !ZarUnpack(zar, dar) || !DarParse(dar.data(), dar.size(), top))
		return out;
	for (const DarMember &m : top) {
		if (m.name != "scenerio.gcx")
			continue;
		// NUL terminated names "MPO_OP_*.pmf" in the script's string data.
		const std::string g((const char *)m.data.data(), m.data.size());
		for (size_t p = g.find("MPO_OP_"); p != std::string::npos; p = g.find("MPO_OP_", p + 1)) {
			size_t e = g.find('\0', p);
			if (e == std::string::npos || e - p > 40)
				continue;
			std::string name = g.substr(p, e - p);
			if (!EndsWith(name, ".pmf"))
				continue;
			std::string path = "PSP_GAME/USRDIR/mpg/" + name;
			if (!iso.Find(path) && std::find(out.begin(), out.end(), path) == out.end())
				out.push_back(path);
		}
	}
	return out;
}

}  // namespace content
}  // namespace mpo
