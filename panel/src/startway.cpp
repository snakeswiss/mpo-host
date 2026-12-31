// startway.h. The steps' names are brain/lobbyway.py's WORDS: tests/panel/check_log_words.py compares both lists.
#include "startway.h"
#include "i18n.h"
#include <algorithm>

struct Step { const char *name, *key; };
static const Step kSteps[] = {
    {"a page after the save was loaded", "way_menu"}, {"the base menu", "way_menu"}, {"the base menu's own pages", "way_menu"}, {"the base menu: MATCH", "way_menu"},
    {"MATCH: INFRASTRUCTURE+", "way_net"}, {"CONNECT TO SERVER", "way_net"},
    {"Terms of Use", "way_login"}, {"a message with OK", "way_login"}, {"LOG IN TO SERVER", "way_login"}, {"account and password", "way_login"},
    {"Is this OK?", "way_login"}, {"the log-in's OK", "way_login"},
    {"Select Lobby", "way_lobby"}, {"Lobby Menu", "way_lobby"},
    {"CREATE GAME: Basic Info", "way_create"}, {"Rules and Map List", "way_create"}, {"Detailed Settings", "way_create"}, {"Host Info", "way_info"},
    {"Team Select", "way_team"}, {"the last \"Is this OK?\"", "way_team"},
    {"JOIN GAME: the rooms", "way_rooms"}, {"the room's menu", "way_rooms"}, {"Remove Password Lock", "way_lock"}, {"the room", "way_room"},
};

float StartFraction(const Json& st) {
    const int of = st["of"].Int(0);
    return of > 0 ? std::clamp((float)st["n"].Int(0) / (float)of, 0.0f, 1.0f) : -1.0f;
}

std::string StartLine(const Json& st) {
    const std::string step = st["step"].Text(), words = st["words"].Text(), says = st["says"].Text();
    if (step.empty() && words.empty()) return {};
    std::string line;
    for (const Step& s : kSteps) if (step == s.name) line = T(s.key);
    if (line.empty()) return words.empty() ? step : words;
    if (st["of"].Int(0) > 0) line = TF("way_line", line.c_str(), st["n"].Int(0), st["of"].Int(0));
    // (the game's error stays in `says` once it was seen: it counts while the brain waits to go in again)
    if (!says.empty() && words.rfind("the game says", 0) == 0) line += " " + TF("way_says", says.c_str());
    else if (st["waits_s"].Int(0) >= 10) line += " " + TF("way_slow", st["waits_s"].Int(0));
    return line;
}

std::string PaceLine(const Json& p) {
    if (!p["slow"].Truthy()) return {};
    double least = 1;
    for (const char* k : {"host", "dolls"}) if (p[k].kind == Json::Num) least = std::min(least, p[k].Dbl());
    return PaceWords((int)(least * 100), p["take_out"].Int(0));
}

std::string PaceWords(int percent, int takeOut) {
    return TF("pace_slow", std::to_string(percent).c_str()) + " " + (takeOut > 0 ? TF("pace_take_out", std::to_string(takeOut).c_str()) : std::string(T("pace_cores")));
}
