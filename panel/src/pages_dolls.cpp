// DOLLS (app.h): the host's bots (the project's notes). How many, the seat kept for a real player, the team; then each
// doll: its name (SAVEMGO_BOT_1... by default, renamable before the game or live; a name without BOT is allowed with a
// warning, the room's comment always says the room has bots), its level (1 to 10, or AUTO between the bounds; AUTO
// forced in a ranked game, never below the floor), its unit (one save per doll, made on the server by tools/units within
// Snake's caps); the unit drawn as the games' TEAM SELECT screen; the dolls in the game now.
#include "app.h"
#include "i18n.h"
#include "startway.h"
#include "ui.h"
#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstring>

using namespace ui;

static const char* const kLevelKeys[11] = {"", "lv1", "lv2", "lv3", "lv4", "lv5", "lv6", "lv7", "lv8", "lv9", "lv10"};

// the room is there and nobody real is in it: the dolls never play a round among themselves
bool App::NoRealPlayer() const {
    const HostStatus st = Status();
    for (const auto& p : st.players) if (!p.host && !p.doll) return false;
    return st.state == "online";
}

// why fewer dolls play than are set, in words ("": all is as set). The server says "seats" too when no real player is there
std::string App::DollsWait(const std::string& code, const std::string& why) const {
    int dolls = 0;
    for (const auto& p : Status().players) dolls += p.doll;
    if (NoRealPlayer() && (code == "seats" || (code.empty() && dolls > 0))) return T(dolls > 0 ? "dw_in_room" : "dw_no_player");
    if (code.empty()) return "";
    const std::string key = "dw_" + code;
    return HasKey(key.c_str()) ? T(key.c_str()) : why.empty() ? code : why;
}

bool App::NamesDirty() const {
    for (int i = 0; i < kDollsMax; ++i)
        if (DollNameShown(dollsServer_["names"][(size_t)i].Text(), i) != dNames_[i]) return true;
    return false;
}

bool App::DollEditsDirty() const {
    if (NamesDirty()) return true;
    for (int i = 0; i < kDollsMax; ++i) if (dLevel_[i] != dLevelServer_[i] || dUnitDirty_[i]) return true;
    return false;
}

static bool SameName(const char* a, const char* b) {   // two dolls' names alike, case ignored (the server's rule)
    for (; *a && *b; ++a, ++b) if (tolower((unsigned char)*a) != tolower((unsigned char)*b)) return false;
    return *a == *b;
}

static std::string LevelText(int l) {
    l = std::clamp(l, 1, 10);
    return std::to_string(l) + "  " + T(kLevelKeys[l]);
}

// the server's answer to a call on one doll (doll-set): the page takes it whole, or, while other rows hold edits not
// saved yet, that doll's row only
void App::DollsTake(const Json& a, int slot) {
    if (dolls_.Dump() == dollsServer_.Dump() && !DollEditsDirty()) { dollsServer_ = a; dolls_ = a; DollEditsFrom(a); return; }
    char names[kDollsMax][sizeof dNames_[0]];
    int level[kDollsMax], prof[kDollsMax], seed[kDollsMax];
    bool dirty[kDollsMax];
    for (int i = 0; i < kDollsMax; ++i) {
        memcpy(names[i], dNames_[i], sizeof names[i]);
        level[i] = dLevel_[i]; prof[i] = dProfile_[i]; seed[i] = dSeed_[i]; dirty[i] = dUnitDirty_[i];
    }
    dollsServer_ = a;
    dolls_.Set("slots", a["slots"]).Set("names", a["names"]).Set("live", a["live"]);
    DollEditsFrom(a);
    for (int i = 0; i < kDollsMax; ++i) {
        if (i == slot - 1) continue;
        memcpy(dNames_[i], names[i], sizeof names[i]);
        dLevel_[i] = level[i]; dProfile_[i] = prof[i]; dSeed_[i] = seed[i]; dUnitDirty_[i] = dirty[i];
    }
}

// the page's edits from an answer of the server (dolls-get, dolls-set): names, each doll's level and unit request
void App::DollEditsFrom(const Json& a) {
    const Json& slots = a["slots"];
    for (int i = 0; i < kDollsMax; ++i) {
        const std::string n = a["names"][(size_t)i].kind == Json::Str ? a["names"][(size_t)i].Text() : DefaultDollName(i);
        snprintf(dNames_[i], kDollNameMax + 1, "%s", DollNameShown(n, i).c_str());   // (its default in the one spelling)
        const Json* sl = nullptr;
        for (const Json& x : slots.a) if (x["slot"].Int() == i + 1) sl = &x;
        // a slot's own level / AUTO, else the host's (the project's notes)
        const bool autoOn = sl && (*sl)["auto"].kind == Json::Bool ? (*sl)["auto"].b : a["auto"].Truthy();
        const int lv = sl && (*sl)["level"].kind == Json::Num ? (*sl)["level"].Int() : a["level"].Int(5);
        dLevel_[i] = dLevelServer_[i] = autoOn ? 0 : std::clamp(lv, 1, 10);
        const Json& u = sl ? (*sl)["unit"] : Json();
        const int p = UnitProfileIndex(u["profile"].Text());
        dProfile_[i] = p >= 0 ? p : kUnitProfileDefault;
        dSeed_[i] = u["seed"].Int(i + 1);
        dUnitDirty_[i] = false;
    }
}

void App::LoadDolls() {
    if (dollsLoading_ || !server_) return;
    dollsLoading_ = true;
    const int forHost = server_->Host();
    server_->Call("dolls-get", HostArgs(), [this, forHost](bool ok, const Json& a, const std::string&) {
        dollsLoading_ = false;
        dollsAt_ = ImGui::GetTime();
        if (!ok || !server_ || forHost != server_->Host()) return;
        const bool untouched = !dollsLoaded_ || (dolls_.Dump() == dollsServer_.Dump() && !DollEditsDirty()) || dollsFor_ != forHost;
        dollsServer_ = a;
        if (untouched) {
            dolls_ = a;
            DollEditsFrom(a);
        } else dolls_.Set("live", a["live"]).Set("most", a["most"]).Set("ranked", a["ranked"]).Set("waiting_code", a["waiting_code"])
                   .Set("waiting_why", a["waiting_why"]).Set("slots", a["slots"]).Set("unit_note", a["unit_note"])
                   .Set("host_notices", a["host_notices"]);
        dollsLoaded_ = true;
        dollsFor_ = forHost;
    });
}

void App::LoadUnit(int slot) {
    if (!server_ || unitLoading_) return;
    unitLoading_ = true;
    unitSlot_ = slot;
    const int forHost = server_->Host();
    server_->Call("unit-get", HostArgs().Set("slot", slot), [this, forHost, slot](bool ok, const Json& a, const std::string&) {
        unitLoading_ = false;
        if (!server_ || forHost != server_->Host() || slot != unitSlot_) return;
        // {unit: the unit file (its soldiers), summary, written} (the project's notes); an older shape had the soldiers at the top
        unit_ = !ok ? Json() : a["unit"].kind == Json::Obj ? a["unit"] : a;
        if (ok && a.Has("written")) unit_.Set("written", a["written"].Truthy());
    });
}

void App::SaveDolls() {
    Json a = HostArgs();
    for (const char* k : {"count", "team", "auto_min", "auto_max", "ranked_floor"}) a.Set(k, dolls_[k].Int());
    a.Set("seat_for_player", dolls_["seat_for_player"].Truthy());
    Json names = Json::Array(), slots = Json::Array();
    const bool plus = CurGame() == GAME_PLUS;
    for (int i = 0; i < kDollsMax; ++i) {
        names.Push(Json::Of(DollNameShown(dNames_[i], i)));
        Json sl = Json::Object();
        sl.Set("slot", i + 1).Set("auto", dLevel_[i] == 0);
        if (dLevel_[i] > 0) sl.Set("level", dLevel_[i]);
        if (dUnitDirty_[i]) {   // a new unit, made by tools/units on the server (refused outside Snake's caps)
            Json u = Json::Object();
            if (plus) u.Set("profile", std::string(UnitProfileId(dProfile_[i])));
            u.Set("seed", dSeed_[i]).Set("count", 4);
            sl.Set("unit", u);
        }
        slots.Push(sl);
    }
    a.Set("names", names).Set("slots", slots);
    Call("dolls-set", a, T("ok_dolls_saved"), [this](bool ok, const Json& r, const std::string&) {
        if (!ok) return;
        dolls_ = r; dollsServer_ = r;
        DollEditsFrom(r);
        for (const Json& w : r["warnings"].a) Toast(TrMsg(w.Text()));
        if (unitSlot_) LoadUnit(unitSlot_);
    });
}

// the games' TEAM SELECT screen (read-only): a doll's unit as the server made it (unit-get: its soldiers), or the team rules
// when none is shown; the theme's tactical picture, a white header row, dark rows
static std::string BestGrade(const Json& grades) {
    static const char* const k[] = {"C", "B", "A", "S", "S2", "S3"};
    int best = -1;
    for (const auto& g : grades.o)
        for (int i = 0; i < 6; ++i) if (g.second.Text() == k[i]) best = std::max(best, i);
    return best < 0 ? std::string("-") : k[best];
}

static void TeamSelect(int game, const Json& unit, const std::string& whose) {
    TeamRule tr = DollTeamRule(game);
    const Json& sol = unit["soldiers"];
    const bool real = sol.kind == Json::Arr && sol.Size() > 0;
    if (real) tr.members = (int)std::min<size_t>(sol.Size(), 4);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImVec2 a = ImGui::GetCursorScreenPos();
    const float w = ImGui::GetContentRegionAvail().x, rowH = 26 * S, head = 70 * S;
    const float h = head + rowH * (tr.members + 1) + 44 * S;
    const ImVec2 b(a.x + w, a.y + h);
    const bool plus = game == GAME_PLUS;
    dl->AddRectFilledMultiColor(a, b, plus ? C(0x46582A) : C(0x3A0A06), plus ? C(0x5E7236) : C(0x5A140C), plus ? C(0x2E3A1C) : C(0x1A0402), plus ? C(0x2A341A) : C(0x120202));
    dl->PushClipRect(a, b, true);
    // a tactical map's lines and the MPO+ crosses (drawn, not the game's picture)
    for (int i = 0; i < 9; ++i) {
        const float x = a.x + w * (0.05f + 0.11f * i), y0 = a.y + h * (0.1f + 0.08f * (i % 3));
        dl->AddLine(ImVec2(x, y0), ImVec2(x + w * 0.07f, y0 + h * 0.5f), C(0xFFFFFF, 0x12), 2 * S);
        dl->AddCircle(ImVec2(x + w * 0.03f, y0 + h * 0.3f), 9 * S, C(0xFFFFFF, 0x10), 0, 1.5f * S);
    }
    if (plus) for (int i = 0; i < 4; ++i) Cross(dl, ImVec2(a.x + w * (0.62f + 0.11f * i), a.y + h * (0.25f + 0.12f * (i % 2))), 18 * S, C(0x000000, 0x30));
    dl->PopClipRect();
    FitText(dl, F.page, ImVec2(a.x + 14 * S, a.y + 10 * S), w * 0.6f, kWhite, real ? whose.c_str() : T("l_ts_title1"), RowSpacing());
    FitText(dl, F.title, ImVec2(a.x + 14 * S, a.y + 12 * S + F.page->FontSize), w * 0.6f, kWhite, T("l_ts_title2"), RowSpacing());
    const char* tag = T("l_readonly");
    const float tw = FitWidth(F.small, tag, w * 0.35f, RowSpacing());
    dl->AddRectFilled(ImVec2(b.x - tw - 24 * S, a.y + 12 * S), ImVec2(b.x - 10 * S, a.y + 14 * S + F.small->FontSize + 6 * S), C(0x000000, 0x80));
    FitText(dl, F.small, ImVec2(b.x - tw - 17 * S, a.y + 15 * S), w * 0.35f, plus ? C(0xC8F08A) : C(0xFFB0A8), tag, RowSpacing());
    GameChip(dl, ImVec2(b.x - 70 * S, a.y + 38 * S), ImVec2(b.x - 10 * S, a.y + 62 * S), game, true);
    // the table
    const float fr[5] = {0.34f, 0.20f, 0.14f, 0.32f, 0.0f};
    const char* heads[4] = {T("c_name"), T("c_life"), T("c_rank"), T("c_perks")};
    float y = a.y + head;
    float x = a.x + 8 * S;
    const float tw2 = w - 16 * S;
    for (int c = 0; c < 4; ++c) {
        const float cw = std::floor(tw2 * fr[c]);
        dl->AddRectFilled(ImVec2(x, y), ImVec2(x + cw - 3 * S, y + rowH - 3 * S), C(0xF4F4F4));
        const float t = FitWidth(F.small, heads[c], cw - 10 * S, RowSpacing());
        FitText(dl, F.small, ImVec2(std::floor(x + (cw - 3 * S - t) * 0.5f), y + (rowH - 3 * S - F.small->FontSize) * 0.5f), cw - 10 * S, C(0x111111), heads[c], RowSpacing());
        x += cw;
    }
    y += rowH;
    for (int i = 0; i < tr.members; ++i) {
        x = a.x + 8 * S;
        char life[48];
        std::string name, grade = tr.grades, perks = plus ? T("v_perks_plus") : T("v_perks_mpo");
        if (real) {   // the soldier the server made: its name, life, best grade, skills
            const Json& x = sol[(size_t)i];
            name = x["name"].Text();
            snprintf(life, sizeof life, "%d / %d", x["life"].Int(x["life_max"].Int()), x["life_max"].Int(x["life"].Int()));
            grade = BestGrade(x["grades"]);
            perks.clear();
            for (const Json& p : x["perks"].a) perks += (perks.empty() ? "" : ", ") + PerkName(p.Text());
            if (perks.empty()) perks = "-";
        } else {
            if (plus) snprintf(life, sizeof life, "%s %d", T("v_upto"), tr.life);
            else snprintf(life, sizeof life, "%d / %d", tr.life, tr.life);
            name = TF(plus ? "v_character_n" : "v_soldier_n", i + 1);
        }
        const std::string cells[4] = {name, life, grade, perks};
        for (int c = 0; c < 4; ++c) {
            const float cw = std::floor(tw2 * fr[c]);
            dl->AddRectFilled(ImVec2(x, y), ImVec2(x + cw - 3 * S, y + rowH - 3 * S), C(0x0A0C08, 0xD0));
            ImFont* f = c == 0 ? F.row : F.body;
            const float t = FitWidth(f, cells[c].c_str(), cw - 12 * S, c == 0 ? RowSpacing() : 0);
            FitText(dl, f, ImVec2(c == 0 ? x + 8 * S : std::floor(x + (cw - 3 * S - t) * 0.5f), y + (rowH - 3 * S - f->FontSize) * 0.5f), cw - 12 * S, kWhite, cells[c].c_str(),
                    c == 0 ? RowSpacing() : 0);
            x += cw;
        }
        y += rowH;
    }
    const TeamRule caps = DollTeamRule(game);
    const std::string rule = TF(plus ? "p_team_rule_plus" : "p_team_rule_mpo", caps.members, caps.life, caps.grades);
    dl->PushClipRect(a, b, true);
    Wrapped(dl, F.body, ImVec2(a.x + 12 * S, y + 6 * S), w - 24 * S, C(0xE8E8E8), rule.c_str());
    dl->PopClipRect();
    if (ImGui::IsMouseHoveringRect(a, b)) SetHelp(T("l_ts_title2"), T("h_team_select"));
    ImGui::Dummy(ImVec2(w, h + 6 * S));
}

void App::DollBackToGenerated(int slot) {
    if (!server_) return;
    server_->Call("doll-set", HostArgs().Set("slot", slot).Set("profile", Json()), [this, slot](bool ok, const Json& a, const std::string& err) {
        if (!ok) { ErrorSound(); Toast(TrMsg(err), true); return; }
        DollsTake(a, slot);
        Toast(TF("ok_generated_unit", slot));
    });
}

void App::DemoDollsOut() {
    if (edDolls_.empty()) return;
    const Json& prof = edDolls_[0].profile;
    Json reasons = Json::Array();
    for (const auto& p : doll::Check(prof, doll::BuiltinCatalogue(GAME_PLUS, "US"))) {
        Json args = Json::Array();
        for (const auto& x : p.args) args.Push(Json::Of(x));
        reasons.Push(Json::Object().Set("path", p.path).Set("code", p.code).Set("args", args));
    }
    for (Json* d : {&dolls_, &dollsServer_}) {
        auto& live = d->o["live"].a;
        if (live.size() > 0) live[0].Set("state", std::string("ejected"));
        if (live.size() > 1) live[1].Set("state", std::string("unit_out")).Set("reasons", reasons);
        if (live.size() > 2) live[2].Set("said", Json::Object().Set("kind", std::string("side_not_changed")).Set("why", std::string("the game kept the old side")).Set("age", 5));
        auto& slots = d->o["slots"].a;
        if (slots.size() > 1) slots[1].Set("profile", prof);
        d->Set("waiting_code", std::string("ejected"));
    }
}

// what became of an order to change sides, in the program's words (the brain's events, brain/sides.py: `order`, `order_refused`,
// `side_changed`, `side_not_changed`); another order, or a word this program does not know: nothing
static std::string OrderSaid(const std::string& who, const Json& s) {
    const std::string kind = s["kind"].Text(), note = s["note"].Text(), why = s["why"].Text(), side = s[kind == "side_changed" ? "to" : "arg"].Text();
    const char* const n = who.c_str();
    const char* const team = side == "red" ? T("v_red") : side == "blue" ? T("v_blue") : nullptr;
    if (kind == "side_changed") return team ? std::string(TF("od_side_done", n, team)) : std::string();
    if (kind == "side_not_changed") {
        if (why == "the game did not offer that side") return TF("od_side_closed", n);
        return why == "the team menu did not open" || why == "the game kept the old side" ? std::string(TF("od_side_failed", n)) : std::string();
    }
    if (s["order"].Text() != "team") return {};
    if (kind == "order_refused") return why.rfind("REAL COMBAT", 0) == 0 ? who + ": " + T("p_order_team_rc") : std::string();
    if (kind != "order") return {};
    if (note == "at the next team menu") return TF("od_side_menu", n);
    if (!team) return {};
    if (note == "on that side already") return TF("od_side_same", n, team);
    if (note == "changes sides in the next round") return TF("od_side_next", n, team);
    return note == "changes sides at the next quiet moment" ? std::string(TF("od_side_soon", n, team)) : std::string();
}

void App::PageDolls() {
    if (NeedHost()) return;
    const HostEntry* h = CurHost();
    const int game = h->game;
    if (!dollsLoaded_ || dollsFor_ != server_->Host() || ImGui::GetTime() - dollsAt_ > 3.0) LoadDolls();
    if (!dollsLoaded_) { Para(T("p_loading")); return; }
    if (demo_ && demoDialog_ == DEMO_DOLLS_OUT) DemoDollsOut();
    Para(T("p_dolls_intro"));
    // a ranked game (REAL COMBAT, A11): the dolls play at the automatic level, never below the floor
    const int floor = std::clamp(dolls_["ranked_floor"].Int(kRankedFloorDefault), kRankedFloorMin, 10);
    const bool rankedNow = dolls_["ranked"].Truthy();
    const bool rankedNext = !rankedNow && gs_.Get("mode") == 0 && gsFor_ == server_->Host();
    const bool ranked = rankedNow || rankedNext;
    if (rankedNow) Para(TF("p_dolls_ranked", floor), kWarnInk);
    else if (rankedNext) Para(TF("p_dolls_ranked_next", floor), kWarnInk);
    // why fewer dolls run than are set (the server's word for it)
    if (const std::string why = DollsWait(dolls_["waiting_code"].Text(), dolls_["waiting_why"].Text()); !why.empty()) Para(why, kInfoInk);
    const int most = std::max(0, dolls_["most"].Int(5));
    const int count = std::clamp(dolls_["count"].Int(), 0, kDollsMax);
    // how many, the seat, the team
    Section(T("l_dolls_count"));
    if (const int d = ValueRow("dcount", T("l_dolls_number"), std::to_string(count).c_str(), T("l_dolls_number"), TF("h_dolls_number", most)))
        dolls_.Set("count", std::clamp(count + d, 0, std::min(most, kDollsMax)));
    if (ValueRow("dseat", T("l_seat_player"), dolls_["seat_for_player"].Truthy() ? T("v_on") : T("v_off"), T("l_seat_player"), T("h_seat_player")))
        dolls_.Set("seat_for_player", !dolls_["seat_for_player"].Truthy());
    static const char* const kTeams[3] = {"v_auto", "v_red", "v_blue"};
    if (const int d = ValueRow("dteam", T("l_dolls_team"), T(kTeams[std::clamp(dolls_["team"].Int(), 0, 2)]), T("l_dolls_team"), T("h_dolls_team")))
        dolls_.Set("team", (dolls_["team"].Int() + d + 3) % 3);
    // the automatic level's bounds (every doll on AUTO), the ranked floor
    Section(T("l_dolls_level"));
    const int lo = std::clamp(dolls_["auto_min"].Int(1), 1, 10), hi = std::clamp(dolls_["auto_max"].Int(10), lo, 10);
    if (const int d = ValueRow("dmin", T("l_auto_min"), LevelText(lo).c_str(), T("l_auto_min"), T("h_auto_min")))
        dolls_.Set("auto_min", std::clamp(lo + d, 1, hi));
    if (const int d = ValueRow("dmax", T("l_auto_max"), LevelText(hi).c_str(), T("l_auto_max"), T("h_auto_max")))
        dolls_.Set("auto_max", std::clamp(hi + d, lo, 10));
    if (const int d = ValueRow("dfloor", T("l_ranked_floor"), LevelText(floor).c_str(), T("l_ranked_floor"), T("h_ranked_floor")))
        dolls_.Set("ranked_floor", std::clamp(floor + d, kRankedFloorMin, 10));
    // each doll: its name, its level, its unit (names: only the game's limits refuse one; without BOT: a warning)
    Section(T("l_dolls_each"));
    std::string bad, noBot;
    const bool plus = game == GAME_PLUS;
    for (int i = 0; i < kDollsMax; ++i) {
        const std::string n = std::to_string(i);
        const bool used = i < count;
        SubTitle((TF("l_doll_n", i + 1) + (used ? std::string() : std::string("   ") + T("v_doll_not_in_use"))).c_str());
        if (used) TextRow(("dname" + n).c_str(), T("l_doll_name"), dNames_[i], sizeof dNames_[i], TF("l_doll_n", i + 1), TF("h_doll_name", i + 1, i + 1, kDollNameMax), false, 0.5f, 0);
        bool ok = DollNameOk(dNames_[i], i);
        for (int k = 0; k < i && ok; ++k) ok = !SameName(dNames_[k], dNames_[i]);
        if (!ok && bad.empty()) bad = dNames_[i][0] ? dNames_[i] : "-";
        if (ok && !DollNameSaysBot(dNames_[i]) && noBot.empty()) noBot = dNames_[i];
        if (!used) continue;         // (its rows come with NUMBER OF DOLLS)
        // level: AUTO (0) or 1 to 10; forced AUTO from the floor in a ranked game
        const std::string lv = ranked ? TF("v_level_auto_ranked", std::max(lo, floor), std::max(hi, floor))
                                      : dLevel_[i] == 0 ? TF("v_level_auto", lo, hi) : LevelText(dLevel_[i]);
        if (const int d = ValueRow(("dlv" + n).c_str(), T("l_level"), lv.c_str(), T("l_level"), std::string(T("h_level")) + "  " + T("h_level_auto"), !ranked))
            dLevel_[i] = (dLevel_[i] + d + 11) % 11;
        // the unit: MPO+ its profile (and a new seed), MPO the owner's fixed caps (a new seed draws other soldiers)
        const Json* sl = nullptr;
        for (const Json& x : dolls_["slots"].a) if (x["slot"].Int() == i + 1) sl = &x;
        // a doll of the DOLL EDITOR keeps exactly its own unit until GENERATED UNIT takes it back
        const bool own = sl && (*sl)["profile"].kind == Json::Obj;
        std::string uv = own ? std::string(T("v_unit_editor")) + "  " + TF("v_ed_soldiers", (int)(*sl)["profile"]["unit"]["soldiers"].Size())
                       : dUnitDirty_[i] ? (plus ? std::string(T((std::string("v_prof_") + UnitProfileId(dProfile_[i])).c_str())) + "  #" + std::to_string(dSeed_[i])
                                                : TF("v_unit_seed", dSeed_[i])) + "  " + T("v_unit_new")
                                        : UnitLine(game, sl ? (*sl)["unit"] : Json());
        if (const int d = ValueRow(("dunit" + n).c_str(), T("l_unit"), uv.c_str(), T("l_unit"), own ? T("h_unit_editor") : plus ? T("h_unit_plus") : T("h_unit_mpo"), plus && !own)) {
            dProfile_[i] = (dProfile_[i] + d + kUnitProfiles) % kUnitProfiles;
            dUnitDirty_[i] = true;
        }
        if (own) {
            if (Button(("dgen" + n).c_str(), T("b_generated_unit"), T("b_generated_unit"), T("h_generated_unit"))) DollBackToGenerated(i + 1);
        } else if (Button(("dnew" + n).c_str(), T("b_new_unit"), T("b_new_unit"), T("h_new_unit"))) { dSeed_[i] += 1; dUnitDirty_[i] = true; }
        SameLineFit(ButtonWidth(T("b_show_unit")));
        if (Button(("dshow" + n).c_str(), T("b_show_unit"), T("b_show_unit"), T("h_show_unit"), !dUnitDirty_[i])) LoadUnit(i + 1);
        Gap(2);
    }
    if (!bad.empty()) Para(TF("p_doll_name_bad", bad.c_str(), kDollNameMax), kErrInk);
    for (int i = 0; i < kDollsMax; ++i)
        if (ScoreTableName(dNames_[i]) != dNames_[i]) { Para(TF("p_name_score_table", dNames_[i], ScoreTableName(dNames_[i]).c_str()), kInfoInk); break; }
    if (!noBot.empty()) Para(TF("p_doll_name_nobot", noBot.c_str()), kWarnInk);
    bool defaults = true;
    for (int i = 0; i < kDollsMax; ++i) defaults = defaults && DefaultDollName(i) == dNames_[i];
    if (Button("dnamesdef", T("b_default_names"), T("b_default_names"), T("h_default_names"), !defaults))
        for (int i = 0; i < kDollsMax; ++i) snprintf(dNames_[i], sizeof dNames_[i], "%s", DefaultDollName(i).c_str());
    Gap(4);
    const bool dirty = dolls_.Dump() != dollsServer_.Dump() || DollEditsDirty();
    if (Button("dsave", T("b_save"), T("b_save"), T("h_dolls_save"), dirty && bad.empty())) SaveDolls();
    SameLineFit(ButtonWidth(T("b_reload")));
    if (Button("dreload", T("b_reload"), T("b_reload"), T("h_reload"))) { dollsLoaded_ = false; LoadDolls(); }
    if (dirty) Para(T("p_unsaved"), kInfoInk);
    // a doll's unit as TEAM SELECT shows it (SHOW UNIT), else the rules Snake set for the bots
    Section(T("l_dolls_team_rules"));
    const bool shown = unitSlot_ > 0 && unit_["soldiers"].kind == Json::Arr;
    TeamSelect(game, shown ? unit_ : Json(), shown ? TF("l_unit_of", dNames_[unitSlot_ - 1]) : std::string());
    if (unitLoading_) Para(T("p_loading"));
    else if (shown && unit_.Has("written") && !unit_["written"].Truthy()) Para(T("p_unit_not_written"), kInfoInk);
    // an MPO+ server that has not read the disc's recruits draws its units from generic types (the agent's unit_note,
    // "@w_unit_no_table|<types>..."): the number of types only, the program's own words
    const std::string un = dolls_["unit_note"].Text();
    if (un.rfind("@w_unit_no_table|", 0) == 0) {
        std::string n;
        for (size_t i = strlen("@w_unit_no_table|"); i < un.size() && isdigit((unsigned char)un[i]); ++i) n += un[i];
        Para(TF("w_unit_no_table", n.empty() ? "3" : n.c_str()), kWarnInk);
    } else if (!un.empty()) Para(TrMsg(un).c_str(), kWarnInk);
    // in the game now
    Section(T("l_dolls_now"));
    const Json& live = dolls_["live"];
    if (live.Size() == 0) Para(T("p_no_dolls_now"));
    else {
        const std::vector<float> fr = {0.30f, 0.16f, 0.10f, 0.14f, 0.14f, 0.16f};
        TableHeader({{T("c_name"), fr[0]}, {T("c_state"), fr[1]}, {T("c_team"), fr[2]}, {T("c_level_now"), fr[3]}, {T("c_kd"), fr[4]}, {T("c_soldiers"), fr[5]}}, true);
        const std::string wc = dolls_["waiting_code"].Text();
        const bool alone = NoRealPlayer() && (wc.empty() || wc == "seats");
        for (size_t i = 0; i < live.Size(); ++i) {
            const Json& d = live[i];
            char kd[24];
            const auto num = [](int v) { return v < 0 ? std::string("-") : std::to_string(v); };     // (below 0: the server does not know it)
            snprintf(kd, sizeof kd, "%s / %s", num(d["kills"].Int(-1)).c_str(), num(d["deaths"].Int(-1)).c_str());
            const int t = d["team"].Int(-1);
            // with no real player the dolls play no round: in the room or not started yet, they wait for him
            const std::string word = d["state"].Text();
            const std::string stKey = "ds_" + (alone && (word == "in_room" || word == "waiting") ? std::string("waiting_player") : word);
            const std::string state = d["state"].kind != Json::Str ? std::string("-") : HasKey(stKey.c_str()) ? T(stKey.c_str()) : d["state"].Text();
            const int left = d["soldiers_left"].Int(-1);
            TableRow(("dl" + std::to_string(i)).c_str(),
                     {d["name"].Text(), state, t == 0 ? T("v_red") : t == 1 ? T("v_blue") : "-", d["level"].Dbl() > 0 ? Dec(d["level"].Dbl(), 1) : std::string("-"), d["kills"].Int(-1) < 0 && d["deaths"].Int(-1) < 0 ? std::string("-") : std::string(kd),
                      left < 0 ? std::string("-") : std::to_string(left) + " / 4"},
                     fr, {0, 0, t == 0 ? C(0xFF6A5A) : C(0x9CC0FF)}, true);
        }
    }
    // a doll on its way into the room: how far (contract 1.15)
    for (const Json& d : live.a)
        if (const std::string way = d["state"].Text() == "starting" ? StartLine(d["start"]) : std::string(); !way.empty()) Para((d["name"].Text() + ": " + way).c_str(), kInfoInk);
    // a doll the room put out stays out (its seat stays empty) until the owner brings it back; a unit the room refuses: why
    for (size_t i = 0; i < live.Size(); ++i) {
        const Json& d = live[i];
        const std::string st = d["state"].Text(), who = d["name"].Text();
        if (st == "ejected") {
            Para(TF("p_doll_ejected", who.c_str()), kWarnInk);
            if (Button(("dback" + std::to_string(i)).c_str(), TF("b_doll_back", who.c_str()).c_str(), TF("b_doll_back", who.c_str()), T("h_doll_back")))
                Call("doll-order", HostArgs().Set("slot", d["slot"].Int((int)i + 1)).Set("order", std::string("join")), TF("ok_order_sent", who.c_str()));
        } else if (st == "unit_out") {
            const Json& cat = EditorCatalogue(game);
            Para(TF("p_doll_unit_out", who.c_str()), kWarnInk);
            for (const auto& pr : doll::ProblemsFrom(d["reasons"])) Para(("- " + doll::ProblemText(pr, cat)).c_str(), kWarnInk);
        }
    }
    // orders to a doll in the game (the agent's doll-order, the project's notes): a role until another order,
    // a team (it changes sides as a player does, brain/sides.py), or leave the room; its weapons are
    // its unit's (no loadout order)
    // only a doll that is in the room hears one (a server older than contract 1.5 sends no state: every doll)
    std::vector<int> there;
    for (size_t i = 0; i < live.Size(); ++i)
        if (live[i]["state"].kind != Json::Str || live[i]["state"].Text() == "in_room") there.push_back((int)i);
    if (live.Size() > 0) Section(T("l_doll_orders"));
    if (live.Size() > 0 && there.empty()) Para(T("p_orders_none"), kInfoInk);
    else if (live.Size() > 0) {
        static const char* const kOrders[] = {"v_order_free", "v_order_objective", "v_order_hide", "v_order_defend", "v_order_follow",
                                              "v_order_target", "v_order_team_red", "v_order_team_blue", "v_order_team_auto", "v_order_again"};
        static const char* const kWire[] = {"free", "objective", "hide", "defend", "follow", "target", "team red", "team blue", "team auto", "leave"};
        const int nOrders = 10, nDolls = (int)there.size();
        orderDoll_ = std::clamp(orderDoll_, 0, nDolls - 1);
        const Json& od = live[there[orderDoll_]];
        const std::string dollName = od["name"].Text();
        if (const int d = ValueRow("odoll", T("l_order_doll"), dollName.c_str(), T("l_order_doll"), T("h_doll_order")))
            orderDoll_ = (orderDoll_ + d + nDolls) % nDolls;
        const bool again = orderKind_ == nOrders - 1;    // (the wire's "leave": it goes and comes back by itself)
        const bool team = orderKind_ >= 6 && orderKind_ <= 8;
        const char* const help = T(again ? "h_order_again" : team ? "h_order_team" : "h_doll_order");
        if (const int d = ValueRow("okind", T("l_order"), T(kOrders[orderKind_]), T("l_order"), help))
            orderKind_ = (orderKind_ + d + nOrders) % nOrders;
        // FOLLOW, TARGET: a player in the room now (not the host bot, not that doll)
        std::vector<std::string> names;
        for (const auto& p : Status().players) if (!p.host && p.name != dollName) names.push_back(p.name);
        const bool needName = orderKind_ == 4 || orderKind_ == 5;
        if (needName && names.empty()) Para(T("p_no_players"));
        else if (needName) {
            const int n = (int)names.size();
            orderPlayer_ = std::clamp(orderPlayer_, 0, n - 1);
            if (const int d = ValueRow("oplayer", T("l_order_player"), names[orderPlayer_].c_str(), T("l_order_player"), T("h_order_player")))
                orderPlayer_ = (orderPlayer_ + d + n) % n;
        }
        if (team && orderKind_ != 8) Para(T("p_order_team_cost"), kInfoInk);
        if (Button("osend", T("b_send_order"), T("b_send_order"), help, !needName || !names.empty())) {
            std::string order = kWire[orderKind_];
            if (needName) order += " " + names[orderPlayer_];
            Call("doll-order", HostArgs().Set("slot", od["slot"].Int(there[orderDoll_] + 1)).Set("order", order), TF(again ? "ok_order_again" : "ok_order_sent", dollName.c_str()));
        }
    }
    // what became of each doll's newest order, below the button so that nothing moves under the mouse (contract 1.22; the server keeps it until the next one, shown while it is news)
    for (const Json& d : live.a)
        if (d["said"].kind == Json::Obj && d["said"]["age"].Int() < 180)
            if (const std::string said = OrderSaid(d["name"].Text(), d["said"]); !said.empty()) Para(said.c_str(), kInfoInk);
    Para(T("p_dolls_fair"));
    StubNote();
}
