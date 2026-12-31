// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: text and voice language combinations (program choice, voice overlay, language index).
// Design and evidence
#pragma once
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

namespace mpo {
namespace content {

enum class Game { MPO, MPOPlus };
enum class Region { US, EU, JP };
enum class Lang { EN, FR, DE, IT, ES, JA };

const char *LangCode(Lang l);                 // "en", "fr", "de", "it", "es", "ja"
bool ParseLang(const std::string &s, Lang *out);  // codes, English or native names

struct Disc {
	std::string path;   // ISO or CSO
	std::string id;     // "ULES01003"
	Game game = Game::MPO;
	Region region = Region::US;
};

// Identifies disc images by PARAM.SFO DISC_ID. Unknown files are skipped.
std::vector<Disc> ScanDiscs(const std::vector<std::string> &paths);
// Every *.iso / *.cso in a directory (not recursive).
std::vector<Disc> ScanDirectory(const std::string &dir);
bool IdentifyDisc(const std::string &path, Disc *out);

// A file from the PC placed in the program disc image (added, or replacing the disc's file).
// stageFolder: hostPath is a SaveMGO custom stage folder (cache.dar, data.cnf, minifont.fcx_us,
// scenerio.gcx_us, <module>.rlc_us, ...) packed into a stage archive (_zar) with the members of
// the program disc's region (suffix _us / _eu / _jp removed; unsuffixed files for all regions).
struct HostFile {
	std::string discPath;   // "PSP_GAME/USRDIR/stage/n24kai/_zar" (folders are created)
	std::string hostPath;
	bool stageFolder = false;
};

struct Plan {
	bool ok = false;
	std::string error;
	Disc program;            // the disc to boot
	bool overlay = false;    // the program disc is used through an overlay cache
	bool voice = false;      // voices come from voiceDisc
	Disc voiceDisc;
	bool repair = false;     // the program disc lacks files its scripts open (ULES00645 dumps
	                         // with only the French opening videos): the overlay adds them
	Disc extraDisc;          // where the added English videos are copied from (US disc), may be empty
	std::string cachePath;   // overlay cache file (when overlay)
	std::vector<HostFile> hostFiles;          // see AddHostFiles
	std::vector<std::string> hostSlotPages;   // host files in slot.dat page format, appended
	int pspLanguage = 1;     // value for the PSP system language parameter (g_Config.iLanguage)
	int langIndex = -1;      // EU builds: game language index 0 EN 1 FR 2 DE 3 IT 4 ES; -1 = fixed by the build
	std::vector<std::string> notes;    // for the player: short English sentences without disc ids or
	                                   // paths, translated by the launcher (keys: PlayerTexts())
	std::vector<std::string> details;  // the same facts for logs (disc ids, file names), never shown
};

// Every text this module gives the player (plan notes and errors, preparation progress and
// errors, save copy notes): the launcher's string tables need a row for each.
std::vector<std::string> PlayerTexts();

// Text language selects the program (EU for EN/FR/DE/IT/ES, JP for JA; EN falls back to US when
// no EU disc is found, or uses US first with preferUSForEnglish). Voice language selects the
// overlay source (JP disc for JA voices, US then EU disc for EN voices).
Plan ChoosePlan(Game game, Lang text, Lang voice, const std::vector<Disc> &found,
                const std::string &overlayDir, bool preferUSForEnglish = false);

// Host files: adds files from the PC to the program disc image (custom stage folders, extra
// slot.dat pages). Sets plan.overlay and the cache path (<prog>_<voice|fix|base>.bin); the cache
// is rebuilt when a host file changes (size or time). Call before OverlayCacheValid/BuildOverlay.
void AddHostFiles(Plan &plan, const std::vector<HostFile> &files, const std::vector<std::string> &slotPages,
                  const std::string &overlayDir);
// Every file under hostDir as discDir/<relative path> (e.g. <user>/savempo/files/stage ->
// PSP_GAME/USRDIR/stage).
std::vector<HostFile> HostFilesFromFolder(const std::string &hostDir, const std::string &discDir);
// The SaveMGO update folder (<user>/savempo/files, read by the custom maps' part):
// every stage/<name>/ folder becomes PSP_GAME/USRDIR/stage/<name>/_zar and every slot/<n>_<region>
// page of the program's region is appended to slot.dat (keys: HostSlotKeys).
void AddSaveMgoFiles(Plan &plan, const std::string &filesRoot, const std::string &overlayDir);
// slot.dat keys (size_in_sectors << 20 | sector) of plan.hostSlotPages after the build, same
// order; 0 for a page that was not added. Empty when the cache cannot be read.
std::vector<uint32_t> HostSlotKeys(const Plan &plan);

// Overlay cache: built once per (program disc, voice disc); later boots only map sectors.
typedef std::function<void(float progress, const std::string &what)> ProgressFn;
bool OverlayCacheValid(const Plan &plan, std::string *why = nullptr);
bool BuildOverlay(const Plan &plan, const ProgressFn &progress, std::string *error);

// Makes the plan active for the next boot: the program disc's block device gets the overlay,
// and the EU language index hooks are registered. Call before booting plan.program.path.
// The caller also sets g_Config.iLanguage = plan.pspLanguage.
void Activate(const Plan &plan);
void Deactivate();
const Plan *ActivePlan();

// Registers the function called (on the emulator thread) when the player changes the language
// in the game's options (EU builds, --cpu=recomp). The frontend stores it (Lang in mpo.ini) and
// uses it for the next ChoosePlan. SetLanguageChangedCallback is the same function.
void OnLanguageChanged(std::function<void(Lang)> cb);
void SetLanguageChangedCallback(std::function<void(Lang)> cb);

// Live text language of the running EU program (0 EN 1 FR 2 DE 3 IT 4 ES), for the pause menu:
// -1 when the running program has no live switch (US / JP programs, or no recompiled code).
int LiveLanguageIndex();
// Sets it: from the next logic tick the game uses this index, as after its own OPTIONS >
// LANGUAGE (the change callback above reports it). False when there is no live switch.
bool SetWantedLanguageIndex(int index);

// ---- disc and overlay checks ----
// While an object lives, block devices made on this thread (ConstructBlockDevice) read the disc
// image as it is on disk, without the overlay: the disc check must hash the raw image, else a
// language overlay or the MPO EU repair reads as a modified disc.
class RawDiscScope {
public:
	RawDiscScope();
	~RawDiscScope();
	RawDiscScope(const RawDiscScope &) = delete;
	RawDiscScope &operator=(const RawDiscScope &) = delete;
};
// SHA-256 (64 hex digits) of what the plan's overlay cache makes the game read on top of the
// discs: the header fields that define it, the range table and the data area (log names and
// report excluded). The same discs, extra disc and builder version give the same digest, so a
// release can list the valid ones; an edited cache gives another. False when the cache cannot be
// read (why set).
bool OverlayDigest(const Plan &plan, std::string *hex, std::string *why = nullptr);

// ---- saves across regions ----
// A program disc reads saves under its own disc id only (PSP/SAVEDATA/<id><nnn>), so with the EU
// program for English text a player's US saves are invisible. PlanSaveCopies lists the copies
// the plan needs: for each save number the program's id lacks, the newest save of the same
// game under another region's id; for an MPO+ program also the MPO saves it imports units from
// (MPO id of the program's region). MPO saves of the European version have another format: an
// MPO copy between EU and US or JP is converted (save_convert.h). ApplySaveCopies copies byte for
// byte with the file times (the savedata key is the same in all regions), or converts, and never
// overwrites or deletes: the original stays, an existing save under the target id is never touched.
struct SaveSlot {
	std::string dir;      // "ULUS10290001"
	std::string discId;   // "ULUS10290"
	std::string number;   // "001"
	Game game = Game::MPO;
	Region region = Region::US;
	std::string title;    // SAVEDATA_TITLE (player name)
	std::string detail;   // SAVEDATA_DETAIL
	uint64_t mtime = 0;   // time of the last save (newest file)
};
struct SaveCopy {
	SaveSlot from;
	std::string toDir;    // "ULES01003001"
	std::string note;     // for the player (translate with the launcher's strings): "Saves of the US
	                      // version are copied for the European version (the originals stay)"
	bool crossJapan = false;  // JP <-> US/EU copy: also show kSaveCopyJapanWarning
	bool convert = false;     // MPO save between EU and US / JP: converted for toRegion
	Region toRegion = Region::US;
	std::string detail;   // for logs: "ULUS10290001 -> ULES01003001, the original stays"
};
const char *const kSaveCopyJapanWarning = "Japanese saves differ slightly from the others: check that the copy loads";
const char *const kSaveCopyFailed = "A save could not be copied (nothing was changed)";
std::vector<SaveSlot> ListSaves(const std::string &saveDataDir, Game game);
std::vector<SaveCopy> PlanSaveCopies(const Plan &plan, const std::string &saveDataDir);
// Returns the number of folders copied or converted, -1 when one of them failed (error =
// kSaveCopyFailed, the reason is logged, the others are still made; nothing existing is changed).
int ApplySaveCopies(const std::vector<SaveCopy> &copies, const std::string &saveDataDir, std::string *error);

// Headless and development: MPO_TEXT_LANG, MPO_VOICE_LANG (en, fr, de, it, es, ja),
// MPO_DISC_DIR (default: the booted disc's folder), MPO_OVERLAY_DIR (default
// <memstick>/MPO/overlay), MPO_HOST_FILES (a SaveMGO files folder for AddSaveMgoFiles),
// MPO_SAVE_COPY=1 (PlanSaveCopies + ApplySaveCopies on <memstick>/PSP/SAVEDATA at boot). Read when the boot disc is opened if Activate() was not called.
void ConfigureFromEnvironment(const std::string &bootPath);

}  // namespace content
}  // namespace mpo
