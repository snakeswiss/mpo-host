// The owner's own PSP disc image (ISO or CSO), read in place: no file of the game is shipped with the
// program, and nothing is extracted but the few menu files assets.cpp needs (the project's notes).
// ISO9660; CSO = CISO v1 (index of blocks, each raw deflate or stored).
#pragma once
#include "config.h"
#include <cstdint>
#include <cstdio>
#include <map>
#include <string>
#include <vector>

namespace disc {

struct GameIdInfo { const char* id; int game; const char* region; };
// the six discs (MPO: ULUS10202, ULES00645, ULJM05193; MPO+: ULUS10290, ULES01003, ULJM05261)
const GameIdInfo* FindGameId(const std::string& discId);

class Image {
public:
    ~Image() { Close(); }
    // opens an ISO or a CSO; err: "@key|arg" (i18n) when it fails
    bool Open(const std::string& path, std::string* err);
    void Close();
    bool IsOpen() const { return f_ != nullptr; }
    bool IsCso() const { return cso_; }
    uint64_t Size() const { return size_; }                  // the image's bytes (a CSO: the disc's, uncompressed)
    // a file of the disc ("PSP_GAME/USRDIR/stage/ntmenu2/_zar", any case); false when missing or larger than maxSize
    bool Read(const std::string& path, std::vector<uint8_t>& out, size_t maxSize = 256u << 20);
    // a part of a file (slot.dat's pages); false past its end
    bool ReadPart(const std::string& path, uint64_t offset, size_t n, std::vector<uint8_t>& out);
    bool Exists(const std::string& path) const;
    std::string DiscId() const { return discId_; }          // PARAM.SFO DISC_ID ("" when not a PSP disc)
    std::string Title() const { return title_; }            // PARAM.SFO TITLE
    int Game() const;                                        // GAME_MPO, GAME_PLUS, -1 another disc
    bool ReadAt(uint64_t at, uint8_t* dst, size_t n);        // the disc's bytes (a CSO block by block)

private:
    bool ReadBlock(uint32_t block, std::vector<uint8_t>& out);
    void Walk(uint32_t lba, uint32_t size, const std::string& prefix, int depth);
    FILE* f_ = nullptr;
    bool cso_ = false;
    uint64_t size_ = 0;
    uint32_t blockSize_ = 2048, align_ = 0;
    std::vector<uint32_t> index_;                            // CSO: block offsets (bit 31: stored)
    uint32_t cachedBlock_ = 0xFFFFFFFF;
    std::vector<uint8_t> cache_;
    std::map<std::string, std::pair<uint32_t, uint32_t>> files_;   // lower-case path -> (lba, size)
    std::string discId_, title_;
};

// PARAM.SFO: the value of a text key ("" when missing)
std::string SfoString(const std::vector<uint8_t>& sfo, const char* key);

}  // namespace disc
