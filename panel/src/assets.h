// The menu art, the menu sounds and the menu text of the games, taken at run time from the owner's own disc
// image into the program's cache (<config>/cache/<DISC_ID>/), as the PC program's HD builders do: nothing of the games
// is in the program, its package or the repository. Until a disc is given (or when a file is not found) the
// program draws its own imitation of the style (ui.cpp) and plays its own synthesised clicks (sound.cpp).
//
// What is taken (formats: the project's notes, the menu art and the sounds):
//   stage/briefing/_zar -> cache.qar -> lay_slashbg_0.txp #0 (weapons pattern), #1 (FOX HOUND emblem),
//                                       lay_multiindex_0.txp #3 (hatch bar): the ntmenu panel's art, as the PC program's
//                                       online gate screen draws it
//   stage/ntmenu2/_zar  -> cache.qar -> every TXP texture (the online menus' own art, for later use) and the
//                                       font sheets among them; minifont.fcx -> the menu strings (rule and map names)
//   stage/r_main01/_zar -> nested DARs -> the resident system sound pack (SEP, known by its SHA-256) -> the five
//                                       menu sounds rendered as the game's driver plays them (cursor, confirm,
//                                       back, tab, error), WAV files
#pragma once
#include "config.h"
#include <atomic>
#include <cstdint>
#include <functional>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

namespace assets {

struct Rgba {                                 // a picture, R in the low byte (the PSP CLUT's ABGR8888 order)
    int w = 0, h = 0;
    std::vector<uint32_t> px;
    bool Empty() const { return px.empty(); }
};

// ---- decoders (pure: unit-tested on loose files with `MPO-Host --probe <file>`) --------------------------
std::string Sha256Hex(const uint8_t* p, size_t n);
bool InflateZlib(const uint8_t* p, size_t n, std::vector<uint8_t>& out, size_t expected = 0);   // zlib stream
// _zar (u32 size + zlib) -> DAR; a plain DAR is returned as it is
bool ZarToDar(const std::vector<uint8_t>& zar, std::vector<uint8_t>& dar);
struct Member { std::string name; size_t offset = 0, size = 0; };
bool DarMembers(const uint8_t* d, size_t n, std::vector<Member>& out);    // DAR: u32 count, name NUL, align 4, u32 size, align 16
bool DarMember(const std::vector<uint8_t>& dar, const std::string& name, std::vector<uint8_t>& out);
bool QarBlocks(const std::vector<uint8_t>& qar, std::vector<Member>& out); // cache.qar: TXP blocks + tail directory
bool QarBlock(const std::vector<uint8_t>& qar, const std::string& name, std::vector<uint8_t>& out);
int TxpCount(const std::vector<uint8_t>& txp);
bool DecodeTxp(const std::vector<uint8_t>& txp, int index, Rgba& out);     // CLUT4 / CLUT8, zlib or not, PSP swizzle
// GCX string table of a stage minifont.fcx (the project's PC program)
bool FcxStrings(const std::vector<uint8_t>& fcx, std::vector<std::string>& out);
// SEP sound pack: its sample table (u32 offsets from the sample data; a sample: u32 bytes, u32, PSP ADPCM blocks)
int SepSampleCount(const std::vector<uint8_t>& sep);
bool SepSample(const std::vector<uint8_t>& sep, int index, const uint8_t** data, uint32_t* bytes);
std::vector<int16_t> DecodeVag(const uint8_t* data, size_t size, bool loop, size_t maxSamples);
// slot.dat members (the project's PC program): type = key >> 24 (0x14 txp, 0x37 sep)
struct SlotMember { int page = 0; uint32_t key = 0; size_t offset = 0, size = 0; };
bool SlotMembers(const std::vector<uint8_t>& slot, std::vector<SlotMember>& out);

// ---- the menu sounds --------------------------------------------------------------------------------------
enum MenuSound { MS_CURSOR, MS_CONFIRM, MS_BACK, MS_TAB, MS_ERROR, MS_COUNT };
extern const char* const kMenuSoundFiles[MS_COUNT];     // "cursor.wav" ...
// the system sound pack among the members of a stage archive (zlib DAR with nested DARs), by its SHA-256
bool FindMenuSoundPack(const std::vector<uint8_t>& dar, std::vector<uint8_t>& pack, std::string& hash);
bool KnownPackHash(const std::string& hex);
// the five sounds, mono 16-bit 44100 Hz, as the game's sound driver plays them 
bool RenderMenuSounds(const std::vector<uint8_t>& pack, std::vector<int16_t> out[MS_COUNT]);
// a note of a SEP sample played with an envelope, the way RenderMenuSounds plays one (the slot.dat proof)
std::vector<int16_t> PlaySample(const std::vector<uint8_t>& sep, int index, int pitch, uint32_t adsr1, uint32_t adsr2, int keyMs);
std::vector<uint8_t> WavMono(const std::vector<int16_t>& pcm, int rate);
std::vector<uint8_t> WavStereo48k(const std::vector<int16_t>& mono, int rate, float gain);   // for plat::SoundPlay
bool ReadWavMono(const std::string& path, std::vector<int16_t>& pcm, int& rate);

// ---- files ----------------------------------------------------------------------------------------------
bool WritePng(const std::string& path, const Rgba& img);
bool ReadPng(const std::string& path, Rgba& img);
bool WriteFile(const std::string& path, const void* data, size_t n);
bool ReadFile(const std::string& path, std::vector<uint8_t>& out, size_t maxSize = 512u << 20);

// ---- the extraction: a disc image -> the cache ------------------------------------------------------------
struct Extracted {
    bool ok = false;
    std::string discId, title, folder, error;    // error: "@key|arg"
    int game = -1;
    int art = 0, textures = 0, fonts = 0, sounds = 0, strings = 0;   // what was written
    int faces = 0, gear = 0;                      // the doll editor's portraits (-1: a cache made before it), weapon and item
                                                  // pictures (dollart.h)
    std::vector<std::string> notes;               // "@key|arg" lines (what was found, what was not)
};
// progress(fraction, "@key|arg"); cancel stops between steps
Extracted Extract(const std::string& image, const std::string& cacheDir, const std::function<void(float, const std::string&)>& progress,
                  const std::atomic<bool>* cancel);
// a cache folder written before (its manifest): the disc's id, title, game ("" none)
bool ReadManifest(const std::string& folder, Extracted& out);

// ---- the art and sounds the program uses, per game -----------------------------------------------------------
enum ArtId { ART_PATTERN, ART_EMBLEM, ART_HATCH, ART_COUNT };
extern const char* const kArtFiles[ART_COUNT];   // the cache's PNG names
struct GameAssets {
    std::string discId, folder;
    Rgba art[ART_COUNT];
    Rgba font;                                    // the menus' bold capitals sheet (fonts/menu_font.png), empty: none
    bool sounds = false;
    std::vector<std::string> soldierNames;        // the European MPO+ disc's: the kinds of soldier in its five languages (doll::kDiscSoldierNames each)
    std::vector<std::string> perkNames;           // the same disc's names of the soldier skills (perks), kDiscPerkNames in each of the five languages
    std::vector<std::string> mapNames;            // the disc's map list names (minifont.fcx 0x2B4.., "" not read)
};

// the background job of the OPTIONS page and of the start: one disc at a time
class Store {
public:
    ~Store();
    void Start(int game, const std::string& image, const std::string& cacheDir);   // extracts (or finds the cache) in the background
    void Cancel() { cancel_ = true; }
    bool Busy() const { return busy_; }
    float Progress() const { return progress_; }
    std::string Step() const;                     // "@key|arg" of the step running
    int BusyGame() const { return busyGame_; }
    // the last result for a game, and its assets (loaded from the cache); gen changes at each new result
    Extracted Result(int game) const;
    GameAssets Assets(int game) const;           // a copy, taken under the lock
    unsigned Gen() const { return gen_; }
    // the cache of a disc already extracted (at start): by the image's id, or by the game alone when the owner has moved the image away
    bool LoadCached(int game, const std::string& image, const std::string& cacheDir);
    // a cache folder written before, without its disc (the screenshots: MPO-Host --shots ... --disc-cache <folder>)
    bool LoadFolder(const std::string& folder);

private:
    void Run(int game, std::string image, std::string cacheDir);
    mutable std::mutex mu_;
    std::thread th_;
    std::atomic<bool> busy_{false}, cancel_{false};
    std::atomic<float> progress_{0};
    std::atomic<unsigned> gen_{0};
    std::atomic<int> busyGame_{-1};
    std::string step_;
    Extracted result_[GAME_COUNT];
    GameAssets assets_[GAME_COUNT];
};
Store& Get();
// the cache folder a disc image's extraction goes to ("" when the image cannot be read)
std::string CacheFolderFor(const std::string& cacheDir, const std::string& discId);
bool LoadAssets(const std::string& folder, GameAssets& out);

}  // namespace assets
