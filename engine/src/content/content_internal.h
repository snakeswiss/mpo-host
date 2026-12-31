// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content module: shared declarations (ISO reader, game formats, overlay cache layout).
#pragma once
#include <cstdint>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include "mpo_content.h"

class BlockDevice;
class FileLoader;

namespace mpo {
namespace content {

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;

#ifdef MPO_PRODUCT
// Products write no line of this module, and no format string reaches the binary.
#define clog(...) ((void)0)
#else
void clog(const char *fmt, ...);
#endif

// A host path as log lines and messages show it: whole in test builds, the file name only in
// products (the user folder's path holds the account name).
inline std::string ShownPath(const std::string &path) {
#ifdef MPO_PRODUCT
	size_t slash = path.find_last_of("/\\");
	return slash == std::string::npos ? path : path.substr(slash + 1);
#else
	return path;
#endif
}

inline u32 rd32(const u8 *p) { return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24; }
inline void wr32(u8 *p, u32 v) { p[0] = (u8)v; p[1] = (u8)(v >> 8); p[2] = (u8)(v >> 16); p[3] = (u8)(v >> 24); }
inline void wr32be(u8 *p, u32 v) { p[3] = (u8)v; p[2] = (u8)(v >> 8); p[1] = (u8)(v >> 16); p[0] = (u8)(v >> 24); }

const u32 kSector = 2048;

// ---- disc access ----

// A file loader and its block device (ISO, CSO, CHD...). Open() owns both; Wrap() borrows a device.
struct DiscImage {
	FileLoader *loader = nullptr;
	BlockDevice *device = nullptr;
	bool owned = true;
	~DiscImage();
	bool Open(const std::string &path, std::string *error);
	void Wrap(BlockDevice *dev) { device = dev; owned = false; }
	bool ReadSectors(u32 lba, u32 count, u8 *out) const;
	u32 NumBlocks() const;
};

struct IsoEntry {
	std::string path;   // "PSP_GAME/USRDIR/slot.dat"
	u32 lba = 0;
	u32 size = 0;
	u32 recSector = 0;  // sector holding the directory record
	u32 recOffset = 0;  // offset of the record in that sector
};

class IsoReader {
public:
	explicit IsoReader(const DiscImage *disc) : disc_(disc) {}
	bool Load(std::string *error);
	const std::vector<IsoEntry> &Files() const { return files_; }
	const IsoEntry *Find(const std::string &path) const;
	// Directories ("" = root; record location = its record in the parent, root: PVD).
	const std::vector<IsoEntry> &Dirs() const { return dirs_; }
	const IsoEntry *FindDir(const std::string &path) const;
	bool Read(const IsoEntry &e, std::vector<u8> &out) const;
	u32 VolumeBlocks() const { return volumeBlocks_; }
	// Every sector that holds directory records, plus the primary volume descriptor (16).
	const std::vector<u32> &MetaSectors() const { return metaSectors_; }
	// md5 of the volume descriptor, the directory sectors and the volume size.
	void Fingerprint(u8 out[16]) const;

private:
	bool Walk(u32 lba, u32 size, const std::string &prefix, int depth, u32 recSector, u32 recOffset);
	const DiscImage *disc_;
	std::vector<IsoEntry> files_;
	std::vector<IsoEntry> dirs_;
	std::vector<u32> metaSectors_;
	u32 volumeBlocks_ = 0;
};

bool ReadParamSfoDiscId(const DiscImage &disc, std::string *id);
bool DiscIdInfo(const std::string &id, Game *game, Region *region);

// ---- game formats ----

bool Inflate(const u8 *src, size_t len, size_t expected, std::vector<u8> &out);
bool Deflate(const u8 *src, size_t len, int level, std::vector<u8> &out);

struct DarMember {
	std::string name;
	std::vector<u8> data;
};
bool DarParse(const u8 *d, size_t len, std::vector<DarMember> &out);
void DarBuild(const std::vector<DarMember> &members, std::vector<u8> &out);
bool ZarUnpack(const std::vector<u8> &zar, std::vector<u8> &dar);
bool ZarPack(const std::vector<u8> &dar, int level, std::vector<u8> &zar);
// First `want` bytes of a zlib stream (fewer when the stream is shorter).
bool InflateHead(const u8 *src, size_t len, size_t want, std::vector<u8> &out);
// Name and data of the first member of a (possibly truncated) DAR.
bool DarFirstMember(const std::vector<u8> &dar, std::string *name, std::vector<u8> *data);

// Slot page buffers declared by a stage's data.cnf: ".slot <name> <count> <total bytes>".
struct SlotPool {
	std::string name;
	u32 count = 0;
	u32 total = 0;
	u32 Per() const { return count ? total / count : 0; }   // bytes of one buffer
};
bool ParseSlotPools(const std::string &cnf, std::vector<SlotPool> &out);
// Raises the total of every pool listed in perBuffer (bytes of one buffer) when that is larger.
// Returns the number of lines changed.
int PatchSlotPools(std::string &cnf, const std::map<std::string, u32> &perBuffer);

// Sound pack bytes compared without the region build tag and the bank id.
bool SepSameCore(const std::vector<u8> &a, const std::vector<u8> &b);
// Bank id of a sound pack: "SP" + id at offset 0 and "EP" + id + 0 in the last 4 bytes of the
// declared size (u32 at 4). The id is region data (MPO+ segrp_<n>: US n - 16, JP n + 52; MPO
// streams JP = US + 3): the game finds banks by id, so a pack from the voice disc must carry the
// program disc's id, or it answers another bank's requests (measured: the player's hit grunt,
// bank 0x89 on US, played an enemy grunt from the JP pack whose own id is 0x89).
int SepId(const u8 *p, size_t len);             // -1 when not a pack
bool SepSetId(u8 *p, size_t len, int id);       // false when the layout is unexpected

// md5 of the video (0xE0) and audio (0xBD) payloads of a PSMF file.
bool PmfStreamHashes(const std::vector<u8> &pmf, u8 video[16], u8 audio[16]);

struct SlotMember {
	u32 key;      // type << 24 | strcode24
	u32 offset;   // in the page data
	u32 size;
	u32 flags;    // offset bits 30..31
};
struct SlotPage {
	u32 index = 0;
	u32 pos = 0;        // byte offset of the page in slot.dat (sector aligned)
	u32 next = 0;       // byte offset of the next page
	u32 dataPos = 0;    // byte offset of the page data
	u32 dataSize = 0;   // page header entry value
	std::vector<SlotMember> members;
	u32 Bytes() const { return next - pos; }
	u32 Key() const { return (Bytes() / kSector) << 20 | pos / kSector; }
};
// Total bytes of the page starting at p (needs its table sectors), 0 when invalid.
u32 SlotPageBytes(const u8 *p, size_t len);
// Parses one page; p holds the page bytes, pos is its offset in slot.dat.
bool SlotParsePage(const u8 *p, size_t len, u32 pos, u32 index, SlotPage &pg);
// Rebuilds a page (p = its bytes) with some members replaced (by key). Returns the page bytes
// (sector padded, never less data than before); empty when larger than maxBytes (0 = no limit).
std::vector<u8> SlotRebuildPage(const u8 *p, const SlotPage &page,
                                const std::map<u32, const std::vector<u8> *> &repl, u32 maxBytes);

// Replaces every GCX 32-bit value constant (tag 0x0A) equal to a key of `keys`. Returns the count.
int GcxPatchKeys(std::vector<u8> &gcx, const std::map<u32, u32> &keys);

// ---- overlay cache file ----
// Sector 0: header. Then the data area (sector aligned blobs), then the range table, the name
// table and a text report. A virtual sector without a range reads the base disc (below
// baseBlocks) or zeros. Written to <path>.tmp and renamed when complete.
const char kOverlayMagic[8] = {'M', 'P', 'O', 'O', 'V', 'L', '1', 0};
const u32 kOverlayVersion = 2;
const u32 kBuilderVersion = 9;   // bump when the build rules change (old caches are rebuilt)
enum OverlaySource : u32 { SrcBase = 0, SrcVoice = 1, SrcCache = 2 };

#pragma pack(push, 1)
struct OverlayHeader {
	char magic[8];
	u32 version;
	u32 builderVersion;
	char baseId[16];
	char voiceId[16];
	u8 baseFingerprint[16];
	u8 voiceFingerprint[16];
	u32 baseBlocks;
	u32 voiceBlocks;
	u32 totalBlocks;     // virtual disc size
	u32 numRanges;
	u64 dataOffset;      // file offset of the data area
	u64 tableOffset;     // file offset of the range table
	u32 namesBytes;      // name table size (NUL separated), after the ranges
	u32 reportBytes;     // report text size, after the names
	u64 fileBytes;
	u32 complete;        // 1 when fully written
	char extraId[16];    // disc the missing opening videos were copied from ("" = none)
	u8 hostHash[16];     // HostInputsHash of the host files and slot pages (zeros = none)
	u32 reserved[3];
};
struct OverlayRange {
	u32 virtStart;
	u32 count;
	u32 source;      // OverlaySource
	u32 nameOffset;  // into the name table, 0xFFFFFFFF = none
	u64 srcOffset;   // sector (base, voice) or byte offset in the data area (cache)
};
#pragma pack(pop)
static_assert(sizeof(OverlayHeader) == 176, "header layout (tools/re/ovlcheck.py HDR)");
static_assert(sizeof(OverlayRange) == 24, "range layout");

struct OverlayReport {
	int wholeFiles = 0;          // files served from the voice disc
	int stageMembers = 0;        // sound packs swapped inside stage archives
	int stagesRebuilt = 0;
	int slotPagesInPlace = 0;
	int slotPagesRelocated = 0;
	int slotPagesKept = 0;       // could not be swapped (key also used by the main module)
	int slotPacks = 0;           // sound packs swapped in slot.dat (in place or relocated)
	int gcxKeysPatched = 0;
	int sizesPatched = 0;        // stream sizes in scripts set to the voice disc file's size
	int poolsRaised = 0;         // data.cnf ".slot" lines raised to the voice disc's buffer size
	int streamIdsSet = 0;        // whole sound streams served with the program's bank id
	int slotPacksIdKept = 0;     // slot packs left as they were: bank id not found
	int filesAdded = 0;          // files the program disc lacks (MPO EU opening videos)
	int hostAdded = 0;           // host files added / replacing a disc file / slot pages appended
	int hostReplaced = 0;
	int hostSlotPages = 0;
	std::vector<std::string> kept;   // members left from the program disc, with the reason
};

struct BuildInputs {
	std::string basePath;
	std::string voicePath;   // empty: no voice change
	std::string extraPath;   // empty: no disc to copy missing videos from
	std::string outPath;
	std::vector<HostFile> hostFiles;
	std::vector<std::string> hostSlotPages;
	std::string region;      // "us", "eu", "jp": member choice in stage folders
};
bool BuildOverlayFile(const BuildInputs &in, const ProgressFn &progress, OverlayReport *report, std::string *error);
// md5 of the host inputs (disc path, host path, size, mtime of each file, folders listed);
// zeros when there are none.
void HostInputsHash(const std::vector<HostFile> &files, const std::vector<std::string> &pages, u8 out[16]);
// "PSP_GAME/USRDIR/x" form: '/' separators, no leading slash, no "disc0:".
std::string NormalizeDiscPath(const std::string &p);
// Stage archive (_zar) from a SaveMGO stage folder for a region suffix ("us", "eu", "jp").
bool PackStageFolder(const std::string &folder, const std::string &region, std::vector<u8> &zar,
                     std::vector<std::string> *members, std::string *error);
// Program discs that lack files their scripts open (the ULES00645 dump has only the French
// opening videos): names relative to the disc root.
std::vector<std::string> MissingOpeningVideos(const IsoReader &iso);
// Reads and checks a cache against the two discs (ids, fingerprints, block counts, version).
struct OverlayFile {
	OverlayHeader header{};
	std::vector<OverlayRange> ranges;
	std::string names;
	std::string report;
};
bool ReadOverlayFile(const std::string &cachePath, OverlayFile *out, std::string *why);
bool CheckOverlayFile(const OverlayFile &f, const DiscImage &base, const DiscImage *voice, std::string *why);

// Language index hooks (EU builds), lang.cpp.
// Player-facing save copy note (saves.cpp) and every variant of it.
std::string SaveCopyText(Region from, Region to, bool forImport);
std::vector<std::string> SaveCopyTexts();

void RegisterLanguageHooks(const std::string &discId, int wantIndex);
void NotifyLanguageChanged(int index);

}  // namespace content
}  // namespace mpo
