// cli.h
#include "cli.h"
#include "assets.h"
#include "disc.h"
#include "live_check.h"
#include "i18n.h"
#include "loglines.h"
#include "packstream.h"
#include "platform.h"
#include "report.h"
#include "savezip.h"
#include "sound.h"
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

using namespace assets;

static std::string Base(const std::string& p) {
    const size_t s = p.find_last_of("/\\");
    return s == std::string::npos ? p : p.substr(s + 1);
}

static std::string Clean(const std::string& s) {
    std::string o;
    for (char c : s) o += (isalnum((unsigned char)c) || c == '_' || c == '-' || c == '.') ? c : '_';
    return o;
}

// every TXP texture of a QAR into out/<qar name>/
static int QarDump(const std::vector<uint8_t>& qar, const std::string& out, const char* label) {
    std::vector<Member> bs;
    if (!QarBlocks(qar, bs)) { printf("%s: not a QAR\n", label); return 0; }
    plat::MakeDirs(out);
    int pics = 0, fails = 0;
    for (const Member& b : bs) {
        const std::vector<uint8_t> t(qar.begin() + b.offset, qar.begin() + b.offset + b.size);
        const int n = TxpCount(t);
        for (int i = 0; i < n; ++i) {
            Rgba img;
            if (DecodeTxp(t, i, img) && WritePng(plat::Join(out, Clean(b.name) + "_" + std::to_string(i) + ".png"), img)) {
                ++pics;
                printf("  %-40s #%d %dx%d\n", b.name.c_str(), i, img.w, img.h);
            } else ++fails;
        }
    }
    printf("%s: %zu TXP blocks, %d pictures written, %d textures not decoded (other formats)\n", label, bs.size(), pics, fails);
    return pics;
}

// the samples of a SEP pack as WAV files (each played once at 44.1 kHz with a plain envelope), the first `limit`
static int SepDump(const std::vector<uint8_t>& sep, const std::string& out, const std::string& tag, int limit) {
    const int n = SepSampleCount(sep);
    int written = 0;
    for (int i = 0; i < n && written < limit; ++i) {
        const uint8_t* data = nullptr;
        uint32_t bytes = 0;
        if (!SepSample(sep, i, &data, &bytes) || bytes < 32) continue;
        const std::vector<int16_t> raw = DecodeVag(data, bytes, false, 44100 * 10);
        // the same sample through the driver model (pitch 0x1000, the cursor sound's envelope words, 200 ms key-on)
        const std::vector<int16_t> played = PlaySample(sep, i, 0x1000, 0x80ff, 0x1fe0, 200);
        if (raw.empty()) continue;
        plat::MakeDirs(out);
        const std::vector<uint8_t> w = WavMono(raw, 44100), w2 = WavMono(played, 44100);
        WriteFile(plat::Join(out, tag + "_s" + std::to_string(i) + ".wav"), w.data(), w.size());
        WriteFile(plat::Join(out, tag + "_s" + std::to_string(i) + "_played.wav"), w2.data(), w2.size());
        int peak = 0;
        for (int16_t v : raw) peak = std::max(peak, std::abs((int)v));
        printf("  %s sample %d: %u ADPCM bytes -> %zu samples (%.3f s), peak %d; played %zu samples\n", tag.c_str(), i, bytes, raw.size(),
               raw.size() / 44100.0, peak, played.size());
        ++written;
    }
    return written;
}

static int Probe(const std::string& path, const std::string& out) {
    std::vector<uint8_t> d;
    if (!ReadFile(path, d, 1024u << 20)) { printf("cannot read %s\n", path.c_str()); return 2; }
    printf("%s: %zu bytes, sha256 %s\n", Base(path).c_str(), d.size(), Sha256Hex(d.data(), d.size()).substr(0, 16).c_str());
    plat::MakeDirs(out);
    // slot.dat: the header 0x00010001 and pages from 0x800
    std::vector<SlotMember> sm;
    if (d.size() > 0x1000 && d[4] == 1 && d[5] == 0 && d[6] == 1 && d[7] == 0 && SlotMembers(d, sm)) {
        int txp = 0, sep = 0, pics = 0, seps = 0, packHits = 0, menuLike = 0;
        for (const SlotMember& m : sm) {
            const int type = (int)(m.key >> 24);
            const std::vector<uint8_t> mem(d.begin() + m.offset, d.begin() + m.offset + m.size);
            char tag[32];
            snprintf(tag, sizeof tag, "p%03d_%06x", m.page, m.key & 0xFFFFFF);
            if (type == 0x14) {
                ++txp;
                if (pics < 24) {
                    plat::MakeDirs(plat::Join(out, "txp"));
                    Rgba img;
                    if (DecodeTxp(mem, 0, img) && WritePng(plat::Join(out, "txp", std::string(tag) + ".png"), img)) ++pics;
                }
            } else if (type == 0x37 || (mem.size() > 4 && mem[0] == 'S' && mem[1] == 'P')) {
                ++sep;
                if (KnownPackHash(Sha256Hex(mem.data(), mem.size()))) ++packHits;
                // a pack holding the menu samples at their measured lengths (index 98: 384 bytes, 5: 6880 ...)
                std::vector<int16_t> pcm[MS_COUNT];
                if (RenderMenuSounds(mem, pcm)) ++menuLike;
                if (seps < 3) seps += SepDump(mem, plat::Join(out, "sep"), tag, 4) > 0 ? 1 : 0;
            }
        }
        printf("slot.dat: %zu members, %d TXP (%d decoded to PNG, first 24), %d SEP (samples of the first 3 packs to WAV)\n", sm.size(), txp, pics, sep);
        printf("slot.dat: system menu sound pack by SHA-256: %d; packs with the menu samples at the measured lengths: %d\n", packHits, menuLike);
        return 0;
    }
    // SEP pack
    if (d.size() > 0x40 && d[0] == 'S' && d[1] == 'P') {
        printf("SEP: %d samples, known menu pack: %s\n", SepSampleCount(d), KnownPackHash(Sha256Hex(d.data(), d.size())) ? "yes" : "no");
        std::vector<int16_t> pcm[MS_COUNT];
        if (RenderMenuSounds(d, pcm))
            for (int s = 0; s < MS_COUNT; ++s) { const auto w = WavMono(pcm[s], 44100); WriteFile(plat::Join(out, kMenuSoundFiles[s]), w.data(), w.size()); }
        SepDump(d, out, Clean(Base(path)), 1000);
        return 0;
    }
    // ISO or CSO
    {
        disc::Image img;
        std::string err;
        if (img.Open(path, &err)) {
            printf("disc image (%s): %s \"%s\", game %d\n", img.IsCso() ? "CSO" : "ISO", img.DiscId().c_str(), img.Title().c_str(), img.Game());
            for (const char* f : {"PSP_GAME/USRDIR/stage/briefing/_zar", "PSP_GAME/USRDIR/stage/ntmenu2/_zar", "PSP_GAME/USRDIR/stage/r_main01/_zar"})
                printf("  %s: %s\n", f, img.Exists(f) ? "present" : "missing");
            return 0;
        }
    }
    // _zar or DAR
    std::vector<uint8_t> dar;
    std::vector<Member> ms;
    if (ZarToDar(d, dar) && DarMembers(dar.data(), dar.size(), ms)) {
        printf("DAR (%s): %zu members, %zu bytes\n", dar.size() != d.size() ? "zlib _zar" : "plain", ms.size(), dar.size());
        for (const Member& m : ms) printf("  %-36s %9zu\n", m.name.c_str(), m.size);
        std::vector<uint8_t> qar, fcx, pack;
        if (DarMember(dar, "cache.qar", qar)) QarDump(qar, plat::Join(out, "qar"), "cache.qar");
        std::vector<std::string> strs;
        if (DarMember(dar, "minifont.fcx", fcx) && FcxStrings(fcx, strs)) {
            printf("minifont.fcx: %zu strings; the first ASCII ones:\n", strs.size());
            int shown = 0;
            for (size_t i = 0; i < strs.size() && shown < 12; ++i) {
                bool ascii = !strs[i].empty();
                for (unsigned char c : strs[i]) if (c < 32 || c > 126) ascii = false;
                if (ascii) { printf("  0x%03zx %s\n", i, strs[i].c_str()); ++shown; }
            }
        }
        std::string hash;
        printf("system menu sound pack: %s\n", FindMenuSoundPack(dar, pack, hash) ? hash.c_str() : "not in this archive");
        // the SEP packs inside cache.dar (nested DAR)
        std::vector<uint8_t> cdar;
        std::vector<Member> cm;
        int seps = 0;
        if (DarMember(dar, "cache.dar", cdar) && DarMembers(cdar.data(), cdar.size(), cm)) {
            int la2 = 0;
            for (const Member& m : cm) {
                if (m.name.size() > 4 && m.name.compare(m.name.size() - 4, 4, ".la2") == 0) ++la2;
                if (m.name.size() > 4 && m.name.compare(m.name.size() - 4, 4, ".sep") == 0 && seps < 2) {
                    const std::vector<uint8_t> sep(cdar.begin() + m.offset, cdar.begin() + m.offset + m.size);
                    seps += SepDump(sep, plat::Join(out, "sep"), Clean(m.name), 3) > 0;
                }
            }
            printf("cache.dar: %zu members, %d LA2 layouts\n", cm.size(), la2);
        }
        return 0;
    }
    // a QAR or a TXP alone
    std::vector<Member> bs;
    if (QarBlocks(d, bs)) return QarDump(d, plat::Join(out, "qar"), "QAR") > 0 ? 0 : 1;
    if (TxpCount(d) > 0) {
        int pics = 0;
        for (int i = 0; i < TxpCount(d); ++i) { Rgba img; if (DecodeTxp(d, i, img) && WritePng(plat::Join(out, Clean(Base(path)) + "_" + std::to_string(i) + ".png"), img)) ++pics; }
        printf("TXP: %d textures, %d written\n", TxpCount(d), pics);
        return pics ? 0 : 1;
    }
    printf("unknown format\n");
    return 1;
}

int CliMain(int argc, char** argv) {
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--agent-check")) return AgentCheck(argc, argv);
        if (!strcmp(argv[i], "--extract") && i + 2 < argc) {
            const Extracted r = Extract(argv[i + 1], argv[i + 2], [](float f, const std::string& s) { printf("[%3d%%] %s\n", (int)(f * 100), TrMsg(s).c_str()); }, nullptr);
            if (!r.ok) { printf("failed: %s\n", TrMsg(r.error).c_str()); return 1; }
            printf("%s \"%s\" (%s) -> %s\n", r.discId.c_str(), r.title.c_str(), r.game == GAME_MPO ? "MPO" : "MPO+", r.folder.c_str());
            printf("art %d, ntmenu2 textures %d, font sheets %d, menu sounds %d, menu strings %d\n", r.art, r.textures, r.fonts, r.sounds, r.strings);
            printf("doll editor: portraits %d, weapon and item pictures %d\n", r.faces, r.gear);
            for (const std::string& n : r.notes) printf("note: %s\n", TrMsg(n).c_str());
            return 0;
        }
        if (!strcmp(argv[i], "--probe") && i + 2 < argc) return Probe(argv[i + 1], argv[i + 2]);
        if (!strcmp(argv[i], "--pack") && i + 2 < argc) return PackTo(argv[i + 1], argv[i + 2]);
        if (!strcmp(argv[i], "--pack-maps") && i + 2 < argc) {             // SERVER's MAPS FROM A FOLDER: the pack it would send (tests/panel/maps_test.py)
            std::string pack, why;
            if (!PackMaps(argv[i + 1], pack, why)) { printf("%s\n", TrMsg(why).c_str()); return 1; }
            FILE* f = plat::Open(argv[i + 2], "wb");
            const bool ok = f && fwrite(pack.data(), 1, pack.size(), f) == pack.size();
            if (f) fclose(f);
            return ok ? 0 : 1;
        }
        if (!strcmp(argv[i], "--start-language")) {                       // the language this start speaks: the one chosen in OPTIONS, else English
            Config c;
            c.Load();
            printf("%s\n", c.language.c_str());
            return 0;
        }
        if (!strcmp(argv[i], "--log-words") && i + 1 < argc) {           // each line of a file: what LOG makes of it (tests/panel/check_log_words.py)
            FILE* f = plat::Open(argv[i + 1], "rb");
            char line[4096];
            while (f && fgets(line, sizeof line, f)) {
                line[strcspn(line, "\r\n")] = 0;
                const std::string key = LogKey(line);
                printf("%s\t%s\n", key.c_str(), key.empty() || key == "-" ? "" : TrMsg(key).c_str());
            }
            if (f) fclose(f);
            return f ? 0 : 1;
        }
        if (!strcmp(argv[i], "--report-test") && i + 1 < argc) return report::Test(argv[i + 1]);
        if (!strcmp(argv[i], "--own-sounds") && i + 1 < argc) return sound::WriteOwn(argv[i + 1]) == sound::COUNT ? 0 : 1;
    }
    return -1;
}
