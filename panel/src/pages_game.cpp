// CREATE GAME (app.h): every host setting of both games, drawn from the one settings table (i18n/settings_table.py,
// rules.h) in the games' own order: BASIC INFO, RULES AND MAP LIST (16 rounds, SaveMGO's custom maps on MPO+),
// DETAILED SETTINGS (the battle settings, REAL COMBAT / VR), HOST INFO (common settings, one block a rule), WEAPON /
// ITEM LIMITS, TEAM SELECT. A setting whose place is not decoded yet is marked so; it is kept and sent all the same.
#include "app.h"
#include "i18n.h"
#include "platform.h"
#include "ui.h"
#include <algorithm>
#include <cmath>
#include <cstring>

using namespace ui;

static const char* const kTabs[6] = {"gt_basic", "gt_rotation", "gt_detailed", "gt_hostinfo", "gt_weapons", "gt_team"};

void App::LoadSettings() {
    if (gsLoading_ || !server_) return;
    gsLoading_ = true;
    const int forHost = server_->Host();
    server_->Call("settings-get", HostArgs(), [this, forHost](bool ok, const Json& a, const std::string& err) {
        gsLoading_ = false;
        if (!server_ || forHost != server_->Host()) return;
        if (!ok) { gsError_ = err; return; }
        GameSettings g;
        g.FromJson(a["settings"]);
        g.game = CurGame();
        gs_ = gsServer_ = g;
        gsVersion_ = a["version"].Text();
        gsRunningSame_ = a["running_same"].Truthy();
        gsPwSet_ = a["password_set"].Truthy();
        gsPending_ = (int)a["pending"].Size();
        // what the running room's menu path could not set (settings-get's room_plan.not_applied: keys of the file)
        gsNotApplied_.clear();
        for (const Json& k : a["room_plan"]["not_applied"].a) {
            const std::string key = k.Text();
            const SettingDef* d = FindSetting(key);
            const std::string word = key == "rotation[0].map" ? T("rp_first_map") : key == "rotation[1:]" ? T("rp_other_rounds")
                                     : d ? T(d->label) : key;
            gsNotApplied_ += (gsNotApplied_.empty() ? "" : ", ") + word;
        }
        snprintf(gName_, sizeof gName_, "%s", g.name.c_str());
        snprintf(gComment_, sizeof gComment_, "%s", g.comment.c_str());
        gPass_[0] = 0;
        gsLoaded_ = true;
        gsFor_ = forHost;
        gsError_.clear();
    });
}

void App::RemoveRoomPassword() {
    Json a = HostArgs();
    a.Set("settings", Json::Object().Set("password", std::string()));
    const int game = gs_.game;
    Call("settings-set", a, T("ok_pw_removed"), [this, game](bool ok, const Json& r, const std::string&) {
        if (!ok) return;
        gsPwSet_ = gsRunningSame_ = false;
        gsVersion_ = r["version"].Text();
        cfg.lastGame[game].password.clear();
        if (!demo_) cfg.Save();
    });
}

void App::SaveSettings(bool restart) {
    gs_.name = gName_;
    gs_.comment = gComment_;
    Json s = gs_.ToJson(false);
    if (gPass_[0]) s.Set("password", std::string(gPass_));
    Json a = HostArgs();
    a.Set("settings", s).Set("restart", restart).Set("base", gsVersion_);
    const GameSettings saved = gs_;
    Call("settings-set", a, "", [this, saved, restart](bool ok, const Json& r, const std::string&) {
        if (!ok) return;
        // when the room takes them (the server says: now, or with the next room) and what it noticed
        const std::string when = r["takes_effect"].Text();
        Toast(when == "now" || (when.empty() && restart) ? T("ok_saved_restarted") : when.empty() ? T("ok_saved") : T("ok_saved_next_room"));
        for (const Json& w : r["warnings"].a) Toast(TrMsg(w.Text()));
        gsServer_ = saved;
        gsVersion_ = r["version"].Text();
        gsRunningSame_ = restart || when == "now";
        gsPending_ = gsRunningSame_ ? 0 : gsPending_;
        if (gPass_[0]) gsPwSet_ = true;
        // kept on this PC: the last settings saved for this game (a new host gets them)
        GamePreset& last = cfg.lastGame[saved.game];
        last.game = saved.game;
        last.settings = saved.ToJson(false).Dump();
        if (gPass_[0]) last.password = gPass_;
        plat::Wipe(gPass_, sizeof gPass_);
        if (!demo_) cfg.Save();
    });
}

// a row of the table: its value as the game words it, the arrows change it
static std::string ValueText(const SettingDef& d, int v) {
    if (d.kind == SK_CHOICE || d.kind == SK_FIXED) return T(d.choices[std::clamp(v, 0, (int)d.choices.size() - 1)]);
    if (v == 0 && d.zero) return T(d.zero);
    std::string s = std::to_string(v);
    if (d.unit && *d.unit) s += std::string(" ") + T(d.unit);
    return s;
}

void App::GameRows(int section) {
    // section: 0 basic, 2 detailed, 3 common, 4 weapons, or 100 + rule
    const int game = CurGame();
    for (const SettingDef& d : Settings()) {
        if (!SettingFor(d, game)) continue;
        const char* sec = d.section;
        const bool mine = (section == 0 && !strcmp(sec, "basic")) || (section == 2 && !strcmp(sec, "detailed")) || (section == 3 && !strcmp(sec, "common")) ||
                          (section == 4 && !strcmp(sec, "weapons")) || (section >= 100 && !strcmp(sec, "rule") && d.rule == section - 100);
        if (!mine) continue;
        // MPO's rows take their place from MPO+'s map until an MPO disc is checked (settings_table.py MPO_MAPPED)
        const bool fromPlus = game == GAME_MPO && d.decoded && !MpoRowsMapped() && strcmp(sec, "basic") != 0;
        std::string help = T(d.help);
        if (!d.decoded) help += std::string("  ") + T("h_not_decoded");
        if (fromPlus) help += std::string("  ") + T("h_mpo_map");
        if (!d.seen) help += std::string("  ") + T("h_not_seen");
        // a preset (FIRST / MOCK / REAL BATTLE) sets the Host Info rows. The game greys them; here a change of one goes to
        // CUSTOMIZE by itself (the owner found every row grey and no way in, 23/12)
        const bool presetRow = !strcmp(sec, "common") || !strcmp(sec, "rule") || !strcmp(sec, "weapons") || !strcmp(d.key, "mode");
        const bool byPreset = presetRow && gs_.Get("preset") != kPresetCustomize;
        if (byPreset) help += std::string("  ") + T("h_preset_locked");
        const float frac = 0.55f;
        if (d.kind == SK_TEXT) {
            const bool pw = !strcmp(d.key, "password"), cm = !strcmp(d.key, "comment");
            char* buf = !strcmp(d.key, "name") ? gName_ : cm ? gComment_ : gPass_;
            const size_t n = !strcmp(d.key, "name") ? sizeof gName_ : cm ? sizeof gComment_ : sizeof gPass_;
            const size_t most = cm ? (size_t)kCommentMax + 1 : (size_t)d.hi + 1;
            // (the room's password is shown as the players must type it: in capitals)
            TextRow(d.key, T(d.label), buf, std::min(n, most), T(d.label), pw && gsPwSet_ ? help + "  " + T("h_pw_set") : help, false, 1.0f - frac,
                    ImGuiInputTextFlags_CharsUppercase);
            if (!cm && !pw && strlen(gName_) < (size_t)kRoomNameMin) Para(TF("p_room_name_short", kRoomNameMin, kRoomNameMax), kErrInk);
            if (pw && gsPwSet_ && !gPass_[0]) Para(T("h_pw_set"), kInfoInk);   // (the field is empty after a save: the lock is still there)
            if (pw && !RoomPasswordOk(gPass_)) Para(TF("p_room_password_bad", kRoomPasswordMax), kErrInk);
            // (an empty field keeps the lock: taking it off is a button of its own)
            if (pw && gsPwSet_ && Button("gpwoff", T("b_pw_remove"), T("b_pw_remove"), T("q_pw_remove"))) Ask(T("q_pw_remove"), [this] { RemoveRoomPassword(); });
            if (cm) {
                Para(TF("p_room_comment", RoomCommentNotice(gs_.Get("mode") == 0).c_str()), kInfoInk);
            }
        } else {
            const int v = gs_.Get(d.key);
            const bool fixed = d.kind == SK_FIXED;
            // HOST-ONLY: not a setting of this room but the server's switch for every host, shown and changed here as well (SERVER has it too)
            if (!strcmp(d.key, "host_only")) {
                const bool known = EveryHostRead(), on = known ? everyHost_["host_only"].b : v != 0;
                if (ValueRow(d.key, T(d.label), ValueText(d, on).c_str(), T(d.label), help, known, frac))
                    Call("server-set", Json::Object().Set("host_only", !on), T("ok_saved"), [this](bool ok, const Json& a, const std::string&) { if (ok) everyHost_ = a; });
                continue;
            }
            const int delta = ValueRow(d.key, T(d.label), ValueText(d, v).c_str(), T(d.label), help, !fixed, frac,
                                       d.key == std::string("mode") && v == 0 ? C(0xFFE08A) : 0);
            if (delta) {
                const int nv = SettingStep(d, v, delta > 0 ? 1 : -1);
                if (!strcmp(d.key, "preset")) ApplyPreset(gs_, nv);   // the game's preset writes its rows
                else {
                    if (byPreset) gs_.Set("preset", kPresetCustomize);
                    gs_.Set(d.key, nv);
                }
            }
        }
        if (!d.decoded || !d.seen || fromPlus) {
            // the row's tag: NOT DECODED (or NOT SEEN): the value is kept and sent, applied once its place is known;
            // MPO+ MAP: an MPO row placed by MPO+'s map, to be checked on an MPO disc
            const ImVec2 a = ImGui::GetItemRectMin(), b = ImGui::GetItemRectMax();
            const float split = d.kind == SK_TEXT ? a.x + (b.x - a.x) * frac : a.x + (b.x - a.x) * frac;
            const char* tag = !d.seen ? T("tag_not_seen") : !d.decoded ? T("tag_not_decoded") : T("tag_mpo_map");
            ImDrawList* dl = ImGui::GetWindowDrawList();
            const float tw = SpacedWidth(F.small, F.small->FontSize * 0.85f, tag, 0) + 10 * S;
            const ImVec2 ta(split - tw - 8 * S, (a.y + b.y) * 0.5f - F.small->FontSize * 0.5f - 1 * S), tb(split - 8 * S, (a.y + b.y) * 0.5f + F.small->FontSize * 0.5f);
            if (ta.x > a.x + (b.x - a.x) * 0.30f) {
                dl->AddRectFilled(ta, tb, !d.seen ? C(0x5A6E9A) : !d.decoded ? C(0xF0B83A) : C(0xB8C8DC));
                dl->AddText(F.small, F.small->FontSize * 0.85f, ImVec2(ta.x + 5 * S, ta.y + 1 * S), C(0x1A1A1A), tag);
                Note(dl, ta, tb, "", 0, true);
            }
        }
    }
}

void App::GameRotation() {
    const int game = CurGame();
    auto& rot = gs_.rotation;
    if (rot.empty()) rot.push_back({1, 1});
    rotPick_ = std::clamp(rotPick_, 0, (int)rot.size() - 1);
    Para(TF("p_rotation", kRotationMax));
    const std::vector<float> fr = {0.08f, 0.36f, 0.40f, 0.16f};
    TableHeader({{"#", fr[0]}, {T("c_rule"), fr[1]}, {T("c_map"), fr[2]}, {T("c_kind"), fr[3]}});
    for (int i = 0; i < (int)rot.size(); ++i) {
        const GameMap* m = FindMap(rot[i].second);
        bool click = false;
        const ImVec2 a = ImGui::GetCursorScreenPos();
        const float rowW = ImGui::GetContentRegionAvail().x;
        TableRow(("rot" + std::to_string(i)).c_str(), {std::to_string(i + 1), RuleName(rot[i].first, game), MapName(rot[i].second),
                                                        m && m->custom ? "SAVEMGO" : T("v_stock")},
                 fr, {0, 0, 0, m && m->custom ? C(0xFFE08A) : 0}, false, &click, T("l_rotation_row"), T("h_rotation_row"));
        if (i == rotPick_) {
            // the round the rows below change: a red frame and the white mark, the text left as it is (legible)
            ImDrawList* dl = ImGui::GetWindowDrawList();
            const float y1 = ImGui::GetCursorScreenPos().y - 2 * S;
            dl->AddRect(ImVec2(a.x + 1 * S, a.y + 1 * S), ImVec2(a.x + rowW - 1 * S, y1), C(0xC80C0C), 0, 0, 3 * S);
            dl->AddRectFilled(a, ImVec2(a.x + 5 * S, y1), kWhite);
        }
        if (click) rotPick_ = i;
    }
    Gap(4);
    Section(TF("l_round_n", rotPick_ + 1).c_str());
    auto& cur = rot[rotPick_];
    const std::vector<int> rules = GameRuleIds(game);
    std::vector<int> maps = GameMapIds(game);
    const bool noMaps = game == GAME_PLUS && !CustomMaps();      // only the disc's own maps are offered, and a custom one kept from before is said below
    if (noMaps) maps.erase(std::remove_if(maps.begin(), maps.end(), [](int id) { const GameMap* m = FindMap(id); return m && m->custom; }), maps.end());
    if (const int d = ValueRow("rrule", T("c_rule"), RuleName(cur.first, game).c_str(), T("c_rule"), T("h_rule_pick"))) {
        int k = (int)(std::find(rules.begin(), rules.end(), cur.first) - rules.begin());
        k = (k + d + (int)rules.size()) % (int)rules.size();
        cur.first = rules[k];
    }
    const GameMap* cm = FindMap(cur.second);
    const std::string mapV = MapName(cur.second) + (cm && cm->custom ? "  (SAVEMGO)" : "");
    if (const int d = ValueRow("rmap", T("c_map"), mapV.c_str(), T("c_map"), game == GAME_PLUS ? T("h_map_pick_plus") : T("h_map_pick_mpo"))) {
        int k = (int)(std::find(maps.begin(), maps.end(), cur.second) - maps.begin());
        if (k >= (int)maps.size()) k = 0;
        k = (k + d + (int)maps.size()) % (int)maps.size();
        cur.second = maps[k];
    }
    // said at once, before it is saved: a map that players on PSP and PPSSPP do not have
    std::vector<int> lacked;
    for (const auto& r : rot) if (PspLacks(r.second) && std::find(lacked.begin(), lacked.end(), r.second) == lacked.end()) lacked.push_back(r.second);
    for (const int m : lacked) Para(TF("w_map_psp", MapName(m).c_str(), kPspPlugin), kWarnInk);
    Gap(4);
    if (Button("radd", T("b_add_round"), T("b_add_round"), T("h_add_round"), (int)rot.size() < kRotationMax)) {
        rot.insert(rot.begin() + rotPick_ + 1, rot[rotPick_]);
        ++rotPick_;
    }
    SameLineFit(ButtonWidth(T("b_remove_round")));
    if (Button("rdel", T("b_remove_round"), T("b_remove_round"), T("h_remove_round"), rot.size() > 1, true)) {
        rot.erase(rot.begin() + rotPick_);
        rotPick_ = std::max(0, rotPick_ - 1);
    }
    SameLineFit(ButtonWidth(T("b_up")));
    if (Button("rup", T("b_up"), T("b_up"), T("h_move_round"), rotPick_ > 0)) { std::swap(rot[rotPick_], rot[rotPick_ - 1]); --rotPick_; }
    SameLineFit(ButtonWidth(T("b_down")));
    if (Button("rdown", T("b_down"), T("b_down"), T("h_move_round"), rotPick_ + 1 < (int)rot.size())) { std::swap(rot[rotPick_], rot[rotPick_ + 1]); ++rotPick_; }
    if (noMaps) Para(T("p_no_maps"), std::any_of(rot.begin(), rot.end(), [](const std::pair<int, int>& r) { const GameMap* m = FindMap(r.second); return m && m->custom; }) ? kWarnInk : kSubtitle);
    else if (game == GAME_PLUS) Para(T("p_custom_maps"));
    else Para(T("p_custom_maps_mpo"));
}

void App::GamePresets() {
    Section(T("l_kept_settings"));
    const GamePreset& last = cfg.lastGame[CurGame()];
    if (!last.settings.empty()) {
        if (ValueRow("uselast", T("l_last_saved"), T("b_use"), T("l_last_saved"), T("h_last_saved"))) {
            Json j;
            if (Json::Parse(last.settings, j)) {
                gs_.FromJson(j);
                gs_.game = CurGame();
                snprintf(gName_, sizeof gName_, "%s", gs_.name.c_str());
                snprintf(gComment_, sizeof gComment_, "%s", gs_.comment.c_str());
            }
        }
    }
    std::vector<int> mine;           // this game's presets
    for (int i = 0; i < (int)cfg.presets.size(); ++i) if (cfg.presets[i].game == CurGame()) mine.push_back(i);
    if (!mine.empty()) {
        const int n = (int)mine.size();
        presetPick_ = std::clamp(presetPick_, 0, n - 1);
        const std::string name = cfg.presets[mine[presetPick_]].name;
        const std::string help = TF("h_use_preset", name.c_str());
        const std::string shown = name + (n > 1 ? "  (" + std::to_string(presetPick_ + 1) + " / " + std::to_string(n) + ")" : "");
        if (const int d = ValueRow("prepick", T("l_preset"), shown.c_str(), T("l_preset"), help)) presetPick_ = (presetPick_ + d + n) % n;
        if (Button("preuse", T("b_use"), T("l_preset"), help)) {
            Json j;
            if (Json::Parse(cfg.presets[mine[presetPick_]].settings, j)) {
                gs_.FromJson(j);
                gs_.game = CurGame();
                snprintf(gName_, sizeof gName_, "%s", gs_.name.c_str());
                snprintf(gComment_, sizeof gComment_, "%s", gs_.comment.c_str());
            }
        }
        SameLineFit(ButtonWidth(T("b_forget")));
        if (Button("preforget", T("b_forget"), T("l_preset"), help, true, true))
            Ask(TF("q_forget_preset", name.c_str()), [this, name] {
                const int at = cfg.FindPreset(name);
                if (at >= 0) cfg.presets.erase(cfg.presets.begin() + at);
                if (!demo_) cfg.Save();
            });
    }
    TextRow("prename", T("l_preset_name"), gPreset_, sizeof gPreset_, T("l_preset_name"), T("h_preset_name"), false, 0.5f, ImGuiInputTextFlags_CharsUppercase);
    if (Button("presave", T("b_save_preset"), T("b_save_preset"), T("h_preset_name"), gPreset_[0] != 0)) {
        gs_.name = gName_;
        gs_.comment = gComment_;
        GamePreset p;
        p.name = gPreset_;
        p.game = CurGame();
        p.settings = gs_.ToJson(false).Dump();
        const auto keep = [this, p] {
            const int at = cfg.FindPreset(p.name);
            if (at >= 0) cfg.presets[at] = p;
            else cfg.presets.push_back(p);
            if (!demo_) cfg.Save();
            Toast(TF("ok_preset", p.name.c_str()));
            gPreset_[0] = 0;
        };
        // (a name kept before is asked first; the list has kMaxPresets places)
        if (cfg.FindPreset(p.name) >= 0) Ask(TF("q_preset_replace", p.name.c_str()), keep);
        else if ((int)cfg.presets.size() >= Config::kMaxPresets) Toast(TF("e_presets_full", Config::kMaxPresets), true);
        else keep();
    }
}

void App::PageGame() {
    if (NeedHost()) return;
    if ((!gsLoaded_ || gsFor_ != server_->Host()) && !gsLoading_) LoadSettings();
    if (!gsLoaded_) { Para(gsError_.empty() ? T("p_loading") : TrMsg(gsError_)); return; }
    const int game = CurGame();
    // the game type, chosen before the room is made: UNRANKED (VIRTUAL COMBAT, the
    // default: no statistics report reaches SaveMGO) or RANKED (REAL COMBAT: only the real players' results count). It is the
    // game's own MODE row: a preset sets it as the game does (REAL BATTLE is the ranked one), CUSTOMIZE keeps the other rows
    {
        const bool rk = gs_.Get("mode") == 0;
        if (ValueRow("gtype", T("l_game_type"), rk ? T("v_ranked") : T("v_unranked"), T("l_game_type"), T("h_game_type"), true, 0.5f, rk ? C(0xFFE08A) : 0)) {
            const int preset = gs_.Get("preset");
            if (preset == kPresetCustomize) gs_.Set("mode", rk ? 1 : 0);
            else if (!rk) ApplyPreset(gs_, 2);           // REAL BATTLE
            else if (preset == 2) ApplyPreset(gs_, 1);   // back to MOCK BATTLE, the default
        }
        const int floor = std::max(kRankedFloorMin, dollsLoaded_ && dollsFor_ == server_->Host() ? dolls_["ranked_floor"].Int(kRankedFloorDefault) : kRankedFloorDefault);
        Para(gs_.Get("mode") == 0 ? TF("p_ranked_note", floor) : std::string(T("p_unranked_note")), gs_.Get("mode") == 0 ? kWarnInk : kInfoInk);
        Gap(4);
    }
    // the game's own steps of CREATE GAME, as tabs
    {
        const float w = ImGui::GetContentRegionAvail().x;
        const float tw = std::floor((w - 5 * 4 * S) / 6);
        for (int i = 0; i < 6; ++i) {
            if (i) ImGui::SameLine(0, 4 * S);
            const ImVec2 a = ImGui::GetCursorScreenPos();
            ImGui::PushID(i);
            const bool click = ImGui::InvisibleButton("##tab", ImVec2(tw, 30 * S));
            const bool hov = ImGui::IsItemHovered();
            ImGui::PopID();
            ImDrawList* dl = ImGui::GetWindowDrawList();
            dl->AddRectFilled(a, ImVec2(a.x + tw, a.y + 30 * S), gameTab_ == i ? kCursor : hov ? C(0x7A7A7A) : kStrip);
            const float t = FitWidth(F.small, T(kTabs[i]), tw - 8 * S, RowSpacing());
            FitText(dl, F.small, ImVec2(std::floor(a.x + (tw - t) * 0.5f), a.y + (30 * S - F.small->FontSize) * 0.5f), tw - 8 * S, kWhite, T(kTabs[i]), RowSpacing());
            if (hov) SetHelp(T(kTabs[i]), T("h_game_tabs"));
            if (click && gameTab_ != i) { gameTab_ = i; TabSound(); }
        }
        Gap(8);
    }
    switch (gameTab_) {
    case 0: Section(T("gt_basic")); GameRows(0); break;
    case 1: Section(T("gt_rotation")); GameRotation(); break;
    case 2: {
        Section(T("gt_detailed"));
        GameRows(2);
        break;
    }
    case 3:
        if (gs_.Get("preset") != kPresetCustomize) Para(T("p_preset_readonly"), kInfoInk);
        Section(T("l_common_settings"));
        GameRows(3);
        for (const GameRule& r : GameRules()) {
            if (!(r.games & (game == GAME_MPO ? 1 : 2))) continue;
            Section(RuleName(r.id, game).c_str());
            GameRows(100 + r.id);
        }
        break;
    case 4:
        if (gs_.Get("preset") != kPresetCustomize) Para(T("p_preset_readonly"), kInfoInk);
        Section(T("gt_weapons"));
        GameRows(4);
        Para(T("p_weapons_dolls"));
        break;
    case 5: {
        Section(T("gt_team"));
        const bool hostOut = !EveryHostRead() || everyHost_["host_only"].b;
        Para(T(hostOut ? "p_team_host_out" : "p_team_host_only"));
        const TeamRule tr = DollTeamRule(game);
        InfoRow(T("sl_host_only"), T(hostOut ? "v_yes" : "v_no"));
        InfoRow(T("l_dolls_team_rules"), TF(game == GAME_MPO ? "v_team_rule_mpo" : "v_team_rule_plus", tr.members, tr.life, tr.grades).c_str());
        Gap(4);
        if (Button("todolls", T("m_dolls"), T("m_dolls"), T("mh_dolls"))) { page_ = PG_DOLLS; TabSound(); }
        break;
    }
    }
    // what is decoded: an honest count (no line when every row of the game is located in the game itself)
    int all = 0, dec = 0;
    for (const SettingDef& d : Settings()) if (SettingFor(d, game)) { ++all; if (d.decoded) ++dec; }
    Gap(4);
    if (game == GAME_MPO && !MpoRowsMapped()) Para(TF("p_decoded_mpo", dec, all, all - dec), kInfoInk);
    else if (dec < all) Para(TF("p_decoded_count", dec, all), kInfoInk);
    // save
    const bool dirty = !(gs_ == gsServer_) || strcmp(gName_, gsServer_.name.c_str()) || strcmp(gComment_, gsServer_.comment.c_str()) || gPass_[0];
    Section(T("l_save"));
    if (!gsRunningSame_) Para(gsPending_ > 0 ? TF("p_running_older_n", gsPending_) : std::string(T("p_running_older")), kInfoInk);
    if (!gsNotApplied_.empty()) Para(TF("p_room_plan", gsNotApplied_.c_str()), kInfoInk);
    const bool taken = strlen(gName_) >= (size_t)kRoomNameMin && RoomPasswordOk(gPass_);   // (what the game would not take is not saved)
    if (Button("gsave", T("b_save"), T("b_save"), T("h_game_save"), dirty && taken)) SaveSettings(false);
    SameLineFit(ButtonWidth(T("b_save_restart")));
    if (Button("gsaverestart", T("b_save_restart"), T("b_save_restart"), T("h_game_save_restart"), taken))
        Ask(WithPlayers("q_save_restart", server_->Host()), [this] { SaveSettings(true); });
    SameLineFit(ButtonWidth(T("b_reload")));
    if (Button("greload", T("b_reload"), T("b_reload"), T("h_reload"))) { gsLoaded_ = false; LoadSettings(); }
    if (dirty) Para(T("p_unsaved"), kInfoInk);
    GamePresets();
    StubNote();
}
