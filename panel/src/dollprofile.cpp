// dollprofile.h. Check() follows tools/units/dollprofile.py validate() rule by rule (BUILD, 21/12) on what the catalogue
// says; the server's profile-check stays the judge (the plausibility table, the disc's template, the room).
#include "dollprofile.h"
#include "config.h"
#include "i18n.h"
#include "platform.h"
#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstring>
#include <map>

#include "doll_catalogue.inc"

namespace doll {

const Json& BuiltinCatalogue(int game, const std::string& region) {
    static std::map<std::string, Json> made;
    const std::string key = std::string(game == GAME_MPO ? "mpo" : "mpoplus") + "/" + region;
    auto it = made.find(key);
    if (it != made.end()) return it->second;
    Json cat;
    Json::Parse(game == GAME_MPO ? kCatalogueMpo : kCataloguePlus, cat);
    for (const RegionTypes& r : kTypes) {
        Json t, c;
        if (key == std::string(r.game) + "/" + r.region && Json::Parse(r.types, t) && Json::Parse(r.characters, c)) cat.Set("types", t).Set("characters", c).Set("region", region);
    }
    return made.emplace(key, cat).first->second;
}

const char* GameId(int game) { return game == GAME_MPO ? "mpo" : "mpoplus"; }
int GameOf(const Json& p) { return p["game"].Text() == "mpo" ? GAME_MPO : GAME_PLUS; }

static bool IsInt(const Json& v) { return v.kind == Json::Num && v.n == (double)(long long)v.n; }
static std::string Num(long long v) { return std::to_string(v); }

const Json* TypeEntry(const Json& cat, int type) {
    for (const Json& t : cat["types"].a) if (t["type"].Int(-1) == type) return &t;
    return nullptr;
}

const Json* WeaponEntry(const Json& cat, int code) {
    if (code & kItemFlag) {
        for (const Json& w : cat["items"].a) if ((w["id"].Int(-1) | kItemFlag) == code || w["id"].Int(-1) == code) return &w;
        return nullptr;
    }
    for (const Json& w : cat["weapons"].a) if (w["id"].Int(-1) == code) return &w;
    return nullptr;
}

std::vector<std::string> CrashRegions(const Json& cat, const Json& t) {
    const Json& in = cat["regions"];
    std::vector<std::string> v;
    for (const Json& r : t["crashes"].a) {
        bool joins = in.kind != Json::Arr;
        for (const Json& x : in.a) joins = joins || x.Text() == r.Text();
        if (joins) v.push_back(r.Text());
    }
    return v;
}

const Json* CharacterEntry(const Json& cat, int id) {
    for (const Json& c : cat["characters"].a) if (c["id"].Int(-1) == id) return &c;
    return nullptr;
}

bool DoublesOk(const Json& cat) { return !cat["codes"].Has("type_twice"); }

int OwnWeapon(const Json& cat, const Json& s) {
    const Json* c = s["unique"].kind == Json::Num ? CharacterEntry(cat, s["unique"].Int()) : nullptr;
    return c ? (*c)["weapon"].Int(0) : 0;
}

bool OwnOpen(const Json& cat, const Json& s) {
    const Json* c = s["unique"].kind == Json::Num ? CharacterEntry(cat, s["unique"].Int()) : nullptr;
    return c && (*c)["editable"].Truthy() && (*c)["life"].kind == Json::Num;
}

bool Edited(const Json& s) { return s["unique"].kind == Json::Num && s["edited"].Truthy(); }

void OwnValues(const Json& cat, Json& s) {
    const Json* c = CharacterEntry(cat, s["unique"].Int(-1));
    if (!c) return;
    for (const char* k : {"life", "stamina", "grades", "perks"}) if ((*c)[k].kind != Json::Null) s.Set(k, (*c)[k]);
}

Values ValuesOf(int game, const Json& cat, const Json& s) {
    Values v;
    if (s["unique"].kind == Json::Num && !Edited(s)) {
        const Json* c = CharacterEntry(cat, s["unique"].Int());
        v.fixed = true;
        v.known = c && (*c)["life"].kind == Json::Num;
        if (v.known) { v.life = (*c)["life"].Int(); v.stamina = (*c)["stamina"].Int(-1); v.grades = (*c)["grades"]; v.perks = (*c)["perks"]; }
        return v;
    }
    if (game != GAME_MPO) {
        v.life = s["life"].Int(); v.stamina = s["stamina"].Int(); v.grades = s["grades"]; v.perks = s["perks"];
        return v;
    }
    const Json& f = cat["fixed"];
    const Json* te = TypeEntry(cat, s["type"].Int(-1));
    v.fixed = true;
    v.perks = f["perks"];
    if (te && (*te)["life"].kind == Json::Num && (*te)["grades"].kind == Json::Obj) {
        v.life = (*te)["life"].Int(); v.stamina = (*te)["stamina"].Int(-1); v.grades = (*te)["grades"];
        if ((*te)["perks"].kind == Json::Arr) v.perks = (*te)["perks"];
    } else {
        v.life = f["life"].Int(210);
        v.grades = Json::Object();
        for (const Json& k : cat["skills"].a) v.grades.Set(k.Text(), f["grade"].Text().empty() ? std::string("S") : f["grade"].Text());
    }
    return v;
}

void SetCharacter(Json& soldiers, size_t i, const Json& c) {
    Json& s = soldiers.a[i];
    s.Set("type", c["type"].Int()).Set("unique", c["id"].Int());
    s.o.erase("edited");                                    // (the game's values, until the owner changes one)
    if (!c["soldier_name"].Text().empty()) s.Set("name", c["soldier_name"].Text());
    Json& eq = s.o["equipment"];
    if (eq.kind != Json::Arr) eq = Json::Array();
    while (eq.Size() < (size_t)kSlots) eq.Push(Json::Of(0));
    const int w = c["weapon"].Int(0);
    if (!w) return;
    size_t at = kSlots;                                     // his weapon: where it is, else the first free place, else UP
    for (size_t k = 0; k < (size_t)kSlots; ++k) if (eq[k].Int(0) == w) return;
    for (size_t k = kSlots; k-- > 0;) if (eq[k].Int(0) == 0) at = k;
    eq.a[at == (size_t)kSlots ? 0 : at] = Json::Of(w);
}

void SetRecruit(const Json& cat, Json& soldiers, size_t i, int type) {
    Json& s = soldiers.a[i];
    s.Set("type", type);
    if (!s.Has("unique")) return;
    const int w = OwnWeapon(cat, s);
    s.o.erase("unique");
    s.o.erase("edited");
    if (s["equipment"].kind == Json::Arr) for (Json& e : s.o["equipment"].a) if (w && e.Int(0) == w) e = Json::Of(0);
    Json others = soldiers;
    others.a.erase(others.a.begin() + (long)i);
    s.Set("name", NewSoldier(GAME_PLUS, cat, others)["name"].Text());   // (a free BOT name: his own goes with him)
}

std::vector<int> EquipChoices(const Json& cat) {
    std::vector<int> v = {0};
    for (const Json& w : cat["weapons"].a) if (!w["reserved"].Truthy()) v.push_back(w["id"].Int());
    for (const Json& w : cat["items"].a) v.push_back(w["id"].Int() | kItemFlag);
    return v;
}

std::string EquipName(const Json& cat, int code) {
    if (code == 0) return "-";
    const std::string key = (code & kItemFlag ? "it_" : "wn_") + Num(code & ~kItemFlag);
    if (HasKey(key.c_str())) return T(key.c_str());
    const Json* w = WeaponEntry(cat, code);
    if (w && !(*w)["name"].Text().empty()) return (*w)["name"].Text();
    char b[24];
    snprintf(b, sizeof b, code & kItemFlag ? "ITEM %d" : "#%d", code & ~kItemFlag);
    return b;
}

std::string ClassName(const std::string& id) {
    const std::string key = "sl_w_" + (id == "assault_rifles" ? std::string("rifles") : id == "sniper_rifles" ? std::string("snipers") : id);
    return HasKey(key.c_str()) ? T(key.c_str()) : id;
}

int GradeIndex(const Json& cat, const std::string& letter) {
    const Json& g = cat["grades"];
    for (size_t i = 0; i < g.Size(); ++i) if (g[i].Text() == letter) return (int)i;
    return -1;
}

std::string GradeTop(const Json& cat, int life) {
    const Json& g = cat["grades"];
    if (!g.Size()) return "";
    if (life > 300 && cat["grade_max_high_life"].kind == Json::Str) return cat["grade_max_high_life"].Text();
    return g[g.Size() - 1].Text();
}

int LifeMax(const Json& cat, const Json& s) {
    const Json* te = TypeEntry(cat, s["type"].Int(-1));
    const int most = cat["life"]["max"].Int(400);
    return te && (*te)["life_max"].kind == Json::Num ? std::min(most, (*te)["life_max"].Int()) : most;
}

int StaminaMax(const Json& cat, const Json& s) {
    const Json* te = TypeEntry(cat, s["type"].Int(-1));
    const int most = cat["stamina"]["max"].Int(99900);
    return te && (*te)["stamina_max"].kind == Json::Num ? std::min(most, (*te)["stamina_max"].Int() / 10 * 10) : most;
}

int PerksMax(const Json& cat, const Json& s) {
    const Json* te = TypeEntry(cat, s["type"].Int(-1));
    const int most = cat["perks_max"].Int(4);
    return te && (*te)["perks_max"].kind == Json::Num ? std::min(most, (*te)["perks_max"].Int()) : most;
}

int GradeTopFor(const Json& cat, const Json& s, const std::string& skill) {
    const Json* te = TypeEntry(cat, s["type"].Int(-1));
    const int top = std::max(0, GradeIndex(cat, GradeTop(cat, s["life"].Int())));
    const int own = te ? GradeIndex(cat, (*te)["grade_caps"][skill.c_str()].Text()) : -1;
    return own < 0 ? top : std::min(top, own);
}

bool FitToCharacter(const Json& cat, Json& s) {
    const std::string before = s.Dump();
    if (s["life"].Int() > LifeMax(cat, s)) s.Set("life", LifeMax(cat, s));
    if (s["stamina"].Int() > StaminaMax(cat, s)) s.Set("stamina", StaminaMax(cat, s));
    if (s["grades"].kind == Json::Obj)
        for (const Json& k : cat["skills"].a) {
            const int top = GradeTopFor(cat, s, k.Text());
            if (GradeIndex(cat, s["grades"][k.Text().c_str()].Text()) > top) s.o["grades"].Set(k.Text(), cat["grades"][(size_t)top].Text());
        }
    if (s["perks"].kind == Json::Arr) {
        const Json* te = TypeEntry(cat, s["type"].Int(-1));
        auto& v = s.o["perks"].a;
        if (te && (*te)["perks"].kind == Json::Arr)
            v.erase(std::remove_if(v.begin(), v.end(), [&](const Json& x) {
                for (const Json& y : (*te)["perks"].a) if (y.Text() == x.Text()) return false;
                return true;
            }), v.end());
        if ((int)v.size() > PerksMax(cat, s)) v.resize((size_t)PerksMax(cat, s));
    }
    return s.Dump() != before;
}

static bool SoldierNameOk(const Json& cat, const std::string& n) {
    const std::string chars = cat["names"]["soldier_chars"].Text().empty() ? std::string("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .-") : cat["names"]["soldier_chars"].Text();
    const int most = cat["names"]["soldier_max"].Int(15);
    if (n.empty() || (int)n.size() > most || n.front() == ' ' || n.back() == ' ') return false;
    for (char c : n) if (chars.find(c) == std::string::npos) return false;
    return true;
}

static std::string Prefix(const Json& cat) {
    return cat["names"]["soldier_prefix"].kind == Json::Str ? cat["names"]["soldier_prefix"].Text() : std::string("BOT ");
}

Json NewSoldier(int game, const Json& cat, const Json& soldiers) {
    std::vector<int> used;
    std::vector<std::string> names;
    for (const Json& s : soldiers.a) { used.push_back(s["type"].Int(-1)); names.push_back(s["name"].Text()); }
    // (MPO: the free one with the most S grades, since the game fixes them by character)
    int type = cat["types"].Size() ? cat["types"][(size_t)0]["type"].Int(20) : 20, best = -1;
    for (const Json& t : cat["types"].a) {
        if (t["unique"].Truthy() || !CrashRegions(cat, t).empty() || std::find(used.begin(), used.end(), t["type"].Int(-1)) != used.end()) continue;
        int score = 0;
        if (game == GAME_MPO) for (const auto& g : t["grades"].o) score += g.second.Text() == "S";
        if (score > best) { best = score; type = t["type"].Int(); }
    }
    // a free name: BOT ALPHA, BOT BRAVO ... (the catalogue's letters only)
    static const char* const kCalls[] = {"ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF", "HOTEL"};
    std::string name;
    for (const char* c : kCalls) {
        const std::string n = Prefix(cat) + c;
        if (std::find(names.begin(), names.end(), n) == names.end()) { name = n; break; }
    }
    if (name.empty()) name = Prefix(cat) + Num((long long)soldiers.Size() + 1);
    Json s = Json::Object();
    s.Set("type", type).Set("name", name);
    Json eq = Json::Array();
    // a new soldier is armed: a rifle (another one for each soldier), a handgun, grenades, the last place free
    for (const char* cls : {"assault_rifles", "handguns", "throwing", ""}) {
        std::vector<int> of;
        for (const Json& w : cat["weapons"].a) if (*cls && !w["reserved"].Truthy() && w["class"].Text() == cls) of.push_back(w["id"].Int());
        eq.Push(Json::Of(of.empty() ? 0 : !strcmp(cls, "assault_rifles") ? of[soldiers.Size() % of.size()] : of[0]));
    }
    s.Set("equipment", eq);
    if (game == GAME_MPO) {
        const Json& f = cat["fixed"];
        s.Set("life", f["life"].Int(210));
        Json g = Json::Object();
        for (const Json& k : cat["skills"].a) g.Set(k.Text(), f["grade"].Text().empty() ? std::string("S") : f["grade"].Text());
        s.Set("grades", g);
        s.Set("perks", f["perks"].kind == Json::Arr ? f["perks"] : Json::Array());
        return s;
    }
    // MPO+: a solid soldier inside the caps (LIFE 300 keeps S3 open; stamina at its middle)
    const int lifeMax = std::min(300, cat["life"]["max"].Int(400));
    const int stMax = cat["stamina"]["max"].Int(99900), step = std::max(1, cat["stamina"]["step"].Int(10));
    s.Set("life", lifeMax).Set("stamina", stMax / 2 / step * step);
    Json g = Json::Object();
    const std::string mid = cat["grades"].Size() > 3 ? cat["grades"][(size_t)3].Text() : std::string("S");
    for (const Json& k : cat["skills"].a) g.Set(k.Text(), mid);
    s.Set("grades", g);
    s.Set("perks", Json::Array());
    FitToCharacter(cat, s);
    return s;
}

Json NewProfile(int game, const std::string& name, const Json& cat) {
    Json p = Json::Object();
    p.Set("format", std::string(kFormat)).Set("game", std::string(GameId(game))).Set("name", name);
    p.Set("level", std::string("auto")).Set("auto_min", 6).Set("auto_max", 10).Set("fit", std::string("derive"));   // (it always comes; the owner may choose STAY OUT)
    p.Set("taste", Json::Object());
    Json sol = Json::Array();
    const int n = game == GAME_MPO ? std::max(1, cat["soldiers"]["min"].Int(4)) : std::clamp(4, 1, std::max(1, cat["soldiers"]["max"].Int(4)));   // (a whole unit: ready to be given)
    for (int i = 0; i < n; ++i) sol.Push(NewSoldier(game, cat, sol));
    Json unit = Json::Object();
    unit.Set("soldiers", sol);
    p.Set("unit", unit);
    return p;
}

// ---- the check ------------------------------------------------------------------------------------------------------
static void Add(std::vector<Problem>& e, const std::string& path, const char* code, std::vector<std::string> args = {}) {
    e.push_back({path, code, std::move(args), ""});
}

static void CheckSoldier(int game, const Json& cat, const Json& s, const std::string& p, std::vector<Problem>& e) {
    const std::string n = s["name"].Text();
    const bool unique = s.Has("unique");
    const Json* who = unique && IsInt(s["unique"]) ? CharacterEntry(cat, s["unique"].Int()) : nullptr;
    if (s["name"].kind != Json::Str || !SoldierNameOk(cat, n)) Add(e, p + ".name", "name_chars");
    else if (who && (*who)["name_fixed"].Truthy()) { if (n != (*who)["soldier_name"].Text()) Add(e, p + ".name", "character_name", {(*who)["soldier_name"].Text()}); }
    else if (n.compare(0, Prefix(cat).size(), Prefix(cat)) != 0) Add(e, p + ".name", "name_tag", {Prefix(cat)});
    const Json* te = !unique && IsInt(s["type"]) ? TypeEntry(cat, s["type"].Int()) : nullptr;
    const int own = who ? (*who)["weapon"].Int(0) : 0;
    if (unique) {
        const std::vector<std::string> crash = who ? CrashRegions(cat, *who) : std::vector<std::string>();
        std::string regions;
        for (const std::string& r : crash) regions += (regions.empty() ? "" : "/") + r;
        if (!IsInt(s["type"]) || s["type"].Int() < 0) Add(e, p + ".type", "type_unknown");
        else if (!who) Add(e, p + ".type", "character_unknown");
        else if (s["type"].Int() != (*who)["type"].Int()) Add(e, p + ".type", "character_type", {(*who)["name"].Text()});
        else if (!crash.empty()) Add(e, p + ".type", "type_crashes_region", {regions});
        if (cat.Has("characters_ok") && !cat["characters_ok"].Truthy()) Add(e, p + ".type", "characters_missing");
    } else if (!te) Add(e, p + ".type", "type_unknown");
    else if (const auto crash = CrashRegions(cat, *te); !crash.empty()) {   // a region whose game does not know it (A22 addendum 3)
        std::string regions;
        for (const std::string& r : crash) regions += (regions.empty() ? "" : "/") + r;
        Add(e, p + ".type", "type_crashes_region", {regions});
    }
    const Json& eq = s["equipment"];
    const bool slots = eq.kind == Json::Null || (eq.kind == Json::Arr && eq.Size() <= (size_t)kSlots);
    if (!slots) Add(e, p + ".equipment", "equipment_slots");
    size_t ownAt = kSlots;                              // his own weapon, in one of his places
    for (size_t k = eq.Size(); slots && own && k-- > 0;) if (eq[k].Int(0) == own) ownAt = k;
    if (own && ownAt == (size_t)kSlots) {
        const Json* w = WeaponEntry(cat, own);
        Add(e, p + ".equipment", "character_weapon", {(*who)["name"].Text(), w ? (*w)["name"].Text() : Num(own)});
    }
    if (slots) {
        for (size_t k = 0; k < eq.Size(); ++k) {
            const int w = eq[k].Int(-1);
            if (w == 0 || (own && k == ownAt)) continue;
            const std::string ep = p + ".equipment[" + Num((long long)k) + "]";
            const Json* we = IsInt(eq[k]) ? WeaponEntry(cat, w) : nullptr;
            if (we && (*we)["reserved"].Truthy()) Add(e, ep, "equipment_reserved");
            else if (!we) Add(e, ep, "equipment_unknown");
            else for (size_t j = 0; j < k; ++j) if (eq[j].Int(-1) == w) { Add(e, ep, "equipment_twice"); break; }
        }
    }
    if (game == GAME_MPO || (unique && !Edited(s))) return;           // LIFE, stamina, grades and perks: the owner's fixed caps (A4), or the character's own
    const int lifeMin = cat["life"]["min"].Int(1), lifeMax = cat["life"]["max"].Int(400);
    const int life = s["life"].Int(-1);
    if (!IsInt(s["life"]) || life < lifeMin || life > lifeMax) Add(e, p + ".life", "life_range", {Num(lifeMin), Num(lifeMax)});
    else if (te && (*te)["life_max"].kind == Json::Num && life > (*te)["life_max"].Int()) Add(e, p + ".life", "life_not_plausible", {Num((*te)["life_max"].Int())});
    const int stMin = cat["stamina"]["min"].Int(1), stMax = cat["stamina"]["max"].Int(99900);
    const int st = s["stamina"].Int(-1);
    if (!IsInt(s["stamina"]) || st < stMin || st > stMax) Add(e, p + ".stamina", "stamina_range", {Num(stMin), Num(stMax)});
    else if (te && (*te)["stamina_max"].kind == Json::Num && (st + 9) / 10 * 10 > (*te)["stamina_max"].Int())
        Add(e, p + ".stamina", "stamina_not_plausible", {Num((*te)["stamina_max"].Int())});
    const Json& g = s["grades"];
    bool all = g.kind == Json::Obj && g.Size() == cat["skills"].Size();
    for (const Json& k : cat["skills"].a) all = all && g.Has(k.Text().c_str());
    if (!all) Add(e, p + ".grades", "grades_missing");
    else {
        std::string letters;
        for (const Json& x : cat["grades"].a) letters += (letters.empty() ? "" : "/") + x.Text();
        const int top = GradeIndex(cat, GradeTop(cat, life));
        for (const Json& k : cat["skills"].a) {
            const std::string gp = p + ".grades." + k.Text();
            const int gi = GradeIndex(cat, g[k.Text().c_str()].Text());
            if (gi < 0) Add(e, gp, "grade_unknown", {letters});
            else if (gi > top) Add(e, gp, "grade_high_life", {GradeTop(cat, life)});
            else if (te && (*te)["grade_caps"].Has(k.Text().c_str()) && gi > GradeIndex(cat, (*te)["grade_caps"][k.Text().c_str()].Text()))
                Add(e, gp, "grade_not_plausible", {(*te)["grade_caps"][k.Text().c_str()].Text()});
        }
    }
    const Json& perks = s["perks"];
    int pmax = cat["perks_max"].Int(4);
    if (te && (*te)["perks_max"].kind == Json::Num) pmax = std::min(pmax, (*te)["perks_max"].Int());
    if (perks.kind != Json::Null && perks.kind != Json::Arr) { Add(e, p + ".perks", "perks_max", {Num(pmax)}); return; }
    if ((int)perks.Size() > pmax) Add(e, p + ".perks", "perks_max", {Num(pmax)});
    for (size_t k = 0; k < perks.Size(); ++k) {
        const std::string id = perks[k].Text(), pp = p + ".perks[" + Num((long long)k) + "]";
        bool known = false;
        for (const Json& x : cat["perks"].a) known = known || x["id"].Text() == id;
        bool twice = false;
        for (size_t j = 0; j < k; ++j) twice = twice || perks[j].Text() == id;
        bool allowed = true;
        if (te && (*te)["perks"].kind == Json::Arr) {
            allowed = false;
            for (const Json& x : (*te)["perks"].a) allowed = allowed || x.Text() == id;
        }
        if (!known) Add(e, pp, "perk_unknown");
        else if (twice) Add(e, pp, "perk_twice");
        else if (!allowed) Add(e, pp, "perk_not_allowed");
    }
}

std::vector<Problem> Check(const Json& p, const Json& cat, int maxSoldiers) {
    std::vector<Problem> e;
    if (p.kind != Json::Obj || p["format"].Text() != kFormat) { Add(e, "format", "format"); return e; }
    if (p["game"].Text() != "mpo" && p["game"].Text() != "mpoplus") { Add(e, "game", "game"); return e; }
    const int game = GameOf(p);
    const std::string name = p["name"].Text();
    bool nameOk = p["name"].kind == Json::Str && !name.empty() && name.size() <= (size_t)cat["names"]["doll_max"].Int(16) && name.front() != ' ' && name.back() != ' ';
    for (unsigned char c : name) nameOk = nameOk && c >= 32 && c < 127;
    if (p["name"].kind != Json::Null && !nameOk) Add(e, "name", "doll_name");
    const Json& lv = p["level"];
    if (!(lv.kind == Json::Str && lv.Text() == "auto") && !(IsInt(lv) && lv.Int() >= 1 && lv.Int() <= 10) && lv.kind != Json::Null) Add(e, "level", "level");
    const int lo = p.Has("auto_min") ? p["auto_min"].Int(-1) : 1, hi = p.Has("auto_max") ? p["auto_max"].Int(-1) : 10;
    if (lo < 1 || hi > 10 || lo > hi) Add(e, "auto_min", "auto_range");
    const std::string fit = p.Has("fit") ? p["fit"].Text() : std::string("refuse");
    if (fit != "refuse" && fit != "derive") Add(e, "fit", "fit");
    if (p["unit"].Has("seed") && !IsInt(p["unit"]["seed"])) Add(e, "unit.seed", "seed");
    const Json& sol = p["unit"]["soldiers"];
    const int least = cat["soldiers"]["min"].Int(1), most = std::min(cat["soldiers"]["max"].Int(4), maxSoldiers);
    if (sol.kind != Json::Arr || sol.Size() == 0) { Add(e, "unit.soldiers", "too_few_soldiers", {Num(least)}); return e; }
    if ((int)sol.Size() > most) Add(e, "unit.soldiers", "too_many_soldiers", {Num(most)});
    if ((int)sol.Size() < least) Add(e, "unit.soldiers", "too_few_soldiers", {Num(least)});
    for (size_t i = 0; i < sol.Size(); ++i) {
        const std::string sp = "unit.soldiers[" + Num((long long)i) + "]";
        const Json& s = sol[i];
        if (s.kind != Json::Obj) { Add(e, sp, "soldier"); continue; }
        CheckSoldier(game, cat, s, sp, e);
        for (size_t j = 0; j < sol.Size(); ++j)
            if (j != i && s["name"].kind == Json::Str && sol[j]["name"].kind == Json::Str && sol[j]["name"].Text() == s["name"].Text()) { Add(e, sp + ".name", "name_twice"); break; }
        bool twice = false;
        for (size_t j = 0; j < sol.Size(); ++j) twice = twice || (j != i && s.Has("unique") && sol[j].kind == Json::Obj && sol[j]["unique"].Dump() == s["unique"].Dump());
        if (twice) Add(e, sp + ".type", "character_twice");
        else if (game == GAME_PLUS && !DoublesOk(cat) && IsInt(s["type"]))
            for (size_t j = 0; j < sol.Size(); ++j)
                if (j != i && IsInt(sol[j]["type"]) && sol[j]["type"].Int() == s["type"].Int()) { Add(e, sp + ".type", "type_twice"); break; }
    }
    return e;
}

std::vector<Problem> Notes(const Json& p, const Json& cat) {
    std::vector<Problem> v;
    const Json& sol = p["unit"]["soldiers"];
    for (size_t i = 0; i < sol.Size(); ++i) {
        const Json* te = TypeEntry(cat, sol[i]["type"].Int(-1));
        if (!te) continue;
        for (const auto& kv : (*te)["seen"].o)
            if (kv.second["state"].Text() == "other")
                Add(v, "unit.soldiers[" + Num((long long)i) + "].type", "type_other_character", {kv.first, kv.second["name"].Text().empty() ? std::string("?") : kv.second["name"].Text()});
    }
    return v;
}

std::vector<Problem> ProblemsFrom(const Json& errors) {
    std::vector<Problem> v;
    for (const Json& x : errors.a) {
        Problem p{x["path"].Text(), x["code"].Text(), {}, x["text"].Text()};
        for (const Json& a : x["args"].a) p.args.push_back(a.kind == Json::Num ? Num((long long)a.n) : a.Text());
        v.push_back(p);
    }
    return v;
}

static std::vector<std::string>& DiscNames() { static std::vector<std::string> v; return v; }
void SetDiscSoldierNames(const std::vector<std::string>& names) { DiscNames() = names; }

std::string CharacterName(const std::string& en) {
    // the catalogue's generic names, their text here and their place in the disc's list
    static const struct { const char* en; const char* key; int disc; } kNames[] = {
        {"USSR male soldier", "cn_ussr_m", 0}, {"USSR female soldier", "cn_ussr_f", 1}, {"FOX Unit soldier", "cn_fox", 2},
        {"Maintenance crew", "cn_maint", 3}, {"Male scientist", "cn_sci_m", 4}, {"Female scientist", "cn_sci_f", 5},
        {"High-rank officer", "cn_high_off", 6}, {"High official", "cn_official", 7}, {"Ocelot Unit male soldier", "cn_oce_m", 9},
        {"KGB soldier", "cn_kgb", 10}, {"GRU soldier", "cn_gru", 11}, {"Gurlukovich soldier", "cn_gurlukovich", 13},
        {"High-Tech soldier", "cn_tech", 14}, {"Tengu soldier", "cn_tengu", 15}, {"Genome Soldier", "cn_genome", 17},
        {"Ocelot Unit female soldier", "cn_oce_f", 20}, {"Female officer", "cn_off_f", 23}, {"GA-KO soldier", "cn_gako", -1}};
    std::string base = en, tail;                 // " A", or " (red)"
    if (en.size() > 2 && en[en.size() - 2] == ' ' && isupper((unsigned char)en.back())) { base = en.substr(0, en.size() - 2); tail = en.substr(en.size() - 2); }
    else if (const size_t b = en.rfind(" ("); b != std::string::npos && en.back() == ')') {
        const std::string colour = "cl_" + en.substr(b + 2, en.size() - b - 3);
        if (HasKey(colour.c_str())) { base = en.substr(0, b); tail = std::string(" (") + T(colour.c_str()) + ")"; }
    }
    for (const auto& n : kNames)
        if (base == n.en) {
            const size_t at = n.disc < 0 ? DiscNames().size() : (size_t)(CurLang() * kDiscSoldierNames + n.disc);      // (Lang: English, French, German, Italian, Spanish first)
            const auto& disc = DiscNames();
            return (CurLang() != L_EN && CurLang() <= L_ES && at < disc.size() && !disc[at].empty() ? disc[at] : std::string(T(n.key))) + tail;
        }
    static const std::string kSoldier = " soldier";
    if (en.size() <= kSoldier.size() || en.compare(en.size() - kSoldier.size(), kSoldier.size(), kSoldier) != 0) return en;
    const std::string who = en.substr(0, en.size() - kSoldier.size());      // a country, a state, a shop ...
    std::string key = "cc_";
    for (char c : who) key += c == ' ' ? '_' : (char)tolower((unsigned char)c);
    return TF("cn_soldier_of", HasKey(key.c_str()) ? T(key.c_str()) : who.c_str());
}

std::string ProblemText(const Problem& p, const Json& cat) {
    const std::string key = "dp_" + p.code;
    if (HasKey(key.c_str())) {
        const std::string a0 = p.args.empty() ? std::string() : p.code == "weapon_class_limit" ? ClassName(p.args[0]) : p.args[0], a1 = p.args.size() > 1 ? CharacterName(p.args[1]) : "";
        return TF(key.c_str(), a0.c_str(), a1.c_str());
    }
    // a code this program does not know yet: the server's English text, else the catalogue's with its {0} {1}
    std::string t = !p.text.empty() ? p.text : cat["codes"][p.code.c_str()].Text();
    if (t.empty()) return p.code;
    for (size_t i = 0; i < p.args.size(); ++i) {
        const std::string mark = "{" + Num((long long)i) + "}";
        for (size_t at; (at = t.find(mark)) != std::string::npos;) t.replace(at, mark.size(), p.args[i]);
    }
    return t;
}

const Problem* FirstAt(const std::vector<Problem>& list, const std::string& path) {
    for (const Problem& p : list)
        if (p.path == path || (p.path.size() > path.size() && p.path.compare(0, path.size(), path) == 0 && (p.path[path.size()] == '.' || p.path[path.size()] == '[')))
            return &p;
    return nullptr;
}

int DropItems(Json& p, const Json& cat) {
    int n = 0;
    if (p.kind != Json::Obj || p["unit"]["soldiers"].kind != Json::Arr) return 0;
    for (Json& s : p.o["unit"].o["soldiers"].a) {
        if (s.kind != Json::Obj || s["equipment"].kind != Json::Arr) continue;
        for (Json& e : s.o["equipment"].a) {
            const int code = e.Int(0);
            if ((code & kItemFlag) && !WeaponEntry(cat, code)) { e = Json::Of(0); ++n; }
        }
    }
    return n;
}

// ---- files ----------------------------------------------------------------------------------------------------------
bool ReadFile(const std::string& path, Json& out, std::string& why) {
    FILE* f = plat::Open(path, "rb");
    if (!f) { why = "@dp_file_read|" + plat::HideHome(path); return false; }
    std::string text;
    char buf[16384];
    size_t n;
    while ((n = fread(buf, 1, sizeof buf, f)) > 0 && text.size() < 1024 * 1024) text.append(buf, n);
    fclose(f);
    Json j;
    if (!Json::Parse(text, j) || j.kind != Json::Obj) { why = "@dp_file_json|" + plat::HideHome(path); return false; }
    if (j["format"].Text() != kFormat) { why = "@dp_file_format|" + plat::HideHome(path); return false; }
    out = j;
    return true;
}

// the profile as a readable file: one field a line at the top, each soldier on its own line
bool WriteFile(const std::string& path, const Json& p) {
    FILE* f = plat::Open(path + ".new", "wb");
    if (!f) return false;
    std::string o = "{\n";
    bool first = true;
    for (const auto& kv : p.o) {
        if (kv.first == "unit") continue;
        o += std::string(first ? "" : ",\n") + "  " + JsonQuote(kv.first) + ": " + kv.second.Dump();
        first = false;
    }
    o += std::string(first ? "" : ",\n") + "  \"unit\": {";
    bool f2 = true;
    for (const auto& kv : p["unit"].o) {
        if (kv.first == "soldiers") continue;
        o += std::string(f2 ? "" : ", ") + JsonQuote(kv.first) + ": " + kv.second.Dump();
        f2 = false;
    }
    o += std::string(f2 ? "" : ", ") + "\"soldiers\": [\n";
    const Json& sol = p["unit"]["soldiers"];
    for (size_t i = 0; i < sol.Size(); ++i) o += "    " + sol[i].Dump() + (i + 1 < sol.Size() ? ",\n" : "\n");
    o += "  ]}\n}\n";
    const bool ok = fwrite(o.data(), 1, o.size(), f) == o.size();
    fclose(f);
    if (!ok) { plat::RemoveFile(path + ".new"); return false; }
    return plat::MoveOver(path + ".new", path);
}

std::string FileName(const std::string& dollName) {
    std::string o;
    for (char c : dollName) o += (isalnum((unsigned char)c) || c == '-' || c == '_' || c == '.') ? c : '_';
    while (!o.empty() && o[0] == '.') o.erase(0, 1);
    if (o.empty()) o = "doll";
    return o.substr(0, 40) + ".json";
}

std::vector<Entry> LoadAll(const std::string& dir) {
    std::vector<std::pair<int, Entry>> v;
    for (const std::string& n : plat::List(dir, false)) {
        if (n.size() < 6 || n.compare(n.size() - 5, 5, ".json") != 0) continue;
        Entry e;
        std::string why;
        if (!ReadFile(plat::Join(dir, n), e.profile, why)) continue;
        e.file = n;
        const int order = e.profile["order"].Int(1 << 20);
        e.profile.o.erase("order");
        v.push_back({order, e});
    }
    std::stable_sort(v.begin(), v.end(), [](const auto& a, const auto& b) { return a.first != b.first ? a.first < b.first : a.second.file < b.second.file; });
    std::vector<Entry> out;
    for (auto& x : v) out.push_back(std::move(x.second));
    return out;
}

bool Save(const std::string& dir, Entry& e, int order) {
    if (!plat::MakeDirs(dir)) return false;
    if (e.file.empty()) {
        const std::string base = FileName(e.profile["name"].Text());
        std::string n = base;
        for (int k = 2; plat::IsFile(plat::Join(dir, n)) && k < 1000; ++k) n = base.substr(0, base.size() - 5) + "_" + std::to_string(k) + ".json";
        e.file = n;
    }
    Json p = e.profile;
    p.Set("order", order);
    return WriteFile(plat::Join(dir, e.file), p);
}

bool Remove(const std::string& dir, const Entry& e) {
    return e.file.empty() || plat::RemoveFile(plat::Join(dir, e.file));
}

}  // namespace doll
