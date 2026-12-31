// sound.h
#include "sound.h"
#include "assets.h"
#include "config.h"
#include "platform.h"
#include <cmath>
#include <mutex>
#include <vector>

namespace sound {
namespace {

constexpr int kRate = 44100;
struct Set_ { std::vector<int16_t> pcm[COUNT]; int rate = kRate; bool loaded = false; };
std::mutex gMu;
Set_ gOwn, gDisc[GAME_COUNT];
std::vector<uint8_t> gWav[COUNT];               // the set playing now, at the volume set, 48 kHz stereo
int gGame = GAME_PLUS, gVolume = 60;
bool gOn = true, gDirty = true;

// a tone with a short attack and an exponential release; f1 != f0: a glide
void Tone(std::vector<float>& out, double startS, double durS, double f0, double f1, double amp) {
    const size_t a = (size_t)(startS * kRate), n = (size_t)(durS * kRate);
    if (out.size() < a + n) out.resize(a + n, 0.0f);
    double ph = 0;
    for (size_t i = 0; i < n; ++i) {
        const double t = (double)i / n, f = f0 + (f1 - f0) * t;
        ph += 2 * 3.14159265358979323846 * f / kRate;   // (no M_PI: mingw without _USE_MATH_DEFINES)
        const double env = std::min(1.0, i / (0.002 * kRate)) * std::exp(-4.0 * t);
        // a square-ish tone (two odd harmonics): closer to the games' short blips than a sine
        out[a + i] += (float)(amp * env * (std::sin(ph) + 0.22 * std::sin(3 * ph) + 0.08 * std::sin(5 * ph)));
    }
}

std::vector<int16_t> Pcm(const std::vector<float>& f) {
    std::vector<int16_t> o(f.size());
    for (size_t i = 0; i < f.size(); ++i) o[i] = (int16_t)std::lround(std::max(-1.0f, std::min(1.0f, f[i])) * 32767);
    return o;
}

void MakeOwn() {
    std::vector<float> s;
    Tone(s, 0, 0.030, 1800, 1800, 0.40); gOwn.pcm[CURSOR] = Pcm(s); s.clear();                            // about -9 dBFS
    Tone(s, 0, 0.060, 1100, 1100, 0.45); Tone(s, 0.055, 0.090, 1650, 1650, 0.45); gOwn.pcm[CONFIRM] = Pcm(s); s.clear();
    Tone(s, 0, 0.060, 1500, 1500, 0.40); Tone(s, 0.055, 0.090, 1000, 1000, 0.40); gOwn.pcm[BACK] = Pcm(s); s.clear();
    Tone(s, 0, 0.060, 900, 1500, 0.35); gOwn.pcm[TAB] = Pcm(s); s.clear();
    Tone(s, 0, 0.070, 220, 200, 0.50); Tone(s, 0.120, 0.110, 220, 190, 0.50); gOwn.pcm[FAIL] = Pcm(s); s.clear();
    gOwn.rate = kRate;
    gOwn.loaded = true;
}

const Set_& Current() {
    const Set_& d = gDisc[gGame >= 0 && gGame < GAME_COUNT ? gGame : GAME_PLUS];
    return d.loaded ? d : gOwn;
}

void Rebuild() {
    const Set_& s = Current();
    const float gain = (float)gVolume / 100.0f;
    for (int i = 0; i < COUNT; ++i) gWav[i] = assets::WavStereo48k(s.pcm[i], s.rate, gain);
    gDirty = false;
}

}  // namespace

void Init() {
    std::lock_guard<std::mutex> g(gMu);
    if (!gOwn.loaded) MakeOwn();
    gDirty = true;
}

void SetDiscSounds(int game, const std::string& folder) {
    if (game < 0 || game >= GAME_COUNT) return;
    Set_ s;
    if (!folder.empty()) {
        s.loaded = true;
        for (int i = 0; i < COUNT; ++i) {
            int rate = 0;
            if (!assets::ReadWavMono(plat::Join(folder, "sounds", assets::kMenuSoundFiles[i]), s.pcm[i], rate)) { s.loaded = false; break; }
            s.rate = rate;
        }
    }
    std::lock_guard<std::mutex> g(gMu);
    gDisc[game] = s.loaded ? s : Set_();
    gDirty = true;
}

void SetGame(int game) {
    std::lock_guard<std::mutex> g(gMu);
    if (game != gGame) { gGame = game; gDirty = true; }
}

void Set(bool on, int volume) {
    std::lock_guard<std::mutex> g(gMu);
    volume = volume < 0 ? 0 : volume > 100 ? 100 : volume;
    if (volume != gVolume) gDirty = true;
    gOn = on;
    gVolume = volume;
}

void Play(Id id) {
    std::vector<uint8_t> w;
    {
        std::lock_guard<std::mutex> g(gMu);
        if (!gOn || gVolume == 0 || id < 0 || id >= COUNT) return;
        if (!gOwn.loaded) MakeOwn();
        if (gDirty) Rebuild();
        w = gWav[id];
    }
    if (w.size() > 44) {
        static std::vector<uint8_t> playing;      // (PlaySound plays from memory: the bytes must stay)
        plat::SoundStop();
        playing.swap(w);
        plat::SoundPlay(playing.data(), playing.size());
    }
}

Source SourceOf(int game) {
    std::lock_guard<std::mutex> g(gMu);
    return game >= 0 && game < GAME_COUNT && gDisc[game].loaded ? DISC : OWN;
}

void Shutdown() { plat::SoundShutdown(); }

int WriteOwn(const std::string& outDir) {
    Init();
    plat::MakeDirs(outDir);
    int n = 0;
    std::lock_guard<std::mutex> g(gMu);
    for (int i = 0; i < COUNT; ++i) {
        const std::vector<uint8_t> w = assets::WavMono(gOwn.pcm[i], gOwn.rate);
        if (assets::WriteFile(plat::Join(outDir, assets::kMenuSoundFiles[i]), w.data(), w.size())) ++n;
    }
    return n;
}

}  // namespace sound
