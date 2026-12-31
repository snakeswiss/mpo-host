// What the two windows share (main_win.cpp: Win32 + Direct3D 11 on Windows; main_glfw.cpp: GLFW + OpenGL 3 on
// Linux): the fonts of the chosen language, the SaveMPO logo at the header's height, the textures of the disc's
// art, the layout check and the screenshots.
#pragma once
#include "imgui.h"
#include <cstdint>
#include <string>
#include <vector>

class App;

namespace gui {

// the fonts at ui::S for the language: Barlow Condensed (Regular, Bold) and Fira Mono, built in; for Japanese
// M PLUS 1p (built in too, as the project's launcher does). The renderer then makes its font texture again.
void BuildFonts(const std::string& programDir);
// the language chosen has no font on this computer (Korean, Chinese: no system font and none in the "fonts" folder)
bool LangFontMissing();

// the logo (RGBA, w0 x h0) at a height: an area average in premultiplied alpha (no dark fringes); its width
int ScaleLogo(const std::vector<unsigned char>& rgba, int w0, int h0, int height, std::vector<unsigned char>& out);

// a texture of the window's renderer from RGBA pixels (R in the low byte), linear filtering; set by the main file
extern ImTextureID (*MakeTexture)(const uint32_t* rgba, int w, int h);
extern void (*FreeTexture)(ImTextureID tex);

// offscreen pictures, drawn by the renderer of the window
struct Target {
    bool layoutOnly = false;       // --selftest --no-pictures: the texts are laid out and checked, nothing is drawn or written
    virtual ~Target() = default;
    virtual bool Begin(int w, int h) = 0;
    virtual void End() = 0;
    virtual void Fonts() = 0;                 // the fonts and the logo again (the language, ui::S)
    virtual void NewFrame() = 0;
    virtual void Draw() = 0;
    virtual bool Save(const std::string& path) = 0;
};

// MPO-Host --selftest <folder>: every page and state with the stub's made-up server, every language, three
// window sizes; <folder>/layout_report.txt (texts cut or pushed out of their cell, texts on top of each other).
// 0: no error.
int SelfTest(App& app, const std::string& out, Target& t, int onlyLang = -1);
// MPO-Host --shots <folder> [WxH]: every page and state at that size (1920 x 1080 by default, the launcher's scale
// 1.5), English in <folder>, the other languages in <folder>/<code>; layout_report.txt too
// (--lang <code>: that language only, in its folder)
int Shots(App& app, const std::string& out, Target& t, int w, int h, bool allLangs, int onlyLang = -1);
// MPO-Host --shots <folder> --live <user>@<address>[:<port>] (--key <file> | --password-env <VAR>) [--trust]: the pages
// of a host of each game on a real server (App::InitLive), English, <folder>/<mpo|plus>_<page>.png and layout_report.txt
int LiveShots(App& app, const std::string& out, Target& t, int w, int h);
// MPO-Host --shots <folder> --quick <user@address[:port]> (--key <file> | --password-env <VAR>) [--trust] --qs-account ID
// --qs-password-env VAR [--qs-game mpo|plus] [--qs-disc IMAGE] [--qs-save FOLDER]: QUICK SETUP's GO with no one at the
// screen, to its end (30 minutes at most): quick_report.txt (each step, its note), quick.png, dashboard.png. 0: ONLINE.
int QuickProof(App& app, const std::string& out, Target& t, int w, int h);

}  // namespace gui
