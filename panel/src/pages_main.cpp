// DASHBOARD, HOSTS, PLAYERS (app.h).
#include "app.h"
#include "i18n.h"
#include "platform.h"
#include "sound.h"
#include "startway.h"
#include "ui.h"
#include <algorithm>
#include <cmath>
#include <cstring>

using namespace ui;

static std::string Dur(int s) {
    if (s < 0) return "-";
    char b[32];
    if (s >= 86400) snprintf(b, sizeof b, "%dd %02dh", s / 86400, (s / 3600) % 24);
    else if (s >= 3600) snprintf(b, sizeof b, "%dh %02dm", s / 3600, (s / 60) % 60);
    else snprintf(b, sizeof b, "%d:%02d", s / 60, s % 60);
    return b;
}

static ImU32 StateInk(const std::string& st) { return st == "online" ? kOk : st == "starting" ? kWarnInk : kErrInk; }
static const char* StateText(const std::string& st) { return st == "online" ? T("s_online") : st == "starting" ? T("s_starting") : T("s_offline"); }
static const char* TeamText(int t) { return t == 0 ? T("v_red") : t == 1 ? T("v_blue") : "-"; }
static ImU32 TeamInk(int t) { return t == 0 ? C(0xFF6A5A) : t == 1 ? C(0x9CC0FF) : 0; }

// why the host shown has no room now: it is starting, it is on but its game is not open, or it is stopped
const char* App::NoRoomText(const HostStatus& st) const {
    const HostEntry* h = CurHost();
    return st.state == "starting" ? T("p_starting") : h && h->enabled ? T("p_offline_on") : T("p_offline");
}

// a question that ends a room says how many real players are in it
std::string App::WithPlayers(const char* question, int host) const {
    for (const auto& e : Status().hosts) if (e.id == host && e.players > 0) return TF("q_players_there", e.players) + "  " + T(question);
    return T(question);
}

// ---- DASHBOARD ------------------------------------------------------------------------------------------------------------------------
void App::PageDashboard() {
    if (NeedHost()) return;
    ServerOldBlock(true);
    const HostStatus st = Status();
    const HostEntry* h = CurHost();
    ImDrawList* dl = ImGui::GetWindowDrawList();
    // the host's state, large, as the lobby's room line
    {
        const ImVec2 a = ImGui::GetCursorScreenPos();
        const float w = ImGui::GetContentRegionAvail().x, hh = 64 * S;
        dl->AddRectFilled(a, ImVec2(a.x + w, a.y + hh), C(0x1E1E1E, 0xE0));
        dl->AddRectFilled(a, ImVec2(a.x + 6 * S, a.y + hh), StateInk(st.state));
        StatusLight(dl, ImVec2(a.x + 30 * S, a.y + hh * 0.5f), 10 * S, st.state == "online" ? C(0x2FD04A) : st.state == "starting" ? C(0xF0B83A) : C(0xE03030),
                    st.state == "starting");
        FitText(dl, F.title, ImVec2(a.x + 52 * S, a.y + (hh - F.title->FontSize) * 0.5f), 230 * S, kWhite, StateText(st.state), RowSpacing());
        GameChip(dl, ImVec2(a.x + 290 * S, a.y + 18 * S), ImVec2(a.x + 350 * S, a.y + hh - 18 * S), h->game);
        FitText(dl, F.page, ImVec2(a.x + 364 * S, a.y + 10 * S), w - 380 * S, kWhite, st.room.empty() ? h->name.c_str() : st.room.c_str(), 0);
        const std::string sub = st.state == "online" ? TF("d_lobby_line", st.lobby.c_str(), h->port) : TrMsg(st.reason);
        FitText(dl, F.body, ImVec2(a.x + 364 * S, a.y + 12 * S + F.page->FontSize), w - 380 * S, C(0xC8C8C8), sub.c_str(), 0);
        ImGui::Dummy(ImVec2(w, hh + 6 * S));
    }
    if (h->reports24h > 0) Para(TF("d_reports24", h->reports24h), kErrInk);
    Section(T("l_game_now"));
    if (st.state == "online") {
        const std::string rm = RuleName(st.rule, h->game) + "  /  " + MapName(st.map);
        InfoRow(T("l_rule_map"), rm.c_str());
        InfoRow(T("l_game_type"), st.ranked ? T("v_ranked") : T("v_unranked"), st.ranked ? kWarnInk : 0, 0.5f, T("l_game_type"), T("h_game_type"));
        if (st.locked >= 0) InfoRow(T("sl_password"), st.locked ? T("v_on") : T("v_off"), 0, 0.5f, T("sl_password"), T("h_locked"));
        if (st.rounds > 0) InfoRow(T("l_round"), (std::to_string(st.round) + " / " + std::to_string(st.rounds)).c_str());
        if (st.timeLeftS >= 0) InfoRow(T("l_time_left"), Dur(st.timeLeftS).c_str());
        int real = 0, dolls = 0;
        for (const auto& p : st.players) { if (p.doll) ++dolls; else if (!p.host) ++real; }
        InfoRow(T("l_players"), TF("d_players_line", real, dolls, st.maxPlayers).c_str(), 0, 0.5f, T("l_players"), T("h_players_line"));
        InfoRow(T("l_game_age"), Dur(st.gameAgeS).c_str());
        if (const std::string slow = PaceLine(st.pace); !slow.empty()) Para(slow, kWarnInk);        // (the room below real time, contract 1.18)
    } else {
        Para(NoRoomText(st));
        if (const std::string way = st.state == "starting" ? StartLine(st.start) : std::string(); !way.empty()) Para(way, kInfoInk);     // (how far)
    }
    // why fewer dolls run than are set (the server's doll manager)
    if (const std::string why = DollsWait(st.dollsWaitCode, st.dollsWaitWhy); !why.empty()) Para(why, kInfoInk);
    Gap(6);
    if (Button("restart", T("b_new_room"), T("b_new_room"), T("h_restart_game"), st.state != "offline"))
        Ask(WithPlayers("q_restart_game", h->id), [this] { Call("host-restart", HostArgs(), T("ok_restarted")); });
    if (st.state == "offline") {     // (also when the host is on and its game did not open: a try now)
        SameLineFit(ButtonWidth(T("b_start_host")));
        if (Button("starthost", T("b_start_host"), T("b_start_host"), T("h_start_host"))) Call("host-start", HostArgs(), T("ok_started"));
    }
    if (h->enabled) {
        SameLineFit(ButtonWidth(T("b_stop_host")));
        if (Button("stophost", T("b_stop_host"), T("b_stop_host"), T("h_stop_host"), true, true))
            Ask(WithPlayers("q_stop_host", h->id), [this] { Call("host-stop", HostArgs(), T("ok_stopped")); });
    }
    SameLineFit(ButtonWidth(T("m_dolls")));
    if (Button("todolls", T("m_dolls"), T("m_dolls"), T("mh_dolls"))) { page_ = PG_DOLLS; TabSound(); }
    // every host of the server
    Section(T("l_every_host"));
    TableHeader({{T("c_game"), 0.10f}, {T("c_name"), 0.34f}, {T("c_state"), 0.16f}, {T("c_players"), 0.14f}, {T("c_dolls"), 0.12f}, {T("c_port"), 0.14f}});
    for (const auto& e : st.hosts) {
        bool click = false;
        const std::string id = "dh" + std::to_string(e.id);
        const ImVec2 a = ImGui::GetCursorScreenPos();
        TableRow(id.c_str(), {e.game == GAME_MPO ? "MPO" : "MPO+", e.name, StateText(e.state), std::to_string(e.players) + " / " + std::to_string(e.maxPlayers),
                              std::to_string(e.dolls), std::to_string(e.port)},
                 {0.10f, 0.34f, 0.16f, 0.14f, 0.12f, 0.14f}, {0, 0, e.state == "online" ? C(0xD8FFD8) : e.state == "starting" ? C(0xFFE9A8) : C(0xFFC8C0)}, false,
                 &click, T("l_host_shown"), T("h_pick_host"));
        if (e.id == st.host) dl->AddRectFilled(ImVec2(a.x, a.y), ImVec2(a.x + 4 * S, a.y + 24 * S), kWhite);
        if (click) PickHost(e.id);
    }
    // the server
    Section(T("l_server"));
    char b[160];
    snprintf(b, sizeof b, "%s %%  (%d %s)", st.cpu < 0 ? "-" : Dec(st.cpu, 0).c_str(), st.cores, T("u_cores"));
    InfoRow(T("l_cpu"), b);
    if (st.hostPct >= 0) InfoRow(T("l_cpu_host"), TF("v_cpu_shares", Dec(st.hostPct, 0).c_str(), Dec(std::max(0.0, st.dollsPct), 0).c_str()).c_str(), 0, 0.5f, T("l_cpu_host"), T("h_cpu_host"));
    snprintf(b, sizeof b, "%d / %d %s", std::max(0, st.memTotalMb - st.memAvailMb), st.memTotalMb, T("u_mb"));
    InfoRow(T("l_memory"), b);
    InfoRow(T("l_disk"), (Dec(st.diskFreeGb, 1) + " " + T("u_gb")).c_str());
    InfoRow(T("l_uptime"), Dur(st.uptimeS).c_str());
    InfoRow(T("l_system"), (st.os + "  " + st.arch).c_str());
    InfoRow(T("l_agent"), st.agent.empty() ? T("v_not_installed") : st.agent.c_str(), server_ && server_->IsStub() ? kWarnInk : 0);
    StubNote();
}

// ---- HOSTS ---------------------------------------------------------------------------------------------------------------------------------
void App::PageHosts() {
    if (NeedServer()) return;
    const HostStatus st = Status();
    Para(T("p_hosts"));
    Section(T("l_hosts_list"));
    if (st.hosts.empty()) Para(T("p_no_host"));
    else {
        TableHeader({{T("c_game"), 0.10f}, {T("c_name"), 0.30f}, {T("c_port"), 0.12f}, {T("c_account"), 0.20f}, {T("c_state"), 0.14f}, {T("c_players"), 0.14f}});
        for (const auto& e : st.hosts) {
            bool click = false;
            TableRow(("hh" + std::to_string(e.id)).c_str(),
                     {e.game == GAME_MPO ? "MPO" : "MPO+", e.name, std::to_string(e.port), e.account.empty() ? "-" : e.account, StateText(e.state),
                      std::to_string(e.players) + " / " + std::to_string(e.maxPlayers)},
                     {0.10f, 0.30f, 0.12f, 0.20f, 0.14f, 0.14f}, {e.game == GAME_MPO ? C(0xFFB0A8) : C(0xC8F08A)}, false, &click, T("l_host_actions"), T("h_host_actions"));
            if (click) PickHost(e.id, [this, id = e.id] { hostMenuFor_ = hostMenuFor_ == id ? 0 : id; });
            if (hostMenuFor_ == e.id) {
                Gap(2);
                ImGui::Indent(14 * S);
                const Json args = Json::Object().Set("host", e.id);
                if (e.state == "offline") {
                    if (Button("hstart", T("b_start_host"), T("b_start_host"), T("h_start_host"))) Call("host-start", args, T("ok_started"));
                    if (e.enabled) SameLineFit(ButtonWidth(T("b_stop_host")));
                }
                if (e.enabled && Button("hstop", T("b_stop_host"), T("b_stop_host"), T("h_stop_host"), true, true))
                    Ask(WithPlayers("q_stop_host", e.id), [this, args] { Call("host-stop", args, T("ok_stopped")); });
                SameLineFit(ButtonWidth(T("b_new_room")));
                if (Button("hrestart", T("b_new_room"), T("b_new_room"), T("h_restart_game"), e.state != "offline"))
                    Ask(WithPlayers("q_restart_game", e.id), [this, args] { Call("host-restart", args, T("ok_restarted")); });
                SameLineFit(ButtonWidth(T("m_game")));
                if (Button("hgame", T("m_game"), T("m_game"), T("mh_game"))) { page_ = PG_GAME; TabSound(); }
                SameLineFit(ButtonWidth(T("b_remove_host")));
                if (Button("hremove", T("b_remove_host"), T("b_remove_host"), T("h_remove_host"), true, true)) {
                    const int id = e.id;
                    Ask(TF("q_remove_host", e.name.c_str()), [this, id] { Call("host-remove", Json::Object().Set("host", id), T("ok_removed")); hostMenuFor_ = 0; });
                }
                ImGui::Unindent(14 * S);
                Gap(6);
            }
        }
    }
    // a new host: the game (the server may run both), its SaveMGO account, its UDP port
    Section(T("l_add_host"));
    if (ValueRow("nhgame", T("l_game"), nhGame_ == GAME_MPO ? T("v_game_mpo") : T("v_game_plus"), T("l_game"), T("h_nh_game"))) nhGame_ = 1 - nhGame_;
    std::vector<std::string> kept;
    for (const auto& a : cfg.accounts) kept.push_back(a.id);
    const int nk = (int)kept.size();
    const std::string keptV = nhSaved_ == 0 ? T("v_new_account") : kept[std::min(nhSaved_, nk) - 1];
    if (const int d = ValueRow("nhkept", T("l_kept_account"), keptV.c_str(), T("l_kept_account"), T("h_kept_account"), nk > 0)) nhSaved_ = (nhSaved_ + d + nk + 1) % (nk + 1);
    if (nhSaved_ == 0) {
        TextRow("nhid", T("l_account_id"), nhId_, sizeof nhId_, T("l_account_id"), T("h_account_id"), false, 0.5f, ImGuiInputTextFlags_CharsUppercase);
        TextRow("nhpw", T("l_account_pw"), nhPw_, sizeof nhPw_, T("l_account_pw"), T("h_account_pw"), true, 0.5f);
    }
    const std::string port = nhPort_ == 0 ? T("v_next_free") : std::to_string(nhPort_);
    if (const int d = ValueRow("nhport", T("l_udp_port"), port.c_str(), T("l_udp_port"), T("h_udp_port"))) nhPort_ = nhPort_ == 0 ? (d > 0 ? 5730 : 0) : nhPort_ + d < 5730 ? 0 : std::min(5745, nhPort_ + d);
    Gap(4);
    const bool okAcc = nhSaved_ > 0 || (nhId_[0] && nhPw_[0]);
    if (ActionRow("addhost", T("b_addhost"), T("b_addhost"), T("h_addhost"), okAcc && !nhBusy_)) {
        Json a = Json::Object();
        const std::string id = nhSaved_ > 0 ? cfg.accounts[nhSaved_ - 1].id : std::string(nhId_);
        const std::string pw = nhSaved_ > 0 ? cfg.accounts[nhSaved_ - 1].password : std::string(nhPw_);
        a.Set("game", std::string(nhGame_ == GAME_MPO ? "mpo" : "plus")).Set("account", id).Set("password", pw).Set("port", nhPort_);
        const std::string disc = DiscIdOf(nhGame_);
        if (!disc.empty()) a.Set("disc", disc);
        if (!cfg.lastGame[nhGame_].settings.empty()) { Json s; if (Json::Parse(cfg.lastGame[nhGame_].settings, s)) a.Set("settings", s); }
        nhBusy_ = true;
        if (nhSaved_ == 0) { cfg.KeepAccount(id, pw); cfg.Save(); }
        Call("host-add", a, "", [this](bool ok, const Json& r, const std::string&) {
            nhBusy_ = false;
            if (!ok) return;
            Toast(TF("ok_host_added", r["host"].Int(), r["port"].Int()));
            SelectHost(r["host"].Int());
            plat::Wipe(nhPw_, sizeof nhPw_);
            nhId_[0] = 0;
        });
    }
    Para(T("p_add_host_note"));
    StubNote();
}

// ---- PLAYERS -------------------------------------------------------------------------------------------------------------------------------------
void App::PagePlayers() {
    if (NeedHost()) return;
    const HostStatus st = Status();
    const HostEntry* h = CurHost();
    Section(TF("l_players_of", st.room.c_str()).c_str());
    if (st.players.empty()) Para(st.state == "online" ? T("p_no_players") : NoRoomText(st));
    else {
        const std::vector<float> fr = {0.30f, 0.10f, 0.14f, 0.12f, 0.10f, 0.12f, 0.12f};
        TableHeader({{T("c_name"), fr[0]}, {T("c_team"), fr[1]}, {T("c_kind"), fr[2]}, {T("c_soldiers"), fr[3]}, {T("c_kd"), fr[4]}, {T("c_points"), fr[5]},
                     {T("c_ping"), fr[6]}}, true);
        for (const auto& p : st.players) {
            bool click = false;
            char kd[24];
            // (what the server does not know, below 0, is a dash: never a 0 that was not counted)
            const auto num = [](int v) { return v < 0 ? std::string("-") : std::to_string(v); };
            snprintf(kd, sizeof kd, "%s / %s", num(p.kills).c_str(), num(p.deaths).c_str());
            const std::string kind = p.host ? T("v_host") : p.doll ? (p.level > 0 ? TF("v_doll_level", Dec(p.level, 1).c_str()) : std::string(T("v_doll"))) : T("v_player");
            const std::string ping = p.host || p.doll || p.ping < 0 ? std::string("-") : std::to_string(p.ping) + " ms";
            const std::string left = p.host || p.soldiersLeft < 0 ? std::string("-") : std::to_string(p.soldiersLeft) + " / 4";
            TableRow(("pl" + p.name).c_str(), {p.name, TeamText(p.team), kind, left, p.kills < 0 && p.deaths < 0 ? std::string("-") : std::string(kd), num(p.points), ping}, fr,
                     {p.doll ? C(0xC8C8C8) : kWhite, TeamInk(p.team), p.doll ? C(0xF0D08A) : 0}, true, p.host || p.doll ? nullptr : &click,
                     p.doll ? T("v_doll") : T("l_player_actions"), p.doll ? T("h_doll_row") : T("h_player_actions"));
            if (click) { menuPlayer_ = menuPlayer_ == p.name ? "" : p.name; }
            if (const auto k = kicking_.find(p.name); k != kicking_.end() && plat::NowMs() - k->second < 300000) Para(TF("p_kicking", p.name.c_str()), kWarnInk);
            if (menuPlayer_ == p.name) {
                Gap(2);
                ImGui::Indent(14 * S);
                const std::string n = p.name;
                // the host bot's HOST-ONLY MENU: SEND EJECTION WARNING, EJECT PLAYER (the project's notes, host-order and kick)
                if (Button("warn", T("b_warn"), T("b_warn"), T("h_warn"))) Call("host-order", HostArgs().Set("order", "warn " + n), TF("ok_warned", n.c_str()));
                // opened disc by disc (kick_ok, with the reason); KICK goes to cover first, KICK NOW does not
                const std::string why = st.kickOk ? std::string() : st.kickWhy.empty() ? std::string(T("p_kick_off")) : TrMsg(st.kickWhy);
                SameLineFit(ButtonWidth(T("b_kick")));
                if (Button("kick", T("b_kick"), T("b_kick"), st.kickOk ? std::string(T("h_kick")) + "  " + T("h_kick_cover") : why, st.kickOk, true))
                    Call("kick", HostArgs().Set("name", n), TF("ok_kicked", n.c_str()));
                SameLineFit(ButtonWidth(T("b_kick_now")));
                if (Button("kicknow", T("b_kick_now"), T("b_kick_now"), st.kickOk ? std::string(T("h_kick_now")) : why, st.kickOk, true))
                    Call("kick", HostArgs().Set("name", n).Set("now", true), TF("ok_kicked", n.c_str()));
                SameLineFit(ButtonWidth(T("b_blacklist")));
                if (Button("black", T("b_blacklist"), T("b_blacklist"), st.listsOk ? T("h_blacklist") : T("p_lists_off"), st.listsOk, true))
                    Call("list-add", Json::Object().Set("list", std::string("black")).Set("name", n), TF("ok_blacklisted", n.c_str()));
                SameLineFit(ButtonWidth(T("b_whitelist")));
                if (Button("white", T("b_whitelist"), T("b_whitelist"), T("h_whitelist")))
                    Call("list-add", Json::Object().Set("list", std::string("white")).Set("name", n), TF("ok_whitelisted", n.c_str()), [this](bool ok, const Json& a, const std::string&) {
                        if (ok) for (const Json& w : a["warnings"].a) Toast(TrMsg(w.Text()));
                    });
                if (!st.kickOk) Para(why, kWarnInk);
                ImGui::Unindent(14 * S);
                Gap(6);
            }
        }
        Para(T("p_players_round"));
        Para(TF("p_dolls_marked", h->game == GAME_MPO ? "MPO" : "MPO+"));
    }
    // the host bot in the room: the game's RESTART GAME, the host's notices (the host's Dolls settings: dolls-set
    // host_notices; the project's notes proposal 1.10). No kick-vote setting: only the host nominates and one vote against
    // cancels, so the dolls never vote.
    Section(T("l_room_tools"));
    if (!dollsLoaded_ || dollsFor_ != server_->Host() || ImGui::GetTime() - dollsAt_ > 3.0) LoadDolls();
    if (Button("roomrestart", T("b_restart_game"), T("b_restart_game"), T("h_room_restart"), st.state == "online"))
        Ask(T("q_room_restart"), [this] { Call("host-order", HostArgs().Set("order", std::string("restart-game")), T("ok_room_restart")); });
    const bool notices = !dolls_.Has("host_notices") || dolls_["host_notices"].Truthy();
    if (ValueRow("notices", T("l_host_notices"), notices ? T("v_on") : T("v_off"), T("l_host_notices"), T("h_host_notices"), dollsLoaded_)) {
        dolls_.Set("host_notices", !notices);
        dollsServer_.Set("host_notices", !notices);     // (not an edit of the DOLLS page: saved at once)
        Call("dolls-set", HostArgs().Set("host_notices", !notices), T("ok_saved"));
    }
    // the player lists (every host of the server)
    Section(T("l_lists"));
    if (!st.listsOk) Para(T("p_lists_off"), kWarnInk);
    else if (!st.whiteOk) Para(T("p_white_off"), kInfoInk);
    // the names eject nobody until the owner turns the automatic lists on himself (HOSTOPS.md 1.7, lists-auto); while
    // they are not proven (lists_ok, white_ok), this and WHITELIST ONLY can be turned off, not on; the names stay editable
    if (st.listsAuto >= 0 && ValueRow("listsauto", T("l_lists_auto"), st.listsAuto ? T("v_on") : T("v_off"), T("l_lists_auto"), st.listsOk ? T("h_lists_auto") : T("p_lists_off"),
                                      st.listsOk || st.listsAuto == 1))
        Call("lists-auto", HostArgs().Set("on", st.listsAuto != 1), T("ok_saved"));
    if (ValueRow("whiteonly", T("l_white_only"), st.whiteOnly ? T("v_on") : T("v_off"), T("l_white_only"), st.whiteOk ? T("h_white_only") : T("p_white_off"),
                 st.whiteOk || st.whiteOnly))
        Call("white-only", Json::Object().Set("on", !st.whiteOnly));
    auto listWarnings = [this](bool ok, const Json& a, const std::string&) { if (ok) for (const Json& w : a["warnings"].a) Toast(TrMsg(w.Text())); };
    auto list = [&](const char* which, const std::vector<std::string>& l, char* buf, size_t n, const char* label, const char* help) {
        TextRow(which, label, buf, n, label, help, false, 0.5f, ImGuiInputTextFlags_CharsUppercase);
        if (buf[0]) {
            if (Button((std::string(which) + "add").c_str(), T("b_add"), label, help)) {
                Call("list-add", Json::Object().Set("list", std::string(which)).Set("name", std::string(buf)), T("ok_saved"), listWarnings);
                buf[0] = 0;
            }
        }
        for (const auto& name : l) {
            if (ValueRow((std::string(which) + name).c_str(), name.c_str(), T("b_remove"), label, help) != 0)
                Call("list-remove", Json::Object().Set("list", std::string(which)).Set("name", name), T("ok_saved"));
        }
    };
    list("black", st.black, blackName_, sizeof blackName_, T("l_blacklist"), T("h_blacklist_row"));
    Gap(4);
    list("white", st.white, whiteName_, sizeof whiteName_, T("l_whitelist"), T("h_whitelist_row"));
    int real = 0;
    for (const auto& p : st.players) real += !p.host && !p.doll && !p.name.empty();
    if (Button("whiteall", T("b_white_players"), T("b_white_players"), T("h_white_players"), real > 0)) {
        for (const auto& p : st.players)
            if (!p.host && !p.doll && !p.name.empty() && std::find(st.white.begin(), st.white.end(), p.name) == st.white.end())
                Call("list-add", Json::Object().Set("list", std::string("white")).Set("name", p.name), "");
        Toast(T("m_white_players"));
    }
    LastKicks();
    StubNote();
}
