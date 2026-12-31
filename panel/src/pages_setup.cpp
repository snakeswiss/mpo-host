// HOST ACCOUNT, NETWORK, SERVER, OPTIONS, ABOUT (app.h).
#include "app.h"
#include "assets.h"
#include "gui.h"
#include "i18n.h"
#include "platform.h"
#include "sound.h"
#include "ui.h"
#include "version.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <ctime>

using namespace ui;

static void Copy(char* dst, size_t n, const std::string& s) { snprintf(dst, n, "%s", s.c_str()); }

// ---- HOST ACCOUNT ----------------------------------------------------------------------------------------------------------------
void App::PageAccount() {
    if (NeedHost()) return;
    if (!aLoaded_ || aFor_ != server_->Host()) {
        aLoaded_ = true;
        aFor_ = server_->Host();
        server_->Call("account-get", HostArgs(), [this](bool ok, const Json& a, const std::string&) {
            if (!ok) return;
            Copy(aId_, sizeof aId_, a["account"].Text());
            aPwSet_ = a["password_set"].Truthy();
            aIdSet_ = aId_;
            aPw_[0] = 0;
        });
    }
    Para(T("p_account"));
    Section(T("l_account"));
    TextRow("aid", T("l_account_id"), aId_, sizeof aId_, T("l_account_id"), T("h_account_id"), false, 0.5f, ImGuiInputTextFlags_CharsUppercase);
    TextRow("apw", T("l_account_pw"), aPw_, sizeof aPw_, T("l_account_pw"), T("h_account_pw"), !aShow_);
    const bool pwKept = aPwSet_ && aIdSet_ == aId_;           // (another account needs its own password)
    if (pwKept && !aPw_[0]) Para(T("h_acc_pw_set"), kInfoInk);
    if (ValueRow("ashow", T("a_show"), aShow_ ? T("v_on") : T("v_off"), T("a_show"), T("h_a_show"))) aShow_ = !aShow_;
    if (ValueRow("akeep", T("l_keep_pc"), aKeep_ ? T("v_on") : T("v_off"), T("l_keep_pc"), T("h_keep_pc"))) aKeep_ = !aKeep_;
    Gap(4);
    if (Button("asave", T("b_save_restart"), T("b_save_restart"), T("h_account_save"), aId_[0] && (aPw_[0] || pwKept))) {
        const auto save = [this] {
            Json a = HostArgs();
            a.Set("account", std::string(aId_));
            if (aPw_[0]) a.Set("password", std::string(aPw_));
            if (aKeep_ && aPw_[0]) { cfg.KeepAccount(aId_, aPw_); if (!demo_) cfg.Save(); }
            Call("account-set", a, T("ok_account"), [this](bool ok, const Json&, const std::string&) {
                if (ok) { Call("host-restart", HostArgs()); aPwSet_ = true; aIdSet_ = aId_; plat::Wipe(aPw_, sizeof aPw_); }
            });
        };
        const HostEntry* h = CurHost();
        if (h && h->state == "online") Ask(T("q_acc_restart"), save); else save();
    }
    Section(T("l_kept_accounts"));
    if (cfg.accounts.empty()) Para(T("p_no_kept"));
    else {
        const int n = (int)cfg.accounts.size();
        aKept_ = std::clamp(aKept_, 0, n - 1);
        const std::string id = cfg.accounts[aKept_].id;
        if (const int d = ValueRow("kpick", T("l_account_id"), (n > 1 ? id + "  (" + std::to_string(aKept_ + 1) + " / " + std::to_string(n) + ")" : id).c_str(), id, T("h_kept_use")))
            aKept_ = (aKept_ + d + n) % n;
        if (Button("kuse", T("b_use"), id, T("h_kept_use"))) {
            Copy(aId_, sizeof aId_, id);
            Copy(aPw_, sizeof aPw_, cfg.accounts[aKept_].password);
        }
        SameLineFit(ButtonWidth(T("b_forget")));
        if (Button("kforget", T("b_forget"), id, T("h_forget_kept"), true, true))
            Ask(TF("q_forget_kept", id.c_str()), [this, id] { cfg.ForgetAccount(id); if (!demo_) cfg.Save(); });
    }
    StubNote();
}

// ---- NETWORK ------------------------------------------------------------------------------------------------------------------------------
void App::PageNetwork() {
    if (!Connected()) { NotConnected(); return; }
    if (!netLoaded_) {
        netLoaded_ = true;
        server_->Call("network-get", Json::Object(), [this](bool ok, const Json& a, const std::string&) {
            if (!ok) return;
            net_ = a;
            Copy(nGate_, sizeof nGate_, a["gate"].Text()); Copy(nStun_, sizeof nStun_, a["stun"].Text()); Copy(nWeb_, sizeof nWeb_, a["web"].Text());
            Copy(nGatePort_, sizeof nGatePort_, std::to_string(a["gate_port"].Int(5731))); Copy(nStunPort_, sizeof nStunPort_, std::to_string(a["stun_port"].Int(3478)));
            Copy(nWebPort_, sizeof nWebPort_, std::to_string(a["web_port"].Int(80)));
        });
    }
    Para(T("p_network"));
    Section(T("l_servers"));
    const bool custom = net_["custom"].Truthy();
    if (ValueRow("ncustom", T("l_servers"), custom ? T("v_custom_server") : T("v_savemgo"), T("l_servers"), T("h_servers"))) net_.Set("custom", !custom);
    // (SaveMGO's own: shown, not typed)
    const Json& own = net_["savemgo"];
    const auto row = [&](const char* key, const char* label, const char* help, char* buf, size_t size) {
        const bool port = strstr(key, "_port") != nullptr;
        if (custom) { TextRow(key, T(label), buf, size, T(label), T(help), false, 0.5f, port ? ImGuiInputTextFlags_CharsDecimal : 0); return; }
        const Json& v = own[key];
        InfoRow(T(label), v.kind == Json::Null ? buf : port ? std::to_string(v.Int(0)).c_str() : v.Text().c_str(), 0, 0.5f, T(label), T(help));
    };
    row("gate", "l_gate", "h_gate", nGate_, sizeof nGate_);
    row("gate_port", "l_gate_port", "h_gate", nGatePort_, sizeof nGatePort_);
    row("stun", "l_stun", "h_stun", nStun_, sizeof nStun_);
    row("stun_port", "l_stun_port", "h_stun", nStunPort_, sizeof nStunPort_);
    row("web", "l_web", "h_web", nWeb_, sizeof nWeb_);
    row("web_port", "l_web_port", "h_web", nWebPort_, sizeof nWebPort_);
    // (shown, not set here: one or more, asked only when the first is silent, contract 1.20)
    if (!net_["stun2"].Text().empty()) InfoRow(T("l_stun2"), net_["stun2"].Text().c_str(), 0, 0.5f, T("l_stun2"), T("h_stun2"));
    Gap(4);
    if (Button("nsave", T("b_save_restart_hosts"), T("b_save_restart_hosts"), T("h_net_save"))) {
        const auto save = [this] {
            Json a = Json::Object();
            a.Set("custom", net_["custom"].Truthy()).Set("gate", std::string(nGate_)).Set("stun", std::string(nStun_)).Set("web", std::string(nWeb_))
                .Set("gate_port", atoi(nGatePort_)).Set("stun_port", atoi(nStunPort_)).Set("web_port", atoi(nWebPort_)).Set("restart", true);
            // the agent restarts every host with the new servers (network-set's "restart")
            Call("network-set", a, T("ok_saved_restarted"), [this](bool ok, const Json& r, const std::string&) { if (ok) { net_ = r; netLoaded_ = false; } });
        };
        bool online = false;
        for (const auto& h : Status().hosts) online = online || h.state == "online";
        if (online) Ask(T("q_net_restart"), save); else save();
    }
    SameLineFit(ButtonWidth(T("b_restore_savemgo")));
    if (Button("nrestore", T("b_restore_savemgo"), T("b_restore_savemgo"), T("h_restore_savemgo"), custom)) {
        // SaveMGO's own servers (network-get's "savemgo") into the form; SAVE AND RESTART THE HOSTS applies them
        const Json& sv = net_["savemgo"];
        net_.Set("custom", false);
        if (sv.kind == Json::Obj) {
            Copy(nGate_, sizeof nGate_, sv["gate"].Text()); Copy(nStun_, sizeof nStun_, sv["stun"].Text()); Copy(nWeb_, sizeof nWeb_, sv["web"].Text());
            Copy(nGatePort_, sizeof nGatePort_, std::to_string(sv["gate_port"].Int(5731))); Copy(nStunPort_, sizeof nStunPort_, std::to_string(sv["stun_port"].Int(3478)));
            Copy(nWebPort_, sizeof nWebPort_, std::to_string(sv["web_port"].Int(80)));
        } else netLoaded_ = false;
    }
    Section(T("l_udp_ports"));
    const HostStatus st = Status();
    TableHeader({{T("c_host"), 0.40f}, {T("c_port"), 0.20f}, {T("c_firewall"), 0.40f}});
    for (const auto& h : st.hosts)
        TableRow(("np" + std::to_string(h.id)).c_str(), {h.name, std::to_string(h.port), st.firewall.empty() ? "-" : st.firewall == "none" ? T("v_fw_none") : st.firewall}, {0.40f, 0.20f, 0.40f});
    Para(T("p_ports"));
    StubNote();
}

void SplitPort(std::string& host, int& port);      // app.cpp: "address:port"

// this PC's clock against UTC, in minutes
static int LocalOffset() {
    const time_t now = time(nullptr);
    struct tm lt{};
    if (!plat::LocalTime(now, lt)) return 0;
    return (int)std::lround((double)(plat::TimeGm(&lt) - now) / 60.0);
}

// ---- SERVER ------------------------------------------------------------------------------------------------------------------------------------
void App::PageServer() {
    Para(T("p_server"));
    if (!cfg.servers.empty()) {
        Section(T("l_saved_servers"));
        for (size_t i = 0; i < cfg.servers.size(); ++i) {
            const ServerEntry& e = cfg.servers[i];
            const bool cur = (int)i == cfg.current;
            const std::string v = cur && Connected() ? T("s_connected") : T("b_connect");
            if (ValueRow(("sv" + std::to_string(i)).c_str(), (e.Name() + "  (" + e.host + ")").c_str(), v.c_str(), e.Name(), T("h_saved_server")) && !(cur && Connected()))
                ConnectTo((int)i);
        }
    }
    Section(T("l_connection"));
    TextRow("slabel", T("l_server_name"), fLabel_, sizeof fLabel_, T("l_server_name"), T("h_server_name"));
    TextRow("shost", T("l_address"), fHost_, sizeof fHost_, T("l_address"), T("h_address"));
    TextRow("sport", T("l_ssh_port"), fPort_, sizeof fPort_, T("l_ssh_port"), T("h_ssh_port"), false, 0.5f, ImGuiInputTextFlags_CharsDecimal);
    TextRow("suser", T("l_user"), fUser_, sizeof fUser_, T("l_user"), T("h_user"));
    if (ValueRow("skey", T("l_signin"), fUseKey_ ? T("v_ssh_key") : T("v_password"), T("l_signin"), T("h_signin"))) fUseKey_ = !fUseKey_;
    if (fUseKey_) {
        if (FileRow("skeyfile", T("l_key_file"), fKey_, sizeof fKey_, T("b_choose_file"), T("l_key_file"), T("h_key_file"))) plat::Pick(PICK_KEY, true, T("l_key_file"));
        std::string picked;
        if (plat::Picked(PICK_KEY, picked)) Copy(fKey_, sizeof fKey_, picked);
        TextRow("skeypass", T("l_key_pass"), fKeyPass_, sizeof fKeyPass_, T("l_key_pass"), T("h_key_pass"), true);
        if (SudoUser()) TextRow("ssudo", T("l_sudo_pw"), fPass_, sizeof fPass_, T("l_sudo_pw"), T("h_sudo_pw"), true);
    } else {
        TextRow("spass", T("l_password"), fPass_, sizeof fPass_, T("l_password"), T("h_password"), true);
        NewPasswordRow("snewpw");
        if (ValueRow("srem", T("l_remember"), fRemember_ ? T("v_on") : T("v_off"), T("l_remember"), T("h_remember"))) fRemember_ = !fRemember_;
    }
    Gap(4);
    if (Connected() || LinkState() == Link::Connecting) {
        if (Button("disconnect", T("b_disconnect"), T("b_disconnect"), T("h_disconnect"), !demo_)) Disconnect();
    } else {
        if (Button("connect", T("b_connect"), T("b_connect"), T("h_connect"), fHost_[0] != 0 && NewPasswordOk())) Connect();
        // the server in the form, when this PC keeps it
        std::string host = fHost_;
        int port = atoi(fPort_);
        SplitPort(host, port);
        if (const int kept = cfg.FindServer(host, port); kept >= 0) {
            const std::string name = cfg.servers[kept].Name();
            SameLineFit(ButtonWidth(T("b_forget")));
            if (Button("sforget", T("b_forget"), name, T("h_forget_kept"), true, true))
                Ask(TF("q_forget_kept", name.c_str()), [this, host, port] {
                    cfg.ForgetServer(cfg.FindServer(host, port));
                    fLabel_[0] = fHost_[0] = 0;
                    plat::Wipe(fPass_, sizeof fPass_);
                    if (!demo_) cfg.Save();
                });
        }
    }
    std::string msg;
    const Link l = LinkState(&msg);
    if (l == Link::AuthFailed) Para(TrMsg(SignInError(msg)), kErrInk);
    else if (l == Link::Unreachable) Para(TF("e_unreachable", msg.c_str()), kErrInk);
    else if (l == Link::Error && !msg.empty()) Para(msg, kErrInk);
    CheckBlock();
    // the server program
    Section(T("l_install"));
    const HostStatus st = Status();
    InfoRow(T("l_installed_version"), !Connected() ? T("s_noconn") : st.agent.empty() ? T("v_not_installed") : st.agent.c_str(), server_ && server_->IsStub() ? kWarnInk : 0);
    InfoRow(T("l_program_version"), ProgramVersion());
    if (!server_ || !server_->IsStub()) {
        // what INSTALL / UPDATE sends: the server package and the owner's disc images (only those the server does not hold)
        const InstallSources src = Sources();
        InfoRow(T("l_package"), src.serverDir.empty() ? T("v_no_package") : plat::HideHome(src.serverDir).c_str(), src.serverDir.empty() ? kErrInk : 0, 0.5f,
                T("l_package"), T("h_package"));
        LookServerHas();
        std::string ids, kept;                       // the ones to send, the ones it keeps
        for (const std::string& d : serverHas_.disc) if (!d.empty()) kept += (kept.empty() ? "" : "  ") + d;
        for (const auto& d : src.discs) if (kept.find(d.first) == std::string::npos) ids += (ids.empty() ? "" : "  ") + d.first;
        const std::string shown = (kept.empty() ? kept : TF("v_discs_on_server", kept.c_str()) + (ids.empty() ? "" : "   ")) + ids;
        InfoRow(T("l_discs_sent"), shown.empty() ? T("v_no_disc_given") : shown.c_str(), shown.empty() ? kWarnInk : 0, 0.5f, T("l_discs_sent"), T("h_discs_sent"));
        if (kept.empty()) Para(T("p_given_once"), kInfoInk);
    }
    const InstallProgress ip = server_ ? server_->install() : InstallProgress();
    if (ip.running) {
        Progress(ip.fraction, TrMsg(ip.phase).c_str());
        if (!ip.buildStage.empty()) Para(T("p_building"), kInfoInk);
        if (Button("icancel", T("b_cancel"), T("b_cancel"), T("h_install_cancel"), true, true) && server_) server_->CancelInstall();
    } else {
        ServerOldBlock(false);
        const bool noPart = st.agent.empty() && PackPublic();
        if (noPart) Para(T("p_no_part"), kWarnInk);
        if (Button("install", st.agent.empty() ? T("b_install") : T("b_update"), T("b_install"), T("h_install"), Connected() && !noPart)) {
            if (st.agent.empty()) Ask(T("q_install"), [this] { StartInstall(false); });
            else AskUpdate();
        }
        if (ip.done && !ip.ask.empty() && !mgo1Asked_ && !qs_.running) {      // (QUICK SETUP asks by itself)
            mgo1Asked_ = true;
            Ask(TrMsg(ip.ask), [this] { StartInstall(false, true); });
        }
        if (ip.done) Para(ip.ok ? T("ok_installed") : TrMsg(ip.error), ip.ok ? kOk : kErrInk);
        if (ip.done && ip.ok && !ip.without.empty()) Para(TrMsg(ip.without), kInfoInk);
    }
    // (a warning whole, over as many lines as it needs; the others one row each)
    for (size_t i = 0; i < ip.lines.size(); ++i) {
        const std::string& l = ip.lines[i];
        if (l.rfind("@iw_", 0) == 0 && l.rfind("@iw_parts|", 0) != 0) Para(TrMsg(l), kWarnInk);
        else LineRow(("il" + std::to_string(i)).c_str(), "", TrMsg(l), kWhite);
    }
    // how many hosts and dolls together (contract 1.18): the server's own number, or the owner's
    if (const Json& b = st.budget; b["plan"].kind == Json::Num) {
        Section(T("l_members"));
        const int plan = b["plan"].Int(), most = std::max(2, b["mem_max"].Int(plan));
        int own = b["owner"].Int(0);                   // 0: automatic
        if (membersWant_ == own) membersWant_ = -1;    // (the server has it)
        if (membersWant_ >= 0) own = membersWant_;
        const std::string shown = own ? std::to_string(own) : TF("v_members_auto", plan);
        if (const int d = ValueRow("members", T("l_members"), shown.c_str(), T("l_members"), T("h_members"), Connected())) {
            // automatic, then 2, 3 ... what the memory holds; the first step from automatic goes to its neighbours
            int next = own ? own + d : plan + d;
            if (own && next == plan) next = 0;
            membersWant_ = next == 0 ? 0 : std::clamp(next, 2, most);
            membersAt_ = ImGui::GetTime();
            membersSent_ = false;
        }
        if (membersWant_ >= 0 && !membersSent_ && ImGui::GetTime() - membersAt_ > 0.8) {      // (once the clicks have stopped)
            membersSent_ = true;
            Json a = Json::Object();
            if (membersWant_) a.Set("value", membersWant_); else a.Set("value", std::string("auto"));
            Call("members-max", a, T("ok_saved"), [this](bool ok, const Json&, const std::string&) { if (!ok) membersWant_ = -1; });
        }
        if (own > plan) Para(TF("w_members_over", std::to_string(own).c_str(), std::to_string(plan).c_str(), std::to_string(b["cores"].Int(st.cores)).c_str()), kWarnInk);
    }
    MapsBlock();
    // the daily restart
    Section(T("l_daily_restart"));
    // chosen by half hours on this PC's clock; the server keeps it as UTC ("HH:MM"; an older one the hour alone)
    const int off = LocalOffset();
    int at = -1;                                       // minutes of the day here, -1 off
    if (int hh = 0, mm = 0; !st.schedule.empty() && st.schedule != "off" && sscanf(st.schedule.c_str(), "%d:%d", &hh, &mm) >= 1) at = ((hh * 60 + mm + off) % 1440 + 1440) % 1440;
    if (schedWant_ == at) schedWant_ = -2;             // (the server has it)
    if (schedWant_ > -2) at = schedWant_;
    char sv[48];
    if (at < 0) snprintf(sv, sizeof sv, "%s", T("v_off"));
    else snprintf(sv, sizeof sv, "%02d:%02d", at / 60, at % 60);
    if (const int d = ValueRow("sched", T("l_daily_restart"), sv, T("l_daily_restart"), T("h_daily_restart"), Connected() && !st.agent.empty())) {
        const int step = ((at < 0 ? 0 : at / 30 + 1) + d + 49) % 49;
        schedWant_ = step == 0 ? -1 : (step - 1) * 30;
        schedAt_ = ImGui::GetTime();
        schedSent_ = false;
    }
    if (schedWant_ > -2 && !schedSent_ && ImGui::GetTime() - schedAt_ > 0.8) {      // (once the clicks have stopped)
        schedSent_ = true;
        char v[16] = "off";
        const int utc = ((schedWant_ - off) % 1440 + 1440) % 1440;
        if (schedWant_ >= 0) snprintf(v, sizeof v, "%02d:%02d", utc / 60, utc % 60);
        Call("schedule-set", Json::Object().Set("value", std::string(v)), T("ok_saved"), [this](bool ok, const Json&, const std::string&) { if (!ok) schedWant_ = -2; });
    }
    EveryHostBlock();
    WholeServerBlock();
    StubNote();
}

// ---- OPTIONS -------------------------------------------------------------------------------------------------------------------------------------
void App::PageOptions() {
    Section(T("l_interface"));
    if (const int d = ValueRow("lang", T("l_language"), kLangNames[CurLang()], T("l_language"), T("h_language"))) {
        const int l = (CurLang() + d + L_COUNT) % L_COUNT;
        SetLang(l);
        cfg.language = kLangCodes[l];
        fontsDirty = true;
        if (!demo_) cfg.Save();
    }
    // Korean or Chinese with no font on the computer: said in English (the language's own letters may be the ones missing)
    if (gui::LangFontMissing()) Para(TIn(L_EN, "p_lang_font_missing"), kWarnInk);
    char sc[16];
    snprintf(sc, sizeof sc, "%d %%", (int)std::lround(cfg.scale * 100));
    if (const int d = ValueRow("scale", T("l_scale"), sc, T("l_scale"), T("h_scale"))) {
        cfg.scale = std::clamp(std::round((cfg.scale + d * 0.125f) * 8) / 8, 0.75f, 2.0f);
        fontsDirty = true;
        if (!demo_) cfg.Save();
    }
    Section(T("l_sounds"));
    if (ValueRow("snd", T("l_menu_sounds"), cfg.sound ? T("v_on") : T("v_off"), T("l_menu_sounds"), T("h_menu_sounds"))) {
        cfg.sound = !cfg.sound;
        sound::Set(cfg.sound, cfg.soundVolume);
        if (!demo_) cfg.Save();
    }
    char vol[16];
    snprintf(vol, sizeof vol, "%d %%", cfg.soundVolume);
    if (const int d = ValueRow("vol", T("l_volume"), vol, T("l_volume"), T("h_volume"), cfg.sound)) {
        cfg.soundVolume = std::clamp(cfg.soundVolume + d * 10, 0, 100);
        sound::Set(cfg.sound, cfg.soundVolume);
        if (!demo_) cfg.Save();
    }
    for (int g = 0; g < GAME_COUNT; ++g) {
        const char* label = g == GAME_MPO ? T("l_sounds_mpo") : T("l_sounds_plus");
        InfoRow(label, sound::SourceOf(g) == sound::DISC ? T("v_sound_disc") : T("v_sound_own"), sound::SourceOf(g) == sound::DISC ? kOk : kSubtitle, 0.5f, label, T("h_sound_source"));
    }
    // the owner's discs: the menu art, fonts and sounds taken into the cache (nothing of the games ships)
    Section(T("l_discs"));
    Para(T("p_discs"));
    assets::Store& store = assets::Get();
    for (int g = 0; g < GAME_COUNT; ++g) {
        const char* label = g == GAME_MPO ? T("l_disc_mpo") : T("l_disc_plus");
        if (FileRow(g == GAME_MPO ? "dmpo" : "dplus", label, disc_[g], sizeof disc_[g], T("b_choose_file"), label, T("h_disc_path"))) plat::Pick(g == GAME_MPO ? PICK_DISC_MPO : PICK_DISC_PLUS, true, label);
        std::string picked;
        if (plat::Picked(g == GAME_MPO ? PICK_DISC_MPO : PICK_DISC_PLUS, picked)) Copy(disc_[g], sizeof disc_[g], picked);
        const bool busy = store.Busy();
        if (Button(g == GAME_MPO ? "takempo" : "takeplus", T("b_take_art"), T("b_take_art"), T("h_take_art"), disc_[g][0] && !busy)) {
            cfg.disc[g] = disc_[g];
            if (!demo_) cfg.Save();
            store.Start(g, disc_[g], cfg.CacheDir());
        }
        if (busy && store.BusyGame() == g) Progress(store.Progress(), TrMsg(store.Step()).c_str());
        else if (demo_ && demoDialog_ == DEMO_OPTIONS_EXTRACT && g == GAME_PLUS) Progress(0.42f, T("x_ntmenu"));
        const assets::Extracted r = store.Result(g);
        if (r.ok) {
            InfoRow(T("l_disc_found"), (r.discId + "  " + r.title).c_str(), kOk);
            InfoRow(T("l_disc_taken"), TF("v_taken", r.art, r.textures, r.fonts, r.sounds, r.strings).c_str());
            InfoRow(T("l_disc_editor"), TF("v_taken_editor", std::max(0, r.faces), r.gear).c_str());
            for (const auto& n : r.notes) Para(TrMsg(n), kWarnInk);
        } else if (!r.error.empty()) Para(TrMsg(r.error), kErrInk);
        else InfoRow(T("l_disc_found"), T("v_no_disc_own"), kSubtitle);
        Gap(6);
    }
    if (ValueRow("discart", T("l_disc_art"), cfg.discArt ? T("v_on") : T("v_off"), T("l_disc_art"), T("h_disc_art"))) {
        cfg.discArt = !cfg.discArt;
        assetsGen_ = ~0u;
        if (!demo_) cfg.Save();
    }
    InfoRow(T("l_cache"), plat::HideHome(cfg.CacheDir()).c_str(), 0, 0.5f, T("l_cache"), T("h_cache"));
    if (Button("cachefolder", T("b_open_folder"), T("b_open_folder"), T("h_cache"))) { plat::MakeDirs(cfg.CacheDir()); plat::OpenFolder(cfg.CacheDir()); }
}

// ---- ABOUT --------------------------------------------------------------------------------------------------------------------------------------------
void App::PageAbout() {
    Section(T("app_title"));
    InfoRow(T("l_program_version"), (std::string("MPO Host ") + ProgramVersion()).c_str());
    const HostStatus st = Status();
    InfoRow(T("l_installed_version"), st.agent.empty() ? "-" : st.agent.c_str(), server_ && server_->IsStub() ? kWarnInk : 0);
    Para(T("p_about"));
    GuideButton();
    ReportBlock();
    Section(T("l_about_stub"));
    Para(T("p_about_stub"));
    Section(T("l_about_assets"));
    Para(T("p_about_assets"));
    Section(T("l_licenses"));
    Para(T("p_licenses"));
    Gap(4);
    if (Button("savemgo", T("b_savemgo_site"), T("b_savemgo_site"), T("h_logo"))) plat::OpenUrl("https://mgo2pc.com/portal/");
}
