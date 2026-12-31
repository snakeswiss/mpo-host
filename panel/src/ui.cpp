// ui.h
#include "ui.h"
#include "i18n.h"
#include "sound.h"
#include "imgui_internal.h"
#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstring>

namespace ui {

Fonts F;
float S = 1.0f;
bool gLayoutCheck = false;
std::vector<LayoutItem> gLayout;
ArtTex gPattern, gEmblem, gHatch, gGameFont;

// the font sheet: cells of 14 x 21.33 pixels, row 0 = 0x20..0x3F, row 1 = 0x40..0x5F; the capitals' ink from y 4 to
// 15 of a row (measured on ULUS10290's ntmenu2 sheet: row sums of the alpha). Glyph widths: the ink of each cell.
static int sGlyphW[64];
static bool sGlyphReady = false;
void SetGameFontWidths(const uint32_t* px, int w, int h) {
    sGlyphReady = false;
    if (!px || w != 448 || h != 64) return;
    for (int c = 0; c < 64; ++c) {
        const int cx = (c % 32) * 14, y0 = (c / 32) * 21;
        int right = -1;
        for (int x = 0; x < 14; ++x) {
            if (x == 13 && right < 12) break;        // (ink in the last column alone is the next glyph's soft edge: B, before C)
            for (int y = y0; y < y0 + 20; ++y)
                if ((px[y * w + cx + x] >> 24) > 40) right = std::max(right, x);
        }
        sGlyphW[c] = right < 0 ? 5 : right + 1;
    }
    sGlyphReady = true;
}

static bool GameChars(const char* t) {
    for (const unsigned char* p = (const unsigned char*)t; *p; ++p) if (*p < 0x20 || *p > 0x7E) return false;
    return true;
}

float GameTextWidth(const char* text, float cap) {
    const float k = cap / 12.0f;
    float w = 0;
    for (const unsigned char* p = (const unsigned char*)text; *p; ++p) {
        int c = toupper(*p) - 0x20;
        if (c < 0 || c >= 64) c = 0;
        w += (sGlyphW[c] + 1.5f) * k;
    }
    return w;
}

bool GameText(ImDrawList* dl, ImVec2 pos, float cap, ImU32 col, const char* text, float maxW) {
    if (!gGameFont.tex || !sGlyphReady || LangIsCjk() || !GameChars(text)) return false;
    float k = cap / 12.0f;
    const float full = GameTextWidth(text, cap);
    if (full > maxW && full > 0) k *= std::max(0.7f, maxW / full);
    float x = pos.x;
    for (const unsigned char* p = (const unsigned char*)text; *p; ++p) {
        int c = toupper(*p) - 0x20;
        if (c < 0 || c >= 64) c = 0;
        // only the glyph's own ink: its cell's columns 0 .. width and the rows 1 .. 18.8 of its row (rows are 64 / 3
        // pixels apart; the next row's ink starts 0.3 pixel after a cell's last row and every glyph's ink starts at
        // column 0, so a full cell would blend the neighbours' edges in with the texture's filtering)
        const float cx = (float)((c % 32) * 14), rowTop = (float)(c / 32) * (64.0f / 3.0f);
        const float sx0 = cx + 0.5f, sx1 = cx + std::min(13.5f, sGlyphW[c] + 0.5f), sy0 = rowTop + 1.0f, sy1 = rowTop + 18.8f;
        const ImVec2 a(std::round(x), std::round(pos.y + (sy0 - rowTop - 4.0f) * k));
        const ImVec2 b(a.x + (sx1 - sx0) * k, a.y + (sy1 - sy0) * k);
        if (c != 0) dl->AddImage(gGameFont.tex, a, b, ImVec2(sx0 / 448.0f, sy0 / 64.0f), ImVec2(sx1 / 448.0f, sy1 / 64.0f), col);
        x += (sGlyphW[c] + 1.5f) * k;
    }
    Note(dl, pos, ImVec2(std::min(x, pos.x + maxW), pos.y + cap), text, 0);
    return true;
}
static std::string sHelpTitle, sHelpText, sNextTitle, sNextText;

// ---- palettes: the project's PC program (neutral, MPO, MPO+) -------------------------------------------
static const Palette kPalettes[3] = {
    {C(0x060606), C(0x2A2622), C(0xD4CDB9), C(0xA8A090), C(0x0A0A0A), C(0xD4CDB9), C(0x000000, 0xA0), C(0x3A3836), C(0x5E5A55), C(0xFFFFFF),
     C(0xB5B0A6), C(0x77736C), C(0x8CC63F), C(0xF0B83A), C(0xF05050), C(0xE6E0D0)},
    {C(0x000000), C(0x701000), C(0xDE1010), C(0x9A0A0A), C(0xFFFFFF), C(0xDE1010), C(0x000000, 0xA8), C(0x3A3A3A), C(0x8C8C8C), C(0xFFFFFF),
     C(0xB5B0A6), C(0x77736C), C(0x8CC63F), C(0xF0B83A), C(0xFF5A4A), C(0xD4CDB9)},
    {C(0x0C1008), C(0x3E5A1C), C(0xA50808), C(0x700606), C(0xFFFFFF), C(0x84B539), C(0x000000, 0x9C), C(0x4A5A30), C(0x6E5D4E), C(0xFFFFFF),
     C(0xC6CFB4), C(0x7F8A6C), C(0x9CD04A), C(0xF0B83A), C(0xFF5A4A), C(0xD3CAC0)},
};
static int gTheme = TH_NEUTRAL;
const Palette& Pal() { return kPalettes[gTheme]; }
void SetTheme(int t) { gTheme = t < 0 || t > 2 ? TH_NEUTRAL : t; }
int ActiveTheme() { return gTheme; }

ImU32 Alpha(ImU32 c, float a) {
    const unsigned al = (unsigned)std::lround(((c >> 24) & 0xFF) * std::clamp(a, 0.0f, 1.0f));
    return (c & 0x00FFFFFF) | (al << 24);
}
ImU32 Mix(ImU32 a, ImU32 b, float t) {
    auto ch = [&](int s) { return (ImU32)std::lround(((a >> s) & 0xFF) * (1 - t) + ((b >> s) & 0xFF) * t) << s; };
    return ch(0) | ch(8) | ch(16) | ch(24);
}

// ---- sounds and help ------------------------------------------------------------------------------------------------------
static bool BackId(const char* id) { return !strcmp(id, "no") || strstr(id, "cancel") || strstr(id, "back") || !strcmp(id, "disconnect"); }
void ClickSound(const char* id) { sound::Play(id && BackId(id) ? sound::BACK : sound::CONFIRM); }
void CursorSound() { sound::Play(sound::CURSOR); }
void TabSound() { sound::Play(sound::TAB); }
void ErrorSound() { sound::Play(sound::FAIL); }

void SetHelp(const std::string& t, const std::string& x) { sNextTitle = t; sNextText = x; }
void Frame() {
    sHelpTitle = sNextTitle;
    sHelpText = sNextText;
    sNextTitle.clear();
    sNextText.clear();
}
const std::string& HelpTitle() { return sHelpTitle; }
const std::string& HelpText() { return sHelpText; }

void Note(ImDrawList* dl, ImVec2 a, ImVec2 b, const char* text, int fit, bool box) {
    if (!gLayoutCheck || !text) return;
    gLayout.push_back({a, b, dl->GetClipRectMin(), dl->GetClipRectMax(), text, fit, box, dl});
}

// ---- text ------------------------------------------------------------------------------------------------------------------
float RowSpacing() { return LangIsCjk() ? 0.0f : 0.9f * S; }

static unsigned NextCp(const char*& p) {
    unsigned c = 0;
    const int n = ImTextCharFromUtf8(&c, p, nullptr);
    p += n ? n : 1;
    return c;
}

float SpacedWidth(ImFont* f, float size, const char* text, float spacing) {
    float w = 0;
    for (const char* p = text; *p;) w += f->GetCharAdvance((ImWchar)NextCp(p)) * size / f->FontSize + spacing;
    return w > 0 ? w - spacing : 0;
}

static void Spaced(ImDrawList* dl, ImFont* f, float size, ImVec2 pos, ImU32 col, const char* text, float spacing) {
    if (spacing == 0) { dl->AddText(f, size, ImVec2(std::floor(pos.x), std::floor(pos.y)), col, text); return; }
    float x = pos.x;
    char buf[8];
    for (const char* p = text; *p;) {
        const char* s0 = p;
        const unsigned c = NextCp(p);
        const size_t n = (size_t)(p - s0);
        memcpy(buf, s0, n);
        buf[n] = 0;
        dl->AddText(f, size, ImVec2(std::floor(x), std::floor(pos.y)), col, buf);
        x += f->GetCharAdvance((ImWchar)c) * size / f->FontSize + spacing;
    }
}

void SpacedText(ImDrawList* dl, ImFont* f, float size, ImVec2 pos, ImU32 col, const char* text, float spacing) {
    Spaced(dl, f, size, pos, col, text, spacing);
    Note(dl, pos, ImVec2(pos.x + SpacedWidth(f, size, text, spacing), pos.y + size), text);
}

static std::string Cut(ImFont* f, const char* text, float maxW) {
    const float dots = SpacedWidth(f, f->FontSize, "...", 0);
    std::string out;
    float w = 0;
    for (const char* p = text; *p;) {
        const char* s0 = p;
        const float cw = f->GetCharAdvance((ImWchar)NextCp(p));
        if (w + cw + dots > maxW) break;
        w += cw;
        out.append(s0, p);
    }
    return out + "...";
}

float FitWidth(ImFont* f, const char* text, float maxW, float spacing) {
    float w = SpacedWidth(f, f->FontSize, text, spacing);
    if (w <= maxW) return w;
    w = SpacedWidth(f, f->FontSize, text, 0);
    if (w <= maxW) return w;
    ImFont* sf = F.small && F.small->FontSize < f->FontSize ? F.small : f;
    w = SpacedWidth(sf, sf->FontSize, text, 0);
    if (w <= maxW) return w;
    return SpacedWidth(sf, sf->FontSize, Cut(sf, text, maxW).c_str(), 0);
}

float FitText(ImDrawList* dl, ImFont* f, ImVec2 pos, float maxW, ImU32 col, const char* text, float spacing) {
    const float size = f->FontSize;
    float w = SpacedWidth(f, size, text, spacing);
    if (w <= maxW) { Spaced(dl, f, size, pos, col, text, spacing); Note(dl, pos, ImVec2(pos.x + w, pos.y + size), text, 0); return w; }
    w = SpacedWidth(f, size, text, 0);
    if (w <= maxW) { Spaced(dl, f, size, pos, col, text, 0); Note(dl, pos, ImVec2(pos.x + w, pos.y + size), text, 1); return w; }
    ImFont* sf = F.small && F.small->FontSize < size ? F.small : f;
    const ImVec2 sp(pos.x, pos.y + (size - sf->FontSize) * 0.5f);
    w = SpacedWidth(sf, sf->FontSize, text, 0);
    if (w <= maxW) { Spaced(dl, sf, sf->FontSize, sp, col, text, 0); Note(dl, sp, ImVec2(sp.x + w, sp.y + sf->FontSize), text, 2); return w; }
    const std::string cut = Cut(sf, text, maxW);
    w = SpacedWidth(sf, sf->FontSize, cut.c_str(), 0);
    Spaced(dl, sf, sf->FontSize, sp, col, cut.c_str(), 0);
    Note(dl, sp, ImVec2(sp.x + w, sp.y + sf->FontSize), text, 3);
    return w;
}

void DrawText(ImDrawList* dl, ImFont* f, ImVec2 pos, ImU32 col, const char* text) {
    dl->AddText(f, f->FontSize, pos, col, text);
    const ImVec2 sz = f->CalcTextSizeA(f->FontSize, FLT_MAX, 0, text);
    Note(dl, pos, ImVec2(pos.x + sz.x, pos.y + sz.y), text);
}

float WrappedHeight(ImFont* f, float width, const char* text) { return f->CalcTextSizeA(f->FontSize, FLT_MAX, width, text).y; }

float Wrapped(ImDrawList* dl, ImFont* f, ImVec2 pos, float width, ImU32 col, const char* text, float size) {
    if (size <= 0) size = f->FontSize;
    dl->AddText(f, size, pos, col, text, nullptr, width);
    const ImVec2 sz = f->CalcTextSizeA(size, FLT_MAX, width, text);
    Note(dl, pos, ImVec2(pos.x + std::min(sz.x, width), pos.y + sz.y), text, 0, true);
    return sz.y;
}

std::string Upper(const std::string& s) {
    std::string o;
    for (size_t i = 0; i < s.size(); ++i) {
        const unsigned char c = (unsigned char)s[i];
        if (c >= 'a' && c <= 'z') o += (char)(c - 32);
        else if (c == 0xC3 && i + 1 < s.size() && (unsigned char)s[i + 1] >= 0xA0 && (unsigned char)s[i + 1] <= 0xBE && (unsigned char)s[i + 1] != 0xB7) {
            o += (char)c; o += (char)((unsigned char)s[i + 1] - 0x20); ++i;      // Latin-1 lower case letters
        } else if (i + 1 < s.size() && (c == 0xD0 || c == 0xD1)) {               // Cyrillic: a .. ya, then ie .. dzhe
            const int u = ((c & 0x1F) << 6) | ((unsigned char)s[i + 1] & 0x3F);
            const int up = u >= 0x430 && u <= 0x44F ? u - 0x20 : u >= 0x450 && u <= 0x45F ? u - 0x50 : u;
            o += (char)(0xC0 | (up >> 6)); o += (char)(0x80 | (up & 0x3F)); ++i;
        } else o += (char)c;
    }
    return o;
}

// ---- drawing ---------------------------------------------------------------------------------------------------------------------
void Hatch(ImDrawList* dl, ImVec2 a, ImVec2 b, ImU32 col, float spacing, float thick) {
    const float h = b.y - a.y;
    dl->PushClipRect(a, b, true);
    for (float x = a.x - h; x < b.x; x += spacing) dl->AddLine(ImVec2(x, b.y), ImVec2(x + h, a.y), col, thick);
    dl->PopClipRect();
}

void Brackets(ImDrawList* dl, ImVec2 a, ImVec2 b, ImU32 col, float len, float t) {
    dl->AddRectFilled(a, ImVec2(a.x + len, a.y + t), col); dl->AddRectFilled(a, ImVec2(a.x + t, a.y + len), col);
    dl->AddRectFilled(ImVec2(b.x - len, a.y), ImVec2(b.x, a.y + t), col); dl->AddRectFilled(ImVec2(b.x - t, a.y), ImVec2(b.x, a.y + len), col);
    dl->AddRectFilled(ImVec2(a.x, b.y - t), ImVec2(a.x + len, b.y), col); dl->AddRectFilled(ImVec2(a.x, b.y - len), ImVec2(a.x + t, b.y), col);
    dl->AddRectFilled(ImVec2(b.x - len, b.y - t), b, col); dl->AddRectFilled(ImVec2(b.x - t, b.y - len), b, col);
}

void Scanlines(ImDrawList* dl, ImVec2 a, ImVec2 b, ImU32 col, float spacing) {
    for (float y = a.y; y < b.y; y += spacing) dl->AddRectFilled(ImVec2(a.x, y), ImVec2(b.x, y + 1), col);
}

void Arrow(ImDrawList* dl, float x, float y, float s, int dir, ImU32 col) {
    if (dir < 0) dl->AddTriangleFilled(ImVec2(x - s * 0.5f, y), ImVec2(x + s * 0.5f, y - s * 0.6f), ImVec2(x + s * 0.5f, y + s * 0.6f), col);
    else dl->AddTriangleFilled(ImVec2(x + s * 0.5f, y), ImVec2(x - s * 0.5f, y - s * 0.6f), ImVec2(x - s * 0.5f, y + s * 0.6f), col);
}

void Cross(ImDrawList* dl, ImVec2 c, float s, ImU32 col) {
    const float t = s * 0.32f;
    dl->AddRectFilled(ImVec2(c.x - t, c.y - s), ImVec2(c.x + t, c.y + s), col);
    dl->AddRectFilled(ImVec2(c.x - s, c.y - t), ImVec2(c.x - t, c.y + t), col);
    dl->AddRectFilled(ImVec2(c.x + t, c.y - t), ImVec2(c.x + s, c.y + t), col);
}

void XMark(ImDrawList* dl, ImVec2 c, float s, ImU32 col, float t) {
    dl->AddLine(ImVec2(c.x - s, c.y - s), ImVec2(c.x + s, c.y + s), col, t);
    dl->AddLine(ImVec2(c.x - s, c.y + s), ImVec2(c.x + s, c.y - s), col, t);
}

void RotateFrom(ImDrawList* dl, int start, ImVec2 c, float r) {
    const float cs = std::cos(r), sn = std::sin(r);
    for (int i = start; i < dl->VtxBuffer.Size; ++i) {
        ImVec2& p = dl->VtxBuffer[i].pos;
        const float x = p.x - c.x, y = p.y - c.y;
        p = ImVec2(c.x + x * cs - y * sn, c.y + x * sn + y * cs);
    }
}

void Backdrop(ImDrawList* dl, ImVec2 a, ImVec2 b) {
    const Palette& p = Pal();
    const float w = b.x - a.x, h = b.y - a.y;
    dl->AddRectFilled(a, b, p.base);
    // the launcher: the theme's light from the right, darker on the left and at the top and bottom
    dl->AddRectFilledMultiColor(a, b, Alpha(p.glow, 0.0f), Alpha(p.glow, 0.75f), Alpha(p.glow, 0.75f), Alpha(p.glow, 0.0f));
    if (gTheme == TH_MPO && gEmblem.tex) {
        const float eh = h * 0.9f, ew = eh * gEmblem.w / std::max(1.0f, gEmblem.h);
        dl->AddImage(gEmblem.tex, ImVec2(b.x - ew * 0.75f, a.y + h * 0.05f), ImVec2(b.x - ew * 0.75f + ew, a.y + h * 0.05f + eh), ImVec2(0, 0), ImVec2(1, 1), C(0xFFFFFF, 0x10));
    } else if (gTheme == TH_PLUS) {
        const float s = std::min(w, h) * 0.16f;
        Cross(dl, ImVec2(b.x - s * 1.4f, a.y + s * 1.6f), s, C(0x000000, 0x40));
        Cross(dl, ImVec2(b.x - s * 3.6f, a.y + s * 3.9f), s * 0.7f, C(0x000000, 0x30));
    } else if (gTheme == TH_MPO) {
        // our own mark in place of the disc's emblem: a large faint ring with a star
        const ImVec2 c(b.x - h * 0.28f, a.y + h * 0.46f);
        dl->AddCircle(c, h * 0.34f, C(0xFFFFFF, 0x0C), 64, h * 0.035f);
        dl->AddCircle(c, h * 0.25f, C(0xFFFFFF, 0x08), 64, h * 0.012f);
    }
    dl->AddRectFilledMultiColor(a, ImVec2(a.x + w * 0.62f, b.y), C(0x000000, 0xC8), C(0x000000, 0x00), C(0x000000, 0x00), C(0x000000, 0xC8));
    dl->AddRectFilledMultiColor(a, ImVec2(b.x, a.y + 110 * S), C(0x000000, 0x90), C(0x000000, 0x90), C(0x000000, 0x00), C(0x000000, 0x00));
    dl->AddRectFilledMultiColor(ImVec2(a.x, b.y - 150 * S), b, C(0x000000, 0x00), C(0x000000, 0x00), C(0x000000, 0xC0), C(0x000000, 0xC0));
    Scanlines(dl, a, b, C(0x000000, 0x30), std::max(2.0f, std::round(2.0f * S)));
}

// our own weapons pattern: diagonal bands of weapon silhouettes in the panel's ink, as the games' online menus show
// them (drawn, not copied: no shape of the game's art is traced)
static unsigned Hash(int x, int y) {
    unsigned h = (unsigned)x * 73856093u ^ (unsigned)y * 19349663u;
    h ^= h >> 13; h *= 0x5bd1e995u; h ^= h >> 15;
    return h;
}

static void Weapon(ImDrawList* dl, ImVec2 o, int kind, float s, ImU32 ink, ImU32 line) {
    auto R = [&](float x, float y, float w, float h, float r = 0) { dl->AddRectFilled(ImVec2(o.x + x * s, o.y + y * s), ImVec2(o.x + (x + w) * s, o.y + (y + h) * s), ink, r * s); };
    auto L = [&](float x, float y, float w, float h) { dl->AddRect(ImVec2(o.x + x * s, o.y + y * s), ImVec2(o.x + (x + w) * s, o.y + (y + h) * s), line, 0, 0, 1.2f * s); };
    switch (kind) {
    case 0:   // an assault rifle
        R(0, 6, 34, 12, 3); R(34, 2, 70, 16, 2); R(104, 7, 56, 5); R(52, 18, 12, 26, 2); R(72, 18, 10, 14, 2); R(60, -4, 26, 6, 2);
        L(36, 4, 66, 12); dl->AddCircleFilled(ImVec2(o.x + 96 * s, o.y + 0 * s), 5 * s, ink);
        break;
    case 1:   // a pistol
        R(0, 0, 56, 14, 3); R(6, 14, 14, 30, 3); dl->AddCircle(ImVec2(o.x + 28 * s, o.y + 20 * s), 7 * s, line, 0, 2 * s); L(2, 2, 50, 10);
        break;
    case 2:   // a magazine pouch and rounds
        R(0, 0, 34, 48, 4); L(4, 6, 26, 36); for (int i = 0; i < 4; ++i) R(42 + i * 10, 10, 6, 30, 3);
        break;
    case 3:   // a shotgun
        R(0, 8, 40, 12, 4); R(40, 4, 50, 16, 2); R(90, 6, 60, 6); R(96, 14, 40, 6, 3); L(44, 6, 42, 12);
        break;
    default:  // a sight and a grenade
        dl->AddCircleFilled(ImVec2(o.x + 16 * s, o.y + 16 * s), 16 * s, ink); dl->AddCircle(ImVec2(o.x + 16 * s, o.y + 16 * s), 10 * s, line, 0, 2 * s);
        R(38, 6, 46, 20, 9); R(80, 10, 10, 12, 2);
        break;
    }
}

void WeaponsPattern(ImDrawList* dl, ImVec2 a, ImVec2 b) {
    dl->PushClipRect(a, b, true);
    if (gPattern.tex) {
        // the disc's mask (480 x 272) tinted over the panel, covering it (the PC program's online screen: panel 206, pattern 222)
        dl->AddRectFilled(a, b, kPatternInk);
        const float w = b.x - a.x, h = b.y - a.y, k = std::max(w / gPattern.w, h / gPattern.h);
        const ImVec2 c((a.x + b.x) * 0.5f, (a.y + b.y) * 0.5f), half(gPattern.w * k * 0.5f, gPattern.h * k * 0.5f);
        dl->AddImage(gPattern.tex, ImVec2(c.x - half.x, c.y - half.y), ImVec2(c.x + half.x, c.y + half.y), ImVec2(0, 0), ImVec2(1, 1), kPanel);
        dl->PopClipRect();
        return;
    }
    dl->AddRectFilled(a, b, kPanel);
    const ImU32 ink = C(0xCECECE), line = C(0xC2C2C2), text = C(0xBEBEBE);
    const float s = 1.25f * S, cw = 176 * s, ch = 58 * s;
    const ImVec2 c((a.x + b.x) * 0.5f, (a.y + b.y) * 0.5f);
    const float half = std::sqrt((b.x - a.x) * (b.x - a.x) + (b.y - a.y) * (b.y - a.y)) * 0.5f + cw;
    const int start = dl->VtxBuffer.Size;
    static const char* const kStamps[] = {"5.45x39", "9x19", ".45ACP", "7.62", "12GA", "5.56", "40MM", "9x18"};
    int row = 0;
    for (float y = c.y - half; y < c.y + half; y += ch, ++row) {
        int col = 0;
        const float shift = (row % 2) * cw * 0.5f;
        for (float x = c.x - half + shift; x < c.x + half; x += cw, ++col) {
            const unsigned hsh = Hash(col, row);
            Weapon(dl, ImVec2(x, y + (hsh % 7) * s), (int)(hsh % 5), s, ink, line);
            if (hsh % 3 == 0 && F.small)
                dl->AddText(F.small, F.small->FontSize * 0.95f, ImVec2(x + 112 * s, y + 30 * s), text, kStamps[(hsh >> 8) % 8]);
        }
    }
    RotateFrom(dl, start, c, -0.62f);
    dl->PopClipRect();
}

void StripBar(ImDrawList* dl, ImVec2 a, ImVec2 b, const char* label, int link) {
    dl->AddRectFilled(a, b, kStrip);
    // the hatching on the strip's right part, clear of the caption (as the games' header strip)
    const ImVec2 ha(std::floor(a.x + (b.x - a.x) * 0.45f), a.y);
    if (gHatch.tex) dl->AddImage(gHatch.tex, ha, b, ImVec2(0, 0), ImVec2((b.x - ha.x) / std::max(1.0f, gHatch.w * S), 1), C(0xFFFFFF, 0x60));
    else Hatch(dl, ha, b, C(0xFFFFFF, 0x12), 6 * S, 2 * S);
    const float h = b.y - a.y, cy = (a.y + b.y) * 0.5f;
    XMark(dl, ImVec2(a.x + 12 * S, cy), 4.5f * S, kWhite, 2.4f * S);
    if (!GameText(dl, ImVec2(a.x + 24 * S, cy - 4.5f * S), 9 * S, kWhite, label, b.x - a.x - 80 * S))
        FitText(dl, F.small, ImVec2(a.x + 24 * S, cy - F.small->FontSize * 0.5f), b.x - a.x - 80 * S, kWhite, label, RowSpacing());
    // the games' signal mark at the right: the link to the server (2 connected, 1 connecting, 0 none)
    const ImVec2 m(b.x - 18 * S, cy + 4 * S);
    const ImU32 col = link == 2 ? kWhite : link == 1 ? C(0xF0B83A) : C(0x9A9A9A);
    for (int i = 1; i <= 3; ++i) {
        const float r = (2.5f + 3.2f * i) * S;
        dl->PathArcTo(m, r, -IM_PI * 0.78f, -IM_PI * 0.58f, 6); dl->PathStroke(col, 0, 1.5f * S);
        dl->PathArcTo(m, r, -IM_PI * 0.42f, -IM_PI * 0.22f, 6); dl->PathStroke(col, 0, 1.5f * S);
    }
    dl->AddCircleFilled(m, 1.8f * S, col);
    dl->AddLine(m, ImVec2(m.x, m.y + h * 0.25f), col, 1.5f * S);
}

void StatusLight(ImDrawList* dl, ImVec2 c, float r, ImU32 col, bool pulse) {
    const float t = (float)ImGui::GetTime();
    const float glow = pulse ? 0.35f + 0.25f * std::sin(t * 4.0f) : 0.35f;
    dl->AddCircleFilled(c, r * 1.9f, Alpha(col, glow * 0.45f));
    dl->AddCircleFilled(c, r, col);
    dl->AddCircle(c, r, C(0x202020), 0, 1.5f * S);
    dl->AddCircleFilled(ImVec2(c.x - r * 0.35f, c.y - r * 0.35f), r * 0.28f, IM_COL32(255, 255, 255, 90));
}

ImU32 PingColor(int ping) {
    if (ping < 0) return C(0x6E6E6E);
    if (ping < 90) return kOk;
    if (ping < 160) return C(0x6A6A10);
    if (ping < 250) return kWarnInk;
    return kErrInk;
}

void PingBars(ImDrawList* dl, ImVec2 pos, int ping) {
    const int bars = ping < 0 ? 0 : ping < 90 ? 4 : ping < 160 ? 3 : ping < 250 ? 2 : 1;
    for (int i = 0; i < 4; ++i) {
        const float x = pos.x + i * 6 * S, hh = (5 + i * 4) * S;
        dl->AddRectFilled(ImVec2(x, pos.y + 18 * S - hh), ImVec2(x + 4 * S, pos.y + 18 * S), i < bars ? kWhite : C(0x7A7A7A));
    }
    Note(dl, ImVec2(pos.x, pos.y + 1 * S), ImVec2(pos.x + 22 * S, pos.y + 18 * S), "", 0, true);
}

void GameChip(ImDrawList* dl, ImVec2 a, ImVec2 b, int game, bool small) {
    const bool plus = game == 1;
    dl->AddRectFilled(a, b, plus ? C(0x84B539) : C(0xDE1010));
    ImFont* f = small ? F.small : F.row;
    const char* t = plus ? "MPO+" : "MPO";
    const float w = SpacedWidth(f, f->FontSize, t, 0);
    dl->AddText(f, f->FontSize, ImVec2(std::floor((a.x + b.x - w) * 0.5f), std::floor((a.y + b.y - f->FontSize) * 0.5f)), plus ? C(0x10180A) : kWhite, t);
    Note(dl, a, b, t, 0, true);
}

// ---- the panel's widgets ------------------------------------------------------------------------------------------------------------
static ImVec2 RowRect(float h, ImVec2& a) {
    ImGuiWindow* win = ImGui::GetCurrentWindow();
    a = win->DC.CursorPos;
    return ImVec2(a.x + ImGui::GetContentRegionAvail().x, a.y + h);
}

static void Shadowed(ImDrawList* dl, ImFont* f, ImVec2 pos, float maxW, ImU32 col, const char* text, float spacing) {
    // white capitals on the grey rows: a faint dark copy one pixel lower, for reading (not recorded by the layout check)
    const bool check = gLayoutCheck;
    gLayoutCheck = false;
    FitText(dl, f, ImVec2(pos.x, pos.y + std::max(1.0f, std::round(S))), maxW, C(0x000000, 0x38), text, spacing);
    gLayoutCheck = check;
    FitText(dl, f, pos, maxW, col, text, spacing);
}

void Section(const char* label) {
    Gap(6);
    ImVec2 a; const ImVec2 b = RowRect(24 * S, a);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    dl->AddRectFilled(a, b, kStrip);
    Hatch(dl, ImVec2(b.x - (b.x - a.x) * 0.35f, a.y), b, C(0xFFFFFF, 0x14), 6 * S, 2 * S);
    dl->AddRectFilled(a, ImVec2(a.x + 4 * S, b.y), kCursor);
    if (!GameText(dl, ImVec2(a.x + 12 * S, a.y + 7.5f * S), 9 * S, kWhite, label, b.x - a.x - 20 * S))
        FitText(dl, F.small, ImVec2(a.x + 12 * S, a.y + (24 * S - F.small->FontSize) * 0.5f), b.x - a.x - 20 * S, kWhite, label, RowSpacing());
    ImGui::Dummy(ImVec2(b.x - a.x, b.y - a.y + 2 * S));
}

void SubTitle(const char* label) {
    ImVec2 a; const ImVec2 b = RowRect(F.page->FontSize + 8 * S, a);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    FitText(dl, F.page, ImVec2(a.x, a.y + 4 * S), b.x - a.x, kTitle, label, 0);
    ImGui::Dummy(ImVec2(b.x - a.x, b.y - a.y));
}

void Para(const std::string& text, ImU32 col) {
    if (text.empty()) return;
    ImGuiWindow* win = ImGui::GetCurrentWindow();
    const ImVec2 a = win->DC.CursorPos;
    const float w = ImGui::GetContentRegionAvail().x;
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const float h = Wrapped(dl, F.body, ImVec2(a.x + 2 * S, a.y + 3 * S), w - 4 * S, col ? col : kSubtitle, text.c_str());
    ImGui::Dummy(ImVec2(w, h + 6 * S));
}

bool MenuRow(const char* id, const char* label, bool selected, const std::string& ht, const std::string& hx, bool enabled) {
    const float h = 28 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    ImGui::PushID(id);
    const bool clicked = ImGui::InvisibleButton("##row", ImVec2(b.x - a.x, h)) && enabled;
    const bool hov = ImGui::IsItemHovered();
    ImGui::PopID();
    if (clicked) ClickSound(id);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    dl->AddRectFilled(a, ImVec2(b.x, b.y - 1 * S), (hov && enabled) || selected ? kCursor : kRow);
    if (selected && !hov) dl->AddRectFilled(a, ImVec2(a.x + 5 * S, b.y - 1 * S), kWhite);
    Shadowed(dl, F.row, ImVec2(a.x + 12 * S, a.y + (h - F.row->FontSize) * 0.5f), b.x - a.x - 20 * S, enabled ? kWhite : kOff, label, RowSpacing());
    if (hov) SetHelp(ht, hx);
    return clicked;
}

int ValueRow(const char* id, const char* label, const char* value, const std::string& ht, const std::string& hx, bool enabled, float labelFrac, ImU32 vc) {
    const float h = 27 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    const float split = std::floor(a.x + (b.x - a.x) * labelFrac);
    ImGui::PushID(id);
    ImGui::InvisibleButton("##row", ImVec2(b.x - a.x, h));
    const bool hov = ImGui::IsItemHovered();
    int delta = 0;
    if (enabled && hov) {
        const float mx = ImGui::GetIO().MousePos.x;
        // a click near the left arrow: back one; anywhere else: on one (right click: back one)
        if (ImGui::IsItemClicked(ImGuiMouseButton_Left)) delta = mx > split && mx < split + (b.x - split) * 0.25f ? -1 : +1;
        if (ImGui::IsItemClicked(ImGuiMouseButton_Right)) delta = -1;
        const float wheel = ImGui::GetIO().MouseWheel;
        if (wheel != 0 && ImGui::GetIO().KeyShift) delta = wheel > 0 ? +1 : -1;
    }
    ImGui::PopID();
    if (delta) CursorSound();
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImU32 bg = hov && enabled ? kCursor : kRow;
    dl->AddRectFilled(a, ImVec2(split - 1 * S, b.y - 1 * S), bg);
    dl->AddRectFilled(ImVec2(split + 1 * S, a.y), ImVec2(b.x, b.y - 1 * S), bg);
    const ImU32 tc = enabled ? kWhite : kOff;
    const float ty = a.y + (h - 1 * S - F.row->FontSize) * 0.5f;
    Shadowed(dl, F.row, ImVec2(a.x + 10 * S, ty), split - a.x - 18 * S, tc, label, RowSpacing());
    const float vx0 = split + 22 * S, vx1 = b.x - 22 * S;
    const float vw = FitWidth(F.row, value, vx1 - vx0, RowSpacing());
    FitText(dl, F.row, ImVec2(std::floor((vx0 + vx1 - vw) * 0.5f), ty), vx1 - vx0, enabled ? (vc && !hov ? vc : tc) : kOff, value, RowSpacing());
    if (enabled) {
        const float ay = (a.y + b.y - 1 * S) * 0.5f;
        Arrow(dl, split + 11 * S, ay, 7 * S, -1, kWhite);
        Arrow(dl, b.x - 11 * S, ay, 7 * S, +1, kWhite);
    }
    if (hov) SetHelp(ht, hx);
    return delta;
}

// (keep: the room left free at the right end of the field, FileRow's button)
static bool FieldRow(const char* id, const char* label, char* buf, size_t size, const std::string& ht, const std::string& hx, bool password, float valueFrac, int flags, float keep) {
    const float h = 27 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    const float split = std::floor(a.x + (b.x - a.x) * (1.0f - valueFrac));
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const bool hovRow = ImGui::IsMouseHoveringRect(a, b);
    dl->AddRectFilled(a, ImVec2(split - 1 * S, b.y - 1 * S), hovRow ? kCursor : kRow);
    dl->AddRectFilled(ImVec2(split + 1 * S, a.y), ImVec2(b.x, b.y - 1 * S), kRow);
    Shadowed(dl, F.row, ImVec2(a.x + 10 * S, a.y + (h - 1 * S - F.row->FontSize) * 0.5f), split - a.x - 18 * S, kWhite, label, RowSpacing());
    ImGui::SetCursorScreenPos(ImVec2(split + 4 * S, a.y + 3 * S));
    ImGui::PushID(id);
    ImGui::PushFont(F.body);
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(6 * S, (h - 7 * S - F.body->FontSize) * 0.5f));
    ImGui::PushStyleColor(ImGuiCol_FrameBg, kInput);
    ImGui::PushStyleColor(ImGuiCol_FrameBgHovered, C(0xFFFFFF));
    ImGui::PushStyleColor(ImGuiCol_FrameBgActive, C(0xFFFFFF));
    ImGui::PushStyleColor(ImGuiCol_Text, kInputText);
    ImGui::SetNextItemWidth(b.x - split - 8 * S - keep);
    const bool changed = ImGui::InputText("##v", buf, size, flags | (password ? ImGuiInputTextFlags_Password : 0));
    if (ImGui::IsItemHovered() || ImGui::IsItemActive() || hovRow) SetHelp(ht, hx);
    if (gLayoutCheck && !password && buf[0]) Note(dl, ImGui::GetItemRectMin(), ImGui::GetItemRectMax(), "", 0, true);
    ImGui::PopStyleColor(4);
    ImGui::PopStyleVar();
    ImGui::PopFont();
    ImGui::PopID();
    ImGui::SetCursorScreenPos(ImVec2(a.x, b.y));
    ImGui::Dummy(ImVec2(0, 0));
    return changed;
}

bool TextRow(const char* id, const char* label, char* buf, size_t size, const std::string& ht, const std::string& hx, bool password, float valueFrac, int flags) {
    return FieldRow(id, label, buf, size, ht, hx, password, valueFrac, flags, 0);
}

bool FileRow(const char* id, const char* label, char* buf, size_t size, const char* button, const std::string& ht, const std::string& hx) {
    const float h = 27 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    const float bw = std::min(SpacedWidth(F.small, F.small->FontSize, button, 1 * S) + 20 * S, (b.x - a.x) * 0.24f);
    FieldRow(id, label, buf, size, ht, hx, false, 0.5f, 0, bw);
    const ImVec2 end = ImGui::GetCursorScreenPos(), p(b.x - 4 * S - bw, a.y + 3 * S), q(b.x - 4 * S, b.y - 4 * S);
    ImGui::SetCursorScreenPos(p);
    ImGui::PushID(id);
    const bool clicked = ImGui::InvisibleButton("##pick", ImVec2(q.x - p.x, q.y - p.y));
    const bool hov = ImGui::IsItemHovered(), held = ImGui::IsItemActive();
    ImGui::PopID();
    if (clicked) ClickSound(id);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    dl->AddRectFilled(p, q, held ? kCursorDown : hov ? kCursor : C(0x707070));
    Note(dl, p, q, button, 0, true);
    const float tw = FitWidth(F.small, button, bw - 12 * S, 1 * S);
    FitText(dl, F.small, ImVec2(std::floor(p.x + (bw - tw) * 0.5f), p.y + (q.y - p.y - F.small->FontSize) * 0.5f), bw - 12 * S, kWhite, button, 1 * S);
    if (hov) SetHelp(ht, hx);
    ImGui::SetCursorScreenPos(end);
    ImGui::Dummy(ImVec2(0, 0));
    return clicked;
}

void InfoRow(const char* label, const char* value, ImU32 vc, float labelFrac, const std::string& ht, const std::string& hx) {
    const float h = 27 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    const float split = std::floor(a.x + (b.x - a.x) * labelFrac);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    dl->AddRectFilled(a, ImVec2(split - 1 * S, b.y - 1 * S), kRow);
    dl->AddRectFilled(ImVec2(split + 1 * S, a.y), ImVec2(b.x, b.y - 1 * S), C(0xB5B5B5));
    Shadowed(dl, F.row, ImVec2(a.x + 10 * S, a.y + (h - 1 * S - F.row->FontSize) * 0.5f), split - a.x - 18 * S, kWhite, label, RowSpacing());
    FitText(dl, F.body, ImVec2(split + 10 * S, a.y + (h - 1 * S - F.body->FontSize) * 0.5f), b.x - split - 18 * S, vc ? vc : kTitle, value, 0);
    if (!ht.empty() && ImGui::IsMouseHoveringRect(a, b)) SetHelp(ht, hx);
    ImGui::Dummy(ImVec2(b.x - a.x, h));
}

bool ActionRow(const char* id, const char* label, const std::string& ht, const std::string& hx, bool enabled) {
    const float h = 30 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    ImGui::PushID(id);
    const bool clicked = ImGui::InvisibleButton("##act", ImVec2(b.x - a.x, h)) && enabled;
    const bool hov = ImGui::IsItemHovered(), held = ImGui::IsItemActive();
    ImGui::PopID();
    if (clicked) ClickSound(id);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    dl->AddRectFilled(a, ImVec2(b.x, b.y - 2 * S), !enabled ? C(0xB0B0B0) : held ? kCursorDown : hov ? kCursor : C(0x8A8A8A));
    Note(dl, a, b, label, 0, true);
    FitText(dl, F.row, ImVec2(a.x + 10 * S, a.y + (h - 2 * S - F.row->FontSize) * 0.5f), b.x - a.x - 20 * S, enabled ? kWhite : C(0xE0E0E0), label, RowSpacing());
    if (hov) SetHelp(ht, hx);
    return clicked;
}

float ButtonWidth(const char* label) { return std::max(SpacedWidth(F.row, F.row->FontSize, label, RowSpacing()) + 36 * S, 120 * S); }

bool Button(const char* id, const char* label, const std::string& ht, const std::string& hx, bool enabled, bool danger, float width) {
    const float h = 30 * S;
    ImGuiWindow* win = ImGui::GetCurrentWindow();
    const ImVec2 a = win->DC.CursorPos;
    const float w = width > 0 ? width : ButtonWidth(label);
    const ImVec2 b(a.x + w, a.y + h);
    ImGui::PushID(id);
    const bool clicked = ImGui::InvisibleButton("##b", ImVec2(w, h)) && enabled;
    const bool hov = ImGui::IsItemHovered(), held = ImGui::IsItemActive();
    ImGui::PopID();
    if (clicked) ClickSound(id);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    dl->AddRectFilled(a, b, !enabled ? C(0xB4B4B4) : held ? kCursorDown : hov ? kCursor : C(0x707070));
    if (danger) dl->AddRectFilled(ImVec2(a.x, a.y), ImVec2(a.x + 4 * S, b.y), enabled ? kCursor : C(0x8A8A8A));
    Note(dl, a, b, label, 0, true);
    const float tw = FitWidth(F.row, label, w - 16 * S, RowSpacing());
    FitText(dl, F.row, ImVec2(std::floor(a.x + (w - tw) * 0.5f), a.y + (h - F.row->FontSize) * 0.5f), w - 16 * S, enabled ? kWhite : C(0xE6E6E6), label, RowSpacing());
    if (hov) SetHelp(ht, hx);
    return clicked;
}

void SameLineFit(float nextWidth) {
    const float right = ImGui::GetWindowPos().x + ImGui::GetWindowContentRegionMax().x;
    if (ImGui::GetItemRectMax().x + 8 * S + nextWidth <= right) ImGui::SameLine(0, 8 * S);
    else Gap(6);
}

void ScrollInView(float top) {
    ImGuiWindow* win = ImGui::GetCurrentWindow();          // (the page's inner child: the scroll goes on to its parents)
    ImGui::ScrollToRect(win, ImRect(ImVec2(win->Pos.x, top), ImVec2(win->Pos.x + win->Size.x, win->DC.CursorPos.y + 4 * S)));
}

void Gap(float h) { ImGui::Dummy(ImVec2(0, h * S)); }

void TableHeader(const std::vector<std::pair<const char*, float>>& cols, bool dark) {
    const float h = 24 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    float x = a.x;
    const float W = b.x - a.x;
    for (const auto& c : cols) {
        const float w = std::floor(W * c.second);
        dl->AddRectFilled(ImVec2(x, a.y), ImVec2(x + w - 2 * S, b.y - 2 * S), dark ? kStrip : C(0xF4F4F4));
        const float tw = FitWidth(F.small, c.first, w - 10 * S, RowSpacing());
        FitText(dl, F.small, ImVec2(std::floor(x + (w - 2 * S - tw) * 0.5f), a.y + (h - 2 * S - F.small->FontSize) * 0.5f), w - 10 * S, dark ? kWhite : C(0x111111), c.first,
                RowSpacing());
        x += w;
    }
    ImGui::Dummy(ImVec2(W, h));
}

void TableRow(const char* id, const std::vector<std::string>& cells, const std::vector<float>& fracs, const std::vector<ImU32>& colors, bool dark,
              bool* clicked, const std::string& ht, const std::string& hx) {
    const float h = 26 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    ImGui::PushID(id);
    const bool click = ImGui::InvisibleButton("##tr", ImVec2(b.x - a.x, h));
    const bool hov = ImGui::IsItemHovered();
    ImGui::PopID();
    if (clicked) { *clicked = click; if (click) ClickSound(id); }
    ImDrawList* dl = ImGui::GetWindowDrawList();
    float x = a.x;
    const float W = b.x - a.x;
    for (size_t i = 0; i < cells.size() && i < fracs.size(); ++i) {
        const float w = std::floor(W * fracs[i]);
        const ImU32 bg = hov && clicked ? kCursor : dark ? C(0x161A12, 0xD8) : kRow;
        dl->AddRectFilled(ImVec2(x, a.y), ImVec2(x + w - 2 * S, b.y - 2 * S), bg);
        const ImU32 col = i < colors.size() && colors[i] ? colors[i] : kWhite;
        ImFont* f = i == 0 ? F.row : F.body;
        const float sp = i == 0 ? RowSpacing() : 0;
        const float tw = FitWidth(f, cells[i].c_str(), w - 12 * S, sp);
        const float tx = i == 0 ? x + 8 * S : std::floor(x + (w - 2 * S - tw) * 0.5f);
        FitText(dl, f, ImVec2(tx, a.y + (h - 2 * S - f->FontSize) * 0.5f), w - 12 * S, col, cells[i].c_str(), sp);
        x += w;
    }
    if (hov && !ht.empty()) SetHelp(ht, hx);
    ImGui::Dummy(ImVec2(W, 0));
}

void LineRow(const char* id, const std::string& time, const std::string& text, ImU32 ink, float timeFrac) {
    const float h = 26 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    ImGui::PushID(id);
    ImGui::InvisibleButton("##ln", ImVec2(b.x - a.x, h));
    const bool hov = ImGui::IsItemHovered();
    ImGui::PopID();
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImU32 bg = hov ? C(0x2A2F24, 0xE4) : C(0x161A12, 0xD8);
    float x = a.x;
    if (!time.empty()) {
        const float w = std::floor((b.x - a.x) * timeFrac);
        dl->AddRectFilled(a, ImVec2(x + w - 2 * S, b.y - 2 * S), bg);
        FitText(dl, F.row, ImVec2(x + 8 * S, a.y + (h - 2 * S - F.row->FontSize) * 0.5f), w - 12 * S, C(0xD8D8D8), time.c_str(), RowSpacing());
        x += w;
    }
    dl->AddRectFilled(ImVec2(x, a.y), ImVec2(b.x - 2 * S, b.y - 2 * S), bg);
    FitText(dl, F.body, ImVec2(x + 10 * S, a.y + (h - 2 * S - F.body->FontSize) * 0.5f), b.x - x - 22 * S, ink, text.c_str(), 0);
    if (hov) SetHelp(time, text);
    ImGui::Dummy(ImVec2(b.x - a.x, 0));
}

void Progress(float f, const char* label) {
    const float h = 24 * S;
    ImVec2 a; const ImVec2 b = RowRect(h, a);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    f = std::clamp(f, 0.0f, 1.0f);
    dl->AddRectFilled(a, b, kStrip);
    const ImVec2 fe(a.x + (b.x - a.x) * f, b.y);
    dl->AddRectFilled(a, fe, kCursor);
    Hatch(dl, a, fe, C(0x000000, 0x30), 8 * S, 2 * S);
    char pct[16];
    snprintf(pct, sizeof pct, "%d %%", (int)std::lround(f * 100));
    const std::string t = std::string(label) + "   " + pct;
    FitText(dl, F.small, ImVec2(a.x + 8 * S, a.y + (h - F.small->FontSize) * 0.5f), b.x - a.x - 16 * S, kWhite, t.c_str(), RowSpacing());
    ImGui::Dummy(ImVec2(b.x - a.x, h + 4 * S));
}

static std::string sConfirmOpen;
void OpenConfirm(const char* id) { sConfirmOpen = id; ImGui::OpenPopup(id); }

int Confirm(const char* id, const char* title, const std::string& text, const char* yes, const char* no) {
    int r = -1;
    const ImVec2 vp = ImGui::GetMainViewport()->Size;
    ImGui::SetNextWindowPos(ImVec2(vp.x * 0.5f, vp.y * 0.5f), ImGuiCond_Always, ImVec2(0.5f, 0.5f));
    ImGui::SetNextWindowSize(ImVec2(std::min(600 * S, vp.x - 40 * S), 0));
    ImGui::PushStyleColor(ImGuiCol_PopupBg, kPanel);
    ImGui::PushStyleColor(ImGuiCol_ModalWindowDimBg, IM_COL32(0, 0, 0, 160));
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(0, 0));
    if (ImGui::BeginPopupModal(id, nullptr, ImGuiWindowFlags_NoTitleBar | ImGuiWindowFlags_NoResize | ImGuiWindowFlags_NoMove)) {
        // (its height is known from its third picture on: not shown before)
        if (ImGuiWindow* self = ImGui::GetCurrentWindow(); ImGui::IsWindowAppearing()) { self->Hidden = true; self->HiddenFramesCannotSkipItems = 2; }
        ImDrawList* dl = ImGui::GetWindowDrawList();
        const ImVec2 wa = ImGui::GetWindowPos(), wb(wa.x + ImGui::GetWindowWidth(), wa.y + ImGui::GetWindowHeight());
        WeaponsPattern(dl, wa, wb);
        StripBar(dl, wa, ImVec2(wb.x, wa.y + 24 * S), title, 2);
        ImGui::Dummy(ImVec2(0, 34 * S));
        ImGui::Indent(18 * S);
        ImGui::PushItemWidth(-18 * S);
        ImGui::BeginGroup();
        const float w = ImGui::GetWindowWidth() - 36 * S;
        ImGui::BeginChild("##cf", ImVec2(w, 0), ImGuiChildFlags_AutoResizeY);
        Para(text, kTitle);
        Gap(10);
        if (ActionRow("yes", yes, "", "")) { r = 1; ImGui::CloseCurrentPopup(); }
        Gap(4);
        const bool noClick = ActionRow("no", no, "", "");
        const bool esc = !noClick && ImGui::IsKeyPressed(ImGuiKey_Escape);
        if (esc) ClickSound("no");
        if (noClick || esc) { r = 0; ImGui::CloseCurrentPopup(); }
        Gap(14);
        ImGui::EndChild();
        ImGui::EndGroup();
        ImGui::PopItemWidth();
        ImGui::Unindent(18 * S);
        ImGui::EndPopup();
    }
    ImGui::PopStyleVar();
    ImGui::PopStyleColor(2);
    return r;
}

void Theme() {
    ImGuiStyle& st = ImGui::GetStyle();
    st = ImGuiStyle();
    st.WindowPadding = ImVec2(0, 0);
    st.FramePadding = ImVec2(6, 3);
    st.ItemSpacing = ImVec2(0, 0);
    st.ScrollbarSize = 10;
    st.WindowRounding = st.FrameRounding = st.ScrollbarRounding = st.GrabRounding = st.PopupRounding = st.ChildRounding = 0;
    st.WindowBorderSize = 0; st.PopupBorderSize = 0; st.FrameBorderSize = 0; st.ChildBorderSize = 0;
    ImVec4* c = st.Colors;
    auto v = [](ImU32 u) { return ImGui::ColorConvertU32ToFloat4(u); };
    c[ImGuiCol_Text] = v(kTitle);
    c[ImGuiCol_TextDisabled] = v(C(0x7A7A7A));
    c[ImGuiCol_WindowBg] = ImVec4(0, 0, 0, 0);
    c[ImGuiCol_ChildBg] = ImVec4(0, 0, 0, 0);
    c[ImGuiCol_PopupBg] = v(kPanel);
    c[ImGuiCol_Border] = v(kStrip);
    c[ImGuiCol_FrameBg] = v(kInput);
    c[ImGuiCol_FrameBgHovered] = v(C(0xFFFFFF));
    c[ImGuiCol_FrameBgActive] = v(C(0xFFFFFF));
    c[ImGuiCol_ScrollbarBg] = v(C(0x000000, 0x20));
    c[ImGuiCol_ScrollbarGrab] = v(C(0x7A7A7A));
    c[ImGuiCol_ScrollbarGrabHovered] = v(kCursor);
    c[ImGuiCol_ScrollbarGrabActive] = v(kCursor);
    c[ImGuiCol_TextSelectedBg] = v(C(0xE8A0A0));
    c[ImGuiCol_CheckMark] = v(kCursor);
    c[ImGuiCol_Button] = v(kRow);
    c[ImGuiCol_ButtonHovered] = v(kCursor);
    c[ImGuiCol_ButtonActive] = v(kCursorDown);
    c[ImGuiCol_Header] = v(kCursor);
    c[ImGuiCol_HeaderHovered] = v(kCursor);
    c[ImGuiCol_HeaderActive] = v(kCursor);
    c[ImGuiCol_NavHighlight] = v(kCursor);
    st.ScaleAllSizes(S);
}

}  // namespace ui
