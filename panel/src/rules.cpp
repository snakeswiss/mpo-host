// rules.h
#include "rules.h"
#include "i18n.h"
#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <cstring>
#include <iterator>
#include <mutex>

namespace {

const std::vector<GameRule> kRules = {
    {0, "dm", "r_dm", "r_dm", false, true, 3},
    {1, "tdm", "r_tdm", "r_tdm", true, true, 3},
    {2, "cap", "r_cm", "r_cmplus", false, true, 3},
    {3, "tcap", "r_tcm", "r_tcm", true, true, 3},
    {4, "range", "r_sr", "r_sr", true, true, 2},
    {6, "chat", "r_cr", "r_cr", false, false, 2},
};

// in MPO+'s menu order (string id, map id); the names are the disc's own
// ntmenu2 minifont.fcx strings at those ids, read by this program's extraction from ULUS10290 and ULES01003
// (0x2BA, 0x2BE to 0x2C0 name four unreleased maps). MPO offers the
// first ten
const std::vector<GameMap> kMaps = {
    {1, 0x2B4, "n01", "COMM BASE", 3, false, false},
    {2, 0x2B5, "n02", "SOVIET PATROL BASE", 3, false, false},
    {3, 0x2B6, "n03", "SUPPLY DEPOT", 3, false, false},
    {4, 0x2B7, "n05", "TOWN", 3, false, false},
    {5, 0x2B9, "n09", "HOSPITAL", 3, false, false},
    {7, 0x2BB, "n12", "SECURITY BASE", 3, false, false},
    {8, 0x2BD, "n14", "HARBOR", 3, false, false},
    {12, 0x2C1, "n18", "SILO ENTRANCE", 3, false, false},
    // MPO+ everywhere; in MPO only on the EU disc (ULES00645's ntmenu2 text names them, ULUS10202's and ULJM05193's
    // do not): left out of MPO hosts' lists, as US and JP players could not load them (4 = MPO EU)
    {6, 0x2B8, "n06", "WESTERN WILDERNESS", 2 | 4, false, false},
    {9, 0x2BC, "n13", "RAVINE", 2 | 4, false, false},
    {13, 0x2C2, "n22", "PILLBOX PURGATORY", 2, false, false},
    {14, 0x2C6, "n23", "GHOST FACTORY", 2, false, false},
    {15, 0x2C3, "n24", "KILLHOUSE B", 2, false, false},
    {16, 0x2C4, "n25", "KILLHOUSE C", 2, false, false},
    {17, 0x2C5, "n21", "REX HANGAR", 2, false, false},
    // SaveMGO custom maps (MPO+ only; final: the audited final map set)
    {0x12, 0, "n15", "GUEST HOUSE", 2, true, true},
    {0x13, 0, "n16", "AIRPORT", 2, true, true},
    {0x14, 0, "n17", "POWER SUBSTATION", 2, true, true},
    {0x15, 0, "n11", "WARHEAD STORAGE", 2, true, true},
    {0x16, 0, "n25kai", "KILLHOUSE C (VR)", 2, true, false},
    {0x17, 0, "n24kai", "KILLHOUSE B (SHELL)", 2, true, false},
    {0x18, 0, "n18bkai", "SILO ENTRANCE (NIGHT)", 2, true, false},
    {0x19, 0, "n011a", "KILLHOUSE A", 2, true, false},
    {0x20, 0, "n003a", "CITY UNDER SIEGE", 2, true, true},
    {0x21, 0, "w01s02n", "BOSQUE DEL ALBA", 2, true, true},
    {0x22, 0, "w03s04n", "RUINAS DE XOCHIQUETZAL", 2, true, true},
    {0x23, 0, "w00a", "TANKER DECK", 2, true, true},
    {0x24, 0, "s01a", "HELIPORT", 2, true, true},
    {0x25, 0, "s091a", "GROZNYJ GRAD", 2, true, true},
    {0x26, 0, "s121a", "SHAGOHOD'S HANGAR", 2, true, true},
};

#include "settings_table.inc"   // generated from i18n/settings_table.py into the build's gen folder
const std::vector<SettingDef> kSettings(std::begin(kSettingsTable), std::end(kSettingsTable));

std::mutex gNamesMu;
std::map<int, std::string> gDiscNames[GAME_COUNT];   // string id -> the disc's name

bool Ascii(const std::string& s) {
    if (s.empty() || s.size() > 40) return false;
    for (unsigned char c : s) if (c < 32 || c > 126) return false;
    return true;
}

}  // namespace

void ApplyPreset(GameSettings& gs, int preset) {
    gs.Set("preset", preset);
    for (const SettingPreset& p : kPresetTable)
        if (p.preset == preset) gs.Set(p.key, p.value);
}

bool MpoRowsMapped() { return kMpoMapped; }

const std::vector<GameRule>& GameRules() { return kRules; }
const std::vector<GameMap>& GameMaps() { return kMaps; }
const std::vector<SettingDef>& Settings() { return kSettings; }

const GameRule* FindRule(int id) {
    for (const auto& r : kRules) if (r.id == id) return &r;
    return nullptr;
}
const GameMap* FindMap(int id) {
    for (const auto& m : kMaps) if (m.id == id) return &m;
    return nullptr;
}
const SettingDef* FindSetting(const std::string& key) {
    for (const auto& s : kSettings) if (key == s.key) return &s;
    return nullptr;
}

std::string RuleName(int rule, int game) {
    const GameRule* r = FindRule(rule);
    if (!r) return "-";
    return T(game == GAME_MPO ? r->nameMpo : r->namePlus);
}

void SetDiscMapNames(int game, const std::vector<std::string>& byString) {
    if (game < 0 || game >= GAME_COUNT) return;
    std::lock_guard<std::mutex> g(gNamesMu);
    gDiscNames[game].clear();
    for (size_t i = 0; i < byString.size(); ++i)
        if (Ascii(byString[i])) gDiscNames[game][0x2B4 + (int)i] = byString[i];
}

// version 26 (live since the end of December 2026) has every map of the table. For a later map: here and in
// host/mpohostlib/table.py NOT_IN_PLUGIN; the server warns of the same maps (settings-get, @w_map_psp), and no rotation that this program
// makes up holds one
const char* const kPspPlugin = "26";
bool PspLacks(int) { return false; }

int CustomMapOf(const std::string& stage) {
    for (const auto& m : kMaps) if (m.custom && stage == m.stage) return m.id;
    return 0;
}

std::string MapName(int map) {
    const GameMap* m = FindMap(map);
    if (!m) return "-";
    if (m->stringId) {
        std::lock_guard<std::mutex> g(gNamesMu);
        const auto it = gDiscNames[GAME_PLUS].find(m->stringId);   // (the MPO+ disc's list: the string ids are its own)
        if (it != gDiscNames[GAME_PLUS].end()) return it->second;
    }
    return m->name;
}

// the maps a host of that game may put in its rotation. Never the n02pw, n18pw, n22pw data folders (not playable:
// Snake): no map id of the table points at them.
std::vector<int> GameMapIds(int game) {
    std::vector<int> v;
    const int bit = game == GAME_MPO ? 1 : 2;
    for (const auto& m : kMaps) if (m.games & bit) v.push_back(m.id);
    return v;
}

std::vector<int> GameRuleIds(int game) {
    std::vector<int> v;
    for (const auto& r : kRules) if (r.games & (game == GAME_MPO ? 1 : 2)) v.push_back(r.id);
    return v;
}

bool SettingFor(const SettingDef& d, int game) { return (d.games & (game == GAME_MPO ? 1 : 2)) != 0; }

void GameSettings::Defaults() {
    values.clear();
    for (const auto& s : kSettings) values[s.key] = s.def;
}

int GameSettings::Get(const std::string& key) const {
    const auto it = values.find(key);
    if (it != values.end()) return it->second;
    const SettingDef* d = FindSetting(key);
    return d ? d->def : 0;
}

void GameSettings::Set(const std::string& key, int v) {
    const SettingDef* d = FindSetting(key);
    if (!d) return;
    values[key] = std::clamp(v, d->lo, d->hi);
}

Json GameSettings::ToJson(bool withPassword) const {
    Json j = Json::Object();
    j.Set("game", std::string(game == GAME_MPO ? "mpo" : "plus"));
    j.Set("name", name).Set("comment", comment).Set("room_comment", RoomComment(*this)).Set("host_only", false);
    if (withPassword) j.Set("password", password);
    Json rot = Json::Array();
    for (const auto& rm : rotation) rot.Push(Json::Array().Push(Json::Of(rm.first)).Push(Json::Of(rm.second)));
    j.Set("rotation", rot);
    Json v = Json::Object();
    // (a fixed row is the server's own: with another value in a program of another version it refused the whole file)
    for (const auto& s : kSettings) if (SettingFor(s, game) && s.kind != SK_TEXT && s.kind != SK_FIXED) v.Set(s.key, Get(s.key));
    j.Set("values", v);
    return j;
}

void GameSettings::FromJson(const Json& j) {
    if (j.kind != Json::Obj) return;
    game = j["game"].Text() == "mpo" ? GAME_MPO : GAME_PLUS;
    if (j["name"].kind == Json::Str) name = j["name"].Text().substr(0, kRoomNameMax);
    if (j["comment"].kind == Json::Str) comment = j["comment"].Text().substr(0, 128);
    if (j["password"].kind == Json::Str) password = j["password"].Text().substr(0, kRoomPasswordMax);
    if (j["rotation"].kind == Json::Arr) {
        rotation.clear();
        for (const Json& r : j["rotation"].a) {
            const int rule = r[(size_t)0].Int(-1), map = r[(size_t)1].Int(-1);
            const GameMap* m = FindMap(map);
            const GameRule* gr = FindRule(rule);
            if (gr && (gr->games & (game == GAME_MPO ? 1 : 2)) && m && (m->games & (game == GAME_MPO ? 1 : 2)) && (int)rotation.size() < kRotationMax)
                rotation.push_back({rule, map});
        }
        if (rotation.empty()) rotation.push_back({1, 1});
    }
    Defaults();
    for (const auto& kv : j["values"].o) if (kv.second.kind == Json::Num) Set(kv.first, kv.second.Int());
}

const char* UnitProfileId(int i) {
    static const char* const k[kUnitProfiles] = {"rookie", "regular", "veteran", "elite", "max"};
    return k[std::clamp(i, 0, kUnitProfiles - 1)];
}

int UnitProfileIndex(const std::string& id) {
    for (int i = 0; i < kUnitProfiles; ++i) if (id == UnitProfileId(i)) return i;
    return -1;
}

// the skills' bit names (tools/units, the game's CA_ debug names) and the names players know (the project's notes)
static std::vector<std::string>& DiscPerks() { static std::vector<std::string> v; return v; }
void SetDiscPerkNames(const std::vector<std::string>& names) { DiscPerks() = names; }

std::string PerkName(const std::string& id) {
    // in the order of the soldier record's bits, which is the disc's order too (stantman: an older catalogue's spelling)
    static const std::pair<const char*, const char*> k[] = {
        {"firearm_engineer", "ARMS SPECIALIST"}, {"doctor_of_engineering", "ELITE ENGINEER"}, {"engineer", "ENGINEER"}, {"pharmacist", "CHEMIST"},
        {"doctor", "DOCTOR"}, {"dietitian", "NUTRITIONIST"}, {"surveyor", "SURVEYOR"}, {"agent_provocateur", "SPY"}, {"merchant", "ARMS DEALER"},
        {"politician", "POLITICIAN"}, {"athlete", "ATHLETE"}, {"ball_game_player", "QUARTERBACK"}, {"artist", "ARTIST"}, {"assassin", "SCOUT"},
        {"rescue", "RESCUER"}, {"gambler", "GAMBLER"}, {"carrier", "DELIVERYMAN"}, {"decoy", "BAIT"}, {"stuntman", "STUNTMAN"},
        {"headhunter", "HEADHUNTER"}, {"acupuncturist", "ACUPUNCTURIST"}};
    static_assert(sizeof k / sizeof *k == kDiscPerkNames);
    const std::string known = id == "stantman" ? "stuntman" : id;
    for (int i = 0; i < kDiscPerkNames; ++i) {
        if (known != k[i].first) continue;
        const size_t at = (size_t)(CurLang() * kDiscPerkNames + i);          // (Lang: English, French, German, Italian, Spanish first)
        const auto& disc = DiscPerks();
        return CurLang() != L_EN && CurLang() <= L_ES && at < disc.size() && !disc[at].empty() ? disc[at] : k[i].second;
    }
    std::string u;
    for (char c : id) u += c == '_' ? ' ' : (char)toupper((unsigned char)c);
    return u;
}

// the keys: "pk_" + id where it does the same online and offline, else "_on" and "_off" (one of them missing: the program does nothing with it
// there); "pm_...": MPO, where its game does something else than MPO+
std::string PerkHelp(const std::string& id, int game) {
    // read in MPO's program too, with the same effect (tools/units/perks.tsv, game = mpo)
    static const char* const kSameOnMpo[] = {"ball_game_player", "artist", "assassin", "gambler", "decoy", "stuntman"};
    const std::string known = id == "stantman" ? "stuntman" : id;
    const bool same = std::find(std::begin(kSameOnMpo), std::end(kSameOnMpo), known) != std::end(kSameOnMpo);
    const std::string key = (game == GAME_MPO && !same ? "pm_" : "pk_") + known, on = key + "_on", off = key + "_off";
    if (HasKey(key.c_str())) return std::string(T("l_perk_both")) + " " + TF(key.c_str());
    if (!HasKey(on.c_str()) && !HasKey(off.c_str())) return {};
    return std::string(T("l_perk_online")) + " " + TF(HasKey(on.c_str()) ? on.c_str() : "pk_none") + "  " +
           T("l_perk_offline") + " " + TF(HasKey(off.c_str()) ? off.c_str() : "pk_none");
}

static int GradeRank(const std::string& g) {
    static const char* const k[] = {"C", "B", "A", "S", "S2", "S3"};
    for (int i = 0; i < 6; ++i) if (g == k[i]) return i;
    return -1;
}

std::string UnitLine(int game, const Json& u) {
    if (u.kind != Json::Obj) return T("v_unit_default");
    int count = u["count"].Int(-1), life = u["life_max"].Int(u["life"].Int(0));
    std::string best = u["grade_max"].Text();
    const Json& sol = u["soldiers"];
    if (sol.kind == Json::Arr) {
        count = (int)sol.Size();
        for (const Json& x : sol.a) {
            life = std::max(life, x["life_max"].Int(x["life"].Int(0)));
            for (const auto& g : x["grades"].o) if (GradeRank(g.second.Text()) > GradeRank(best)) best = g.second.Text();
        }
    } else if (sol.kind == Json::Num) count = sol.Int();
    std::string s;
    if (game == GAME_PLUS) {
        const int p = UnitProfileIndex(u["profile"].Text());
        if (p >= 0) s = T((std::string("v_prof_") + UnitProfileId(p)).c_str());
        else for (char c : u["profile"].Text()) s += (char)toupper((unsigned char)c);
        if (u["seed"].kind == Json::Num) s += "  #" + std::to_string(u["seed"].Int());
    } else s = TF("v_unit_seed", u["seed"].Int(0));
    if (count > 0) s += "  " + TF(game == GAME_PLUS ? "v_unit_chars" : "v_unit_soldiers", count);
    if (life > 0) s += "  " + TF("v_unit_life", life);
    if (!best.empty()) s += "  " + best;
    return s;
}

TeamRule DollTeamRule(int game) { return game == GAME_MPO ? TeamRule{4, 210, "S"} : TeamRule{4, 400, "S2 / S3"}; }

std::string DefaultDollName(int index) { return kDollPrefix + std::to_string(index + 1); }

// the server's rule (hostnet/names.py default_number): the prefix in any case, then a number without a leading 0
int DefaultDollNumber(const std::string& n) {
    const std::string pre = kDollPrefix;
    if (n.size() <= pre.size() || n.size() > pre.size() + 4 || n[pre.size()] == '0') return 0;
    for (size_t i = 0; i < pre.size(); ++i) if (tolower((unsigned char)n[i]) != tolower((unsigned char)pre[i])) return 0;
    for (size_t i = pre.size(); i < n.size(); ++i) if (!isdigit((unsigned char)n[i])) return 0;
    return atoi(n.c_str() + pre.size());
}

std::string DollNameShown(const std::string& n, int index) { return DefaultDollNumber(n) == index + 1 ? DefaultDollName(index) : n; }

bool DollNameOk(const std::string& n, int index) {
    if (n.empty() || (int)n.size() > kDollNameMax) return false;
    for (unsigned char c : n) if (c < 0x20 || c > 0x7E) return false;
    if (n.front() == ' ' || n.back() == ' ') return false;      // (the doll gate's rule: no space at either end)
    // SAVEMGO_BOT_<k> is doll k's own default name, in any case: no other doll may take it (the project's notes, version 1.1)
    const int k = DefaultDollNumber(n);
    return index < 0 || k == 0 || k == index + 1;
}

bool RoomPasswordOk(const std::string& p) {
    if (p.size() > (size_t)kRoomPasswordMax) return false;
    for (char c : p) if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || strchr("!\"#$&'()=@[;:],./?_^+-", c))) return false;
    return true;
}

std::string ScoreTableName(const std::string& n) {
    // 0x61 to 0x7E of the menus' font, as hostnet/names.py MENU_FONT_61 (NET, 21/12: read from the font of all six discs)
    static const char* const k61[] = {"\u00C0", "\u00C1", "\u00C2", "\u00C4", "\u00C5", "\u00C7", "\u00C8", "\u00C9", "\u00CA", "\u00CB", "\u00CC", "\u00CD", "\u00CE", "\u00CF", "\u00D2",
                                      "\u00D3", "\u00D4", "\u00D6", "\u00D9", "\u00DA", "\u00DB", "\u00DC", "Y", "\u00FF", "\u0152", "\u00DF", "\u00D1", "\u00BF", "\u00A1", "\u00B7"};
    std::string o;
    for (char c : n) {
        if (c >= 'a' && c <= '~') o += k61[c - 'a'];
        else if (c == '\\') o += "\u00A5";
        else o += c == '`' ? ' ' : c;
    }
    return o;
}

bool DollNameSaysBot(const std::string& n) {
    for (size_t i = 0; i + 3 <= n.size(); ++i)
        if ((n[i] | 0x20) == 'b' && (n[i + 1] | 0x20) == 'o' && (n[i + 2] | 0x20) == 't') return true;
    return false;
}

int SettingStep(const SettingDef& d, int v, int dir) {
    if (!d.steps.empty()) {
        const int n = (int)d.steps.size();
        for (int i = 0; i < n; ++i)
            if (d.steps[i] == v) return d.steps[((i + dir) % n + n) % n];
        // not one of the game's options (a file written by hand): the nearest option that way
        if (dir > 0) { for (int x : d.steps) if (x > v) return x; return d.steps.front(); }
        for (int i = n - 1; i >= 0; --i) if (d.steps[i] < v) return d.steps[i];
        return d.steps.back();
    }
    if (d.kind == SK_CHOICE) { const int count = d.hi - d.lo + 1; return ((v + dir - d.lo) % count + count) % count + d.lo; }
    return std::clamp(v + dir * d.step, d.lo, d.hi);
}

std::string RoomCommentNotice(bool ranked) { return ranked ? "RANKED GAME WITH BOTS (DOLLS)." : "BOTS (DOLLS) FILL THE EMPTY SEATS."; }

// The owner's comment as he typed it, nothing before it and nothing after it (his word of 23/12); an empty one is
// the bot notice: the game's own CREATE GAME never sends none. gamefile.py room_comment.
std::string RoomComment(const GameSettings& gs) {
    std::string s = gs.comment;
    while (!s.empty() && s.back() == ' ') s.pop_back();
    while (!s.empty() && s.front() == ' ') s.erase(0, 1);
    if (s.empty()) s = RoomCommentNotice(gs.Get("mode") == 0);
    if ((int)s.size() > kCommentMax) s.resize(kCommentMax);
    return s;
}
