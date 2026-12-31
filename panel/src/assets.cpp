// SPDX-License-Identifier: GPL-2.0-or-later
// assets.h. The TXP, DAR and QAR decoders are the project's own; the menu
// sound pack search, the PSP ADPCM decoder and the envelope too (the last two
// after PPSSPP's Core/HW/SasAudio.cpp), all GPL-2.0-or-later, (c) 2026- SaveMGO. Only hashes, sample indices and
// note values are in this file: no audio or picture bytes of the games.
#include "assets.h"
#include "rules.h"
#include "dollart.h"
#include "disc.h"
#include "platform.h"
#include <openssl/evp.h>
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>

#include "stb_image.h"
#include "stb_image_write.h"

namespace assets {

// ---- small helpers ---------------------------------------------------------------------------------------
static uint32_t U32(const uint8_t* d, size_t n, size_t at) {
    if (at + 4 > n) return 0xFFFFFFFFu;
    return (uint32_t)d[at] | (uint32_t)d[at + 1] << 8 | (uint32_t)d[at + 2] << 16 | (uint32_t)d[at + 3] << 24;
}
static uint32_t U32(const std::vector<uint8_t>& d, size_t at) { return U32(d.data(), d.size(), at); }

std::string Sha256Hex(const uint8_t* p, size_t n) {
    unsigned char md[EVP_MAX_MD_SIZE];
    unsigned int len = 0;
    if (EVP_Digest(p, n, md, &len, EVP_sha256(), nullptr) != 1) return {};
    static const char* hx = "0123456789abcdef";
    std::string s;
    for (unsigned i = 0; i < len; ++i) { s += hx[md[i] >> 4]; s += hx[md[i] & 15]; }
    return s;
}

bool InflateZlib(const uint8_t* p, size_t n, std::vector<uint8_t>& out, size_t expected) {
    if (n < 2 || n > (512u << 20)) return false;
    if (expected) {
        if (expected > (256u << 20)) return false;
        out.assign(expected, 0);
        const int got = stbi_zlib_decode_buffer((char*)out.data(), (int)expected, (const char*)p, (int)n);
        if (got != (int)expected) { out.clear(); return false; }
        return true;
    }
    int len = 0;
    char* r = stbi_zlib_decode_malloc_guesssize_headerflag((const char*)p, (int)n, 1 << 16, &len, 1);
    if (!r) return false;
    out.assign((uint8_t*)r, (uint8_t*)r + len);
    free(r);
    return true;
}

bool ZarToDar(const std::vector<uint8_t>& zar, std::vector<uint8_t>& dar) {
    if (zar.size() > 6 && zar[4] == 0x78) {   // u32 size + zlib (0x78: the zlib header's first byte)
        const uint32_t size = U32(zar, 0);
        if (size == 0 || size > (256u << 20)) return false;
        return InflateZlib(zar.data() + 4, zar.size() - 4, dar, size);
    }
    dar = zar;
    return true;
}

bool DarMembers(const uint8_t* d, size_t len, std::vector<Member>& out) {
    out.clear();
    const uint32_t count = U32(d, len, 0);
    if (count == 0 || count > 8192) return false;
    size_t pos = 4;
    for (uint32_t i = 0; i < count; ++i) {
        if (pos >= len) return false;
        const uint8_t* end = (const uint8_t*)memchr(d + pos, 0, std::min<size_t>(len - pos, 256));
        if (!end) return false;
        Member m;
        m.name.assign((const char*)d + pos, (size_t)(end - (d + pos)));
        pos = ((size_t)(end - d) + 1 + 3) & ~(size_t)3;
        const uint32_t size = U32(d, len, pos);
        if (size == 0xFFFFFFFFu) return false;
        pos = (pos + 4 + 15) & ~(size_t)15;
        if (size > len || pos + size > len) return false;
        m.offset = pos;
        m.size = size;
        out.push_back(m);
        pos += size + 1;
    }
    return true;
}

bool DarMember(const std::vector<uint8_t>& dar, const std::string& name, std::vector<uint8_t>& out) {
    std::vector<Member> ms;
    if (!DarMembers(dar.data(), dar.size(), ms)) return false;
    for (const Member& m : ms)
        if (m.name == name) { out.assign(dar.begin() + m.offset, dar.begin() + m.offset + m.size); return true; }
    return false;
}

bool QarBlocks(const std::vector<uint8_t>& q, std::vector<Member>& out) {
    out.clear();
    if (q.size() < 8) return false;
    const uint32_t dir = U32(q, q.size() - 4);
    const uint32_t count = U32(q, dir);
    if (count == 0xFFFFFFFFu || count > 16384 || dir + 4 + 8ull * count > q.size()) return false;
    size_t namePos = dir + 4 + 8 * (size_t)count, off = 0;
    for (uint32_t i = 0; i < count; ++i) {
        const uint32_t size = U32(q, dir + 4 + 8 * (size_t)i + 4);
        const size_t end = std::find(q.begin() + std::min(namePos, q.size()), q.end(), 0) - q.begin();
        if (end >= q.size()) return false;
        Member m;
        m.name.assign((const char*)q.data() + namePos, end - namePos);
        namePos = end + 1;
        if (off + size > q.size()) return false;
        m.offset = off;
        m.size = size;
        out.push_back(m);
        off = (off + size + 0x7F) & ~(size_t)0x7F;
    }
    return true;
}

bool QarBlock(const std::vector<uint8_t>& q, const std::string& name, std::vector<uint8_t>& out) {
    std::vector<Member> bs;
    if (!QarBlocks(q, bs)) return false;
    for (const Member& b : bs)
        if (b.name == name) { out.assign(q.begin() + b.offset, q.begin() + b.offset + b.size); return true; }
    return false;
}

int TxpCount(const std::vector<uint8_t>& t) {
    const uint32_t n = U32(t, 8);
    return n == 0xFFFFFFFFu || n > 4096 ? 0 : (int)n;
}

bool DecodeTxp(const std::vector<uint8_t>& t, int index, Rgba& out) {
    const uint32_t ntex = U32(t, 8), table = U32(t, 12);
    if (ntex == 0xFFFFFFFFu || index < 0 || (uint32_t)index >= ntex || table == 0xFFFFFFFFu) return false;
    const size_t ent = table + 16 * (size_t)index;
    const uint32_t dims = U32(t, ent), fmtWord = U32(t, ent + 4), dataOff = U32(t, ent + 8), clutOff = U32(t, ent + 12);
    if (dims == 0xFFFFFFFFu || clutOff == 0xFFFFFFFFu) return false;
    const int w = dims & 0xFFF, h = (dims >> 16) & 0xFFF, fmt = fmtWord & 0xF;
    if ((fmt != 4 && fmt != 5) || w == 0 || h == 0 || dataOff >= clutOff || clutOff > t.size()) return false;
    const int ncol = fmt == 4 ? 16 : 256;
    if (clutOff + 4 * (size_t)ncol > t.size()) return false;
    std::vector<uint8_t> pixels;
    if (fmtWord & 0x20000) {                                   // zlib: u32 size + stream
        const uint32_t n = U32(t, dataOff);
        if (n == 0xFFFFFFFFu || dataOff + 4 + (size_t)n > t.size()) return false;
        if (!InflateZlib(t.data() + dataOff + 4, n, pixels)) return false;
    } else {
        pixels.assign(t.begin() + dataOff, t.begin() + clutOff);
    }
    const int bpp = fmt == 4 ? 4 : 8;
    const int unit = 128 / bpp;                                // rows are stored at the width rounded to 16 bytes
    const int bufw = (w + unit - 1) / unit * unit;
    const size_t rowBytes = (size_t)bufw * bpp / 8;
    const size_t rows = pixels.size() / rowBytes;
    if (rows == 0) return false;
    // PSP swizzle: 16 bytes x 8 rows blocks, stored block row by block row
    const size_t paddedRows = (rows + 7) / 8 * 8;
    std::vector<uint8_t> lin(rowBytes * paddedRows, 0);
    const size_t blocksPerRow = rowBytes / 16;
    size_t pos = 0;
    for (size_t by = 0; by < paddedRows; by += 8)
        for (size_t bx = 0; bx < blocksPerRow; ++bx)
            for (size_t r = 0; r < 8; ++r) {
                if (pos + 16 <= pixels.size()) memcpy(&lin[(by + r) * rowBytes + bx * 16], &pixels[pos], 16);
                pos += 16;
            }
    const uint8_t* clut = t.data() + clutOff;
    const int outH = std::min<int>(h, (int)rows);
    out.w = w;
    out.h = outH;
    out.px.assign((size_t)w * outH, 0);
    for (int y = 0; y < outH; ++y)
        for (int x = 0; x < w; ++x) {
            int idx;
            if (fmt == 4) { const uint8_t b = lin[y * rowBytes + x / 2]; idx = (x & 1) ? (b >> 4) : (b & 0xF); }
            else idx = lin[y * rowBytes + x];
            uint32_t c;
            memcpy(&c, clut + 4 * idx, 4);
            out.px[(size_t)y * w + x] = c;
        }
    return true;
}

bool FcxStrings(const std::vector<uint8_t>& d, std::vector<std::string>& out) {
    out.clear();
    size_t p = 4;
    while (p + 4 <= d.size() && U32(d, p) != 0xFFFFFFFFu) p += 4;
    const size_t h = p + 4;
    if (h + 20 > d.size()) return false;
    const uint32_t sot = U32(d, h + 4), sdat = U32(d, h + 8);
    if (sdat < sot || h + sdat > d.size()) return false;
    const size_t n = (sdat - sot) / 4;
    if (n > 65536) return false;
    for (size_t i = 0; i < n; ++i) {
        const uint32_t o = U32(d, h + sot + 4 * i);
        if (o == 0xFFFFFFFFu) return false;
        const size_t a = h + sdat + (o & 0x7FFFFFFFu);
        if (a >= d.size()) { out.emplace_back(); continue; }
        const size_t e = std::find(d.begin() + a, d.end(), 0) - d.begin();
        out.emplace_back((const char*)d.data() + a, e - a);
    }
    return true;
}

// ---- SEP and the PSP ADPCM -------------------------------------------------------------------------------------
int SepSampleCount(const std::vector<uint8_t>& p) {
    const uint32_t table = U32(p, 12), samples = U32(p, 16);
    return table == 0xFFFFFFFFu || samples == 0xFFFFFFFFu || samples < table ? 0 : (int)((samples - table) / 8);
}

bool SepSample(const std::vector<uint8_t>& p, int index, const uint8_t** data, uint32_t* bytes) {
    const uint32_t table = U32(p, 12), samples = U32(p, 16);
    if (table == 0xFFFFFFFFu || samples == 0xFFFFFFFFu || samples < table || index < 0 || (uint32_t)index >= (samples - table) / 8) return false;
    const uint32_t off = U32(p, table + 8 * (size_t)index);
    if (off == 0xFFFFFFFFu) return false;
    const size_t at = (size_t)samples + off;
    const uint32_t len = U32(p, at);
    if (len == 0xFFFFFFFFu || at + 8 + (size_t)len > p.size()) return false;
    *data = p.data() + at + 8;
    *bytes = len;
    return true;
}

std::vector<int16_t> DecodeVag(const uint8_t* data, size_t size, bool loop, size_t maxSamples) {
    static const int coef[5][2] = {{0, 0}, {60, 0}, {115, -52}, {98, -55}, {122, -60}};
    std::vector<int16_t> out;
    const int blocks = (int)(size / 16);
    int loopStart = -1, s1 = 0, s2 = 0;
    // flags 7 ends the sample; with loop on, the block with flags 3 goes back to the block with 6
    for (int b = 0; b < blocks && out.size() < maxSamples;) {
        const uint8_t* p = data + 16 * b;
        const int shift = p[0] & 0xF, filter = std::min(p[0] >> 4, 4), flags = p[1];
        if (flags == 7) break;
        if (flags == 6) loopStart = b;
        for (int i = 2; i < 16; ++i)
            for (int nib = 0; nib < 2; ++nib) {
                const int v = (int16_t)(((p[i] >> (4 * nib)) & 0xF) << 12) >> shift;
                const int s = std::clamp(v + ((s1 * coef[filter][0] + s2 * coef[filter][1]) >> 6), -32768, 32767);
                s2 = s1;
                s1 = s;
                out.push_back((int16_t)s);
            }
        b = (flags == 3 && loop && loopStart >= 0) ? loopStart : b + 1;
    }
    return out;
}

namespace {

// SHA-256 of the resident system sound pack: MPO+ US and EU, MPO+ JP, MPO US and EU, MPO JP. The six packs hold
// the menu samples below byte for byte at the same sample indices (measured).
const char* const kPackHashes[] = {
    "59a3886be07a9a2138101888738c26b98bf4bc03df1341d21495f6bd996af97a",
    "44f518afb26649b72435ad6d1edde28b55c1acabd327bf45b61a17d854727be9",
    "61d2a86d2319ef69e4d766321b439bae2876e30dbbd64883b5fe551cadfa3405",
    "01f2dbe8958144b26d84877de1722050776cfcf0aea002520911113d89cff36a",
};

// one voice of a sound as the game's driver starts it (sceSas trace of the game's own se() calls on MPO+ US):
// sample-table index, pitch (0x1000 = 44100 Hz), the two SimpleADSR words, loop, start and key-on time in ms
struct Note { int sample, pitch; uint32_t adsr1, adsr2; bool loop; int startMs, keyMs; };
const Note kCursor[] = {{98, 16384, 0x80ff, 0x1fe0, true, 0, 64}};
const Note kConfirm[] = {{5, 9163, 0x2c03, 0x4e6b, true, 0, 325}, {6, 12274, 0xab03, 0x4da8, true, 0, 104}, {5, 9163, 0x2c03, 0x4e6b, true, 639, 12}};
const Note kBack[] = {{7, 6889, 0xa50f, 0x4c2a, true, 0, 163}, {5, 16384, 0xa20f, 0x4bee, true, 0, 128}};
const Note kTab[] = {{23, 2295, 0x80ff, 0x1fe0, false, 0, 87}, {44, 4591, 0x80ff, 0x1fe0, true, 99, 87}};
const Note kError[] = {{9, 1596, 0x8008, 0x5fe0, true, 0, 46}, {9, 1596, 0x8008, 0x5fe0, true, 134, 244}};
struct SoundNotes { const Note* notes; int count; };
const SoundNotes kSounds[MS_COUNT] = {{kCursor, 1}, {kConfirm, 3}, {kBack, 2}, {kTab, 2}, {kError, 2}};
// ADPCM byte length of each sample the sounds use (equal on the six discs)
struct Expected { int sample; uint32_t bytes; };
const Expected kExpected[] = {{5, 6880}, {6, 6784}, {7, 1936}, {9, 80}, {23, 1504}, {44, 2416}, {98, 384}};

constexpr int kRate = 44100;
constexpr int64_t kHeightMax = 0x40000000;

int SimpleRate(int n) {
    n &= 0x7F;
    if (n == 0x7F) return 0;
    const int rate = ((7 - (n & 0x3)) << 26) >> (n >> 2);
    return rate == 0 ? 1 : rate;
}
int ExponentRate(int n) {
    n &= 0x7F;
    if (n == 0x7F) return 0;
    const int rate = ((7 - (n & 0x3)) << 24) >> (n >> 2);
    return rate == 0 ? 1 : rate;
}
enum Curve { LinearIncrease = 0, LinearDecrease = 1, LinearBent = 2, ExponentDecrease = 3, ExponentIncrease = 4 };

// the driver's envelope (SimpleADSR words), one step per output sample
struct Envelope {
    int attackRate, decayRate, sustainRate, releaseRate, sustainLevel;
    int attackType, sustainType, releaseType;
    enum State { KeyOnWait, Attack, Decay, Sustain, Release, Off } state = KeyOnWait;
    int64_t height = 0;
    Envelope(uint32_t e1, uint32_t e2) {
        attackRate = SimpleRate(e1 >> 8);
        attackType = (e1 & 0x8000) ? LinearBent : LinearIncrease;
        const int d = (e1 >> 4) & 0xF;
        decayRate = d == 0 ? 0x7FFFFFFF : (int)(0x80000000u >> d);
        sustainType = (e2 >> 14) & 3;
        sustainRate = sustainType == ExponentDecrease ? ExponentRate(e2 >> 6) : SimpleRate(e2 >> 6);
        releaseType = (e2 & 0x20) ? ExponentDecrease : LinearDecrease;
        const int r = e2 & 0x1F;
        if (r == 31) releaseRate = 0;
        else if (releaseType == LinearDecrease) releaseRate = r == 30 ? 0x40000000 : (r == 29 ? 1 : (0x10000000 >> r));
        else releaseRate = r == 0 ? 0x7FFFFFFF : (int)(0x80000000u >> r);
        sustainLevel = (int)(((e1 & 0xF) + 1) << 26);
    }
    void Walk(int type, int rate) {
        int64_t delta;
        switch (type) {
        case LinearIncrease: height += rate; break;
        case LinearDecrease: height -= rate; break;
        case LinearBent: height += height <= kHeightMax * 3 / 4 ? rate : rate / 4; break;
        case ExponentDecrease:
            delta = height - kHeightMax;
            delta += (-delta * rate) >> 32;
            height = delta + kHeightMax - ((int64_t)rate + 3) / 4;
            break;
        case ExponentIncrease:
            delta = height - kHeightMax;
            delta += (-delta * rate) >> 32;
            height = delta + 0x4000 + kHeightMax;
            break;
        default: height = rate; break;
        }
    }
    void Set(State s) { height = std::min(height, kHeightMax); state = s; }
    void Step() {
        switch (state) {
        case KeyOnWait: if (++height >= 31) { height = 0; Set(Attack); } break;
        case Attack: Walk(attackType, attackRate); if (height >= kHeightMax || height < 0) Set(Decay); break;
        case Decay: Walk(ExponentDecrease, decayRate); if (height < sustainLevel) Set(Sustain); break;
        case Sustain: Walk(sustainType, sustainRate); if (height <= 0) { height = 0; Set(Release); } break;
        case Release: Walk(releaseType, releaseRate); if (height <= 0) { height = 0; Set(Off); } break;
        case Off: break;
        }
    }
    int Level() const { return (int)((std::min(height, kHeightMax) + (1 << 14)) >> 15); }
};

bool SearchDar(const uint8_t* d, size_t len, int depth, std::vector<uint8_t>& pack, std::string& hash) {
    std::vector<Member> members;
    if (depth > 3 || !DarMembers(d, len, members)) return false;
    for (const Member& m : members) {
        const uint8_t* p = d + m.offset;
        if (m.size > 0x40 && p[0] == 'S' && p[1] == 'P' && p[3] == 0) {
            const std::string hex = Sha256Hex(p, m.size);
            if (KnownPackHash(hex)) { pack.assign(p, p + m.size); hash = hex; return true; }
        } else if (m.name.size() > 4 && m.name.compare(m.name.size() - 4, 4, ".dar") == 0) {
            if (SearchDar(p, m.size, depth + 1, pack, hash)) return true;
        }
    }
    return false;
}

// one note into mix (int32), as the driver plays it
void MixNote(const std::vector<uint8_t>& pack, const Note& note, std::vector<int32_t>& mix) {
    const uint8_t* data = nullptr;
    uint32_t bytes = 0;
    if (!SepSample(pack, note.sample, &data, &bytes)) return;
    const int start = note.startMs * kRate / 1000;
    const int keyOff = note.keyMs * kRate / 1000;
    // long enough for the loop to cover the key-on time and a release of up to 1 s
    const size_t need = (size_t)(((int64_t)(keyOff + kRate) * note.pitch >> 12) + 64);
    const std::vector<int16_t> src = DecodeVag(data, bytes, note.loop, need);
    Envelope env(note.adsr1, note.adsr2);
    uint32_t frac = 0;
    for (int i = 0; i < 2 * kRate; ++i) {
        if (i == keyOff) env.Set(Envelope::Release);
        env.Step();
        const size_t at = frac >> 12;
        if (env.state == Envelope::Off || at + 1 >= src.size()) break;
        const int f = frac & 0xFFF;                            // two-tap linear interpolation, as the driver
        const int v = src[at] - (((src[at] - src[at + 1]) * f) >> 12);
        const int value = (int)(((int64_t)v * env.Level() + (1 << 14)) >> 15);
        if ((int)mix.size() <= start + i) mix.resize(start + i + 1, 0);
        mix[start + i] += value;
        frac += note.pitch;
    }
}

std::vector<int16_t> Normalize(const std::vector<int32_t>& mix) {
    std::vector<int16_t> out;
    if (mix.empty()) return out;
    int peak = 1;                                              // peak at 80 % of full scale
    for (int32_t v : mix) peak = std::max(peak, std::abs(v));
    out.resize(mix.size());
    for (size_t i = 0; i < mix.size(); ++i) out[i] = (int16_t)((int64_t)mix[i] * 26214 / peak);
    size_t end = out.size();                                   // the release tail below -60 dB is cut
    while (end > 1 && std::abs(out[end - 1]) < 33) --end;
    out.resize(end);
    return out;
}

}  // namespace

const char* const kMenuSoundFiles[MS_COUNT] = {"cursor.wav", "confirm.wav", "back.wav", "tab.wav", "error.wav"};

bool KnownPackHash(const std::string& hex) {
    for (const char* h : kPackHashes) if (hex == h) return true;
    return false;
}

bool FindMenuSoundPack(const std::vector<uint8_t>& dar, std::vector<uint8_t>& pack, std::string& hash) {
    return SearchDar(dar.data(), dar.size(), 0, pack, hash);
}

bool RenderMenuSounds(const std::vector<uint8_t>& pack, std::vector<int16_t> out[MS_COUNT]) {
    for (const Expected& e : kExpected) {
        const uint8_t* data = nullptr;
        uint32_t bytes = 0;
        if (!SepSample(pack, e.sample, &data, &bytes) || bytes != e.bytes) return false;
    }
    for (int s = 0; s < MS_COUNT; ++s) {
        std::vector<int32_t> mix;
        for (int n = 0; n < kSounds[s].count; ++n) MixNote(pack, kSounds[s].notes[n], mix);
        out[s] = Normalize(mix);
        if (out[s].empty()) return false;
    }
    return true;
}

std::vector<int16_t> PlaySample(const std::vector<uint8_t>& sep, int index, int pitch, uint32_t adsr1, uint32_t adsr2, int keyMs) {
    std::vector<int32_t> mix;
    MixNote(sep, Note{index, pitch, adsr1, adsr2, true, 0, keyMs}, mix);
    return Normalize(mix);
}

// ---- slot.dat ------------------------------------------------------------------------------------------------
bool SlotMembers(const std::vector<uint8_t>& d, std::vector<SlotMember>& out) {
    out.clear();
    size_t pos = 0x800;
    int idx = 0;
    while (pos + 4 <= d.size()) {
        const uint32_t n = U32(d, pos);
        if (n == 0 || n > 4096 || pos + 4 + 8ull * n > d.size()) break;
        const size_t data = pos + ((4 + 8 * (size_t)n + 0x7FF) & ~(size_t)0x7FF);
        uint32_t total = 0;
        std::vector<std::pair<uint32_t, uint32_t>> body;
        for (uint32_t i = 0; i < n; ++i) {
            const uint32_t k = U32(d, pos + 4 + 8 * (size_t)i), o = U32(d, pos + 8 + 8 * (size_t)i);
            if (i == 0 && k == 0x7F000002u) total = o & 0x3FFFFFFFu;
            if ((k >> 24) != 0x7F && k != 0) body.push_back({k, o & 0x3FFFFFFFu});
        }
        std::vector<uint32_t> offs;
        for (const auto& b : body) offs.push_back(b.second);
        offs.push_back(total);
        std::sort(offs.begin(), offs.end());
        for (const auto& b : body) {
            uint32_t nxt = total;
            for (uint32_t x : offs) if (x > b.second) { nxt = x; break; }
            if (data + nxt > d.size()) continue;
            out.push_back({idx, b.first, data + b.second, (size_t)(nxt - b.second)});
        }
        pos = data + ((total + 0x7FF) & ~(size_t)0x7FF);
        ++idx;
    }
    return !out.empty();
}

// ---- files ---------------------------------------------------------------------------------------------------
bool WriteFile(const std::string& path, const void* data, size_t n) {
    FILE* f = plat::Open(path, "wb");
    if (!f) return false;
    const bool ok = fwrite(data, 1, n, f) == n;
    return fclose(f) == 0 && ok;
}

bool ReadFile(const std::string& path, std::vector<uint8_t>& out, size_t maxSize) {
    FILE* f = plat::Open(path, "rb");
    if (!f) return false;
    plat::Seek(f, 0, SEEK_END);
    const int64_t n = plat::Tell(f);
    plat::Seek(f, 0, SEEK_SET);
    bool ok = n >= 0 && (uint64_t)n <= maxSize;
    if (ok) { out.resize((size_t)n); ok = fread(out.data(), 1, out.size(), f) == out.size(); }
    fclose(f);
    return ok;
}

static void PngTo(void* ctx, void* data, int size) {
    std::vector<uint8_t>* v = (std::vector<uint8_t>*)ctx;
    v->insert(v->end(), (uint8_t*)data, (uint8_t*)data + size);
}

bool WritePng(const std::string& path, const Rgba& img) {
    if (img.Empty()) return false;
    std::vector<uint8_t> png;
    if (!stbi_write_png_to_func(PngTo, &png, img.w, img.h, 4, img.px.data(), img.w * 4)) return false;
    return WriteFile(path, png.data(), png.size());
}

bool ReadPng(const std::string& path, Rgba& img) {
    std::vector<uint8_t> d;
    if (!ReadFile(path, d, 64u << 20)) return false;
    int w = 0, h = 0, n = 0;
    unsigned char* px = stbi_load_from_memory(d.data(), (int)d.size(), &w, &h, &n, 4);
    if (!px) return false;
    img.w = w; img.h = h;
    img.px.assign((uint32_t*)px, (uint32_t*)px + (size_t)w * h);
    stbi_image_free(px);
    return true;
}

static void Put16(std::vector<uint8_t>& v, uint16_t x) { v.push_back((uint8_t)x); v.push_back((uint8_t)(x >> 8)); }
static void Put32(std::vector<uint8_t>& v, uint32_t x) { for (int i = 0; i < 4; ++i) v.push_back((uint8_t)(x >> (8 * i))); }

static std::vector<uint8_t> Wav(const int16_t* pcm, size_t samples, int channels, int rate) {
    std::vector<uint8_t> v;
    const uint32_t bytes = (uint32_t)(samples * 2);
    v.insert(v.end(), {'R', 'I', 'F', 'F'}); Put32(v, 36 + bytes);
    v.insert(v.end(), {'W', 'A', 'V', 'E', 'f', 'm', 't', ' '}); Put32(v, 16);
    Put16(v, 1); Put16(v, (uint16_t)channels); Put32(v, (uint32_t)rate); Put32(v, (uint32_t)(rate * channels * 2)); Put16(v, (uint16_t)(channels * 2)); Put16(v, 16);
    v.insert(v.end(), {'d', 'a', 't', 'a'}); Put32(v, bytes);
    const size_t at = v.size();
    v.resize(at + bytes);
    if (bytes) memcpy(&v[at], pcm, bytes);
    return v;
}

std::vector<uint8_t> WavMono(const std::vector<int16_t>& pcm, int rate) { return Wav(pcm.data(), pcm.size(), 1, rate); }

std::vector<uint8_t> WavStereo48k(const std::vector<int16_t>& mono, int rate, float gain) {
    std::vector<int16_t> st;
    if (!mono.empty() && rate > 0) {
        const size_t n = (size_t)((double)mono.size() * 48000 / rate);
        st.resize(n * 2);
        for (size_t i = 0; i < n; ++i) {
            const double src = (double)i * rate / 48000;
            const size_t a = (size_t)src;
            const double f = src - a;
            const double s0 = mono[std::min(a, mono.size() - 1)], s1 = mono[std::min(a + 1, mono.size() - 1)];
            const int v = (int)std::lround(std::clamp((s0 + (s1 - s0) * f) * gain, -32768.0, 32767.0));
            st[2 * i] = st[2 * i + 1] = (int16_t)v;
        }
    }
    return Wav(st.data(), st.size(), 2, 48000);
}

bool ReadWavMono(const std::string& path, std::vector<int16_t>& pcm, int& rate) {
    std::vector<uint8_t> d;
    if (!ReadFile(path, d, 16u << 20) || d.size() < 44 || memcmp(d.data(), "RIFF", 4) || memcmp(d.data() + 8, "WAVE", 4)) return false;
    if (U32(d, 16) != 16 || (d[20] | d[21] << 8) != 1 || (d[22] | d[23] << 8) != 1 || (d[34] | d[35] << 8) != 16 || memcmp(d.data() + 36, "data", 4)) return false;
    rate = (int)U32(d, 24);
    const uint32_t n = std::min<uint32_t>(U32(d, 40), (uint32_t)(d.size() - 44));
    pcm.resize(n / 2);
    memcpy(pcm.data(), d.data() + 44, pcm.size() * 2);
    return rate > 0;
}

// ---- the extraction -------------------------------------------------------------------------------------------
const char* const kArtFiles[ART_COUNT] = {"pattern.png", "emblem.png", "hatch.png"};

std::string CacheFolderFor(const std::string& cacheDir, const std::string& discId) {
    std::string id;
    for (char c : discId) if (isalnum((unsigned char)c)) id += c;
    return id.empty() ? std::string() : plat::Join(cacheDir, id);
}

static std::string Clean(const std::string& s) {           // a file name of the cache from a name of the game's
    std::string o;
    for (char c : s) o += (isalnum((unsigned char)c) || c == '_' || c == '-') ? c : '_';
    return o.empty() ? "x" : o;
}

static bool IsFontName(const std::string& n) {
    std::string l = n;
    for (auto& c : l) c = (char)tolower((unsigned char)c);
    return l.find("font") != std::string::npos;
}

Extracted Extract(const std::string& image, const std::string& cacheDir, const std::function<void(float, const std::string&)>& progress,
                  const std::atomic<bool>* cancel) {
    Extracted r;
    auto step = [&](float f, const std::string& s) { if (progress) progress(f, s); };
    auto stopped = [&]() { return cancel && cancel->load(); };
    step(0.02f, "@x_open");
    disc::Image img;
    std::string err;
    if (!img.Open(image, &err)) { r.error = err; return r; }
    r.discId = img.DiscId();
    r.title = img.Title();
    r.game = img.Game();
    if (r.game < 0) { r.error = "@d_err_notmpo|" + r.discId; return r; }
    r.folder = CacheFolderFor(cacheDir, r.discId);
    const std::string artDir = plat::Join(r.folder, "art"), texDir = plat::Join(r.folder, "ntmenu2"), fontDir = plat::Join(r.folder, "fonts"),
                      sndDir = plat::Join(r.folder, "sounds"), txtDir = plat::Join(r.folder, "text");
    for (const std::string& d : {artDir, texDir, fontDir, sndDir, txtDir}) plat::MakeDirs(d);

    // 1. the ntmenu panel's art (briefing stage)
    step(0.10f, "@x_art");
    std::vector<uint8_t> zar, dar, qar, txp;
    if (img.Read("PSP_GAME/USRDIR/stage/briefing/_zar", zar) && ZarToDar(zar, dar) && DarMember(dar, "cache.qar", qar)) {
        struct Src { const char* txp; int index; };
        const Src srcs[ART_COUNT] = {{"lay_slashbg_0.txp", 0}, {"lay_slashbg_0.txp", 1}, {"lay_multiindex_0.txp", 3}};
        for (int i = 0; i < ART_COUNT; ++i) {
            Rgba pic;
            if (QarBlock(qar, srcs[i].txp, txp) && DecodeTxp(txp, srcs[i].index, pic) && WritePng(plat::Join(artDir, kArtFiles[i]), pic)) ++r.art;
            else r.notes.push_back(std::string("@x_note_missing|") + srcs[i].txp + "#" + std::to_string(srcs[i].index));
        }
    } else r.notes.push_back("@x_note_missing|stage/briefing/_zar");
    if (stopped()) { r.error = "@x_cancelled"; return r; }

    // 2. the online menus' own textures and strings (ntmenu2 stage)
    step(0.35f, "@x_ntmenu");
    zar.clear(); dar.clear(); qar.clear();
    if (img.Read("PSP_GAME/USRDIR/stage/ntmenu2/_zar", zar) && ZarToDar(zar, dar)) {
        std::vector<Member> blocks;
        if (DarMember(dar, "cache.qar", qar) && QarBlocks(qar, blocks)) {
            for (const Member& b : blocks) {
                if (stopped()) break;
                const std::vector<uint8_t> t(qar.begin() + b.offset, qar.begin() + b.offset + b.size);
                const int n = TxpCount(t);
                for (int i = 0; i < n; ++i) {
                    Rgba pic;
                    if (!DecodeTxp(t, i, pic)) continue;
                    // the menus' bold capitals: a 448 x 64 sheet of 3 rows of 32 cells (0x20.., 0x40.., accents), as in the
                    // map stages' lay_*_map textures (measured on n01kai, the project's notes)
                    if (pic.w == 448 && pic.h == 64 && !plat::IsFile(plat::Join(fontDir, "menu_font.png")) &&
                        WritePng(plat::Join(fontDir, "menu_font.png"), pic)) ++r.fonts;
                    const std::string name = Clean(b.name) + "_" + std::to_string(i) + ".png";
                    if (WritePng(plat::Join(IsFontName(b.name) ? fontDir : texDir, name), pic)) (IsFontName(b.name) ? r.fonts : r.textures)++;
                }
            }
        } else r.notes.push_back("@x_note_missing|ntmenu2 cache.qar");
        std::vector<uint8_t> fcx;
        std::vector<std::string> strs;
        if (DarMember(dar, "minifont.fcx", fcx) && FcxStrings(fcx, strs)) {
            std::string txt;
            for (size_t i = 0; i < strs.size(); ++i) {
                bool ascii = true;
                for (unsigned char c : strs[i]) if (c < 32 || c > 126) { ascii = c == '\n'; if (!ascii) break; }
                char head[24];
                snprintf(head, sizeof head, "0x%03zx\t", i);
                txt += head;
                if (ascii) { for (char c : strs[i]) txt += c == '\n' ? ' ' : c; }
                else { static const char* hx = "0123456789abcdef"; for (unsigned char c : strs[i]) { txt += hx[c >> 4]; txt += hx[c & 15]; } }
                txt += '\n';
            }
            if (WriteFile(plat::Join(txtDir, "ntmenu2_strings.txt"), txt.data(), txt.size())) r.strings = (int)strs.size();
            WriteFile(plat::Join(fontDir, "ntmenu2_minifont.fcx"), fcx.data(), fcx.size());   // (its glyph block: not decoded yet)
        } else r.notes.push_back("@x_note_missing|ntmenu2 minifont.fcx");
    } else r.notes.push_back("@x_note_missing|stage/ntmenu2/_zar");
    if (stopped()) { r.error = "@x_cancelled"; return r; }

    // 3. the menu sounds (r_main01 stage: the resident system sound pack)
    step(0.70f, "@x_sounds");
    zar.clear(); dar.clear();
    if (img.Read("PSP_GAME/USRDIR/stage/r_main01/_zar", zar) && ZarToDar(zar, dar)) {
        std::vector<uint8_t> pack;
        std::string hash;
        std::vector<int16_t> pcm[MS_COUNT];
        if (!FindMenuSoundPack(dar, pack, hash)) r.notes.push_back("@x_note_nopack");
        else if (!RenderMenuSounds(pack, pcm)) r.notes.push_back("@x_note_badpack|" + hash.substr(0, 12));
        else
            for (int s = 0; s < MS_COUNT; ++s) {
                const std::vector<uint8_t> wav = WavMono(pcm[s], kRate);
                if (WriteFile(plat::Join(sndDir, kMenuSoundFiles[s]), wav.data(), wav.size())) ++r.sounds;
            }
    } else r.notes.push_back("@x_note_missing|stage/r_main01/_zar");

    // 4. the doll editor's pictures and the game's screens they stand in (dollart.h)
    step(0.80f, "@x_editor");
    {
        dollart::Art ed;
        if (dollart::Take(img, r.folder, ed, r.notes)) { r.faces = ed.faces; r.gear = ed.gear; }
    }
    if (stopped()) { r.error = "@x_cancelled"; return r; }

    // 5. the manifest: what was taken, from which disc (no path of the user's in it)
    step(0.95f, "@x_manifest");
    std::string m = "disc_id=" + r.discId + "\ntitle=" + r.title + "\ngame=" + (r.game == GAME_MPO ? "mpo" : "plus") +
                    "\nformat=" + (img.IsCso() ? "cso" : "iso") + "\nart=" + std::to_string(r.art) + "\ntextures=" + std::to_string(r.textures) +
                    "\nfonts=" + std::to_string(r.fonts) + "\nsounds=" + std::to_string(r.sounds) + "\nstrings=" + std::to_string(r.strings) +
                    "\nfaces=" + std::to_string(r.faces) + "\ngear=" + std::to_string(r.gear) + "\n";
    for (const std::string& n : r.notes) m += "note=" + n + "\n";
    WriteFile(plat::Join(r.folder, "manifest.txt"), m.data(), m.size());
    r.ok = true;
    step(1.0f, "@x_done");
    return r;
}

bool ReadManifest(const std::string& folder, Extracted& out) {
    std::vector<uint8_t> d;
    if (folder.empty() || !ReadFile(plat::Join(folder, "manifest.txt"), d, 1 << 20)) return false;
    out = Extracted();
    out.folder = folder;
    out.faces = -1;
    std::string s(d.begin(), d.end());
    size_t a = 0;
    while (a < s.size()) {
        size_t e = s.find('\n', a);
        if (e == std::string::npos) e = s.size();
        const std::string l = s.substr(a, e - a);
        const size_t eq = l.find('=');
        if (eq != std::string::npos) {
            const std::string k = l.substr(0, eq), v = l.substr(eq + 1);
            if (k == "disc_id") out.discId = v;
            else if (k == "title") out.title = v;
            else if (k == "game") out.game = v == "mpo" ? GAME_MPO : GAME_PLUS;
            else if (k == "art") out.art = atoi(v.c_str());
            else if (k == "textures") out.textures = atoi(v.c_str());
            else if (k == "fonts") out.fonts = atoi(v.c_str());
            else if (k == "sounds") out.sounds = atoi(v.c_str());
            else if (k == "strings") out.strings = atoi(v.c_str());
            else if (k == "faces") out.faces = atoi(v.c_str());
            else if (k == "gear") out.gear = atoi(v.c_str());
            else if (k == "note") out.notes.push_back(v);
        }
        a = e + 1;
    }
    out.ok = !out.discId.empty();
    return out.ok;
}

// a text of the cached list as UTF-8: the ones with accents are kept as hexadecimal, the disc's accents as 0x1F and a code
static std::string DiscText(const std::string& kept) {
    std::string raw = kept;
    if (kept.size() >= 8 && kept.size() % 2 == 0 && kept.find_first_not_of("0123456789abcdef") == std::string::npos) {
        raw.clear();
        for (size_t i = 0; i + 1 < kept.size(); i += 2) raw += (char)strtol(kept.substr(i, 2).c_str(), nullptr, 16);
    }
    // (capitals and small letters of French, German, Italian and Spanish, read off the disc's own words)
    static const std::pair<int, const char*> kAccents[] = {
        {0x01, "Ä"}, {0x03, "Ç"}, {0x04, "É"}, {0x05, "Ñ"}, {0x06, "Ö"}, {0x07, "Ü"}, {0x08, "á"}, {0x09, "à"}, {0x0A, "â"}, {0x0B, "ä"}, {0x0E, "ç"}, {0x0F, "é"},
        {0x10, "è"}, {0x11, "ê"}, {0x13, "í"}, {0x17, "ñ"}, {0x18, "ó"}, {0x19, "ò"}, {0x1A, "ô"}, {0x1B, "ö"}, {0x1D, "ú"}, {0x1E, "ù"}, {0x20, "ü"}, {0x28, "ß"},
        {0x4C, "À"}, {0x66, "Â"}, {0x67, "Ê"}, {0x68, "Á"}, {0x6A, "È"}, {0x6B, "Í"}, {0x6C, "Î"}, {0x6E, "Ì"}, {0x6F, "Ó"}, {0x70, "Ô"}, {0x73, "Ú"}, {0x75, "Ù"}};
    std::string s;
    for (size_t i = 0; i < raw.size(); ++i) {
        if (raw[i] != 0x1F) { s += raw[i]; continue; }
        const char* to = nullptr;
        if (i + 1 < raw.size()) for (const auto& a : kAccents) if (a.first == (unsigned char)raw[i + 1]) to = a.second;
        if (!to) return {};                       // (a sign not known: the program's own word instead)
        s += to;
        ++i;
    }
    return s;
}

bool LoadAssets(const std::string& folder, GameAssets& out) {
    out = GameAssets();
    Extracted m;
    if (!ReadManifest(folder, m)) return false;
    out.discId = m.discId;
    out.folder = folder;
    for (int i = 0; i < ART_COUNT; ++i) ReadPng(plat::Join(folder, "art", kArtFiles[i]), out.art[i]);
    ReadPng(plat::Join(folder, "fonts", "menu_font.png"), out.font);
    out.sounds = plat::IsFile(plat::Join(folder, "sounds", kMenuSoundFiles[MS_CURSOR]));
    // the disc's map names (minifont.fcx 0x2B4 on: the host menu's map list, the project's PC program)
    std::vector<uint8_t> t;
    if (ReadFile(plat::Join(folder, "text", "ntmenu2_strings.txt"), t, 4u << 20)) {
        std::string s(t.begin(), t.end());
        size_t a = 0;
        while (a < s.size()) {
            size_t e = s.find('\n', a);
            if (e == std::string::npos) e = s.size();
            const std::string l = s.substr(a, e - a);
            const size_t tab = l.find('\t');
            if (tab != std::string::npos) {
                const long idx = strtol(l.c_str(), nullptr, 16);
                if (idx >= 0x2B4 && idx <= 0x2C6) {
                    if ((int)out.mapNames.size() <= idx - 0x2B4) out.mapNames.resize(idx - 0x2B4 + 1);
                    out.mapNames[idx - 0x2B4] = l.substr(tab + 1);
                }
                // the kinds of soldier, 25 from 0x2FF on, in each language's 871 texts
                if (const long k = idx % 871 - 0x2FF; m.discId == "ULES01003" && idx < 5 * 871 && k >= 0 && k < 25) {
                    out.soldierNames.resize(5 * 25);
                    out.soldierNames[(size_t)(idx / 871 * 25 + k)] = DiscText(l.substr(tab + 1));
                }
                // the soldier skills (perks), 21 from 0x145 on: the soldier record's bits in their order
                if (const long k = idx % 871 - 0x145; m.discId == "ULES01003" && idx < 5 * 871 && k >= 0 && k < kDiscPerkNames) {
                    out.perkNames.resize(5 * kDiscPerkNames);
                    out.perkNames[(size_t)(idx / 871 * kDiscPerkNames + k)] = DiscText(l.substr(tab + 1));
                }
            }
            a = e + 1;
        }
    }
    return true;
}

// ---- the store --------------------------------------------------------------------------------------------------
Store& Get() { static Store s; return s; }

Store::~Store() { cancel_ = true; if (th_.joinable()) th_.join(); }

std::string Store::Step() const { std::lock_guard<std::mutex> g(mu_); return step_; }

Extracted Store::Result(int game) const {
    std::lock_guard<std::mutex> g(mu_);
    return game >= 0 && game < GAME_COUNT ? result_[game] : Extracted();
}

GameAssets Store::Assets(int game) const {
    std::lock_guard<std::mutex> g(mu_);
    return game >= 0 && game < GAME_COUNT ? assets_[game] : GameAssets();
}

bool Store::LoadCached(int game, const std::string& image, const std::string& cacheDir) {
    if (game < 0 || game >= GAME_COUNT || image.empty()) return false;
    // the disc's id from the image (fast: PARAM.SFO only), then its cache folder
    disc::Image img;
    std::string err, folder;
    Extracted m;
    if (img.Open(image, &err)) {
        if (img.Game() != game) return false;
        folder = CacheFolderFor(cacheDir, img.DiscId());
        if (!ReadManifest(folder, m)) return false;
    } else {                                       // the owner has put the image away: what was taken from it stays
        for (const std::string& d : plat::List(cacheDir, true))
            if (Extracted t; ReadManifest(plat::Join(cacheDir, d), t) && t.game == game) { folder = t.folder; m = t; break; }
        if (folder.empty()) return false;
        m.faces = std::max(0, m.faces);            // (nothing to read again)
    }
    GameAssets a;
    if (!LoadAssets(folder, a)) return false;
    {
        std::lock_guard<std::mutex> g(mu_);
        result_[game] = m;
        assets_[game] = std::move(a);
    }
    ++gen_;
    return true;
}

bool Store::LoadFolder(const std::string& folder) {
    Extracted m;
    GameAssets a;
    if (!ReadManifest(folder, m) || m.game < 0 || m.game >= GAME_COUNT || !LoadAssets(folder, a)) return false;
    {
        std::lock_guard<std::mutex> g(mu_);
        result_[m.game] = m;
        assets_[m.game] = std::move(a);
    }
    ++gen_;
    return true;
}

void Store::Start(int game, const std::string& image, const std::string& cacheDir) {
    if (busy_ || game < 0 || game >= GAME_COUNT) return;
    if (th_.joinable()) th_.join();
    busy_ = true;
    cancel_ = false;
    busyGame_ = game;
    progress_ = 0;
    th_ = std::thread([this, game, image, cacheDir]() { Run(game, image, cacheDir); });
}

void Store::Run(int game, std::string image, std::string cacheDir) {
    Extracted r = Extract(image, cacheDir, [this](float f, const std::string& s) {
        progress_ = f;
        std::lock_guard<std::mutex> g(mu_);
        step_ = s;
    }, &cancel_);
    if (r.ok && r.game != game) { r.ok = false; r.error = std::string("@d_err_wronggame|") + r.discId; }
    GameAssets a;
    if (r.ok) LoadAssets(r.folder, a);
    {
        std::lock_guard<std::mutex> g(mu_);
        result_[game] = r;
        if (r.ok) assets_[game] = std::move(a);
        step_.clear();
    }
    ++gen_;
    busyGame_ = -1;
    busy_ = false;
}

}  // namespace assets
