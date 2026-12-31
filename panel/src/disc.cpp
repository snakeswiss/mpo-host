// SPDX-License-Identifier: GPL-2.0-or-later
// disc.h: ISO9660 and CSO (CISO v1) reading. The CSO blocks are raw deflate streams (stb_image's inflater).
#include "disc.h"
#include "platform.h"
#include <algorithm>
#include <cstring>

#include "stb_image.h"   // stbi_zlib_decode_noheader_buffer (implementation in stb_impl.cpp)

namespace disc {

static const GameIdInfo kIds[] = {
    {"ULUS10202", GAME_MPO, "US"}, {"ULES00645", GAME_MPO, "EU"}, {"ULJM05193", GAME_MPO, "JP"},
    {"ULUS10290", GAME_PLUS, "US"}, {"ULES01003", GAME_PLUS, "EU"}, {"ULJM05261", GAME_PLUS, "JP"},
};

const GameIdInfo* FindGameId(const std::string& id) {
    for (const auto& k : kIds) if (id == k.id) return &k;
    return nullptr;
}

static uint32_t Le32(const uint8_t* p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static uint16_t Le16(const uint8_t* p) { return (uint16_t)(p[0] | p[1] << 8); }
static std::string Lower(std::string s) { for (auto& c : s) c = (char)tolower((unsigned char)c); return s; }

std::string SfoString(const std::vector<uint8_t>& d, const char* key) {
    if (d.size() < 20 || memcmp(d.data(), "\0PSF", 4) != 0) return {};
    const uint32_t keys = Le32(&d[8]), data = Le32(&d[12]), n = Le32(&d[16]);
    for (uint32_t i = 0; i < n && 20 + 16 * (size_t)i + 16 <= d.size(); ++i) {
        const uint8_t* e = &d[20 + 16 * i];
        const uint32_t ko = keys + Le16(e), len = Le32(e + 4), off = data + Le32(e + 12);
        if (ko >= d.size()) continue;
        const char* k = (const char*)&d[ko];
        const size_t kmax = d.size() - ko;
        if (strnlen(k, kmax) == kmax || strcmp(k, key) != 0) continue;
        if (off >= d.size() || len > d.size() - off) return {};
        std::string v((const char*)&d[off], len);
        while (!v.empty() && v.back() == 0) v.pop_back();
        return v;
    }
    return {};
}

bool Image::Open(const std::string& path, std::string* err) {
    Close();
    f_ = plat::Open(path, "rb");
    if (!f_) { if (err) *err = "@d_err_open|" + path; return false; }
    uint8_t h[24] = {};
    if (fread(h, 1, sizeof h, f_) != sizeof h) { Close(); if (err) *err = "@d_err_small"; return false; }
    if (!memcmp(h, "CISO", 4)) {
        cso_ = true;
        const uint32_t headerSize = Le32(h + 4);
        size_ = (uint64_t)Le32(h + 8) | (uint64_t)Le32(h + 12) << 32;
        blockSize_ = Le32(h + 16);
        align_ = h[21];
        if (blockSize_ != 2048 || size_ == 0 || size_ > (8ull << 30) || h[20] > 1) { Close(); if (err) *err = "@d_err_cso"; return false; }
        const size_t blocks = (size_t)((size_ + blockSize_ - 1) / blockSize_);
        std::vector<uint8_t> idx((blocks + 1) * 4);
        plat::Seek(f_, headerSize >= 24 ? headerSize : 24, SEEK_SET);
        if (fread(idx.data(), 1, idx.size(), f_) != idx.size()) { Close(); if (err) *err = "@d_err_cso"; return false; }
        index_.resize(blocks + 1);
        for (size_t i = 0; i <= blocks; ++i) index_[i] = Le32(&idx[4 * i]);
    } else if (!memcmp(h, "ZISO", 4) || !memcmp(h, "DAX", 3)) {
        Close(); if (err) *err = "@d_err_format"; return false;
    } else {
        size_ = plat::FileSize(path);
    }
    uint8_t pvd[2048];
    if (!ReadAt(16 * 2048ull, pvd, sizeof pvd) || memcmp(pvd + 1, "CD001", 5) != 0) { Close(); if (err) *err = "@d_err_iso"; return false; }
    files_.clear();
    Walk(Le32(pvd + 156 + 2), Le32(pvd + 156 + 10), "", 0);
    std::vector<uint8_t> sfo;
    if (Read("PSP_GAME/PARAM.SFO", sfo, 1 << 16)) { discId_ = SfoString(sfo, "DISC_ID"); title_ = SfoString(sfo, "TITLE"); }
    if (discId_.empty()) { Close(); if (err) *err = "@d_err_notpsp"; return false; }
    return true;
}

void Image::Close() {
    if (f_) fclose(f_);
    f_ = nullptr;
    cso_ = false;
    size_ = 0;
    index_.clear();
    cachedBlock_ = 0xFFFFFFFF;
    cache_.clear();
    files_.clear();
    discId_.clear();
    title_.clear();
}

int Image::Game() const {
    const GameIdInfo* g = FindGameId(discId_);
    return g ? g->game : -1;
}

bool Image::ReadBlock(uint32_t block, std::vector<uint8_t>& out) {
    if (block + 1 >= index_.size()) return false;
    if (block == cachedBlock_) { out = cache_; return true; }
    const uint32_t a = index_[block], b = index_[block + 1];
    const bool stored = (a & 0x80000000u) != 0;
    const uint64_t pos = (uint64_t)(a & 0x7FFFFFFFu) << align_, end = (uint64_t)(b & 0x7FFFFFFFu) << align_;
    if (end < pos || end - pos > blockSize_ + 1024) return false;
    std::vector<uint8_t> raw((size_t)(end - pos));
    if (plat::Seek(f_, (int64_t)pos, SEEK_SET) != 0 || fread(raw.data(), 1, raw.size(), f_) != raw.size()) return false;
    out.assign(blockSize_, 0);
    if (stored) memcpy(out.data(), raw.data(), std::min<size_t>(raw.size(), blockSize_));
    else if (stbi_zlib_decode_noheader_buffer((char*)out.data(), (int)blockSize_, (const char*)raw.data(), (int)raw.size()) < 0) return false;
    cachedBlock_ = block;
    cache_ = out;
    return true;
}

bool Image::ReadAt(uint64_t at, uint8_t* dst, size_t n) {
    if (!f_ || at + n > size_) return false;
    if (!cso_) return plat::Seek(f_, (int64_t)at, SEEK_SET) == 0 && fread(dst, 1, n, f_) == n;
    std::vector<uint8_t> blk;
    while (n) {
        const uint32_t b = (uint32_t)(at / blockSize_);
        const size_t off = (size_t)(at % blockSize_), take = std::min(n, (size_t)blockSize_ - off);
        if (!ReadBlock(b, blk)) return false;
        memcpy(dst, blk.data() + off, take);
        dst += take; at += take; n -= take;
    }
    return true;
}

void Image::Walk(uint32_t lba, uint32_t size, const std::string& prefix, int depth) {
    if (depth > 12 || size == 0 || size > (4u << 20)) return;
    std::vector<uint8_t> d(size);
    if (!ReadAt((uint64_t)lba * 2048, d.data(), size)) return;
    size_t pos = 0;
    while (pos < size) {
        const uint8_t len = d[pos];
        if (len == 0) { pos = (pos / 2048 + 1) * 2048; continue; }     // records do not cross sectors
        if (pos + len > size || len < 34) break;
        const uint8_t* r = &d[pos];
        const uint32_t elba = Le32(r + 2), esize = Le32(r + 10);
        const uint8_t flags = r[25], nlen = r[32];
        pos += len;
        if (33 + (size_t)nlen > len) break;
        std::string name((const char*)r + 33, nlen);
        if (nlen == 1 && (name[0] == 0 || name[0] == 1)) continue;
        const size_t semi = name.find(';');
        if (semi != std::string::npos) name.resize(semi);
        const std::string full = prefix.empty() ? name : prefix + "/" + name;
        if (flags & 2) Walk(elba, esize, full, depth + 1);
        else files_[Lower(full)] = {elba, esize};
    }
}

bool Image::Exists(const std::string& path) const {
    std::string p = Lower(path);
    while (!p.empty() && p[0] == '/') p.erase(0, 1);
    return files_.count(p) > 0;
}

bool Image::Read(const std::string& path, std::vector<uint8_t>& out, size_t maxSize) {
    std::string p = Lower(path);
    while (!p.empty() && p[0] == '/') p.erase(0, 1);
    const auto it = files_.find(p);
    if (it == files_.end() || it->second.second > maxSize) return false;
    out.resize(it->second.second);
    return ReadAt((uint64_t)it->second.first * 2048, out.data(), out.size());
}

bool Image::ReadPart(const std::string& path, uint64_t offset, size_t n, std::vector<uint8_t>& out) {
    std::string p = Lower(path);
    while (!p.empty() && p[0] == '/') p.erase(0, 1);
    const auto it = files_.find(p);
    if (it == files_.end() || !n || n > (64u << 20) || offset + n > it->second.second) return false;
    out.resize(n);
    return ReadAt((uint64_t)it->second.first * 2048 + offset, out.data(), n);
}

}  // namespace disc
