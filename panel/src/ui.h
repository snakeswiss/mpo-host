// The look of MPO Host, in Dear ImGui: the project's launcher's "clean Portable Ops theme" for the window's frame
// (black, a red light for MPO, a green light for MPO+, Barlow Condensed, upper-case labels, codec corner brackets,
// scan lines; the palettes are in ui.cpp) and, for every page, the panel of the
// games' online menus (ntmenu2: Infrastructure / Infrastructure+): a light grey panel with the weapons pattern, a
// dark header strip with hatching, a dark title, grey rows with white capitals, the red cursor bar, value rows
// with arrows, the help strip at the bottom (measured on pictures
// of the games' own menus). The disc's own art (assets.h) replaces the drawn pattern and hatch when the
// owner gave a disc image. Every text is fitted to its cell (no spacing, then a smaller font, then "...") and the
// layout check records where each text and button went (gui.cpp).
#pragma once
#include "imgui.h"
#include <cstdint>
#include <string>
#include <vector>

namespace ui {

struct Fonts {
    ImFont* hero = nullptr;    // 44: the launcher's big headings ("MPO HOST")
    ImFont* title = nullptr;   // 32: the page title in the panel ("Create Game")
    ImFont* page = nullptr;    // 22: section headings, the menu
    ImFont* row = nullptr;     // 18: rows' labels and values (bold capitals)
    ImFont* body = nullptr;    // 17: text
    ImFont* small = nullptr;   // 14: small capitals, notes
    ImFont* mono = nullptr;    // 14: logs
};
extern Fonts F;
extern float S;                               // the display scale (1.5 at 1920 x 1080: the launcher's 720 dp canvas)

constexpr ImU32 C(unsigned rgb, unsigned a = 255) { return (a << 24) | ((rgb & 0xFF) << 16) | (rgb & 0xFF00) | ((rgb >> 16) & 0xFF); }
ImU32 Alpha(ImU32 c, float a);
ImU32 Mix(ImU32 a, ImU32 b, float t);

// ---- the launcher's palettes (MpoUI.cpp kPalettes): the window's frame ----------------------------------------
enum Theme { TH_NEUTRAL, TH_MPO, TH_PLUS };
struct Palette { ImU32 base, glow, accent, accentDown, accentText, frame, row, rowLine, header, text, textDim, textFaint, ok, warn, error, logo; };
const Palette& Pal();                          // the active one
void SetTheme(int theme);                      // TH_MPO for a host of MPO, TH_PLUS for MPO+, TH_NEUTRAL with none
int ActiveTheme();

// ---- the ntmenu panel's colours (measured on the games' online menus, 480 x 272) ----------------------------------
constexpr ImU32 kPanel = C(0xDEDEDE), kPatternInk = C(0xCECECE), kStrip = C(0x636363), kTitle = C(0x292929), kSubtitle = C(0x4A4A4A),
                kRow = C(0x9C9C9C), kRowAlt = C(0x949494), kRowLine = C(0xCECECE), kHelpBand = C(0xADADAD), kCursor = C(0xC80C0C),
                kCursorDown = C(0x9A0808), kWhite = C(0xFFFFFF), kDimWhite = C(0xE6E6E6), kOff = C(0xBDBDBD), kOk = C(0x2E8B2E),
                kWarnInk = C(0x8A5A00), kErrInk = C(0xB01010), kInfoInk = C(0x1D3F8A), kInput = C(0xF2F2F2), kInputText = C(0x1E1E1E);

// the disc's art (textures made by the window's renderer; 0: draw our own)
struct ArtTex { ImTextureID tex = 0; float w = 0, h = 0; };
extern ArtTex gPattern, gEmblem, gHatch, gGameFont;   // gGameFont: the menus' bold capitals sheet (448 x 64, 3 rows of 32 cells)
// a caption in the game's own capitals (the disc's font sheet); false when there is none or the text has other characters
bool GameText(ImDrawList* dl, ImVec2 pos, float capHeight, ImU32 col, const char* text, float maxW);
float GameTextWidth(const char* text, float capHeight);
void SetGameFontWidths(const uint32_t* rgba, int w, int h);   // measured from the sheet's ink when it is loaded

// ---- sounds and help ---------------------------------------------------------------------------------------------
void ClickSound(const char* id);               // confirm, or back for the ways out (an id with "cancel", "no", "back")
void CursorSound();                            // a value changed, a page changed
void TabSound();
void ErrorSound();
void SetHelp(const std::string& title, const std::string& text);
void Frame();                                  // at the start of a frame: the help of the last one
const std::string& HelpTitle();
const std::string& HelpText();

// ---- the layout check -----------------------------------------------------------------------------------------------
struct LayoutItem { ImVec2 a, b, ca, cb; std::string text; int fit = 0; bool box = false; const void* list = nullptr; };
extern bool gLayoutCheck;
extern std::vector<LayoutItem> gLayout;
void Note(ImDrawList* dl, ImVec2 a, ImVec2 b, const char* text, int fit = 0, bool box = false);

// ---- text --------------------------------------------------------------------------------------------------------------
void SpacedText(ImDrawList* dl, ImFont* f, float size, ImVec2 pos, ImU32 col, const char* text, float spacing);
float SpacedWidth(ImFont* f, float size, const char* text, float spacing);
float RowSpacing();                            // the capitals' letter spacing (none in Japanese)
float FitText(ImDrawList* dl, ImFont* f, ImVec2 pos, float maxW, ImU32 col, const char* text, float spacing);
float FitWidth(ImFont* f, const char* text, float maxW, float spacing);
void DrawText(ImDrawList* dl, ImFont* f, ImVec2 pos, ImU32 col, const char* text);
float Wrapped(ImDrawList* dl, ImFont* f, ImVec2 pos, float width, ImU32 col, const char* text, float size = 0);   // size: the font's own (0) or a smaller one   // its height
float WrappedHeight(ImFont* f, float width, const char* text);
std::string Upper(const std::string& s);       // Latin capitals (Japanese unchanged)

// ---- drawing --------------------------------------------------------------------------------------------------------------
void Hatch(ImDrawList* dl, ImVec2 a, ImVec2 b, ImU32 col, float spacing, float thick);   // diagonal stripes
void Brackets(ImDrawList* dl, ImVec2 a, ImVec2 b, ImU32 col, float len, float thick);    // codec corner brackets
void Scanlines(ImDrawList* dl, ImVec2 a, ImVec2 b, ImU32 col, float spacing);
void Arrow(ImDrawList* dl, float x, float y, float size, int dir, ImU32 col);             // a small solid triangle
void Cross(ImDrawList* dl, ImVec2 c, float size, ImU32 col);                              // the MPO+ "+" motif
void XMark(ImDrawList* dl, ImVec2 c, float size, ImU32 col, float thick);                 // the header strip's x
void RotateFrom(ImDrawList* dl, int vtxStart, ImVec2 center, float radians);             // the vertices drawn since vtxStart
void Backdrop(ImDrawList* dl, ImVec2 a, ImVec2 b);              // the launcher's background of the active theme
void WeaponsPattern(ImDrawList* dl, ImVec2 a, ImVec2 b);       // the ntmenu panel's background (the disc's or ours)
void StripBar(ImDrawList* dl, ImVec2 a, ImVec2 b, const char* label, int linkState);   // the header strip ("x INFRASTRUCTURE+")
void StatusLight(ImDrawList* dl, ImVec2 c, float r, ImU32 col, bool pulse);
void PingBars(ImDrawList* dl, ImVec2 pos, int ping);
ImU32 PingColor(int ping);
void GameChip(ImDrawList* dl, ImVec2 a, ImVec2 b, int game, bool small = false);    // "MPO" red or "MPO+" green

// ---- the panel's widgets (inside a page; the width is the content region's) ----------------------------------------------
void Section(const char* label);               // "COMMON SETTINGS": a dark band with hatching and white small capitals
void SubTitle(const char* label);              // a dark text heading on the panel (no band)
void Para(const std::string& text, ImU32 col = 0);   // wrapped text on the panel (dark)
bool MenuRow(const char* id, const char* label, bool selected, const std::string& helpTitle, const std::string& helpText, bool enabled = true);
// label | value with the game's arrows; returns -1 / +1 when a click changes it
int ValueRow(const char* id, const char* label, const char* value, const std::string& helpTitle, const std::string& helpText, bool enabled = true,
             float labelFrac = 0.5f, ImU32 valueColor = 0);
bool TextRow(const char* id, const char* label, char* buf, size_t size, const std::string& helpTitle, const std::string& helpText, bool password = false,
             float valueFrac = 0.5f, int flags = 0);
bool FileRow(const char* id, const char* label, char* buf, size_t size, const char* button, const std::string& helpTitle, const std::string& helpText);   // a path, with its CHOOSE at the field's end: true when it is clicked
void InfoRow(const char* label, const char* value, ImU32 valueColor = 0, float labelFrac = 0.5f, const std::string& helpTitle = "",
             const std::string& helpText = "");
bool ActionRow(const char* id, const char* label, const std::string& helpTitle, const std::string& helpText, bool enabled = true);   // "CONNECT TO SERVER"
float ButtonWidth(const char* label);
bool Button(const char* id, const char* label, const std::string& helpTitle, const std::string& helpText, bool enabled = true, bool danger = false,
            float width = 0);
void SameLineFit(float nextWidth);
void LineRow(const char* id, const std::string& time, const std::string& text, ImU32 ink, float timeFrac = 0.14f);   // a line of a log: its time ("" none), its text from the left; whole in the help bar
void ScrollInView(float top);             // the page scrolls until what was drawn from this screen height on is in view
void Gap(float h = 8);
// a table: header cells (Team Select's white header row) then rows of cells; widths are fractions of the width
void TableHeader(const std::vector<std::pair<const char*, float>>& cols, bool dark = false);
void TableRow(const char* id, const std::vector<std::string>& cells, const std::vector<float>& fracs, const std::vector<ImU32>& colors = {},
              bool dark = false, bool* clicked = nullptr, const std::string& helpTitle = "", const std::string& helpText = "");
void Progress(float fraction, const char* label);   // a bar with its percent

// a confirmation box (the game's YES / NO): open with OpenConfirm, returns 1 yes, 0 no, -1 still open
void OpenConfirm(const char* id);
int Confirm(const char* id, const char* title, const std::string& text, const char* yes, const char* no);
void Theme();                                  // Dear ImGui's own colours and sizes for the theme

}  // namespace ui
