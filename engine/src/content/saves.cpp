// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content: saves across regions (a program disc reads only saves under its own disc id).
// Copies never overwrite or delete anything; the data files and PARAM.SFO are copied byte for
// byte (the savedata key of a game is the same in every region),
// except MPO saves between the European version and the US / Japanese one, which are converted
// (save_convert.h; the console cipher through the engine's sceSd functions).
#include <algorithm>
#include <cstring>
#include <map>
#include <set>

#include "Common/File/DirListing.h"
#include "Common/File/FileUtil.h"
#include "Common/File/Path.h"
#include "Common/StringUtils.h"
#include "Common/Swap.h"
#include "Core/ELF/ParamSFO.h"
#include "Core/HLE/sceChnnlsv.h"

#include "content_internal.h"
#include "save_convert.h"

namespace mpo {
namespace content {

namespace {

const char *const kIds[2][3] = {{"ULUS10202", "ULES00645", "ULJM05193"}, {"ULUS10290", "ULES01003", "ULJM05261"}};

const char *IdOf(Game g, Region r) {
	return kIds[g == Game::MPO ? 0 : 1][(int)r];
}

bool ReadSlot(const File::FileInfo &dir, SaveSlot *out) {
	if (!dir.isDirectory || dir.name.size() != 12)
		return false;
	Game g;
	Region r;
	if (!DiscIdInfo(dir.name.substr(0, 9), &g, &r))
		return false;
	std::string sfo;
	if (!File::ReadBinaryFileToString(dir.fullName / "PARAM.SFO", &sfo))
		return false;
	ParamSFOData p;
	if (!p.ReadSFO((const u8 *)sfo.data(), sfo.size()))
		return false;
	out->dir = dir.name;
	out->discId = dir.name.substr(0, 9);
	out->number = dir.name.substr(9);
	out->game = g;
	out->region = r;
	out->title = p.GetValueString("SAVEDATA_TITLE");
	out->detail = p.GetValueString("SAVEDATA_DETAIL");
	// Time of the last save: the newest file, a leftover of an unfinished write left out. The
	// folder's own time is not used (a copy's folder is new).
	out->mtime = 0;
	std::vector<File::FileInfo> files;
	File::GetFilesInDir(dir.fullName, &files);
	for (const File::FileInfo &f : files) {
		if (!f.isDirectory && !endsWith(f.name, ".new"))
			out->mtime = std::max(out->mtime, f.mtime);
	}
	return true;
}

bool CopyDir(const Path &src, const Path &dst, std::string *error) {
	if (!File::CreateDir(dst)) {
		*error = "cannot create " + ShownPath(dst.ToString());
		return false;
	}
	std::vector<File::FileInfo> files;
	File::GetFilesInDir(src, &files);
	uint64_t newest = 0;
	for (const File::FileInfo &f : files) {
		if (f.isDirectory)
			continue;
		if (!File::Copy(f.fullName, dst / f.name)) {
			*error = "cannot copy " + ShownPath(f.fullName.ToString());
			return false;
		}
		// The copy keeps the file times: the save lists show the date of the save.
		File::ChangeMTime(dst / f.name, (time_t)f.mtime);
		newest = std::max(newest, f.mtime);
	}
	if (newest)
		File::ChangeMTime(dst, (time_t)newest);
	return true;
}

// ---- MPO (classic) conversion: the console cipher and PARAM.SFO (as tools/saves/mposave.py) ----

const char *const kDataFile = "00000000.000";
// The savedata key of MPO saves (all regions).
const u8 kMpoSaveKey[16] = {0x0a, 0xff, 0xba, 0x98, 0x13, 0x34, 0xfd, 0xac, 0x55, 0x26, 0x81, 0xfa, 0xed, 0xde, 0xbc, 0x76};

struct SfoField {
	size_t entry = 0;  // index table entry
	size_t data = 0;   // offset of the value in the file
	u32 len = 0, max = 0;
	u16 fmt = 0;
};

// The PARAM.SFO is edited in place (same layout as the source, as the reference tool does).
bool SfoFind(const std::string &sfo, const char *key, SfoField *f) {
	if (sfo.size() < 20 || memcmp(sfo.data(), "\0PSF", 4) != 0)
		return false;
	const u8 *p = (const u8 *)sfo.data();
	const u32 keys = rd32(p + 8), data = rd32(p + 12), n = rd32(p + 16);
	for (u32 i = 0; i < n && 20 + 16 * (size_t)i + 16 <= sfo.size(); i++) {
		const u8 *e = p + 20 + 16 * i;
		const size_t ko = keys + (e[0] | e[1] << 8);
		if (ko >= sfo.size() || strcmp(sfo.c_str() + ko, key) != 0)
			continue;
		f->entry = 20 + 16 * i;
		f->fmt = e[2] | e[3] << 8;
		f->len = rd32(e + 4);
		f->max = rd32(e + 8);
		f->data = data + rd32(e + 12);
		return f->data + f->max <= sfo.size();
	}
	return false;
}

bool SfoSetString(std::string &sfo, const char *key, const std::string &value) {
	SfoField f;
	if (!SfoFind(sfo, key, &f) || value.size() + 1 > f.max)
		return false;
	memset(&sfo[f.data], 0, f.max);
	memcpy(&sfo[f.data], value.data(), value.size());
	wr32((u8 *)&sfo[f.entry + 4], (u32)value.size() + 1);
	return true;
}

bool SfoSetInt(std::string &sfo, const char *key, u32 value) {
	SfoField f;
	if (!SfoFind(sfo, key, &f) || f.max < 4)
		return false;
	wr32((u8 *)&sfo[f.data], value);
	return true;
}

// Save crypt mode from SAVEDATA_PARAMS: 0 plain, 1, 3, 5; -1 unknown.
int SfoCryptMode(const std::string &sfo) {
	SfoField f;
	if (!SfoFind(sfo, "SAVEDATA_PARAMS", &f) || f.max < 128)
		return 0;
	switch ((u8)sfo[f.data]) {
	case 0x00: return 0;
	case 0x01: return 1;
	case 0x21: return 3;
	case 0x41: return 5;
	default: return -1;
	}
}

// The data file's hash in SAVEDATA_FILE_LIST (32-byte entries: 13-byte name, 16-byte hash).
u8 *SfoFileHash(std::string &sfo) {
	SfoField f;
	if (!SfoFind(sfo, "SAVEDATA_FILE_LIST", &f))
		return nullptr;
	for (u32 i = 0; i + 32 <= f.max; i += 32) {
		if (strncmp(&sfo[f.data + i], kDataFile, 13) == 0)
			return (u8 *)&sfo[f.data + i + 13];
	}
	return nullptr;
}

bool KirkReady() {
	KirkState *k = __ChnnlsvKirkState();
	if (!k->is_kirk_initialized)
		kirk_init(k);
	return k->is_kirk_initialized != 0;
}

bool SdMac(int mode, const u8 *data, size_t alignedLen, const u8 *key, u8 out[16]) {
	pspChnnlsvContext1 ctx{};
	return sceSdMacInit(ctx, mode) >= 0 && sceSdMacUpdate(ctx, data, (int)alignedLen) >= 0 &&
	       sceSdMacFinal(ctx, out, key) >= 0;
}

// The cipher is a stream keyed by the 16-byte header: the same call encrypts and decrypts.
bool SdCrypt(int mode, const u8 *header, const u8 *key, u8 *data, size_t alignedLen) {
	pspChnnlsvContext2 ctx{};
	u8 h[16];
	memcpy(h, header, 16);
	return sceSdCipherInit(ctx, mode, 2, h, key) >= 0 && sceSdCipherUpdate(ctx, data, (int)alignedLen) >= 0 &&
	       sceSdCipherFinal(ctx) >= 0;
}

// Hash of the data file as stored (header + data, zero padded to 16 bytes).
bool DataHash(int mode, const std::string &file, const u8 *key, u8 out[16]) {
	std::vector<u8> buf(file.begin(), file.end());
	buf.resize((buf.size() + 15) & ~(size_t)15, 0);
	return SdMac(mode, buf.data(), buf.size(), key, out);
}

// The hashes of SAVEDATA_PARAMS (PPSSPP's SavedataParam::UpdateHash order). The console-key hash
// at +0x20 cannot be made off the console: its stored bytes stay.
bool SfoRehash(std::string &sfo, int mode) {
	SfoField f;
	if (!SfoFind(sfo, "SAVEDATA_PARAMS", &f) || f.max < 128)
		return false;
	std::vector<u8> pad(sfo.begin(), sfo.end());
	pad.resize((pad.size() + 15) & ~(size_t)15, 0);
	u8 *pp = &pad[f.data];
	u8 keep[16];
	memcpy(keep, pp + 0x20, 16);
	memset(pp, 0, 128);
	memcpy(pp + 0x20, keep, 16);
	pp[0] |= 0x01;
	if (mode & 6) {
		pp[0] |= (u8)((mode & 6) << 4);
		if (!SdMac(mode & 4 ? 5 : 3, pad.data(), pad.size(), nullptr, pp + 0x70))
			return false;
	}
	if (!SdMac(1, pad.data(), pad.size(), nullptr, pp + 0x10))
		return false;
	memcpy(&sfo[f.data], pp, 128);
	return true;
}

// Writes the MPO save of folder src for the `to` program as folder dst (which must not exist):
// decoded, converted (MpoClassicConvert), encoded with the source's header and crypt mode, PARAM.SFO
// with the target's folder name and parental level and fresh hashes; the other files (icons) copied.
// File times are the source's. False with a reason; nothing is left at dst then.
bool ConvertMpoClassicDir(const Path &src, const Path &dst, Region from, Region to, std::string *why) {
	std::string sfo, file;
	if (!File::ReadBinaryFileToString(src / "PARAM.SFO", &sfo) || !File::ReadBinaryFileToString(src / kDataFile, &file)) {
		*why = "the save cannot be read";
		return false;
	}
	const int mode = SfoCryptMode(sfo);
	u8 *storedHash = SfoFileHash(sfo);
	if (mode < 0 || (mode > 0 && (!storedHash || file.size() <= 16))) {
		*why = "the save's encryption is not one this version knows";
		return false;
	}
	if (mode > 0 && !KirkReady()) {
		*why = "the save cipher is not available";
		return false;
	}
	const u8 *key = mode > 1 ? kMpoSaveKey : nullptr;
	u8 hash[16];
	if (mode > 0 && (!DataHash(mode, file, key, hash) || memcmp(hash, storedHash, 16) != 0)) {
		*why = "the data file does not match its PARAM.SFO hash";
		return false;
	}
	const size_t head = mode > 0 ? 16 : 0;
	std::vector<uint8_t> plain(file.begin() + head, file.end());
	const size_t len = plain.size();
	if (mode > 0) {
		plain.resize((len + 15) & ~(size_t)15, 0);
		if (!SdCrypt(mode, (const u8 *)file.data(), key, plain.data(), plain.size())) {
			*why = "the save cipher failed";
			return false;
		}
		plain.resize(len);
	}
	std::vector<uint8_t> conv;
	if (!MpoClassicConvert(plain, from, to, &conv, why))
		return false;
	std::string outFile(file.data(), head);
	if (mode > 0) {
		const size_t n = conv.size();
		conv.resize((n + 15) & ~(size_t)15, 0);
		if (!SdCrypt(mode, (const u8 *)file.data(), key, conv.data(), conv.size())) {
			*why = "the save cipher failed";
			return false;
		}
		outFile.append((const char *)conv.data(), n);
		if (!DataHash(mode, outFile, key, hash)) {
			*why = "the save cipher failed";
			return false;
		}
		memcpy(storedHash, hash, 16);
	} else {
		outFile.append((const char *)conv.data(), conv.size());
	}
	const std::string folder = dst.GetFilename();
	if (!SfoSetString(sfo, "SAVEDATA_DIRECTORY", folder) || !SfoSetInt(sfo, "PARENTAL_LEVEL", to == Region::US ? 9 : 7) ||
	    (mode > 0 && !SfoRehash(sfo, mode))) {
		*why = "the save's PARAM.SFO is not one this version knows";
		return false;
	}
	if (!File::CreateDir(dst)) {
		*why = "cannot create " + ShownPath(dst.ToString());
		return false;
	}
	std::vector<File::FileInfo> files;
	File::GetFilesInDir(src, &files);
	uint64_t mtime = 0;
	bool ok = true;
	for (const File::FileInfo &f : files) {
		if (f.isDirectory || endsWith(f.name, ".new"))
			continue;
		if (f.name == kDataFile)
			ok = ok && File::WriteDataToFile(false, outFile.data(), outFile.size(), dst / f.name);
		else if (f.name == "PARAM.SFO")
			ok = ok && File::WriteDataToFile(false, sfo.data(), sfo.size(), dst / f.name);
		else
			ok = ok && File::Copy(f.fullName, dst / f.name);
		if (!ok)
			break;
		File::ChangeMTime(dst / f.name, (time_t)f.mtime);
		mtime = std::max(mtime, f.mtime);
	}
	if (!ok) {
		*why = "cannot write " + ShownPath(dst.ToString());
		File::DeleteDirRecursively(dst);
		return false;
	}
	if (mtime)
		File::ChangeMTime(dst, (time_t)mtime);
	return true;
}

}  // namespace

namespace {

const char *Version(Region r) {
	return r == Region::US ? "US" : r == Region::EU ? "European" : "Japanese";
}

}  // namespace

// Player-facing text of a copy (translated by the launcher: MpoStrings rows keyed by the text).
std::string SaveCopyText(Region from, Region to, bool forImport) {
	if (forImport)
		return std::string("Portable Ops saves of the ") + Version(from) + " version are copied so that the " + Version(to) +
		       " version can import units (the originals stay)";
	return std::string("Saves of the ") + Version(from) + " version are copied for the " + Version(to) +
	       " version (the originals stay)";
}

std::vector<std::string> SaveCopyTexts() {
	std::vector<std::string> v;
	const Region rs[] = {Region::US, Region::EU, Region::JP};
	for (bool imp : {false, true})
		for (Region a : rs)
			for (Region b : rs)
				if (a != b)
					v.push_back(SaveCopyText(a, b, imp));
	v.push_back(kSaveCopyJapanWarning);
	v.push_back(kSaveCopyFailed);
	return v;
}

std::vector<SaveSlot> ListSaves(const std::string &saveDataDir, Game game) {
	std::vector<SaveSlot> out;
	std::vector<File::FileInfo> dirs;
	File::GetFilesInDir(Path(saveDataDir), &dirs);
	for (const File::FileInfo &d : dirs) {
		SaveSlot s;
		if (ReadSlot(d, &s) && s.game == game)
			out.push_back(s);
	}
	std::sort(out.begin(), out.end(), [](const SaveSlot &a, const SaveSlot &b) { return a.dir < b.dir; });
	return out;
}

namespace {

// Whether a save of game g made by the `from` version can be used by the `to` version as it is.
// MPO saves differ by region: the decoded data is 42,512 bytes for US and JP and 42,552 for EU
// (another format word, a tail of two CRC-32 the EU program checks, two EU-only fields). Measured
// on 04/11: the EU program shows "data corrupted" for a byte copy of a
// US save, and the MPO+ EU unit import refuses it. Such copies are converted (save_convert.h).
// MPO+ saves are byte-identical between US and EU.
bool SaveFormatsMatch(Game g, Region from, Region to) {
	return !(g == Game::MPO && from != to && (from == Region::EU || to == Region::EU));
}


}  // namespace

std::vector<SaveCopy> PlanSaveCopies(const Plan &plan, const std::string &saveDataDir) {
	std::vector<SaveCopy> out;
	// Targets: the program's own id, and for MPO+ the MPO id it imports units from (same region).
	std::vector<std::pair<Game, std::string>> targets = {{plan.program.game, plan.program.id}};
	if (plan.program.game == Game::MPOPlus)
		targets.push_back({Game::MPO, IdOf(Game::MPO, plan.program.region)});
	for (const auto &t : targets) {
		std::vector<SaveSlot> saves = ListSaves(saveDataDir, t.first);
		// Per save number: the program's own save, else the best other region's save: same
		// family first (US/EU together, JP apart: JP saves differ in a few bytes and may hold
		// roster entries other regions lack), then the newest. Saves of another format
		// (SaveFormatsMatch) are converted.
		bool progJP = plan.program.region == Region::JP;
		auto better = [&](const SaveSlot &a, const SaveSlot &b) {
			bool fa = (a.region == Region::JP) == progJP, fb = (b.region == Region::JP) == progJP;
			return fa != fb ? fa : a.mtime > b.mtime;
		};
		std::map<std::string, const SaveSlot *> own, newest;  // by save number
		for (const SaveSlot &s : saves) {
			if (s.discId == t.second) {
				own[s.number] = &s;
				continue;
			}
			if (!newest.count(s.number) || better(s, *newest[s.number]))
				newest[s.number] = &s;
		}
		for (const auto &n : newest) {
			if (own.count(n.first))
				continue;
			SaveCopy c;
			c.from = *n.second;
			c.toDir = t.second + n.first;
			c.convert = !SaveFormatsMatch(t.first, c.from.region, plan.program.region);
			c.toRegion = plan.program.region;
			c.detail = c.from.dir + " -> " + c.toDir + (t.first == plan.program.game ? "" : " (units imported by MPO+)") +
			           (c.convert ? ", converted" : "") + ", the original stays";
			c.crossJapan = (c.from.region == Region::JP) != (plan.program.region == Region::JP);
			if (c.crossJapan)
				c.detail += " (JP and US/EU saves differ slightly: check it loads)";
			c.note = SaveCopyText(c.from.region, plan.program.region, t.first != plan.program.game);
			out.push_back(c);
		}
	}
	return out;
}

int ApplySaveCopies(const std::vector<SaveCopy> &copies, const std::string &saveDataDir, std::string *error) {
	int done = 0;
	bool failed = false;
	for (const SaveCopy &c : copies) {
		Path dst = Path(saveDataDir) / c.toDir;
		if (File::Exists(dst))
			continue;  // never overwrite
		std::string err;
		const bool ok = c.convert ? ConvertMpoClassicDir(Path(saveDataDir) / c.from.dir, dst, c.from.region, c.toRegion, &err)
		                          : CopyDir(Path(saveDataDir) / c.from.dir, dst, &err);
		if (!ok) {
			// One save that cannot be copied or converted does not stop the others.
			clog("save %s failed: %s: %s", c.convert ? "conversion" : "copy", c.detail.c_str(), err.c_str());
			File::DeleteDirRecursively(dst);
			failed = true;
			continue;
		}
		clog("save %s: %s", c.convert ? "converted" : "copied", c.detail.c_str());
		done++;
	}
	if (failed) {
		if (error)
			*error = kSaveCopyFailed;
		return -1;
	}
	return done;
}

}  // namespace content
}  // namespace mpo
