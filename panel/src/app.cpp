// app.h: the frame, the menu, the connection, the dialogs, the disc's art.
#include "app.h"
#include "applog.h"
#include "disc.h"
#include "gui.h"
#include "i18n.h"
#include "packstream.h"
#include "platform.h"
#include "sound.h"
#include "ui.h"
#include "version.h"
#include "imgui_internal.h"
#include <openssl/rand.h>
#include <algorithm>
#include <cmath>
#include <cstring>

using namespace ui;

static const char* const kPageKeys[PG_COUNT] = {"m_quick", "m_dashboard", "m_hosts", "m_players", "m_dolls", "m_editor", "m_game", "m_report", "m_log",
                                                "m_account", "m_network", "m_server", "m_options", "m_about"};
static const char* const kPageTitles[PG_COUNT] = {"t_quick", "t_dashboard", "t_hosts", "t_players", "t_dolls", "t_editor", "t_game", "t_report", "t_log",
                                                  "t_account", "t_network", "t_server", "t_options", "t_about"};
static const char* const kPageHelp[PG_COUNT] = {"mh_quick", "mh_dashboard", "mh_hosts", "mh_players", "mh_dolls", "mh_editor", "mh_game", "mh_report", "mh_log",
                                                "mh_account", "mh_network", "mh_server", "mh_options", "mh_about"};

const char* ProgramVersion() { return MPOHOST_VERSION; }

static void Copy(char* dst, size_t n, const std::string& s) { snprintf(dst, n, "%s", s.c_str()); }

// ---- start and end ------------------------------------------------------------------------------------------------------
void App::Init(const std::string& dir) {
    exeDir = dir;
    cfg.Load();
    SetLang(LangFromCode(cfg.language));
    applog::Open(plat::Join(Config::Dir(), "logs"));
    applog::Line('I', std::string("---- MPO Host ") + ProgramVersion() + " started, language " + cfg.language);
    sound::Init();
    sound::Set(cfg.sound, cfg.soundVolume);
    server_ = MakeSshServer();
    for (int g = 0; g < GAME_COUNT; ++g) {
        Copy(disc_[g], sizeof disc_[g], cfg.disc[g]);
        Copy(save_[g], sizeof save_[g], cfg.save[g]);
        if (!cfg.disc[g].empty()) pendingDisc_.push_back({g, cfg.disc[g]});
    }
    if (const ServerEntry* e = cfg.Current()) {
        Copy(fLabel_, sizeof fLabel_, e->label); Copy(fHost_, sizeof fHost_, e->host); Copy(fUser_, sizeof fUser_, e->user);
        Copy(fPort_, sizeof fPort_, std::to_string(e->port)); Copy(fPass_, sizeof fPass_, e->password); Copy(fKey_, sizeof fKey_, e->keyPath);
        fUseKey_ = e->useKey; fRemember_ = e->remember;
        if (!e->host.empty() && (e->useKey || !e->password.empty())) Connect();
    }
    page_ = cfg.servers.empty() ? PG_QUICK : PG_DASHBOARD;
    for (int i = 0; i < PG_COUNT; ++i) if (cfg.lastPage == kPageKeys[i] && !cfg.servers.empty()) page_ = i;
}

void App::InitDemo(const std::string& dir, const std::string& discCache) {
    exeDir = dir;
    demo_ = true;
    if (!discCache.empty())
        for (const std::string& d : plat::List(discCache, true)) assets::Get().LoadFolder(plat::Join(discCache, d));
    cfg = Config();
    cfg.proof = true;
    cfg.servers.push_back(ServerEntry());
    cfg.servers[0].label = "EU 1";
    cfg.servers[0].host = "mpo-server.example";
    cfg.current = 0;
    cfg.accounts = {{"EXAMPLEHOST1", ""}, {"EXAMPLEHOST2", ""}, {"EXAMPLEHOST3", ""}};
    Copy(fLabel_, sizeof fLabel_, "EU 1"); Copy(fHost_, sizeof fHost_, "mpo-server.example"); Copy(fPass_, sizeof fPass_, "xxxxxxxxxxxx");
    sound::Init();
    sound::Set(false, 0);
    server_ = MakeStubServer(true);
    server_->Start(SshConfig());
    StubShowcase(*server_);
    server_->SetHost(1);
}

void App::InitLive(const std::string& dir, const SshConfig& c, bool trust) {
    exeDir = dir;
    live_ = true;
    liveTrust_ = trust;
    liveCfg_ = c;
    cfg = Config();
    cfg.proof = true;
    cfg.servers.push_back(ServerEntry());
    cfg.servers[0].label = "TEST";
    cfg.servers[0].host = c.host;
    cfg.servers[0].port = c.port;
    cfg.servers[0].user = c.user;
    cfg.current = 0;
    Copy(fLabel_, sizeof fLabel_, "TEST"); Copy(fHost_, sizeof fHost_, c.host); Copy(fUser_, sizeof fUser_, c.user);
    Copy(fPort_, sizeof fPort_, std::to_string(c.port));
    fUseKey_ = c.useKey;
    Copy(fKey_, sizeof fKey_, c.keyPath);
    sound::Init();
    sound::Set(false, 0);
    server_ = MakeSshServer();
    server_->Start(c);
}

void App::InitQuick(const std::string& dir, const QuickInput& q) {
    exeDir = dir;
    live_ = true;
    liveTrust_ = q.trust;
    cfg = Config();
    cfg.proof = true;
    Copy(fHost_, sizeof fHost_, q.address);
    if (!q.user.empty()) Copy(fUser_, sizeof fUser_, q.user);
    quickIn_ = q;
    fUseKey_ = !q.keyPath.empty();
    Copy(fKey_, sizeof fKey_, q.keyPath);
    Copy(fPass_, sizeof fPass_, q.password);
    qsGame_ = q.game;
    Copy(qsId_, sizeof qsId_, q.account);
    Copy(qsPw_, sizeof qsPw_, q.accountPassword);
    Copy(qsRoomPw_, sizeof qsRoomPw_, q.roomPassword);
    Copy(disc_[q.game], sizeof disc_[q.game], q.disc);
    Copy(save_[q.game], sizeof save_[q.game], q.save);
    cfg.disc[q.game] = q.disc;
    cfg.save[q.game] = q.save;
    sound::Init();
    sound::Set(false, 0);
    page_ = PG_QUICK;
    QuickGo();
}

bool App::QuickProofTick(std::string& report) {
    std::string msg;
    if (server_ && LinkState(&msg) == Link::NeedTrust && liveTrust_) TrustAnswer(true);
    if (askYes_) {                                        // a question of QUICK SETUP: --qs-yes answers it, else no
        auto f = quickIn_.yes ? askYes_ : askNo_;
        askYes_ = askNo_ = nullptr;
        askOpen_ = false;
        if (f) f();
    }
    if (qs_.running || (!qs_.done && qs_.failed < 0)) return false;
    if (qs_.failed >= 0 && quickIn_.againAfter > 0) {     // GO AGAIN, once, as the owner after he put something right
        if (quickFailedAt_ < 0) quickFailedAt_ = ImGui::GetTime();
        if (ImGui::GetTime() - quickFailedAt_ < quickIn_.againAfter) return false;
        quickIn_.againAfter = 0;
        quickFirst_ = "first GO:\n" + QuickReport() + "GO AGAIN:\n";
        if (!quickIn_.account2.empty()) { Copy(qsId_, sizeof qsId_, quickIn_.account2); Copy(qsPw_, sizeof qsPw_, quickIn_.accountPassword2); }
        // (the server asked for a new password: the one the program proposed goes with GO AGAIN, as the owner leaves it)
        QuickGo();
        return false;
    }
    report = quickFirst_ + QuickReport();
    if (server_) for (const auto& l : server_->install().lines) report += "install| " + TrMsg(l) + "\n";
    return true;
}

std::string App::QuickReport() const {
    static const char* const kNames[QS_COUNT] = {"connect", "sign-in", "install", "host", "save", "game", "dolls", "start", "online"};
    static const char* const kState[4] = {"WAITING", "RUNNING", "DONE", "FAILED"};
    std::string report;
    for (int i = 0; i < QS_COUNT; ++i)
        report += std::string(kNames[i]) + ": " + kState[qs_.state[i]] + (qs_.note[i].empty() ? "" : "  " + TrMsg(qs_.note[i])) + "\n";
    if (qs_.failed >= 0 && !qs_.hint.empty()) report += std::string("hint: ") + T(qs_.hint.c_str()) + "\n";
    return report;
}

bool App::LiveReady(std::string* why) {
    std::string msg;
    const Link l = LinkState(&msg);
    if (l == Link::NeedTrust && liveTrust_) {
        liveCfg_.trustedFp = server_->pendingFingerprint();
        server_->Start(liveCfg_);
        return false;
    }
    if (why) *why = "link " + std::to_string((int)l) + " " + TrMsg(msg);
    const HostStatus st = Status();
    return l == Link::Connected && !st.agent.empty() && !st.hosts.empty();
}

std::vector<std::pair<int, int>> App::LiveHosts() const {
    std::vector<std::pair<int, int>> v;
    for (const auto& h : Status().hosts) v.push_back({h.id, h.game});
    return v;
}

const char* App::PageName(int page) { return page >= 0 && page < PG_COUNT ? kPageKeys[page] + 2 : "?"; }

void App::SetLivePage(int page, int host, int tab, float scroll, int unitSlot) {
    demoScroll_ = scroll;
    trustShown_ = false;
    toast_.clear();
    menuPlayer_.clear();
    hostMenuFor_ = 0;
    if (ImGui::GetCurrentContext()) { ImGui::GetCurrentContext()->OpenPopupStack.resize(0); ImGui::ClearActiveID(); }
    if (server_ && server_->Host() != host) SelectHost(host);
    page_ = page;
    gameTab_ = tab;
    if (unitSlot > 0 && unitSlot_ != unitSlot) LoadUnit(unitSlot);
}

void App::Shutdown() {
    if (!demo_ && !live_) cfg.Save();       // first: the connection's last call can take its 20 s, and a PC that shuts down does not wait
    ReportStop();
    applog::Line('I', "closed");
    if (server_) server_->Stop();
    for (auto& t : artTex_) if (t && gui::FreeTexture) gui::FreeTexture(t);
    if (fontTex_ && gui::FreeTexture) gui::FreeTexture(fontTex_);
    for (auto& kv : edTex_) if (kv.second.tex && gui::FreeTexture) gui::FreeTexture(kv.second.tex);
    sound::Shutdown();
}

bool App::Animating() const {
    return !toast_.empty() && ImGui::GetTime() - toastAt_ < ToastSeconds();
}

bool App::Busy() const { return qs_.running || ReportBusy() || assets::Get().Busy() || (server_ && server_->install().running); }

// how long the window may wait for an input before its next picture, in ms: none while it is used or a message is on it; work under
// way (an install can take an hour) 10 pictures a second, else 4 (the status comes once a second); 2 when nobody looks at it
int App::PictureWait(bool used, bool inFront, bool minimised) const {
    if (minimised) return 500;
    if (plat::gNews > 0) { --plat::gNews; return 0; }
    if (used || Animating()) return 0;
    return !inFront ? 500 : Busy() ? 100 : 250;
}

// ---- the server ------------------------------------------------------------------------------------------------------------
std::string App::ServerName() const {
    const ServerEntry* e = const_cast<Config&>(cfg).Current();
    return e ? e->Name() : std::string();
}

// "address:port" (a server whose SSH is not on port 22; one colon only, so an IPv6 address is left as it is)
void SplitPort(std::string& host, int& port) {
    const size_t colon = host.find(':');
    if (colon == std::string::npos || colon != host.rfind(':') || colon + 1 >= host.size() || host.find_first_not_of("0123456789", colon + 1) != std::string::npos) return;
    port = std::clamp(atoi(host.c_str() + colon + 1), 1, 65535);
    host.resize(colon);
}

void App::Connect() {
    std::string host = fHost_;
    if (host.empty()) { Toast(T("e_noaddress"), true); return; }
    // "user@address", as a provider may write it
    const size_t who = host.find('@');
    if (who != std::string::npos) {
        if (who) Copy(fUser_, sizeof fUser_, host.substr(0, who));
        host.erase(0, who + 1);
        Copy(fHost_, sizeof fHost_, host);
    }
    if (host.empty()) { Toast(T("e_noaddress"), true); return; }
    int port = std::clamp(atoi(fPort_), 1, 65535);
    if (const int was = port; SplitPort(host, port), host != fHost_) {      // (typed as address:port: each into its own field)
        Copy(fHost_, sizeof fHost_, host);
        if (port != was) Copy(fPort_, sizeof fPort_, std::to_string(port));
    }
    int i = cfg.FindServer(host, port);
    if (i < 0) { cfg.servers.push_back(ServerEntry()); i = (int)cfg.servers.size() - 1; }
    ServerEntry& e = cfg.servers[i];
    e.label = fLabel_; e.host = host; e.port = port; e.user = fUser_[0] ? fUser_ : "root"; e.useKey = fUseKey_; e.keyPath = fKey_;
    e.remember = fRemember_; e.password = fPass_;
    cfg.current = i;
    schedWant_ = -2;
    membersWant_ = -1;
    cfg.Save();
    SshConfig c;
    c.host = e.host; c.port = e.port; c.user = e.user; c.useKey = e.useKey; c.password = fPass_; c.newPassword = newPwWanted_ ? fNewPass_ : ""; c.keyPath = fKey_; c.keyPass = fKeyPass_;
    c.trustedFp = cfg.TrustedFp(e.host, e.port);
    trustShown_ = false;
    if (!server_) server_ = MakeSshServer();
    server_->Start(c);
    server_->SetHost(e.hostId);
    // (what the last connection was asked and had not answered is not answered any more)
    for (auto& g : gameFiles_) g.second.busy = false;
    dayBusy_ = dailyBusy_ = logLoading_ = false;
    dailyKey_.clear();
    logSourcesLoaded_ = false;
    gsLoaded_ = dollsLoaded_ = aLoaded_ = netLoaded_ = eventsLoaded_ = reportsLoaded_ = false;
}

void App::NewPasswordTick() {
    if (!server_ || demo_) return;
    std::string msg;
    const Link l = LinkState(&msg);
    if (server_->NewPasswordTaken() && fNewPass_[0]) {
        Copy(fPass_, sizeof fPass_, fNewPass_);
        plat::Wipe(fNewPass_, sizeof fNewPass_);
        newPwWanted_ = false;
        if (ServerEntry* e = cfg.Current()) { e->password = fPass_; cfg.Save(); }
        Toast(T("ok_new_pw"));
    } else if (l == Link::AuthFailed && (msg == "@e_pw_expired" || msg.rfind("@e_pw_change", 0) == 0)) {
        if (!newPwWanted_ && !fNewPass_[0]) {
            // one proposed: 14 letters and digits, none that is taken for another
            static const char kSet[] = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789";
            unsigned char r[14];
            if (RAND_bytes(r, sizeof r) == 1) {
                for (size_t i = 0; i < sizeof r; ++i) fNewPass_[i] = kSet[r[i] % (sizeof kSet - 1)];
                fNewPass_[sizeof r] = 0;
            }
        }
        newPwWanted_ = true;
    }
}

void App::NewPasswordRow(const char* id) {
    if (!newPwWanted_ || fUseKey_) return;
    TextRow(id, T("l_new_pw"), fNewPass_, sizeof fNewPass_, T("l_new_pw"), T("h_new_pw"));       // (shown: it is to be written down)
    Para(T("h_new_pw"), kInfoInk);
}

bool App::NewPasswordOk() const {
    if (!newPwWanted_ || fUseKey_) return true;
    for (const char* c = fNewPass_; *c; ++c) if (*c <= ' ' || *c > '~') return false;
    return strlen(fNewPass_) >= 8;
}

void App::ConnectTo(int i) {
    if (i < 0 || i >= (int)cfg.servers.size()) return;
    const ServerEntry& e = cfg.servers[i];
    Copy(fLabel_, sizeof fLabel_, e.label); Copy(fHost_, sizeof fHost_, e.host); Copy(fUser_, sizeof fUser_, e.user);
    Copy(fPort_, sizeof fPort_, std::to_string(e.port)); Copy(fPass_, sizeof fPass_, e.password); Copy(fKey_, sizeof fKey_, e.keyPath);
    fUseKey_ = e.useKey; fRemember_ = e.remember;
    Connect();
}

std::string App::DiscIdOf(int game) const {
    if (game < 0 || game >= GAME_COUNT || cfg.disc[game].empty()) return {};
    disc::Image im;
    if (!im.Open(cfg.disc[game], nullptr) || im.Game() != game) return {};
    return im.DiscId();
}

InstallSources App::Sources() const {
    InstallSources s;
    std::vector<std::string> dirs;
    if (const char* e = getenv("MPOHOST_SERVER_DIR")) dirs.push_back(e);
    dirs.push_back(plat::Join(exeDir, "server"));
    dirs.push_back(plat::Join(exeDir, "..", "host"));
    for (const auto& d : dirs)
        if (!d.empty() && plat::IsFile(plat::Join(d, "install.sh"))) { s.serverDir = d; break; }
    // the package that comes with the program: one archive beside it (panel/build_linux.sh, build.sh)
    const std::string packed = plat::Join(exeDir, "server.tar.gz");
    if (s.serverDir.empty() && plat::IsFile(packed)) s.serverDir = packed;
    for (int g = 0; g < GAME_COUNT; ++g) {
        const std::string id = DiscIdOf(g);
        if (!id.empty()) s.discs.push_back({id, cfg.disc[g]});
        if (plat::IsDir(cfg.save[g])) s.saves.push_back({id.empty() ? serverHas_.disc[g] : id, cfg.save[g]});
    }
    return s;
}

bool App::ServerOld(std::string& has, std::string& mine) {
    if (demo_) { has = "build 1.00 beta 2 0c1d2e3f4a5b"; mine = "build 1.00 beta 3 6b7c8d9e0f1a"; return demoDialog_ == DEMO_SERVER_OLD; }
    const HostStatus st = Status();
    if (!server_ || server_->IsStub() || !st.valid || st.agent.empty()) return false;
    if (!packRead_) { packRead_ = true; packVersion_ = PackVersion(Sources().serverDir); }
    mine = packVersion_;
    has = st.package.empty() ? st.agent : st.package;
    // (a package made without a label says "build 1.00 source" and no hash: it can only be told from a server that names none)
    const size_t sp = mine.rfind(' ');
    const bool hash = sp != std::string::npos && mine.size() - sp == 13 && mine.find_first_not_of("0123456789abcdef", sp + 1) == std::string::npos;
    return !mine.empty() && (st.package.empty() || (hash && st.package != mine));
}

bool App::CustomMaps() {
    if (!Status().agent.empty()) return !Status().mapsOff;
    if (packMaps_ < 0) packMaps_ = demo_ || PackFile(Sources().serverDir, "KIND").rfind("public", 0) != 0;
    return packMaps_ == 1;
}

int App::RealPlayers() const {
    int n = 0;
    for (const auto& h : Status().hosts) n += h.players;
    return n;
}

void App::GuideButton() {
    // panel/guide: LISEZMOI.txt in French, README.txt in English
    const std::string file = plat::Join(exeDir, CurLang() == L_FR ? "LISEZMOI.txt" : "README.txt");
    if ((demo_ || plat::IsFile(file)) && Button("guide", T("b_guide"), T("b_guide"), T("h_guide")) && !demo_) plat::OpenUrl(file);
}

void App::AskUpdate() {
    const int n = RealPlayers();
    Ask(n > 0 ? TF("q_update_players", n) : std::string(T("q_update")), [this] { page_ = PG_SERVER; StartInstall(true); });
}

void App::ServerOldBlock(bool dashboard) {
    std::string has, mine;
    if (!ServerOld(has, mine) || (server_ && server_->install().running)) return;
    if (dashboard) Section(T("p_server_old"));
    else Para(T("p_server_old"), kWarnInk);
    Para(TF("e_server_old", has.c_str(), mine.c_str()), kWarnInk);
    if (dashboard && Button("updatehost", T("b_update"), T("b_update"), T("h_install"))) AskUpdate();
}

void App::StartInstall(bool update, bool stopMgo1) {
    if (!server_) return;
    InstallSources src = Sources();
    src.stopMgo1 = stopMgo1;
    mgo1Asked_ = false;
    server_->SetPackage(src);
    server_->Install(update);
}

void App::Disconnect() { if (server_ && !demo_) server_->Stop(); }

void App::TrustAnswer(bool trust) {
    if (!server_) return;
    const std::string fp = server_->pendingFingerprint();
    ServerEntry* e = cfg.Current();
    if (trust && e && !fp.empty()) {
        cfg.Trust(e->host, e->port, fp);
        cfg.Save();
        Connect();
    } else server_->Stop();
    trustShown_ = false;
}

Json App::HostArgs() const { return Json::Object().Set("host", server_ ? server_->Host() : 1); }

void App::Call(const std::string& cmd, const Json& args, const std::string& okText, std::function<void(bool, const Json&, const std::string&)> done) {
    if (!server_) return;
    server_->Call(cmd, args, [this, okText, done](bool ok, const Json& a, const std::string& err) {
        if (!ok) { Toast(TrMsg(err), true); ErrorSound(); }
        else if (!okText.empty()) Toast(okText);
        if (done) done(ok, a, err);
    });
}

const HostEntry* App::CurHost() const {
    static HostEntry none;
    static HostStatus last;
    last = Status();
    for (const auto& h : last.hosts) if (h.id == last.host) { none = h; return &none; }
    return nullptr;
}

int App::CurGame() const {
    const HostEntry* h = CurHost();
    return h ? h->game : (page_ == PG_QUICK ? qsGame_ : GAME_PLUS);
}

void App::SelectHost(int id) {
    if (!server_ || id == server_->Host()) return;
    server_->SetHost(id);
    if (ServerEntry* e = cfg.Current()) e->hostId = id;
    gsLoaded_ = dollsLoaded_ = aLoaded_ = eventsLoaded_ = false;
    log_.clear();
    unitSlot_ = 0;
    unit_ = Json();
    CursorSound();
}

// edits of CREATE GAME or DOLLS that were not saved: they belong to the host shown
bool App::HostEdits() const {
    if (!server_) return false;
    const bool game = gsLoaded_ && gsFor_ == server_->Host() &&
                      (!(gs_ == gsServer_) || gsServer_.name != gName_ || gsServer_.comment != gComment_ || gPass_[0]);
    const bool dolls = dollsLoaded_ && dollsFor_ == server_->Host() && (dolls_.Dump() != dollsServer_.Dump() || DollEditsDirty());
    return game || dolls;
}

void App::PickHost(int id, std::function<void()> then) {
    if (server_ && id != server_->Host() && HostEdits()) {
        Ask(T("q_host_unsaved"), [this, id, then] { SelectHost(id); if (then) then(); });
        return;
    }
    SelectHost(id);
    if (then) then();
}

double App::ToastSeconds() const { return 4.0 + std::max(0, (int)toast_.size() - 60) / 25.0; }     // (time to read a long one)
void App::Toast(const std::string& t, bool err) { toast_ = t; toastErr_ = err; toastAt_ = ImGui::GetTime(); }

void App::Ask(const std::string& text, std::function<void()> yes, std::function<void()> no) { askText_ = text; askYes_ = std::move(yes); askNo_ = std::move(no); askOpen_ = true; }

// ---- the disc's art and sounds ---------------------------------------------------------------------------------------------------
void App::AssetsTick() {
    assets::Store& st = assets::Get();
    if (!pendingDisc_.empty() && !st.Busy()) {
        // a cache made by a version before the doll editor has no portraits: its disc is read again, in the background
        for (const auto& [g, image] : pendingDisc_)
            if (st.LoadCached(g, image, cfg.CacheDir()) && st.Result(g).faces < 0) refreshDisc_.push_back({g, image});
        pendingDisc_.clear();
    }
    if (!refreshDisc_.empty() && !st.Busy()) {
        const auto r = refreshDisc_.back();
        refreshDisc_.pop_back();
        st.Start(r.first, r.second, cfg.CacheDir());
    }
    const int game = CurGame();
    sound::SetGame(game);
    if (st.Gen() == assetsGen_ && game == artGame_) return;
    assetsGen_ = st.Gen();
    artGame_ = game;
    for (int g = 0; g < GAME_COUNT; ++g) {
        const assets::GameAssets a = st.Assets(g);
        sound::SetDiscSounds(g, a.sounds ? a.folder : std::string());
        if (!a.mapNames.empty()) SetDiscMapNames(g, a.mapNames);
        if (g == GAME_PLUS) doll::SetDiscSoldierNames(cfg.discArt ? a.soldierNames : std::vector<std::string>());
        if (g == GAME_PLUS) SetDiscPerkNames(cfg.discArt ? a.perkNames : std::vector<std::string>());
    }
    // the art of the game shown, else of the other game's disc (the six discs carry the same menu art)
    assets::GameAssets a = st.Assets(game);
    if (a.art[assets::ART_PATTERN].Empty()) a = st.Assets(1 - game);
    ArtTex* dst[assets::ART_COUNT] = {&gPattern, &gEmblem, &gHatch};
    for (int i = 0; i < assets::ART_COUNT; ++i) {
        if (artTex_[i] && gui::FreeTexture) gui::FreeTexture(artTex_[i]);
        artTex_[i] = 0;
        *dst[i] = ArtTex();
        const assets::Rgba& img = a.art[i];
        if (cfg.discArt && !img.Empty() && gui::MakeTexture) {
            artTex_[i] = gui::MakeTexture(img.px.data(), img.w, img.h);
            *dst[i] = ArtTex{artTex_[i], (float)img.w, (float)img.h};
        }
    }
    // the game's capitals for the strip and the section bands
    if (fontTex_ && gui::FreeTexture) gui::FreeTexture(fontTex_);
    fontTex_ = 0;
    gGameFont = ArtTex();
    if (cfg.discArt && !a.font.Empty() && gui::MakeTexture) {
        fontTex_ = gui::MakeTexture(a.font.px.data(), a.font.w, a.font.h);
        gGameFont = ArtTex{fontTex_, (float)a.font.w, (float)a.font.h};
        SetGameFontWidths(a.font.px.data(), a.font.w, a.font.h);
    }
}

// ---- every frame --------------------------------------------------------------------------------------------------------------------
void App::Frame(float w, float h) {
    ui::Frame();
    if (server_) server_->Pump();
    NewPasswordTick();
    EventsTick();
    QuickTick();
    ReportTick();
    GameFilesTick();
    LogTick();
    AssetsTick();
    const int game = CurGame();
    SetTheme(!Connected() && page_ != PG_QUICK ? TH_NEUTRAL : game == GAME_MPO ? TH_MPO : TH_PLUS);
    if (!demo_ && (int)ImGui::GetFrameCount() % 120 == 0 && cfg.lastPage != kPageKeys[page_]) cfg.lastPage = kPageKeys[page_];
    Chrome(w, h);
}

// the program's log (applog.h): the connection and the pages, as they change
void App::LogTick() {
    if (demo_) return;
    std::string msg;
    const Link l = LinkState(&msg);
    if (l != loggedLink_) {
        static const char* const kNames[] = {"none", "connecting", "connected", "the key is new", "the key changed", "sign-in refused", "unreachable", "error"};
        loggedLink_ = l;
        applog::Line(l >= Link::KeyChanged ? 'E' : 'I', std::string("connection: ") + kNames[(int)l] + (msg.empty() ? "" : ", " + msg));
    }
    if (page_ != loggedPage_) { loggedPage_ = page_; applog::Line('I', std::string("page ") + PageName(page_)); }
}

void App::Chrome(float w, float h) {
    ImGui::SetNextWindowPos(ImVec2(0, 0));
    ImGui::SetNextWindowSize(ImVec2(w, h));
    ImGui::Begin("##root", nullptr, ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove | ImGuiWindowFlags_NoSavedSettings |
                                         ImGuiWindowFlags_NoBringToFrontOnFocus | ImGuiWindowFlags_NoScrollWithMouse);
    ImDrawList* bg = ImGui::GetWindowDrawList();
    Backdrop(bg, ImVec2(0, 0), ImVec2(w, h));
    const float menuW = std::floor(std::clamp(w * 0.21f, 250 * S, 300 * S));
    Menu(0, 0, menuW, h);
    Panel(menuW + 10 * S, 18 * S, w - 22 * S, h - 18 * S);
    Dialogs();
    ImGui::End();
}

void App::Menu(float x0, float y0, float x1, float y1) {
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const Palette& p = Pal();
    const float pad = 22 * S;
    float y = y0 + 20 * S;
    // the SaveMPO logo (SaveMGO's brand: the program's own, not the game's), then the program's name
    if (logoTex_) {
        const float lh = 30 * S, lw = logoW_ * lh / std::max(1.0f, logoH_);
        dl->AddImage(logoTex_, ImVec2(x0 + pad, y), ImVec2(x0 + pad + lw, y + lh));
        Note(dl, ImVec2(x0 + pad, y), ImVec2(x0 + pad + lw, y + lh), "", 0, true);
        ImGui::SetCursorScreenPos(ImVec2(x0 + pad, y));
        if (ImGui::InvisibleButton("##logo", ImVec2(lw, lh))) plat::OpenUrl("https://mgo2pc.com/portal/");
        if (ImGui::IsItemHovered()) SetHelp(T("h_logo_t"), T("h_logo"));
        y += lh + 6 * S;
    }
    FitText(dl, F.page, ImVec2(x0 + pad, y), x1 - x0 - 2 * pad, p.text, T("app_title"), RowSpacing());
    const float tw = SpacedWidth(F.page, F.page->FontSize, T("app_title"), RowSpacing());
    FitText(dl, F.small, ImVec2(x0 + pad + tw + 8 * S, y + F.page->FontSize - F.small->FontSize - 2 * S), x1 - x0 - 2 * pad - tw - 8 * S, p.textDim,
            ProgramVersion(), 0);
    y += F.page->FontSize + 14 * S;
    HostPicker(x0 + pad, y, x1 - 12 * S);
    y += 64 * S;
    // the menu: the launcher's rows (upper case, the theme's bar on the page shown, codec brackets)
    const float rowH = 31 * S;
    for (int i = 0; i < PG_COUNT; ++i) {
        const ImVec2 a(x0 + pad - 10 * S, y), b(x1 - 12 * S, y + rowH - 3 * S);
        ImGui::SetCursorScreenPos(a);
        ImGui::PushID(i);
        const bool click = ImGui::InvisibleButton("##m", ImVec2(b.x - a.x, b.y - a.y));
        const bool hov = ImGui::IsItemHovered();
        ImGui::PopID();
        const bool cur = page_ == i;
        if (cur) {
            dl->AddRectFilled(a, b, p.accent);
            Brackets(dl, ImVec2(a.x - 4 * S, a.y - 3 * S), ImVec2(b.x + 4 * S, b.y + 3 * S), p.frame, 9 * S, 2 * S);
        } else if (hov) dl->AddRectFilled(a, b, p.row);
        dl->AddLine(ImVec2(a.x, b.y + 1 * S), ImVec2(b.x, b.y + 1 * S), Alpha(p.rowLine, 0.6f), 1);
        FitText(dl, F.page, ImVec2(a.x + 10 * S, a.y + (b.y - a.y - F.page->FontSize) * 0.5f), b.x - a.x - 20 * S,
                cur ? p.accentText : hov ? p.text : Mix(p.text, p.textDim, 0.35f), T(kPageKeys[i]), RowSpacing());
        if (click && !cur) { page_ = i; TabSound(); }
        if (hov) SetHelp(T(kPageKeys[i]), T(kPageHelp[i]));
        y += rowH;
    }
    StatusBlock(x0 + pad, std::max(y + 10 * S, y1 - 96 * S), x1 - 12 * S, y1 - 14 * S);
}

void App::HostPicker(float x0, float y, float x1) {
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const Palette& p = Pal();
    FitText(dl, F.small, ImVec2(x0, y), x1 - x0, p.textDim, T("l_host_shown"), RowSpacing());
    y += F.small->FontSize + 4 * S;
    const HostStatus st = Status();
    const ImVec2 a(x0 - 10 * S, y), b(x1, y + 36 * S);
    dl->AddRectFilled(a, b, C(0x000000, 0x90));
    dl->AddRect(a, b, Alpha(p.frame, 0.7f), 0, 0, 1.2f * S);
    if (!Connected() || st.hosts.empty()) {
        FitText(dl, F.row, ImVec2(a.x + 10 * S, a.y + (36 * S - F.row->FontSize) * 0.5f), b.x - a.x - 20 * S, p.textDim,
                !Connected() ? T("s_noconn") : st.agent.empty() ? T("v_not_installed") : st.hostsRead ? T("l_no_host") : T("l_reading_hosts"), RowSpacing());
        return;
    }
    int idx = 0;
    for (size_t i = 0; i < st.hosts.size(); ++i) if (st.hosts[i].id == st.host) idx = (int)i;
    const HostEntry& h = st.hosts[idx];
    GameChip(dl, ImVec2(a.x + 8 * S, a.y + 7 * S), ImVec2(a.x + 58 * S, b.y - 7 * S), h.game, true);
    const ImU32 lc = h.state == "online" ? C(0x2FD04A) : h.state == "starting" ? C(0xF0B83A) : C(0xE03030);
    dl->AddCircleFilled(ImVec2(a.x + 70 * S, (a.y + b.y) * 0.5f), 5 * S, lc);
    FitText(dl, F.row, ImVec2(a.x + 82 * S, a.y + (36 * S - F.row->FontSize) * 0.5f), b.x - a.x - 82 * S - 40 * S, p.text, h.name.c_str(), 0);
    if (st.hosts.size() > 1) {
        for (int dir = -1; dir <= 1; dir += 2) {
            const ImVec2 c(dir < 0 ? b.x - 30 * S : b.x - 12 * S, (a.y + b.y) * 0.5f);
            ImGui::SetCursorScreenPos(ImVec2(c.x - 8 * S, a.y));
            ImGui::PushID(dir);
            const bool click = ImGui::InvisibleButton("##hp", ImVec2(16 * S, b.y - a.y));
            const bool hov = ImGui::IsItemHovered();
            ImGui::PopID();
            Arrow(dl, c.x, c.y, 9 * S, dir, hov ? p.accent : p.text);
            if (hov) SetHelp(T("l_host_shown"), T("h_host_shown"));
            if (click) PickHost(st.hosts[(idx + dir + st.hosts.size()) % st.hosts.size()].id);
        }
    }
}

void App::StatusBlock(float x0, float y0, float x1, float y1) {
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const Palette& p = Pal();
    std::string msg;
    const Link l = LinkState(&msg);
    const ImU32 lc = l == Link::Connected ? C(0x2FD04A) : l == Link::Connecting ? C(0xF0B83A) : l == Link::Idle ? C(0x6A6A6A) : C(0xE03030);
    StatusLight(dl, ImVec2(x0 + 6 * S, y0 + 10 * S), 6 * S, lc, l == Link::Connecting);
    const char* state = l == Link::Connected ? T("s_connected") : l == Link::Connecting ? T("s_connecting") : l == Link::Idle ? T("s_noconn")
                      : l == Link::NeedTrust || l == Link::KeyChanged ? T("s_trust") : l == Link::AuthFailed ? T("s_auth") : T("s_unreachable");
    FitText(dl, F.row, ImVec2(x0 + 20 * S, y0 + 10 * S - F.row->FontSize * 0.5f), x1 - x0 - 20 * S, p.text, state, RowSpacing());
    const std::string name = ServerName();
    FitText(dl, F.small, ImVec2(x0, y0 + 24 * S), x1 - x0, p.textDim, name.empty() ? "-" : name.c_str(), 0);
    if (server_ && server_->IsStub() && (l == Link::Connected || demo_)) {
        const ImVec2 a(x0 - 4 * S, y0 + 44 * S), b(x1, y0 + 68 * S);
        dl->AddRectFilled(a, b, C(0xF0B83A, 0x26));
        dl->AddRect(a, b, C(0xF0B83A, 0xA0), 0, 0, 1);
        FitText(dl, F.small, ImVec2(a.x + 6 * S, a.y + (b.y - a.y - F.small->FontSize) * 0.5f), b.x - a.x - 12 * S, p.warn, T("s_stub"), RowSpacing());
        if (ImGui::IsMouseHoveringRect(a, b)) SetHelp(T("s_stub"), T("h_stub"));
    }
}

void App::Panel(float x0, float y0, float x1, float y1) {
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImVec2 a(x0, y0), b(x1, y1);
    dl->AddRectFilled(ImVec2(a.x + 6 * S, a.y + 6 * S), ImVec2(b.x + 6 * S, b.y + 6 * S), C(0x000000, 0x70));   // a shadow
    WeaponsPattern(dl, a, b);
    const float stripH = 24 * S, helpH = 80 * S;      // (three lines of help)
    const int game = CurGame();
    const std::string strip = std::string(game == GAME_MPO ? "INFRASTRUCTURE" : "INFRASTRUCTURE+") + "   /   " + T("app_title") + "   /   " + T(kPageKeys[page_]);
    const Link l = LinkState();
    StripBar(dl, a, ImVec2(b.x, a.y + stripH), strip.c_str(), l == Link::Connected ? 2 : l == Link::Connecting ? 1 : 0);
    // the page's title, as the games' "Network Settings"
    const float ty = a.y + stripH + 8 * S;
    FitText(dl, F.title, ImVec2(a.x + 20 * S, ty), b.x - a.x - 40 * S, kTitle, T(kPageTitles[page_]), 0);
    const float top = ty + F.title->FontSize + 10 * S, bottom = b.y - helpH;
    // the page
    ImGui::SetCursorScreenPos(ImVec2(a.x + 20 * S, top));
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(0, 0));
    ImGui::BeginChild("##page", ImVec2(b.x - a.x - 32 * S, bottom - top - 8 * S), ImGuiChildFlags_None, ImGuiWindowFlags_NoBackground);
    ImGui::PushItemWidth(-1);
    if (page_ != drawnPage_) { ImGui::SetScrollY(0); drawnPage_ = page_; }     // (a page opens at its top, not where the last one was)
    if ((demo_ || live_) && demoScroll_ != 0) { ImGui::SetScrollY(demoScroll_ < 0 ? ImGui::GetScrollMaxY() : demoScroll_); }
    const float innerW = ImGui::GetContentRegionAvail().x - 10 * S;
    ImGui::BeginGroup();
    ImGui::PushClipRect(ImGui::GetCursorScreenPos(), ImVec2(ImGui::GetCursorScreenPos().x + innerW, 1e6f), true);
    ImGui::PopClipRect();
    ImGui::BeginChild("##inner", ImVec2(innerW, 0), ImGuiChildFlags_AutoResizeY, ImGuiWindowFlags_NoBackground | ImGuiWindowFlags_NoScrollbar);
    switch (page_) {
    case PG_QUICK: PageQuick(); break;
    case PG_DASHBOARD: PageDashboard(); break;
    case PG_HOSTS: PageHosts(); break;
    case PG_PLAYERS: PagePlayers(); break;
    case PG_DOLLS: PageDolls(); break;
    case PG_EDITOR: PageEditor(); break;
    case PG_GAME: PageGame(); break;
    case PG_REPORT: PageReport(); break;
    case PG_LOG: PageLog(); break;
    case PG_ACCOUNT: PageAccount(); break;
    case PG_NETWORK: PageNetwork(); break;
    case PG_SERVER: PageServer(); break;
    case PG_OPTIONS: PageOptions(); break;
    case PG_ABOUT: PageAbout(); break;
    }
    Gap(12);
    ImGui::EndChild();
    ImGui::EndGroup();
    ImGui::PopItemWidth();
    ImGui::EndChild();
    ImGui::PopStyleVar();
    // the help strip: the row under the pointer, as the games' help line
    const ImVec2 ha(a.x, bottom), hb(b.x, b.y);
    dl->AddRectFilled(ha, hb, kHelpBand);
    dl->AddRectFilled(ha, ImVec2(hb.x, ha.y + 2 * S), C(0xFFFFFF, 0x50));
    std::string ht = HelpTitle(), hx = HelpText();
    if (ht.empty() && hx.empty()) { ht = T(kPageKeys[page_]); hx = T(kPageHelp[page_]); }
    float hy = ha.y + 8 * S;
    if (!ht.empty()) { FitText(dl, F.small, ImVec2(ha.x + 20 * S, hy), hb.x - ha.x - 40 * S, kWhite, Upper(ht).c_str(), RowSpacing()); hy += F.small->FontSize + 3 * S; }
    dl->PushClipRect(ha, hb, true);
    // a long help text is drawn smaller, never cut
    const float helpW = hb.x - ha.x - 40 * S, helpRoom = hb.y - hy - 3 * S;
    float hs = F.body->FontSize;
    while (hs > F.body->FontSize * 0.7f && F.body->CalcTextSizeA(hs, FLT_MAX, helpW, hx.c_str()).y > helpRoom) hs -= 0.5f * S;
    Wrapped(dl, F.body, ImVec2(ha.x + 20 * S, hy), helpW, kWhite, hx.c_str(), hs);
    dl->PopClipRect();
    // a message for a few seconds, over the strip
    const double age = ImGui::GetTime() - toastAt_;
    // over the page (its rows and buttons are a child window, drawn after this one); a long message on several lines, and longer
    const double shown = ToastSeconds();
    if (!toast_.empty() && age < shown) {
        ImDrawList* fl = ImGui::GetForegroundDrawList();
        const float alpha = (float)std::min(1.0, (shown - age) * 2.0), w = b.x - a.x - 64 * S;
        const bool oneLine = F.row->CalcTextSizeA(F.row->FontSize, FLT_MAX, 0, toast_.c_str()).x <= w;
        const float h = oneLine ? 32 * S : F.body->CalcTextSizeA(F.body->FontSize, FLT_MAX, w, toast_.c_str()).y + 14 * S;
        const ImVec2 ta(a.x + 20 * S, bottom - 8 * S - h), tb(b.x - 20 * S, bottom - 8 * S);
        fl->AddRectFilled(ta, tb, Alpha(toastErr_ ? kCursor : C(0x2E6B2E), alpha * 0.95f));
        if (oneLine) FitText(fl, F.row, ImVec2(ta.x + 12 * S, ta.y + (h - F.row->FontSize) * 0.5f), w, Alpha(kWhite, alpha), toast_.c_str(), 0);
        else fl->AddText(F.body, F.body->FontSize, ImVec2(ta.x + 12 * S, ta.y + 7 * S), Alpha(kWhite, alpha), toast_.c_str(), nullptr, w);
    }
}

// ---- pages' shared pieces ---------------------------------------------------------------------------------------------------------------
void App::NotConnected() {
    Section(T("l_noconn"));
    Para(T("p_noconn"));
    Gap(6);
    if (Button("goquick", T("m_quick"), T("m_quick"), T("mh_quick"))) { page_ = PG_QUICK; }
    SameLineFit(ButtonWidth(T("m_server")));
    if (Button("goserver", T("m_server"), T("m_server"), T("mh_server"))) { page_ = PG_SERVER; }
}

bool App::NeedServer() {
    if (!Connected()) { NotConnected(); return true; }
    const HostStatus st = Status();
    if (st.agent.empty()) {                          // connected, and nothing of ours is there yet
        Section(T("l_no_server_program"));
        Para(T("p_no_server_program"));
        Gap(6);
        if (Button("goquick", T("m_quick"), T("m_quick"), T("mh_quick"))) { page_ = PG_QUICK; }
        SameLineFit(ButtonWidth(T("m_server")));
        if (Button("goserver", T("m_server"), T("m_server"), T("mh_server"))) { page_ = PG_SERVER; }
        return true;
    }
    if (!st.hostsRead) { Section(T("l_reading_hosts")); Para(T("p_reading_hosts")); return true; }
    return false;
}

bool App::NeedHost() {
    if (NeedServer()) return true;
    if (!CurHost()) {
        Section(T("l_no_host"));
        Para(T("p_no_host"));
        Gap(6);
        if (Button("gohosts", T("b_addhost"), T("b_addhost"), T("h_addhost"))) { page_ = PG_HOSTS; addHostOpen_ = true; }
        return true;
    }
    return false;
}

void App::StubNote() {
    if (server_ && server_->IsStub()) Para(T("p_stub_page"), kWarnInk);
}

// ---- dialogs ---------------------------------------------------------------------------------------------------------------------------------
void App::Dialogs() {
    // the server's key, the first time (or changed): the one question asked; never trusted without the owner
    const Link l = LinkState();
    if ((l == Link::NeedTrust || l == Link::KeyChanged || demoDialog_ == DEMO_TRUST) && !trustShown_) { OpenConfirm("##trust"); trustShown_ = true; }
    if (trustShown_) {
        const std::string fp = demo_ ? "SHA256:2Fq8kOe0rN5u+3xJgQx9b0QeV4Q0d1o8P7tYQw1vR3A" : server_ ? server_->pendingFingerprint() : "";
        const bool changed = l == Link::KeyChanged;
        const int r = Confirm("##trust", changed ? T("d_keychanged_t") : T("d_trust_t"), TF(changed ? "d_keychanged" : "d_trust", fp.c_str()), T("b_trust"), T("b_cancel"));
        if (r >= 0 && !demo_) TrustAnswer(r == 1);
        if (r >= 0) trustShown_ = false;
    }
    if (askOpen_) { OpenConfirm("##ask"); askOpen_ = false; }
    const int r = Confirm("##ask", T("d_confirm_t"), askText_, T("b_yes"), T("b_no"));
    if (r == 1 || r == 0) { auto f = r == 1 ? askYes_ : askNo_; askYes_ = askNo_ = nullptr; if (f) f(); }
}

// ---- the made-up server's pages (gui.cpp's screenshots and layout check) ------------------------------------------------------------------
const char* App::DemoName(int page) {
    static const char* const kNames[DEMO_COUNT] = {"quick_setup", "dashboard", "hosts", "players", "dolls", "doll_editor", "create_game", "game_report", "log",
                                                   "host_account", "network", "server", "options", "about",
                                                   "dlg_trust", "dlg_confirm", "hosts_add", "quick_setup_running", "quick_setup_done", "quick_setup_failed",
                                                   "options_extracting", "log_problem_report", "players_menu", "dashboard_mpo", "dolls_mpo", "create_game_mpo",
                                                   "dolls_team_select", "create_game_detailed", "create_game_basic", "create_game_weapons", "dashboard_server_old", "quick_setup_new_password", "server_maps", "server_check", "server_whole",
                                                   "doll_editor_unit", "doll_editor_characters", "doll_editor_equipment", "doll_editor_mpo", "dolls_put_out"};
    return page >= 0 && page < DEMO_COUNT ? kNames[page] : "?";
}

void App::SetDemoPage(int p) {
    demoDialog_ = 0;
    newPwWanted_ = false;
    demoScroll_ = 0;
    trustShown_ = false;
    askOpen_ = false;
    toast_.clear();
    menuPlayer_.clear();
    hostMenuFor_ = 0;
    reportOpen_.clear();
    logView_ = 0;
    qs_ = QuickRun();
    if (ImGui::GetCurrentContext()) { ImGui::GetCurrentContext()->OpenPopupStack.resize(0); ImGui::ClearActiveID(); }
    const int mpoHost = 3, plusHost = 1;
    SelectHost(DemoMpoOnly(p) || demoGame_ == GAME_MPO ? mpoHost : plusHost);
    gsLoaded_ = false; dollsLoaded_ = false; eventsLoaded_ = false; aLoaded_ = false; netLoaded_ = false; reportsLoaded_ = false;
    gameTab_ = 3;
    if (!edLoaded_) EditorLoad();
    EditorSelect(0);
    MapsDemo(p == DEMO_SERVER_MAPS);
    checkOpen_ = false;
    rebootAt_ = 0;
    sysinfo_ = everyHost_ = Json();
    everyAt_ = -100;
    if (p < PG_COUNT) { page_ = p; if (p == PG_GAME) gameTab_ = 1; return; }
    switch (p) {
    case DEMO_TRUST: page_ = PG_SERVER; demoDialog_ = DEMO_TRUST; break;
    case DEMO_CONFIRM: page_ = PG_DASHBOARD; Ask(T("q_restart_game"), [] {}); break;
    case DEMO_ADDHOST: page_ = PG_HOSTS; hostMenuFor_ = plusHost; demoScroll_ = -1; break;
    case DEMO_QS_RUN: case DEMO_QS_DONE: case DEMO_QS_FAIL: case DEMO_QS_NEWPW: page_ = PG_QUICK; QuickDemo(p); break;
    case DEMO_OPTIONS_EXTRACT: page_ = PG_OPTIONS; demoDialog_ = DEMO_OPTIONS_EXTRACT; break;
    case DEMO_REPORT_OPEN: page_ = PG_LOG; logView_ = 1; break;
    case DEMO_PLAYER_MENU: page_ = PG_PLAYERS; menuPlayer_ = "PLAYER_FR"; break;
    case DEMO_MPO_DASHBOARD: page_ = PG_DASHBOARD; break;
    case DEMO_MPO_DOLLS: page_ = PG_DOLLS; break;
    case DEMO_MPO_GAME: page_ = PG_GAME; gameTab_ = 3; break;
    case DEMO_DOLLS_TEAM: page_ = PG_DOLLS; demoScroll_ = -1; unitSlot_ = 0; LoadUnit(2); break;
    case DEMO_GAME_DETAILED: page_ = PG_GAME; gameTab_ = 2; break;
    case DEMO_GAME_BASIC: page_ = PG_GAME; gameTab_ = 0; break;
    case DEMO_GAME_WEAPONS: page_ = PG_GAME; gameTab_ = 4; break;
    case DEMO_SERVER_OLD: page_ = PG_DASHBOARD; demoDialog_ = DEMO_SERVER_OLD; break;
    case DEMO_SERVER_MAPS: page_ = PG_SERVER; demoScroll_ = 560 * ui::S; break;
    case DEMO_SERVER_END: page_ = PG_SERVER; demoScroll_ = -1; break;
    case DEMO_SERVER_CHECK:
        page_ = PG_SERVER; checkOpen_ = true; demoScroll_ = 330 * ui::S;
        if (server_) server_->Call("sysinfo", Json::Object(), [this](bool ok, const Json& a, const std::string&) { if (ok) sysinfo_ = a; });
        break;
    case DEMO_EDITOR_UNIT: page_ = PG_EDITOR; demoScroll_ = 430 * ui::S; break;
    case DEMO_EDITOR_FACES: page_ = PG_EDITOR; edPick_ = 1; demoScroll_ = 860 * ui::S; break;
    case DEMO_EDITOR_SLOTS: page_ = PG_EDITOR; edSlot_ = 1; demoScroll_ = -1; break;
    case DEMO_EDITOR_MPO: page_ = PG_EDITOR; EditorSelect(1); demoScroll_ = 430 * ui::S; break;
    case DEMO_DOLLS_OUT: page_ = PG_DOLLS; demoDialog_ = DEMO_DOLLS_OUT; demoScroll_ = -1; break;
    }
}

ImVec2 App::DemoMouse(int p) const {
    // fractions of the window: a row of the page, so the picture shows the red cursor and the row's help
    switch (p) {
    case PG_DASHBOARD: case DEMO_MPO_DASHBOARD: return ImVec2(0.62f, 0.37f);
    case PG_DOLLS: case DEMO_MPO_DOLLS: return ImVec2(0.70f, 0.42f);
    case DEMO_DOLLS_TEAM: return ImVec2(0.70f, 0.20f);
    case PG_GAME: return ImVec2(0.70f, 0.47f);
    case DEMO_MPO_GAME: case DEMO_GAME_DETAILED: case DEMO_GAME_BASIC: case DEMO_GAME_WEAPONS: return ImVec2(0.70f, 0.33f);
    case PG_NETWORK: return ImVec2(0.65f, 0.36f);
    case PG_OPTIONS: return ImVec2(0.65f, 0.21f);
    case PG_SERVER: return ImVec2(0.65f, 0.47f);
    case PG_HOSTS: return ImVec2(0.62f, 0.30f);
    default: return ImVec2(-1, -1);
    }
}
