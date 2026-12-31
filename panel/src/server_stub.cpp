// STUB SERVER: a made-up server kept in the program's memory, for the screenshots and the layout check only (--shots,
// --selftest: every page drawn with plausible data, no network). The real server is SshServer (remote.cpp), whose
// commands go to the server's agent (the project's notes); this file answers the same commands in the same shapes.
#include "server_api.h"
#include "assets.h"
#include "dollprofile.h"
#include "platform.h"
#include "rules.h"
#include <algorithm>
#include <cmath>
#include <deque>
#include <map>
#include <mutex>

namespace {

struct DollsSet {                  // a host's dolls (DOLLS page)
    int count = 3, level = 5, team = 0;   // team: 0 auto, 1 red, 2 blue
    bool autoLevel = true;
    int autoMin = 1, autoMax = 10;
    std::vector<std::string> names;    // kDollsMax names, SAVEMGO_BOT_1... by default; a rename applies at once
    int levels[kDollsMax] = {0, 0, 7, 0, 3, 0};   // each doll's level: 0 AUTO, 1 to 10
    int profiles[kDollsMax] = {4, 4, 3, 4, 2, 4}, seeds[kDollsMax] = {1, 2, 3, 4, 5, 6};
    bool seatForPlayer = true;
    int rankedFloor = kRankedFloorDefault;   // a ranked room's lowest level (AUTO forced there)
    bool hostNotices = true;           // the host bot's WAITING FOR PLAYER / RESETTING notices
    DollsSet() { for (int i = 0; i < kDollsMax; ++i) names.push_back(DefaultDollName(i)); }
};

struct StubHost {
    HostEntry e;
    GameSettings gs, running;      // saved, and what the game running plays
    DollsSet dolls;
    std::map<int, Json> profiles;  // the doll editor's profile of a slot (1 to 6); none: a generated unit
    std::string password;
    std::vector<PlayerEntry> real; // made-up real players
    uint64_t startedAt = 0;        // TickMs of the last start (0: stopped)
    int version = 1;               // the settings' version (settings-set --base)
    std::deque<std::string> log;
    std::vector<Json> events;
};

class StubServer : public ServerApi {
public:
    explicit StubServer(bool connected) { if (connected) link_ = Link::Connected; Seed(); }
    bool IsStub() const override { return true; }
    bool HasSsh() const override { return false; }
    void Start(const SshConfig&) override { link_ = Link::Connected; running_ = true; }
    void Stop() override { link_ = Link::Idle; running_ = false; }
    bool Running() const override { return running_; }
    Link link(std::string* msg) const override { if (msg) msg->clear(); return link_; }
    std::string pendingFingerprint() const override { return {}; }
    HostStatus status() const override;
    void SetHost(int id) override { std::lock_guard<std::mutex> g(mu_); if (Find(id)) host_ = id; }
    int Host() const override { return host_; }
    void Call(const std::string& cmd, const Json& args, Done done) override;
    void Install(bool update) override;
    void CancelInstall() override { std::lock_guard<std::mutex> g(mu_); if (inst_.running) { inst_.running = false; inst_.done = true; inst_.ok = false; inst_.error = "@i_cancelled"; } }
    InstallProgress install() const override;
    std::vector<Json> TakeEvents() override { std::lock_guard<std::mutex> g(mu_); std::vector<Json> v; v.swap(pendingEvents_); return v; }
    void Pump() override;

    // the made-up host of the screenshots
    void Showcase();
    void SetFacts(const std::string& os, const std::string& arch, const std::string& fw, int cores, int memMb) {
        std::lock_guard<std::mutex> g(mu_);
        facts_os = os; facts_arch = arch; facts_fw = fw; facts_cores = cores; facts_mem = memMb;
    }
    bool installed_ = false;
    std::string facts_os = "Ubuntu 24.04.1 LTS", facts_arch = "x86_64", facts_fw = "ufw";
    int facts_cores = 2, facts_mem = 3820;

private:
    StubHost* Find(int id) { for (auto& h : hosts_) if (h.e.id == id) return &h; return nullptr; }
    const StubHost* Find(int id) const { for (auto& h : hosts_) if (h.e.id == id) return &h; return nullptr; }
    void Seed();
    void Log(StubHost& h, const std::string& line);
    void Event(StubHost& h, const Json& e);
    Json DollsJson(const StubHost& h) const;
    std::vector<PlayerEntry> Players(const StubHost& h) const;
    std::string State(const StubHost& h) const;

    mutable std::mutex mu_;
    Link link_ = Link::Idle;
    bool running_ = false;
    std::vector<StubHost> hosts_;
    std::vector<std::string> saves_{"ULUS10290"};      // the discs with a save (the host's template)
    int host_ = 1;
    std::vector<std::string> black_, white_;
    bool whiteOnly_ = false;
    bool listsAuto_ = false;                    // as today's agent: both lists are open on MPO+ US only
    bool ListsOk() const;
    std::string schedule_ = "off";
    int members_ = 0;
    Json every_ = Json::Object();            // the switches of every host
    std::string boot_ = "a1b2c3d4";
    uint64_t mapsSince_ = 0;                 // the custom maps: the download begun, the owner's own sent, and in play
    bool mapsSent_ = false, mapsOwn_ = false;
    Json network_ = Json::Object();
    struct Pending { Done done; bool ok; Json answer; std::string error; };
    std::deque<Pending> results_;
    InstallProgress inst_;
    uint64_t instAt_ = 0;
    std::vector<Json> pendingEvents_;
    std::vector<Json> reports_;
};

long long Now() { return plat::NowMs(); }

// the example server's disc: the one whose pictures the program shows, else the US one; the catalogue of its region
static std::string StubDisc(int game) {
    const std::string disc = assets::Get().Assets(game).discId;
    return !disc.empty() ? disc : game == GAME_MPO ? "ULUS10202" : "ULUS10290";
}

bool StubServer::ListsOk() const { const StubHost* h = Find(host_); return h && StubDisc(h->e.game) == "ULUS10290"; }
static const Json& StubCatalogue(int game) {
    const std::string d = StubDisc(game);
    return doll::BuiltinCatalogue(game, d.rfind("ULES", 0) == 0 ? "EU" : d.rfind("ULJM", 0) == 0 ? "JP" : "US");
}

void StubServer::Seed() {
    // SaveMGO's own servers, as the game program's preset names them (the project's notes)
    Json sv = Json::Object();
    sv.Set("gate", std::string("mpo.savemgo.com")).Set("gate_port", 5731).Set("stun", std::string("stun.mgo2pc.com")).Set("stun_port", 3478)
        .Set("web", std::string("mpo.savemgo.com")).Set("web_port", 80);
    network_ = sv;
    network_.Set("custom", false).Set("hold_slow", true).Set("savemgo", sv);
}

void StubServer::Showcase() {
    std::lock_guard<std::mutex> g(mu_);
    installed_ = true;
    hosts_.clear();
    const char* names[3] = {"EU PLUS TDM 1", "EU PLUS CAPTURE", "EU MPO CLASSIC"};
    const int games[3] = {GAME_PLUS, GAME_PLUS, GAME_MPO};
    const char* accounts[3] = {"EXAMPLEHOST1", "EXAMPLEHOST2", "EXAMPLEHOST3"};
    for (int i = 0; i < 3; ++i) {
        StubHost h;
        h.e.id = i + 1;
        h.e.game = games[i];
        h.e.port = 5730 + i;
        h.e.account = accounts[i];
        h.e.name = names[i];
        h.e.enabled = true;
        h.gs.game = games[i];
        h.gs.name = names[i];
        if (i == 0) { h.gs.rotation = {{1, 1}, {1, 0x13}, {3, 5}, {1, 0x14}, {3, 17}, {1, 0x20}}; ApplyPreset(h.gs, 2); }   // REAL BATTLE: ranked
        if (i == 1) h.gs.rotation = {{2, 2}, {3, 0x21}, {3, 0x22}, {2, 14}};
        if (i == 2) { h.gs.rotation = {{1, 1}, {3, 4}, {0, 7}, {1, 8}}; h.gs.Set("mode", 1); }
        h.running = h.gs;
        h.dolls.count = i == 2 ? 2 : 3;
        h.dolls.level = i == 1 ? 7 : 5;
        if (i == 0) { h.dolls.names[1] = "FOXHOUND_BOT"; h.dolls.names[2] = "OCELOT"; }   // renamed (DOLLS page; OCELOT: the no-BOT warning)
        h.startedAt = plat::TickMs() - (uint64_t)(1000 * (3600 + 600 * i));
        hosts_.push_back(h);
    }
    // real players (made-up names) in the first two games
    auto add = [](StubHost& h, const char* n, int team, int ping, int k, int d, int left) {
        PlayerEntry p; p.slot = (int)h.real.size() + 1; p.name = n; p.team = team; p.ping = ping; p.kills = k; p.deaths = d;
        p.points = k * 10 - d * 2; p.soldiersLeft = left; h.real.push_back(p);
    };
    add(hosts_[0], "PLAYER_FR", 0, 38, 14, 6, 3);
    add(hosts_[0], "GENE_EU", 1, 54, 9, 10, 2);
    add(hosts_[1], "URSULA_IT", 1, 61, 4, 3, 4);
    // the log and the Game Report of the first host
    StubHost& h = hosts_[0];
    const long long t0 = Now() - 9 * 60 * 1000;
    const char* lines[] = {"@lg_start|build 1.00", "@lg_login|EXAMPLEHOST1", "@lg_lobby|EUROPE 1", "@lg_created|EU PLUS TDM 1", "@lg_round|TEAM DEATHMATCH|COMM BASE",
                           "@lg_doll_join|SAVEMGO_BOT_1", "@lg_doll_join|SAVEMGO_BOT_2", "@lg_doll_join|SAVEMGO_BOT_3", "@lg_join|PLAYER_FR", "@lg_doll_leave|SAVEMGO_BOT_3",
                           "@lg_join|GENE_EU", "@lg_level|SAVEMGO_BOT_1|5|6.4", "@lg_doll_rename|SAVEMGO_BOT_2|FOXHOUND_BOT"};
    for (size_t i = 0; i < sizeof lines / sizeof *lines; ++i) {
        char ts[32];
        const long long t = t0 + (long long)i * 41000;
        snprintf(ts, sizeof ts, "%lld", t);
        h.log.push_back(std::string(ts) + "\t" + lines[i]);
    }
    const char* evs[][4] = {{"join", "PLAYER_FR", "", "0"}, {"team", "PLAYER_FR", "RED", "0"}, {"kill", "PLAYER_FR", "SAVEMGO_BOT_1", "MK22"},
                            {"kill", "SAVEMGO_BOT_2", "PLAYER_FR", "M16A1"}, {"join", "GENE_EU", "", "0"}, {"team", "GENE_EU", "BLUE", "0"},
                            {"headshot", "GENE_EU", "SAVEMGO_BOT_2", "SVD"}, {"soldier", "PLAYER_FR", "2", "0"}, {"kill", "PLAYER_FR", "GENE_EU", "AK-47"},
                            {"fulton", "GENE_EU", "1", "0"}, {"round_end", "RED", "2", "1"}, {"report", "PLAYER_FR", "TEAM DEATHMATCH", "sent"},
                            {"report", "GENE_EU", "TEAM DEATHMATCH", "sent"}, {"report", "SAVEMGO_BOT_1", "TEAM DEATHMATCH", "kept"},
                            {"report", "SAVEMGO_BOT_2", "TEAM DEATHMATCH", "kept"}};
    for (size_t i = 0; i < sizeof evs / sizeof *evs; ++i) {
        Json e = Json::Object();
        e.Set("t", (double)(t0 + 300000 + (long long)i * 23000)).Set("type", std::string(evs[i][0])).Set("a", std::string(evs[i][1])).Set("b", std::string(evs[i][2]))
            .Set("c", std::string(evs[i][3]));
        h.events.push_back(e);
    }
    black_ = {"CHEATER_99"};
    white_ = {};
    schedule_ = "8";
    Json r = Json::Object();
    r.Set("name", std::string("2026-12-14T03-12-40_hung")).Set("host", 2).Set("reason", std::string("hung")).Set("t", (double)(Now() - 5 * 3600 * 1000))
        .Set("size", 18432).Set("what", std::string("@rp_what_hung"));
    reports_.push_back(r);
    Json r2 = Json::Object();
    r2.Set("name", std::string("2026-12-12T21-40-02_lost")).Set("host", 1).Set("reason", std::string("lost")).Set("t", (double)(Now() - 50 * 3600 * 1000))
        .Set("size", 9216).Set("what", std::string("@rp_what_lost"));
    reports_.push_back(r2);
}

std::string StubServer::State(const StubHost& h) const {
    if (!h.e.enabled || !h.startedAt) return "offline";
    return plat::TickMs() - h.startedAt < 4000 ? "starting" : "online";
}

std::vector<PlayerEntry> StubServer::Players(const StubHost& h) const {
    std::vector<PlayerEntry> v;
    if (State(h) != "online") return v;
    PlayerEntry host;
    host.slot = 0; host.name = h.e.account; host.host = true; host.ping = 0;
    v.push_back(host);
    for (const auto& p : h.real) v.push_back(p);
    // the dolls fill the empty seats, one seat kept for a real player (DOLLS page). In a ranked room (REAL COMBAT,
    // mode 0) they play too, at the automatic level never below the host's floor
    const int maxP = h.running.Get("max_players");
    const int room = std::max(0, maxP - (int)h.real.size() - (h.dolls.seatForPlayer ? 1 : 0));   // HOST-ONLY: the host takes no seat
    const int n = std::min(h.dolls.count, room);
    const bool ranked = h.running.Get("mode") == 0;
    const bool autoOn = ranked || h.dolls.autoLevel;
    const float lo = (float)(ranked ? std::max(h.dolls.autoMin, h.dolls.rankedFloor) : h.dolls.autoMin);
    const float hi = (float)std::max((int)lo, h.dolls.autoMax);
    for (int i = 0; i < n; ++i) {
        PlayerEntry d;
        d.slot = (int)v.size();
        d.name = h.dolls.names[i % kDollsMax];
        d.doll = true;
        d.dollSlot = i + 1;
        d.team = h.dolls.team == 1 ? 0 : h.dolls.team == 2 ? 1 : (i + (int)h.real.size()) % 2;
        d.ping = 0;
        d.kills = (int)((i * 7 + h.e.id * 3) % 9);
        d.deaths = (int)((i * 5 + h.e.id) % 8);
        d.points = d.kills * 10 - d.deaths * 2;
        d.level = autoOn ? std::clamp((float)h.dolls.level + 1.4f - 0.9f * i, lo, hi) : (float)h.dolls.level;
        d.soldiersLeft = 4 - (i % 3);
        v.push_back(d);
    }
    return v;
}

HostStatus StubServer::status() const {
    std::lock_guard<std::mutex> g(mu_);
    HostStatus s;
    if (link_ != Link::Connected) return s;
    s.valid = s.hostsRead = true;
    s.agent = installed_ ? "stub build 1.00" : "";
    s.host = host_;
    s.os = facts_os; s.arch = facts_arch; s.firewall = facts_fw;
    s.cores = facts_cores; s.memTotalMb = facts_mem;
    s.bootId = boot_;
    s.budget = Json::Object().Set("cores", facts_cores).Set("plan", 4 * facts_cores).Set("mem_max", 36).Set("owner", members_).Set("members", 7).Set("members_max", members_ ? members_ : 4 * facts_cores);
    int dollsAll = 0;
    for (const auto& h : hosts_) {
        HostEntry e = h.e;
        e.state = State(h);
        const auto ps = Players(h);
        e.players = 0;
        e.dolls = 0;
        for (const auto& p : ps) { if (p.doll) ++e.dolls; else if (!p.host) ++e.players; }
        e.maxPlayers = h.running.Get("max_players");
        e.name = h.running.name;
        e.reports24h = 0;
        for (const auto& r : reports_) if (r["host"].Int() == h.e.id && Now() - (long long)r["t"].Dbl() < 24LL * 3600 * 1000) ++e.reports24h;
        dollsAll += e.dolls;
        s.hosts.push_back(e);
    }
    const double t = plat::TickMs() / 1000.0;
    s.cpu = hosts_.empty() ? 1.5 : std::min(95.0, 8.0 + 14.0 * hosts_.size() + 3.0 * dollsAll + 4.0 * std::sin(t / 7.0));
    s.memAvailMb = std::max(200, facts_mem - 420 - 310 * (int)hosts_.size());
    s.diskFreeGb = 31.4;
    s.uptimeS = 3 * 86400 + 4 * 3600;
    s.load = {s.cpu / 50.0, s.cpu / 55.0, s.cpu / 60.0};
    s.schedule = schedule_;
    s.black = black_;
    s.white = white_;
    s.whiteOnly = whiteOnly_;
    s.listsOk = s.whiteOk = ListsOk();
    s.listsAuto = listsAuto_;
    if (const StubHost* h = Find(host_)) {
        s.kickOk = StubDisc(h->e.game) == "ULUS10290";
        s.kickWhy = s.kickOk ? "" : h->e.game == GAME_MPO ? "@kick_off_mpo" : "@kick_off_disc|" + StubDisc(h->e.game);
        s.state = State(*h);
        s.reason = s.state == "offline" ? (h->e.enabled ? "@st_stopped" : "@st_disabled") : "";
        s.room = h->running.name;
        s.locked = !h->running.password.empty();
        s.lobby = "EUROPE 1";
        s.maxPlayers = h->running.Get("max_players");
        s.ranked = h->running.Get("mode") == 0;
        if (s.state == "online") {
            const int age = (int)((plat::TickMs() - h->startedAt) / 1000);
            s.gameAgeS = age;
            const auto& rot = h->running.rotation;
            const int idx = rot.empty() ? 0 : (age / 600) % (int)rot.size();
            if (!rot.empty()) { s.rule = rot[idx].first; s.map = rot[idx].second; }
            s.round = 1 + (age / 200) % 3;
            s.rounds = 3;
            s.timeLeftS = 600 - age % 600;
            s.players = Players(*h);
        }
    }
    return s;
}

void StubServer::Log(StubHost& h, const std::string& line) {
    h.log.push_back(std::to_string(Now()) + "\t" + line);
    while (h.log.size() > 2000) h.log.pop_front();
}

void StubServer::Event(StubHost& h, const Json& e) {
    h.events.push_back(e);
    if (h.e.id == host_) pendingEvents_.push_back(e);
}

Json StubServer::DollsJson(const StubHost& h) const {
    Json j = Json::Object();
    j.Set("count", h.dolls.count).Set("level", h.dolls.level).Set("team", h.dolls.team).Set("auto", h.dolls.autoLevel).Set("auto_min", h.dolls.autoMin)
        .Set("auto_max", h.dolls.autoMax).Set("seat_for_player", h.dolls.seatForPlayer).Set("host_notices", h.dolls.hostNotices)
        .Set("ranked", h.running.Get("mode") == 0).Set("ranked_floor", h.dolls.rankedFloor)
        .Set("most", h.running.Get("max_players")).Set("game", h.e.game == GAME_MPO ? std::string("mpo") : std::string("plus"));
    Json names = Json::Array(), slots = Json::Array();
    for (const auto& n : h.dolls.names) names.Push(Json::Of(n));
    j.Set("names", names);
    const bool plus = h.e.game == GAME_PLUS;
    for (int i = 0; i < kDollsMax; ++i) {
        Json u = Json::Object();
        if (plus) u.Set("profile", std::string(UnitProfileId(h.dolls.profiles[i])));
        else u.Set("profile", std::string("owner"));
        static const int kLife[kUnitProfiles] = {160, 220, 300, 380, 400};
        static const char* const kBest[kUnitProfiles] = {"A", "S", "S3", "S2", "S2"};
        u.Set("seed", h.dolls.seeds[i]).Set("count", 4).Set("life_max", plus ? kLife[h.dolls.profiles[i]] : 210)
            .Set("grade_max", std::string(plus ? kBest[h.dolls.profiles[i]] : "S"));
        Json sl = Json::Object();
        sl.Set("slot", i + 1).Set("name", h.dolls.names[i]).Set("enabled", i < h.dolls.count).Set("auto", h.dolls.levels[i] == 0)
            .Set("level", h.dolls.levels[i] ? h.dolls.levels[i] : h.dolls.level).Set("unit", u);
        const auto own = h.profiles.find(i + 1);
        sl.Set("profile", own == h.profiles.end() ? Json() : own->second);
        slots.Push(sl);
    }
    j.Set("slots", slots).Set("waiting_code", std::string(""));
    Json live = Json::Array();
    for (const auto& p : Players(h))
        if (p.doll) live.Push(Json::Object().Set("slot", p.dollSlot).Set("name", p.name).Set("state", std::string("in_room")).Set("team", p.team).Set("level", (double)p.level)
                                  .Set("kills", p.kills).Set("deaths", p.deaths).Set("soldiers_left", p.soldiersLeft));
    j.Set("live", live);
    return j;
}

void StubServer::Call(const std::string& cmd, const Json& a, Done done) {
    std::lock_guard<std::mutex> g(mu_);
    Pending r{done, true, Json::Object(), ""};
    const int id = a["host"].Int(host_);
    StubHost* h = Find(id);
    auto fail = [&](const std::string& e) { r.ok = false; r.error = e; };
    if (link_ != Link::Connected) fail("@e_notconnected");
    else if (cmd == "hosts") {
        // (status() carries them)
    } else if (cmd == "host-add") {
        if (!installed_) fail("@e_notinstalled");
        else if (hosts_.size() >= 6) fail("@e_toomanyhosts");
        else {
            StubHost n;
            int nid = 1;
            while (Find(nid)) ++nid;
            int port = a["port"].Int(0);
            if (!port) { port = 5730; for (bool used = true; used;) { used = false; for (auto& x : hosts_) if (x.e.port == port) { used = true; ++port; } } }
            n.e.id = nid;
            n.e.game = a["game"].Text() == "mpo" ? GAME_MPO : GAME_PLUS;
            n.e.port = port;
            n.e.account = a["account"].Text();
            n.e.enabled = true;
            n.gs.game = n.e.game;
            if (a["settings"].kind == Json::Obj) n.gs.FromJson(a["settings"]);
            n.gs.game = n.e.game;
            n.gs.FromJson(n.gs.ToJson(true));          // (maps of the other game left out)
            n.running = n.gs;
            n.startedAt = plat::TickMs();
            Log(n, "@lg_start|build 1.00");
            if (!n.e.account.empty()) Log(n, "@lg_login|" + n.e.account);
            hosts_.push_back(n);
            r.answer.Set("host", nid).Set("port", port).Set("firewall", facts_fw);
        }
    } else if (!h && cmd != "network-get" && cmd != "network-set" && cmd != "list-add" && cmd != "list-remove" && cmd != "white-only" && cmd != "schedule-set" && cmd != "members-max" && cmd.compare(0, 4, "maps") != 0 &&
               cmd.compare(0, 7, "server-") != 0 && cmd != "sysinfo" && cmd != "uninstall" &&
               cmd != "reports" && cmd != "report") {
        fail("@e_nohost");
    } else if (cmd == "host-remove") {
        hosts_.erase(std::remove_if(hosts_.begin(), hosts_.end(), [&](const StubHost& x) { return x.e.id == id; }), hosts_.end());
        if (host_ == id) host_ = hosts_.empty() ? 1 : hosts_[0].e.id;
    } else if (cmd == "host-start") {
        h->e.enabled = true; h->startedAt = plat::TickMs(); h->running = h->gs; Log(*h, "@lg_start|build 1.00");
    } else if (cmd == "host-stop") {
        h->e.enabled = false; h->startedAt = 0; Log(*h, "@lg_stop");
    } else if (cmd == "host-restart") {
        h->e.enabled = true; h->startedAt = plat::TickMs(); h->running = h->gs; Log(*h, "@lg_restart");
        Event(*h, Json::Object().Set("t", (double)Now()).Set("type", std::string("restart")));
    } else if (cmd == "account-get") {
        r.answer.Set("account", h->e.account).Set("password_set", !h->password.empty());
    } else if (cmd == "account-set") {
        const std::string acc = a["account"].Text();
        if (acc.empty() || acc.size() > 16) fail("@e_account");
        else { h->e.account = acc; if (a["password"].kind == Json::Str) h->password = a["password"].Text(); Log(*h, "@lg_login|" + acc); }
    } else if (cmd == "settings-get") {
        r.answer.Set("settings", h->gs.ToJson(false)).Set("password_set", !h->gs.password.empty()).Set("version", std::to_string(h->version))
            .Set("running_same", h->gs == h->running);
    } else if (cmd == "settings-set") {
        if (a["base"].kind == Json::Str && a["base"].Text() != std::to_string(h->version) && !a["force"].Truthy()) fail("@e_changed_elsewhere");
        else {
            GameSettings n;
            n.FromJson(a["settings"]);
            n.game = h->e.game;
            if (a["settings"]["password"].kind != Json::Str) n.password = h->gs.password;
            h->gs = n;
            ++h->version;
            if (a["restart"].Truthy()) { h->running = h->gs; h->startedAt = plat::TickMs(); h->e.enabled = true; Log(*h, "@lg_restart"); }
            r.answer.Set("version", std::to_string(h->version));
        }
    } else if (cmd == "dolls-get") {
        r.answer = DollsJson(*h);
    } else if (cmd == "dolls-set") {
        DollsSet& d = h->dolls;
        if (a.Has("host_notices")) d.hostNotices = a["host_notices"].Truthy();
        // the names first, all checked before anything changes (the game's 16 bytes of printable ASCII, no two alike,
        // no real player's name; a name without BOT is allowed: the room's comment says it has bots); a rename then
        // applies at once (the real host: the doll leaves and comes back under its new name)
        std::vector<std::string> want = d.names;
        if (a["names"].kind == Json::Arr)
            for (size_t i = 0; i < want.size() && i < a["names"].Size(); ++i) want[i] = DollNameShown(a["names"][i].Text(), (int)i);
        std::string bad;
        for (size_t i = 0; i < want.size() && bad.empty(); ++i) {
            if (!DollNameOk(want[i], (int)i)) bad = want[i].empty() ? "-" : want[i];
            for (size_t k = 0; k < i && bad.empty(); ++k) if (want[k] == want[i]) bad = want[i];
            for (const auto& p : h->real) if (bad.empty() && p.name == want[i]) bad = want[i];
        }
        if (!bad.empty()) fail("@e_doll_name|" + bad);
        else {
            for (size_t i = 0; i < want.size(); ++i)
                if (want[i] != d.names[i]) Log(*h, "@lg_doll_rename|" + d.names[i] + "|" + want[i]);
            d.names = want;
            const int most = h->running.Get("max_players");   // HOST-ONLY: every seat is for players and dolls
            d.count = std::clamp(a["count"].Int(d.count), 0, most);
            d.level = std::clamp(a["level"].Int(d.level), 1, 10);
            d.team = std::clamp(a["team"].Int(d.team), 0, 2);
            if (a["auto"].kind == Json::Bool) d.autoLevel = a["auto"].b;
            d.autoMin = std::clamp(a["auto_min"].Int(d.autoMin), 1, 10);
            d.autoMax = std::clamp(a["auto_max"].Int(d.autoMax), d.autoMin, 10);
            if (a["seat_for_player"].kind == Json::Bool) d.seatForPlayer = a["seat_for_player"].b;
            d.rankedFloor = std::clamp(a["ranked_floor"].Int(d.rankedFloor), kRankedFloorMin, 10);
            for (const Json& sl : a["slots"].a) {
                const int k = sl["slot"].Int() - 1;
                if (k < 0 || k >= kDollsMax) continue;
                d.levels[k] = sl["auto"].Truthy() ? 0 : std::clamp(sl["level"].Int(d.level), 1, 10);
                if (sl["unit"].kind == Json::Obj) {
                    const int p = UnitProfileIndex(sl["unit"]["profile"].Text());
                    if (p >= 0) d.profiles[k] = p;
                    d.seeds[k] = sl["unit"]["seed"].Int(d.seeds[k]);
                }
            }
            Log(*h, "@lg_dolls|" + std::to_string(d.count) + "|" + std::to_string(d.level));
            r.answer = DollsJson(*h);
        }
    } else if (cmd == "unit-catalog") {
        const int g = h->e.game;
        r.answer.Set("disc", StubDisc(g)).Set("catalog", StubCatalogue(g));
    } else if (cmd == "profile-check" || cmd == "doll-set" || cmd == "doll-add") {
        // a profile of the doll editor (the project's notes): checked with the program's own copy of the rules
        const Json& cat = StubCatalogue(h->e.game);
        Json prof = a["profile"];
        const bool given = prof.kind == Json::Obj;
        std::vector<doll::Problem> bad;
        const int dropped = given ? doll::DropItems(prof, cat) : 0;
        if (given && doll::GameOf(prof) != h->e.game) bad.push_back({"game", "other_game", {}, ""});
        else if (given) bad = doll::Check(prof, cat);
        auto list = [](const std::vector<doll::Problem>& v) {
            Json l = Json::Array();
            for (const auto& x : v) {
                Json args = Json::Array();
                for (const auto& q : x.args) args.Push(Json::Of(q));
                l.Push(Json::Object().Set("path", x.path).Set("code", x.code).Set("args", args).Set("text", x.code));
            }
            return l;
        };
        const int slot = cmd == "doll-add" ? h->dolls.count + 1 : a["slot"].Int();
        if (cmd == "profile-check") {
            r.answer.Set("valid", bad.empty()).Set("errors", list(bad)).Set("notes", list(doll::Notes(prof, cat))).Set("fit", Json());
            if (dropped) r.answer.Set("profile", prof);
        } else if (slot < 1 || slot > kDollsMax) fail("@e_doll_slot|" + std::to_string(slot));
        else if (!bad.empty()) {
            std::string e = "@e_profile|" + bad[0].path + "|" + bad[0].code;
            for (const auto& q : bad[0].args) e += "|" + q;
            fail(e);
        } else {
            DollsSet& d = h->dolls;
            if (given) {
                h->profiles[slot] = prof;
                d.names[(size_t)slot - 1] = DollNameShown(a["name"].kind == Json::Str ? a["name"].Text() : prof["name"].Text(), slot - 1);
                d.levels[slot - 1] = prof["level"].kind == Json::Num ? prof["level"].Int() : 0;
            } else if (a.Has("profile")) h->profiles.erase(slot);
            if (cmd == "doll-add") d.count = slot;
            r.answer = DollsJson(*h);
        }
    } else if (cmd == "host-order") {
        const std::string o = a["order"].Text();
        if (o.rfind("warn ", 0) == 0 && DefaultDollNumber(o.substr(5)) > 0) fail("@e_kick_doll");
        else if (o != "restart-game" && o.rfind("warn ", 0) != 0) fail("@e_host_order");
        else r.answer = Json::Object().Set("sent", o);
    } else if (cmd == "doll-order") {
        const std::string o = a["order"].Text();
        if (o.rfind("loadout", 0) == 0) fail("@e_doll_order");
        else r.answer = Json::Object().Set("sent", "order " + o);
    } else if (cmd == "saves") {
        Json list = Json::Array();
        for (const std::string& d : saves_) list.Push(Json::Object().Set("disc", d).Set("game", d == "ULUS10202" || d == "ULES00645" || d == "ULJM05193" ? "mpo" : "plus"));
        r.answer = Json::Object().Set("saves", list).Set("dir", "/var/lib/mpohost/saves");
    } else if (cmd == "save-add") {
        const std::string d = a["disc"].Text();
        if (d.empty() || a["archive"].Text().empty()) fail("@e_usage|save-add");
        else {
            if (std::find(saves_.begin(), saves_.end(), d) == saves_.end()) saves_.push_back(d);
            r.answer = Json::Object().Set("save", Json::Object().Set("disc", d).Set("max_team", 4).Set("max_soldiers", 4));
        }
    } else if (cmd == "unit-get") {
        const int k = a["slot"].Int(1) - 1;
        if (k < 0 || k >= kDollsMax) fail("@e_doll_slot|" + std::to_string(k + 1));
        else {
            // a made-up unit within Snake's caps: MPO 4 soldiers at 210 / S / the 4 skills; MPO+ 4 different characters
            static const char* const kNames[] = {"BOT COBRA", "BOT LYNX", "BOT MAMBA", "BOT CONDOR", "BOT HYENA", "BOT OTTER", "BOT IBEX", "BOT PUMA"};
            const bool plus = h->e.game == GAME_PLUS;
            Json sol = Json::Array();
            for (int i = 0; i < 4; ++i) {
                Json g = Json::Object();
                for (const char* sk : {"handgun", "smg", "assault_rifle", "shotgun", "sniper_rifle"}) g.Set(sk, std::string(plus ? (i % 2 ? "S3" : "S2") : "S"));
                Json perks = Json::Array();
                if (plus) for (const char* pk : i % 2 ? std::vector<const char*>{"athlete", "rescue", "stuntman"} : std::vector<const char*>{"ball_game_player", "athlete", "gambler"}) perks.Push(Json::Of(pk));
                else for (const char* pk : {"athlete", "artist", "ball_game_player", "assassin"}) perks.Push(Json::Of(pk));
                const int life = plus ? 400 - 20 * i : 210;
                sol.Push(Json::Object().Set("name", std::string(kNames[(k + i) % 8])).Set("type", 20 + i).Set("life", life).Set("life_max", life).Set("grades", g).Set("perks", perks));
            }
            Json u = Json::Object();
            u.Set("game", std::string(plus ? "mpoplus" : "mpo")).Set("seed", h->dolls.seeds[k]).Set("soldiers", sol).Set("digest", std::string("79fff7977476a2d1"));
            if (plus) u.Set("profile", std::string(UnitProfileId(h->dolls.profiles[k])));
            r.answer.Set("slot", k + 1).Set("unit", u).Set("written", true);
        }
    } else if (cmd == "network-get") {
        r.answer = network_;
    } else if (cmd == "network-set") {
        for (const char* k : {"gate", "stun", "web"}) if (a[k].kind == Json::Str) network_.Set(k, a[k].Text());
        for (const char* k : {"gate_port", "stun_port", "web_port"}) if (a[k].kind == Json::Num) network_.Set(k, a[k].Int());
        for (const char* k : {"custom", "hold_slow"}) if (a[k].kind == Json::Bool) network_.Set(k, a[k].b);
        r.answer = network_;
    } else if (cmd == "kick") {
        for (auto it = h->real.begin(); it != h->real.end(); ++it)
            if (it->name == a["name"].Text()) { Log(*h, "@lg_kick|" + it->name); h->real.erase(it); break; }
    } else if (cmd == "list-add" || cmd == "list-remove") {
        std::vector<std::string>& l = a["list"].Text() == "white" ? white_ : black_;
        const std::string n = a["name"].Text();
        l.erase(std::remove(l.begin(), l.end(), n), l.end());
        if (cmd == "list-add" && !n.empty()) l.push_back(n);
        if (cmd == "list-add" && !(ListsOk() && listsAuto_)) r.answer.Set("warnings", Json::Array().Push(Json::Of(ListsOk() ? "@w_lists_auto_off" : "@w_lists_off")));
    } else if (cmd == "white-only" || cmd == "lists-auto") {
        if (a["on"].Truthy() && !ListsOk()) { r.ok = false; r.error = "@e_lists_off"; }
        else (cmd == "white-only" ? whiteOnly_ : listsAuto_) = a["on"].Truthy();
    } else if (cmd == "schedule-set") {
        schedule_ = a["value"].Text();
    } else if (cmd == "maps" || cmd == "maps-fetch" || cmd == "maps-add" || cmd == "maps-source") {
        // SaveMGO's maps downloaded in a few seconds, one of them left out; the owner's own as sent
        const uint64_t age = mapsSince_ ? plat::TickMs() - mapsSince_ : 0;
        if (cmd == "maps-fetch" && (!mapsSince_ || age > 6000)) mapsSince_ = plat::TickMs();
        if (cmd == "maps-source") mapsOwn_ = a["source"].Text() == "own";
        const auto strs = [](std::initializer_list<const char*> l) { Json x = Json::Array(); for (const char* t : l) x.Push(Json::Of(t)); return x; };
        if (cmd == "maps-add") { mapsSent_ = true; r.answer.Set("added", strs({"n16", "n003a"})).Set("incomplete", strs({"s01a"})); }
        const bool done = mapsSince_ && plat::TickMs() - mapsSince_ > 6000;
        Json said = Json::Array(), sets = Json::Array(), work = Json::Object();
        const auto say = [&said](const char* code, Json args) { said.Push(Json::Object().Set("code", std::string(code)).Set("args", args).Set("text", std::string())); };
        if (mapsSince_) {
            say("@st_maps_load", strs({"31"}));
            if (done) say("@st_maps_here", strs({"30.6"}));
            work.Set("since", (double)Now()).Set("done", done ? (double)Now() : 0.0).Set("said", said);
        }
        if (done || !mapsSince_) sets.Push(Json::Object().Set("source", std::string("savemgo")).Set("made", 1.0).Set("maps", strs({"n011a", "n11", "n15", "n16", "n17", "n24kai", "n25kai"})));
        r.answer.Set("source", std::string(mapsOwn_ ? "own" : "savemgo")).Set("address", true).Set("sets", sets).Set("own", mapsSent_ ? strs({"n003a", "n16"}) : Json::Array()).Set("work", work);
    } else if (cmd == "server-get" || cmd == "server-set") {
        for (const char* k : {"hold_slow", "doll_wait", "host_only"}) if (a[k].kind == Json::Bool) every_.Set(k, a[k].b);
        r.answer.Set("hold_slow", every_["hold_slow"].kind != Json::Bool || every_["hold_slow"].b).Set("doll_wait", every_["doll_wait"].kind != Json::Bool || every_["doll_wait"].b)
            .Set("host_only", every_["host_only"].Truthy());
    } else if (cmd == "sysinfo") {
        r.answer.Set("updates", Json::Object().Set("waiting", 12).Set("security", 3)).Set("reboot_required", true).Set("auto_updates", Json::Object().Set("on", true).Set("reboot", false).Set("at", std::string()));
    } else if (cmd == "server-reboot") {
        if (!a["force"].Truthy()) { fail("@q_reboot_players|3"); r.answer.Set("code", std::string("players")).Set("args", Json::Array().Push(Json::Of(3))); }
        else { r.answer.Set("boot_id", boot_); boot_ = "b" + std::to_string(plat::TickMs()); }
    } else if (cmd == "uninstall") {
        hosts_.clear();
    } else if (cmd == "members-max") {
        members_ = a["value"].kind == Json::Num ? a["value"].Int() : 0;
    } else if (cmd == "log") {
        Json lines = Json::Array();
        for (const auto& l : h->log) lines.Push(Json::Of(l));
        r.answer.Set("lines", lines);
    } else if (cmd == "events") {
        Json ev = Json::Array();
        for (const auto& e : h->events) ev.Push(e);
        r.answer.Set("events", ev);
    } else if (cmd == "reports") {
        Json l = Json::Array();
        for (const auto& x : reports_) l.Push(x);
        r.answer.Set("reports", l).Set("now", (double)Now());
    } else if (cmd == "report") {
        Json lines = Json::Array();
        for (const auto& x : reports_)
            if (x["name"].Text() == a["name"].Text()) {
                lines.Push(Json::Of("@rp_head|" + x["name"].Text()));
                lines.Push(Json::Of("@rp_reason|" + x["reason"].Text()));
                lines.Push(Json::Of(std::string("----")));
                for (int i = 0; i < 6; ++i) lines.Push(Json::Of("@rp_line|" + std::to_string(i + 1)));
            }
        r.answer.Set("lines", lines);
    } else {
        fail("@e_unknown|" + cmd);
    }
    results_.push_back(r);
}

void StubServer::Install(bool update) {
    std::lock_guard<std::mutex> g(mu_);
    inst_ = InstallProgress();
    inst_.running = true;
    inst_.steps = 5;
    inst_.phase = update ? "@i_update" : "@i_check";
    instAt_ = plat::TickMs();
}

InstallProgress StubServer::install() const { std::lock_guard<std::mutex> g(mu_); return inst_; }

void StubServer::Pump() {
    std::deque<Pending> rs;
    {
        std::lock_guard<std::mutex> g(mu_);
        rs.swap(results_);
        if (inst_.running) {
            static const char* const kPhases[] = {"@i_check", "@i_send", "@i_service", "@i_firewall", "@i_done"};
            const float f = std::min(1.0f, (plat::TickMs() - instAt_) / 5000.0f);
            inst_.fraction = f;
            const int step = std::min(4, (int)(f * 5));
            if (step != inst_.step || inst_.lines.empty()) { inst_.step = step; inst_.phase = kPhases[step]; inst_.lines.push_back(kPhases[step]); }
            if (f >= 1.0f) { inst_.running = false; inst_.done = true; inst_.ok = true; installed_ = true; }
        }
    }
    for (auto& r : rs) if (r.done) r.done(r.ok, r.answer, r.error);
}

}  // namespace

std::unique_ptr<ServerApi> MakeStubServer(bool connected) { return std::make_unique<StubServer>(connected); }

void StubShowcase(ServerApi& api) {
    if (StubServer* s = dynamic_cast<StubServer*>(&api)) s->Showcase();
}
