// The command lines that open no window for anyone: --selftest, --shots, and with --shots <folder>
//   --live <user>@<address>[:<port>]    every page from a real server, then a problem report (gui.cpp LiveShots)
//   --quick [<user>@]<address>[:<port>] QUICK SETUP's GO run to its end (gui.cpp QuickProof)
// the same on Windows (main_win.cpp) and Linux (main_glfw.cpp): read and run here.
//   sign-in: --key <file> or --password-env <VAR>, --trust (the server's key taken without asking)
//   --quick: --qs-game mpo|plus, --qs-account <id>, --qs-password-env <VAR>, --qs-disc <image>, --qs-save <folder>,
//            --qs-room-password-env <VAR> (the room's password lock), --qs-yes (yes to its questions; else no),
//            --qs-again <s> (GO AGAIN once, that long after a failed step, with --qs-account2 <id> --qs-password2-env <VAR> when
//            given), --qs-online-wait <s> (how long the last step waits; 600 by default)
//   pictures: --size <W>x<H>, --all-languages, --lang <code>, --disc-cache <cache folder>
// A password comes by the name of an environment variable, never on the command line.
#pragma once
#include "app.h"
#include "gui.h"
#include <string>
#include <vector>

struct ShotArgs {
    std::string selftest, shots;           // the folders ("" not asked for)
    std::string discCache, live, quick, key, passwordEnv, quickPasswordEnv, quickPassword2Env, roomPasswordEnv;
    App::QuickInput q;
    int w = 1920, h = 1080, onlyLang = -1;
    bool allLangs = false, trust = false, noPictures = false;     // noPictures: --selftest's layout check alone, nothing drawn
    bool Any() const { return !selftest.empty() || !shots.empty(); }
};
ShotArgs ParseShotArgs(const std::vector<std::string>& args);      // args[0]: the program (UTF-8)
int RunShots(App& app, const ShotArgs& a, const std::string& programDir, gui::Target& target);   // the exit code
