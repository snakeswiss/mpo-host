// gui.h: the fonts, the logo's scaling, the layout check and the screenshots; and Dear ImGui's failed checks.
#include "gui.h"
#include "app.h"
#include "i18n.h"
#include "platform.h"
#include "ui.h"
#include "imgui.h"
#include "../res/resource.h"
#include <algorithm>
#include <cfloat>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <functional>
#include <map>

// Dear ImGui's checks (imgui_user.h): once per place, in checks.log in the settings folder
void MpoCheckFailed(const char* expr, const char* file, int line) {
    static std::map<std::string, int> seen;
    const std::string key = std::string(file) + ":" + std::to_string(line);
    if (seen[key]++) return;
    FILE* f = plat::Open(plat::Join(Config::Dir(), "checks.log"), "ab");
    if (!f) return;
    fprintf(f, "check failed: %s (%s:%d)\n", expr, file, line);
    fclose(f);
}

namespace gui {

ImTextureID (*MakeTexture)(const uint32_t* rgba, int w, int h) = nullptr;
void (*FreeTexture)(ImTextureID tex) = nullptr;

namespace {
ImVector<ImWchar> gRanges, gTitleRanges, gNameRanges[L_COUNT];
bool gLangFontMissing = false;

// a font file read whole (a CJK system font: tens of MB, read once a build of the fonts, then let go)
struct FontFile { std::vector<unsigned char> data; };
std::map<std::string, FontFile> gFontCache;
const FontFile* LoadFontFile(const std::string& path) {
    auto it = gFontCache.find(path);
    if (it != gFontCache.end()) return it->second.data.empty() ? nullptr : &it->second;
    FontFile& ff = gFontCache[path];
    FILE* f = plat::Open(path, "rb");
    if (!f) return nullptr;
    fseek(f, 0, SEEK_END);
    const long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (n > 0 && n < 64L * 1024 * 1024) { ff.data.resize(n); if (fread(ff.data.data(), 1, n, f) != (size_t)n) ff.data.clear(); }
    fclose(f);
    return ff.data.empty() ? nullptr : &ff;
}

// a font file that holds the font asked for (a collection: that many fonts in it)
bool FontIndexOk(const FontFile& f, int index) {
    const std::vector<unsigned char>& d = f.data;
    if (d.size() < 12) return false;
    auto be32 = [&](size_t at) { return (unsigned)d[at] << 24 | (unsigned)d[at + 1] << 16 | (unsigned)d[at + 2] << 8 | d[at + 3]; };
    if (!memcmp(d.data(), "ttcf", 4)) return index >= 0 && (unsigned)index < be32(8);
    return index == 0 && (be32(0) == 0x00010000u || !memcmp(d.data(), "OTTO", 4) || !memcmp(d.data(), "true", 4));
}

struct CjkFont { const FontFile* file = nullptr; int index = 0; };
struct Cand { const char* name; int index; };
struct CandList { const Cand* c; size_t n; };
template <size_t N> CandList L(const Cand (&c)[N]) { return {c, N}; }

// Korean and Chinese as MGO1 Host does: the system's own font (Windows: Malgun Gothic, Microsoft YaHei, Microsoft JhengHei;
// Linux: Noto Sans CJK, then the older families), else Noto Sans CJK (SIL OFL) put in the "fonts" folder next to the program.
// Japanese has its own font built in (M PLUS 1p).
CandList Candidates(int lang, bool bold) {
#ifdef _WIN32
    static const Cand ko[] = {{"malgun.ttf", 0}, {"gulim.ttc", 0}, {"NotoSansCJK-Regular.ttc", 1}, {"NotoSansCJKkr-Regular.otf", 0}};
    static const Cand zhs[] = {{"msyh.ttc", 0}, {"simsun.ttc", 0}, {"NotoSansCJK-Regular.ttc", 2}, {"NotoSansCJKsc-Regular.otf", 0}};
    static const Cand zht[] = {{"msjh.ttc", 0}, {"mingliu.ttc", 0}, {"NotoSansCJK-Regular.ttc", 3}, {"NotoSansCJKtc-Regular.otf", 0}};
    static const Cand koB[] = {{"malgunbd.ttf", 0}, {"NotoSansCJK-Bold.ttc", 1}, {"NotoSansCJKkr-Bold.otf", 0}};
    static const Cand zhsB[] = {{"msyhbd.ttc", 0}, {"NotoSansCJK-Bold.ttc", 2}, {"NotoSansCJKsc-Bold.otf", 0}};
    static const Cand zhtB[] = {{"msjhbd.ttc", 0}, {"NotoSansCJK-Bold.ttc", 3}, {"NotoSansCJKtc-Bold.otf", 0}};
#else
    static const Cand ko[] = {{"NotoSansCJK-Regular.ttc", 1}, {"NotoSansCJKkr-Regular.otf", 0}, {"NotoSansKR-Regular.otf", 0}, {"NanumGothic.ttf", 0},
                              {"UnDotum.ttf", 0}, {"DroidSansFallbackFull.ttf", 0}, {"wqy-zenhei.ttc", 0}};
    static const Cand zhs[] = {{"NotoSansCJK-Regular.ttc", 2}, {"NotoSansCJKsc-Regular.otf", 0}, {"NotoSansSC-Regular.otf", 0}, {"wqy-zenhei.ttc", 0},
                               {"wqy-microhei.ttc", 0}, {"DroidSansFallbackFull.ttf", 0}};
    static const Cand zht[] = {{"NotoSansCJK-Regular.ttc", 3}, {"NotoSansCJKtc-Regular.otf", 0}, {"NotoSansTC-Regular.otf", 0}, {"wqy-zenhei.ttc", 0},
                               {"wqy-microhei.ttc", 0}, {"DroidSansFallbackFull.ttf", 0}};
    static const Cand koB[] = {{"NotoSansCJK-Bold.ttc", 1}, {"NotoSansCJKkr-Bold.otf", 0}, {"NotoSansKR-Bold.otf", 0}, {"NanumGothicBold.ttf", 0}};
    static const Cand zhsB[] = {{"NotoSansCJK-Bold.ttc", 2}, {"NotoSansCJKsc-Bold.otf", 0}, {"NotoSansSC-Bold.otf", 0}};
    static const Cand zhtB[] = {{"NotoSansCJK-Bold.ttc", 3}, {"NotoSansCJKtc-Bold.otf", 0}, {"NotoSansTC-Bold.otf", 0}};
#endif
    if (bold) return lang == L_KO ? L(koB) : lang == L_ZHS ? L(zhsB) : L(zhtB);
    return lang == L_KO ? L(ko) : lang == L_ZHS ? L(zhs) : L(zht);
}

CjkFont FindCjk(const std::string& programDir, int lang, bool bold = false) {
    const CandList list = Candidates(lang, bold);
    for (size_t i = 0; i < list.n; ++i) {
        const std::string path = plat::FindFont(programDir, list.c[i].name);
        if (path.empty()) continue;
        if (const FontFile* f = LoadFontFile(path))
            if (FontIndexOk(*f, list.c[i].index)) return {f, list.c[i].index};
    }
    return {};
}
}  // namespace

bool LangFontMissing() { return gLangFontMissing; }

// ---- fonts: the project's launcher's (Barlow Condensed; M PLUS 1p for Japanese); Cyrillic from Fira Sans Condensed (built in,
// as MGO1 Host's main font); Korean and Chinese from the system's fonts (MGO1 Host's way) --------------------------------------
void BuildFonts(const std::string& programDir) {
    ImGuiIO& io = ImGui::GetIO();
    io.Fonts->Clear();
    const float S = ui::S;
    const int lang = CurLang();
    {
        ImFontGlyphRangesBuilder b;
        b.AddRanges(io.Fonts->GetGlyphRangesDefault());
        b.AddText(AllText(lang).c_str());
        for (int i = 0; i < L_COUNT; ++i) b.AddText(kLangNames[i]);
        b.AddText("\xE2\x80\xA6\xE2\x80\x9C\xE2\x80\x9D\xE2\x80\x98\xE2\x80\x99\xC2\xB0\xC5\x92\xC5\x93\xE2\x84\x96");
        gRanges.clear();
        b.BuildRanges(&gRanges);
        // the title font draws the page titles, TEAM SELECT's title and the dashboard's state only: its Japanese, Korean
        // and Chinese glyphs are those (every glyph of the language at 32 px and more would make the atlas 3 times larger)
        ImFontGlyphRangesBuilder tb;
        tb.AddRanges(io.Fonts->GetGlyphRangesDefault());
        tb.AddText(PrefixText(lang, {"t_", "s_", "l_ts_title"}).c_str());
        gTitleRanges.clear();
        tb.BuildRanges(&gTitleRanges);
        for (int i = 0; i < L_COUNT; ++i) {
            ImFontGlyphRangesBuilder nb;
            nb.AddText(kLangNames[i]);
            gNameRanges[i].clear();
            nb.BuildRanges(&gNameRanges[i]);
        }
    }
    static const ImWchar kCyrillic[] = {0x0400, 0x052F, 0x2116, 0x2116, 0};
    const void *reg = nullptr, *bold = nullptr, *mono = nullptr, *ja = nullptr, *jaBold = nullptr, *cyr = nullptr, *cyrBold = nullptr;
    size_t nReg = 0, nBold = 0, nMono = 0, nJa = 0, nJaBold = 0, nCyr = 0, nCyrBold = 0;
    plat::Resource(IDR_FONT_REGULAR, reg, nReg);
    plat::Resource(IDR_FONT_BOLD, bold, nBold);
    plat::Resource(IDR_FONT_MONO, mono, nMono);
    plat::Resource(IDR_FONT_JA, ja, nJa);
    plat::Resource(IDR_FONT_JA_BOLD, jaBold, nJaBold);
    plat::Resource(IDR_FONT_CYR, cyr, nCyr);
    plat::Resource(IDR_FONT_CYR_BOLD, cyrBold, nCyrBold);
    // Korean, Chinese: the language's font, and each language's own name in the list (OPTIONS)
    const bool sysCjk = lang == L_KO || lang == L_ZHS || lang == L_ZHT;
    const CjkFont main = sysCjk ? FindCjk(programDir, lang) : CjkFont{};
    CjkFont mainBold = sysCjk ? FindCjk(programDir, lang, true) : CjkFont{};
    if (!mainBold.file) mainBold = main;
    CjkFont names[L_COUNT];
    for (int i : {L_KO, L_ZHS, L_ZHT}) names[i] = i == lang && main.file ? main : FindCjk(programDir, i);
    // no Korean font: Hangul is missing (OPTIONS says so in English); no Chinese font: M PLUS 1p's kanji stand in
    gLangFontMissing = sysCjk && !main.file;
    // cjk: the glyphs taken from the Japanese, Korean or Chinese font (nullptr: none)
    auto add = [&](const void* data, size_t size, float px, bool isBold, const ImWchar* cjk) {
        ImFontConfig c;
        c.FontDataOwnedByAtlas = false;
        c.OversampleH = 2; c.OversampleV = 1;
        ImFont* font = io.Fonts->AddFontFromMemoryTTF((void*)data, (int)size, std::round(px), &c, gRanges.Data);
        auto merge = [&](const void* d, size_t n, int index, float scale, float offset, const ImWchar* ranges) {
            if (!d || !n) return;
            ImFontConfig m;
            m.MergeMode = true; m.FontDataOwnedByAtlas = false; m.FontNo = index;
            m.OversampleH = 1; m.OversampleV = 1; m.PixelSnapH = true;
            m.GlyphOffset = ImVec2(0, -std::round(px * offset));
            io.Fonts->AddFontFromMemoryTTF((void*)d, (int)n, std::round(px * scale), &m, ranges);
        };
        // (ImGui keeps the first font's glyph when merged fonts share one: the language's own font goes first)
        // Cyrillic (Russian, and the name Русский in every language) from Fira Sans Condensed, Barlow having none
        merge(isBold && cyrBold ? cyrBold : cyr, isBold && cyrBold ? nCyrBold : nCyr, 0, 0.98f, 0.0f, kCyrillic);
        const void* jd = isBold && jaBold ? jaBold : ja;
        const size_t jn = isBold && jaBold ? nJaBold : nJa;
        // Japanese: every glyph of the language's strings from M PLUS 1p
        if (lang == L_JA && cjk) merge(jd, jn, 0, 0.92f, 0.06f, cjk);
        // Korean, Chinese: the system's font for the language (M PLUS 1p's kanji for Chinese when there is none)
        if (sysCjk && cjk) {
            const CjkFont& f = isBold ? mainBold : main;
            if (f.file) merge(f.file->data.data(), f.file->data.size(), f.index, 0.94f, 0.06f, cjk);
            else if (lang != L_KO) merge(jd, jn, 0, 0.92f, 0.06f, cjk);
        }
        // the other languages' own names (OPTIONS > LANGUAGE): 日本語 from M PLUS 1p, 한국어 and 中文 from their fonts
        if (!cjk) return font;
        merge(jd, jn, 0, 0.92f, 0.06f, gNameRanges[L_JA].Data);
        for (int i : {L_KO, L_ZHS, L_ZHT}) {
            if (names[i].file) merge(names[i].file->data.data(), names[i].file->data.size(), names[i].index, 0.94f, 0.06f, gNameRanges[i].Data);
            else if (i != L_KO) merge(jd, jn, 0, 0.92f, 0.06f, gNameRanges[i].Data);     // 中文 from M PLUS 1p's kanji
        }
        return font;
    };
    ui::F.hero = add(bold, nBold, 44 * S, true, nullptr);            // ("MPO HOST": Latin only)
    ui::F.title = add(bold, nBold, 32 * S, true, gTitleRanges.Data);
    ui::F.page = add(bold, nBold, 22 * S, true, gRanges.Data);
    ui::F.row = add(bold, nBold, 18 * S, true, gRanges.Data);
    ui::F.body = add(reg, nReg, 17.5f * S, false, gRanges.Data);
    ui::F.small = add(bold, nBold, 14.5f * S, true, gRanges.Data);
    {
        ImFontConfig c;
        c.FontDataOwnedByAtlas = false;
        ui::F.mono = io.Fonts->AddFontFromMemoryTTF((void*)mono, (int)nMono, std::round(14 * S), &c, io.Fonts->GetGlyphRangesDefault());
        // the log's Cyrillic, Japanese, Korean and Chinese (a server message in the program's language)
        ImFontConfig m;
        m.MergeMode = true; m.FontDataOwnedByAtlas = false; m.OversampleH = 1; m.OversampleV = 1; m.PixelSnapH = true;
        if (cyr) io.Fonts->AddFontFromMemoryTTF((void*)cyr, (int)nCyr, std::round(14 * S), &m, kCyrillic);
        if (lang == L_JA && ja) io.Fonts->AddFontFromMemoryTTF((void*)ja, (int)nJa, std::round(14 * S * 0.92f), &m, gRanges.Data);
        if (sysCjk && main.file) { m.FontNo = main.index; io.Fonts->AddFontFromMemoryTTF((void*)main.file->data.data(), (int)main.file->data.size(), std::round(14 * S * 0.94f), &m, gRanges.Data); }
    }
    io.FontDefault = ui::F.body;
    io.Fonts->Build();
    io.Fonts->ClearInputData();                   // the atlas keeps the glyphs; the system fonts' files can go
    gFontCache.clear();
}

// ---- the SaveMPO logo ------------------------------------------------------------------------------------------------------------
int ScaleLogo(const std::vector<unsigned char>& rgba, int w0, int h0, int height, std::vector<unsigned char>& out) {
    if (rgba.empty() || height < 4 || w0 <= 0 || h0 <= 0) return 0;
    const int w = std::max(1, (int)std::lround((double)w0 * height / h0)), h = height;
    out.assign((size_t)w * h * 4, 0);
    const double sx = (double)w0 / w, sy = (double)h0 / h;
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            const double x0 = x * sx, x1 = (x + 1) * sx, y0 = y * sy, y1 = (y + 1) * sy;
            double acc[4] = {0, 0, 0, 0}, area = 0;
            for (int yy = (int)y0; yy < (int)std::ceil(y1) && yy < h0; ++yy) {
                const double wy = std::min(y1, yy + 1.0) - std::max(y0, (double)yy);
                for (int xx = (int)x0; xx < (int)std::ceil(x1) && xx < w0; ++xx) {
                    const double wgt = wy * (std::min(x1, xx + 1.0) - std::max(x0, (double)xx));
                    const unsigned char* p = &rgba[((size_t)yy * w0 + xx) * 4];
                    const double a = p[3] / 255.0;
                    acc[0] += p[0] * a * wgt; acc[1] += p[1] * a * wgt; acc[2] += p[2] * a * wgt; acc[3] += a * wgt;
                    area += wgt;
                }
            }
            unsigned char* q = &out[((size_t)y * w + x) * 4];
            const double a = area > 0 ? acc[3] / area : 0;
            for (int c = 0; c < 3; ++c) q[c] = (unsigned char)(a > 0 ? std::min(255.0, acc[c] / area / a + 0.5) : 0);
            q[3] = (unsigned char)std::min(255.0, a * 255 + 0.5);
        }
    return w;
}

// ---- the layout check and the screenshots ---------------------------------------------------------------------------------------------
namespace {

// a page of the made-up server drawn in five frames (the answers come, the boxes open), the layout noted in the last
void DrawPage(App& app, Target& t, int page, int w, int h) {
    ImGuiIO& io = ImGui::GetIO();
    // a picture lower down the page takes more frames: the answer of the server, the page's height, the scroll, the draw
    int frames = 5;
    for (int fr = 0; fr < frames; ++fr) {
        if (fr == 0) { app.SetDemoPage(page); if (app.DemoScrolls()) frames = 9; }
        ui::gLayoutCheck = fr == frames - 1;
        ui::gLayout.clear();
        t.NewFrame();
        io.DisplaySize = ImVec2((float)w, (float)h);
        io.DisplayFramebufferScale = ImVec2(1, 1);
        const ImVec2 m = app.DemoMouse(page);
        if (m.x >= 0 && fr >= 2) io.AddMousePosEvent(m.x * w, m.y * h);
        else io.AddMousePosEvent(-FLT_MAX, -FLT_MAX);
        ImGui::NewFrame();
        app.Frame((float)w, (float)h);
        ImGui::Render();
        if (fr == frames - 1 && !t.layoutOnly) t.Draw();   // (only the last frame is looked at: the others would cost most of a self-test's time)
    }
    ui::gLayoutCheck = false;
}

// what the last frame drew: texts cut or pushed out of their cell, texts on top of each other
void CheckLayout(FILE* rep, const char* where, int& errors, int& small, int& tight) {
    const auto& L = ui::gLayout;
    auto vis = [](const ui::LayoutItem& it) { return it.b.x > it.ca.x && it.a.x < it.cb.x && it.b.y > it.ca.y && it.a.y < it.cb.y; };
    for (size_t i = 0; i < L.size(); ++i) {
        const auto& it = L[i];
        if (!vis(it) || it.text.empty()) continue;
        if (it.fit == 3) { fprintf(rep, "%s: CUT \"%s\"\n", where, it.text.c_str()); ++errors; }
        else if (it.fit == 2) { fprintf(rep, "%s: small font \"%s\"\n", where, it.text.c_str()); ++small; }
        else if (it.fit == 1) ++tight;
        if (it.a.x < it.ca.x - 1 || it.b.x > it.cb.x + 1) { fprintf(rep, "%s: OUT OF ITS AREA (x) \"%s\"\n", where, it.text.c_str()); ++errors; }
    }
    for (size_t i = 0; i < L.size(); ++i)
        for (size_t j = i + 1; j < L.size(); ++j) {
            const auto& A = L[i]; const auto& B = L[j];
            if (A.list != B.list || !vis(A) || !vis(B) || A.text.empty() || B.text.empty()) continue;
            const float ix = std::min(A.b.x, B.b.x) - std::max(A.a.x, B.a.x), iy = std::min(A.b.y, B.b.y) - std::max(A.a.y, B.a.y);
            if (ix <= 1 || iy <= 1) continue;
            auto in = [](const ui::LayoutItem& o, const ui::LayoutItem& x) { return x.a.x >= o.a.x - 1 && x.a.y >= o.a.y - 1 && x.b.x <= o.b.x + 1 && x.b.y <= o.b.y + 1; };
            if ((A.box && in(A, B)) || (B.box && in(B, A))) continue;
            fprintf(rep, "%s: OVERLAP \"%s\" / \"%s\"\n", where, A.text.c_str(), B.text.c_str());
            ++errors;
        }
}

int Run(App& app, const std::string& out, Target& t, const std::vector<std::pair<int, int>>& sizes, const std::vector<float>& scales, bool allLangs,
        bool pictures, bool langFolders, int onlyLang = -1) {
    plat::MakeDirs(out);
    FILE* rep = plat::Open(plat::Join(out, "layout_report.txt"), "wb");
    if (!rep) return 2;
    int errors = 0, small = 0, tight = 0, saved = 0;
    for (size_t si = 0; si < sizes.size(); ++si) {
        const int w = sizes[si].first, h = sizes[si].second;
        if (!t.Begin(w, h)) { fprintf(rep, "%dx%d: no picture\n", w, h); ++errors; continue; }
        const int l0 = onlyLang >= 0 ? onlyLang : 0, l1 = onlyLang >= 0 ? onlyLang + 1 : allLangs ? (int)L_COUNT : 1;
        for (int lang = l0; lang < l1; ++lang) {
            SetLang(lang);
            ui::S = scales[si];
            app.cfg.scale = 1.0f;
            ui::Theme();
            t.Fonts();
            fprintf(rep, "%dx%d %s: font atlas %d x %d%s\n", w, h, kLangCodes[lang], ImGui::GetIO().Fonts->TexWidth, ImGui::GetIO().Fonts->TexHeight,
                    gLangFontMissing ? ", no font for the language on this computer" : "");
            std::string dir = out;
            if (langFolders && lang != L_EN) { dir = plat::Join(out, kLangCodes[lang]); plat::MakeDirs(dir); }
            else if (!langFolders) { dir = plat::Join(out, std::to_string(w) + "x" + std::to_string(h)); plat::MakeDirs(dir); }
            // every page and state with an MPO+ host shown (green), then again with an MPO host (red: mpo_<page>)
            for (int game : {GAME_PLUS, GAME_MPO}) {
                app.SetDemoGame(game);
                for (int page = 0; page < App::DEMO_COUNT; ++page) {
                    if (game == GAME_MPO && (App::DemoMpoOnly(page) || App::DemoOnce(page))) continue;
                    DrawPage(app, t, page, w, h);
                    const std::string name = std::string(game == GAME_MPO ? "mpo_" : "") + App::DemoName(page);
                    char where[160];
                    snprintf(where, sizeof where, "%dx%d %s %s", w, h, kLangCodes[lang], name.c_str());
                    CheckLayout(rep, where, errors, small, tight);
                    if (pictures) {
                        const std::string file = (langFolders ? std::string() : std::string(kLangCodes[lang]) + "_") + name + ".png";
                        if (t.Save(plat::Join(dir, file))) ++saved;
                    }
                }
            }
            app.SetDemoGame(GAME_PLUS);
            fflush(rep);
        }
        t.End();
    }
    fprintf(rep, "summary: %d errors, %d texts in the small font, %d without the letter spacing, %d pictures\n", errors, small, tight, saved);
    fclose(rep);
    SetLang(L_EN);
    return errors ? 1 : 0;
}

}  // namespace

// QUICK SETUP's GO to its end, the pictures of its page and of the dashboard after it (--shots <folder> --quick ...)
int QuickProof(App& app, const std::string& out, Target& t, int w, int h) {
    plat::MakeDirs(out);
    FILE* rep = plat::Open(plat::Join(out, "quick_report.txt"), "wb");
    if (!rep) return 2;
    if (!t.Begin(w, h)) { fprintf(rep, "no picture\n"); fclose(rep); return 2; }
    SetLang(L_EN);
    ui::S = std::max(1.0f, std::round(h / 720.0f * 4) / 4);
    app.cfg.scale = 1.0f;
    ui::Theme();
    t.Fonts();
    ImGuiIO& io = ImGui::GetIO();
    auto frame = [&] {
        t.NewFrame();
        io.DisplaySize = ImVec2((float)w, (float)h);
        io.DisplayFramebufferScale = ImVec2(1, 1);
        io.AddMousePosEvent(-FLT_MAX, -FLT_MAX);
        ImGui::NewFrame();
        app.Frame((float)w, (float)h);
        ImGui::Render();
        t.Draw();
        plat::SleepMs(50);
    };
    std::string report;
    const uint64_t t0 = plat::TickMs();
    bool installShot = false;
    while (!app.QuickProofTick(report) && plat::TickMs() - t0 < 180ull * 60 * 1000) {        // (the install builds the game program: up to an hour, more on a busy machine)
        frame();
        if (!installShot && plat::TickMs() - t0 > 20000) { t.Save(plat::Join(out, "quick_running.png")); installShot = true; }
    }
    frame();
    t.Save(plat::Join(out, "quick.png"));
    fprintf(rep, "%s", report.empty() ? "not ended within 3 hours\n" : report.c_str());
    fprintf(rep, "seconds: %llu\n", (unsigned long long)((plat::TickMs() - t0) / 1000));
    const bool ok = app.QuickProofOk();
    if (ok) {
        for (int i = 0; i < 100; ++i) frame();               // (QUICK SETUP shows the dashboard 2.5 s after the end)
        t.Save(plat::Join(out, "dashboard.png"));
    }
    fprintf(rep, "result: %s\n", ok ? "ONLINE" : "NOT ONLINE");
    fclose(rep);
    t.End();
    return ok ? 0 : 1;
}

// the real server's pages (--shots <folder> --live ...): each page of a host of each game (MPO red, MPO+ green), drawn
// for a few seconds of frames so the server's answers come in, then saved; layout_report.txt as the self-test's
int LiveShots(App& app, const std::string& out, Target& t, int w, int h) {
    plat::MakeDirs(out);
    FILE* rep = plat::Open(plat::Join(out, "layout_report.txt"), "wb");
    if (!rep) return 2;
    if (!t.Begin(w, h)) { fprintf(rep, "no picture\n"); fclose(rep); return 2; }
    SetLang(L_EN);
    ui::S = std::max(1.0f, std::round(h / 720.0f * 4) / 4);
    app.cfg.scale = 1.0f;
    ui::Theme();
    t.Fonts();
    ImGuiIO& io = ImGui::GetIO();
    auto frames = [&](int n, const std::function<bool()>& until) {
        for (int fr = 0; fr < n; ++fr) {
            ui::gLayoutCheck = fr == n - 1;
            ui::gLayout.clear();
            t.NewFrame();
            io.DisplaySize = ImVec2((float)w, (float)h);
            io.DisplayFramebufferScale = ImVec2(1, 1);
            io.AddMousePosEvent(-FLT_MAX, -FLT_MAX);
            ImGui::NewFrame();
            app.Frame((float)w, (float)h);
            ImGui::Render();
            t.Draw();
            plat::SleepMs(40);
            if (until && until() && fr < n - 2) fr = n - 2;      // one more frame, the layout noted
        }
        ui::gLayoutCheck = false;
    };
    std::string why;
    int waited = 0;
    while (!app.LiveReady(&why) && waited < 1500) { frames(1, nullptr); ++waited; }
    if (!app.LiveReady(&why)) { fprintf(rep, "not ready: %s\n", why.c_str()); fclose(rep); t.End(); return 2; }
    int errors = 0, small = 0, tight = 0, saved = 0;
    std::vector<std::pair<int, int>> pick;                  // the first host of each game
    for (const auto& hg : app.LiveHosts()) {
        bool have = false;
        for (const auto& p : pick) have = have || p.second == hg.second;
        if (!have) pick.push_back(hg);
    }
    struct Shot { int page, tab; float scroll; int unit; const char* name; };
    std::vector<Shot> shots;
    for (int p = 0; p < PG_COUNT; ++p) shots.push_back({p, p == PG_GAME ? 0 : 3, 0, 0, nullptr});
    shots.push_back({PG_GAME, 1, 0, 0, "game_rotation"});
    shots.push_back({PG_GAME, 2, 0, 0, "game_detailed"});
    shots.push_back({PG_GAME, 3, 0, 0, "game_hostinfo"});
    shots.push_back({PG_GAME, 4, 0, 0, "game_weapons"});
    shots.push_back({PG_DOLLS, 3, 620, 0, "dolls_each"});
    shots.push_back({PG_DOLLS, 3, -1, 2, "dolls_team_select"});
    for (const auto& hg : pick) {
        const char* g = hg.second == GAME_MPO ? "mpo" : "plus";
        for (const Shot& sh : shots) {
            app.SetLivePage(sh.page, hg.first, sh.tab, sh.scroll * ui::S / 1.5f, sh.unit);
            frames(60, nullptr);                                  // about 3 s: the page's calls answered
            char where[128];
            snprintf(where, sizeof where, "live %s %s", g, sh.name ? sh.name : App::PageName(sh.page));
            CheckLayout(rep, where, errors, small, tight);
            const std::string file = std::string(g) + "_" + (sh.name ? sh.name : App::PageName(sh.page)) + ".png";
            if (t.Save(plat::Join(out, file))) ++saved;
        }
    }
    // SAVE A PROBLEM REPORT, with the server's part, beside the pictures (tests/panel/check_report.py --zip searches it)
    app.SaveReport(out);
    for (int i = 0; i < 3000 && app.ReportBusy(); ++i) frames(1, nullptr);
    const bool full = !app.ReportPath().empty() && app.ReportNote().empty();
    fprintf(rep, "problem report: %s\n", full ? "written, with the server's part" : app.ReportNote().empty() ? "NOT WRITTEN" : app.ReportNote().c_str());
    if (!full) ++errors;
    fprintf(rep, "summary: %d errors, %d texts in the small font, %d without the letter spacing, %d pictures\n", errors, small, tight, saved);
    fclose(rep);
    t.End();
    return errors ? 1 : 0;
}

int SelfTest(App& app, const std::string& out, Target& t, int onlyLang) {
    return Run(app, out, t, {{1280, 720}, {1600, 900}, {1920, 1080}}, {1.0f, 1.25f, 1.5f}, true, !t.layoutOnly, false, onlyLang);
}

int Shots(App& app, const std::string& out, Target& t, int w, int h, bool allLangs, int onlyLang) {
    return Run(app, out, t, {{w, h}}, {std::max(1.0f, std::round(h / 720.0f * 4) / 4)}, allLangs, true, true, onlyLang);
}

}  // namespace gui
