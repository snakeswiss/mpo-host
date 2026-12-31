// The server's agent, `mpohost-agent` (the project's notes, "Agent commands", version 1 of 15/12): how the pages' commands
// (server_api.h, the project's notes) become its command lines and its answers the pages' shapes. The agent kept the stub's
// command names and JSON, so most calls pass through as they are: `mpohost-agent --host N <command>` with the request
// on stdin, one JSON line out ({"ok": true, ...} or {"ok": false, "code", "args", "error": "@e_<code>|...", "text"}).
#include "remote.h"
#include "i18n.h"
#include "rules.h"
#include <cstdio>
#include <cstring>
#include <set>
#include <sstream>

namespace agent {
// "password,max_players": the settings by the names their rows have on CREATE GAME
std::string Rows(const std::string& keys) {
    std::string words;
    for (size_t a = 0; a < keys.size();) {
        size_t e = keys.find(',', a);
        if (e == std::string::npos) e = keys.size();
        const std::string key = keys.substr(a, e - a), label = "sl_" + key;
        words += (words.empty() ? "" : ", ") + (HasKey(label.c_str()) ? std::string(T(label.c_str())) : key);
        a = e + 1;
    }
    return words;
}

namespace {

const char* const kAgent = "mpohost-agent";

// the commands of the contract (the project's notes); anything else is refused here
const std::set<std::string>& Known() {
    static const std::set<std::string> k = {
        "version", "sysinfo", "install-check", "hosts", "status", "host-add", "host-remove", "host-start", "host-stop", "host-restart",
        "account-get", "account-set", "settings-get", "settings-set", "settings-table", "dolls-get", "dolls-set", "doll-set", "doll-add",
        "doll-remove", "doll-order", "unit-get", "unit-catalog", "profile-check", "network-get", "network-set", "kick", "list-add", "list-remove", "white-only", "lists", "lists-auto",
        "schedule-get", "schedule-set", "members-max", "log", "logs", "logs-get", "events", "reports", "report", "saves", "save-add", "host-order", "server-get", "server-set", "server-reboot", "uninstall", "sysinfo", "maps", "maps-fetch", "maps-add", "maps-source",
        "support-bundle"};
    return k;
}

int GameOf(const Json& v) {
    if (v.kind == Json::Str) return v.Text() == "mpo" ? GAME_MPO : GAME_PLUS;
    if (v.kind == Json::Num) return v.Int() == GAME_MPO ? GAME_MPO : GAME_PLUS;
    return GAME_PLUS;
}

// a host's reason in the program's words
std::string Reason(const std::string& r) {
    const size_t bar = r.find('|');
    if (bar == std::string::npos) return r;
    if (r.rfind("@st_settings", 0) == 0) return r.substr(0, bar + 1) + Rows(r.substr(bar + 1));
    // SaveMGO's own code (the project's notes: c0ffee01 the account or its password, c0ffee02 banned), as the game writes codes
    if (r.compare(0, bar, "@st_login") == 0) {
        std::string code = r.substr(bar + 1);
        for (char& c : code) c = (char)toupper((unsigned char)c);
        return (code == "C0FFEE01" ? "@st_login_bad|" : code == "C0FFEE02" ? "@st_login_banned|" : "@st_login|") + code;
    }
    return r;
}

HostEntry ParseHost(const Json& h) {
    HostEntry e;
    e.id = h["id"].Int(h["host"].Int());
    e.game = GameOf(h["game"]);
    e.port = h["port"].Int();
    e.account = h["account"].Text();
    e.name = h["name"].Text();
    e.state = h["state"].Text().empty() ? "offline" : h["state"].Text();
    e.reason = Reason(h["reason"].Text());
    e.players = h["players"].Int();
    e.dolls = h["dolls"].Int();
    e.maxPlayers = h["max_players"].Int(6);
    e.enabled = h["enabled"].Truthy();
    e.ranked = h["ranked"].Truthy();
    e.disc = h["disc"].Text();
    e.reports24h = h["reports24h"].Int();
    return e;
}

PlayerEntry ParsePlayer(const Json& p) {
    PlayerEntry e;
    e.slot = p["slot"].Int();
    e.name = p["name"].Text();
    const std::string kind = p["kind"].Text();
    e.host = kind == "host" || p["host"].Truthy();
    e.doll = kind == "doll" || (kind.empty() && p["doll"].Truthy());
    e.dollSlot = p["doll"].kind == Json::Num ? p["doll"].Int() : 0;
    e.team = p["team"].Int(-1);
    e.level = (float)p["level"].Dbl();
    e.kills = p["kills"].Int();
    e.deaths = p["deaths"].Int();
    e.points = p["points"].Int();
    e.ping = p["ping"].Int(-1);
    e.soldiersLeft = p["soldiers_left"].Int(-1);
    return e;
}

void ParseServer(const Json& sy, HostStatus& s) {
    if (sy.kind != Json::Obj) return;
    if (sy["os"].kind == Json::Str) s.os = sy["os"].Text();
    if (sy["arch"].kind == Json::Str) s.arch = sy["arch"].Text();
    if (sy["firewall"].kind == Json::Str) s.firewall = sy["firewall"].Text().empty() ? "none" : sy["firewall"].Text();
    if (sy["boot_id"].kind == Json::Str) s.bootId = sy["boot_id"].Text();
    if (sy["cores"].kind == Json::Num) s.cores = sy["cores"].Int();
    if (sy["budget"].kind == Json::Obj && sy["budget"]["plan"].kind == Json::Num) s.budget = sy["budget"];
    if (sy["mem_total_mb"].kind == Json::Num) s.memTotalMb = sy["mem_total_mb"].Int();
    if (sy["mem_avail_mb"].kind == Json::Num) s.memAvailMb = sy["mem_avail_mb"].Int();
    if (sy["disk_free_gb"].kind == Json::Num) s.diskFreeGb = sy["disk_free_gb"].Dbl();
    if (sy["uptime_s"].kind == Json::Num) s.uptimeS = sy["uptime_s"].Int();
    if (sy["cpu"].kind == Json::Num) s.cpu = sy["cpu"].Dbl();
    if (sy["load"].kind == Json::Arr) { s.load.clear(); for (const Json& l : sy["load"].a) s.load.push_back(l.Dbl()); }
}

std::vector<std::string> Strings(const Json& a) {
    std::vector<std::string> v;
    for (const Json& x : a.a) v.push_back(x.Text());
    return v;
}

}  // namespace

bool Map(const std::string& cmd, const Json& args, int host, AgentCall& call, std::string& err) {
    if (!Known().count(cmd)) { err = "@e_unknown|" + cmd; return false; }
    const int h = args["host"].kind == Json::Num ? args["host"].Int() : host;
    Json in = args.kind == Json::Obj ? args : Json::Object();
    in.Set("host", h);
    // the program's own shapes where the contract differs
    if (cmd == "log" && !in.Has("lines")) in.Set("lines", 1000);
    if (cmd == "events" && !in.Has("limit")) in.Set("limit", 2000);
    call.line = cmd == "install-check" ? InstallCheckLine() : std::string(kAgent) + " --host " + std::to_string(h) + " " + cmd;
    call.input = in.Dump();
    call.ctx = args;
    // a new unit is made by tools/units on the server, a restart makes a new room: they take longer
    call.timeoutMs = cmd == "dolls-set" || cmd == "doll-set" || cmd == "doll-add" || cmd == "host-add" || cmd == "save-add" || cmd == "maps-add" ? 300000 : cmd == "uninstall" ? 600000 : 120000;
    return true;
}

bool Writes(const std::string& cmd) {
    for (const char* e : {"-set", "-add", "-remove", "-start", "-stop", "-restart", "-order", "-only", "-auto", "-fetch", "-source", "-reboot"}) {
        const size_t n = strlen(e);
        if (cmd.size() > n && cmd.compare(cmd.size() - n, n, e) == 0) return true;
    }
    return cmd == "kick" || cmd == "uninstall";
}

bool Answer(const std::string& cmd, const Json& answer, const Json& ctx, Json& out, std::string& err) {
    (void)ctx;
    (void)err;
    out = answer;
    out.o.erase("ok");
    if (cmd == "network-get" || cmd == "network-set") {
        // the web server: its name and port (the contract); the page shows them as they are
        if (!out.Has("web_port")) out.Set("web_port", 80);
    }
    return true;
}

std::string Error(const Json& j) {
    const std::string e = j["error"].Text(), text = j["text"].Text();
    // "@e_<code>|arg": the program's own words for it when it has them, else the agent's English sentence
    if (e.size() > 1 && e[0] == '@') {
        const size_t bar = e.find('|');
        const std::string key = e.substr(1, bar == std::string::npos ? std::string::npos : bar - 1);
        if (HasKey(key.c_str())) return e;
    }
    const std::string code = j["code"].Text();
    // the owner's save is fine, the game program that rewrites it is not there (its build failed): not a matter of the save
    if ((code == "save" || code == "unit") && j["args"][(size_t)0].Text() == "mpo_src") return "@e_build_missing";
    // a server package without its soldier records cannot write units: said as the installation says it
    if (code == "unit" && (j["args"][(size_t)0].Text() == "records.py missing" || j["args"][(size_t)0].Text() == "tools/units missing")) return "@iw_units";
    if (!code.empty() && HasKey(("e_" + code).c_str())) {
        std::string m = "@e_" + code;
        for (const Json& a : j["args"].a) { std::string s = a.kind == Json::Num ? std::to_string(a.Int()) : a.Text(); for (char& c : s) if (c == '|') c = ' '; m += "|" + s; }
        return m;
    }
    if (!text.empty()) return text;
    if (!e.empty()) return e[0] == '@' ? e.substr(1) : e;
    return "@ae_noanswer";
}

std::string VersionLine() { return "sh -c 'command -v mpohost-agent >/dev/null 2>&1 && exec mpohost-agent version'"; }

void Version(const Json& v, HostStatus& s) {
    s.agent = v["version"].Text().empty() ? v["agent"].Text() : v["version"].Text();
    s.package = v["package"].Text();
    s.program = v["program"].Text();
    s.unitsOff = v["features"]["unit"].kind == Json::Bool && !v["features"]["unit"].Truthy();
    s.mapsOff = v["features"]["custom_maps"].kind == Json::Bool && !v["features"]["custom_maps"].Truthy();
}

std::string StatusLine(int host) { return std::string(kAgent) + " --host " + std::to_string(host) + " status"; }
std::string HostsLine() { return std::string(kAgent) + " hosts"; }

std::string WatchLine(int host, double since) {
    std::string l = std::string(kAgent) + " --host " + std::to_string(host) + " watch 1";
    if (since >= 0) { char b[32]; snprintf(b, sizeof b, " --since %.0f", since); l += b; }
    return l;
}

void Hosts(const Json& j, HostStatus& s) {
    s.hosts.clear();
    s.hostsRead = true;
    for (const Json& h : j["hosts"].a) s.hosts.push_back(ParseHost(h));
}

std::string EventsLine(int host) { return std::string(kAgent) + " --host " + std::to_string(host) + " events"; }

void Status(const Json& j, HostStatus& s) {
    s.valid = true;
    s.hostsRead = true;
    if (j["package"].kind == Json::Str) s.package = j["package"].Text();
    if (j["hosts"].kind == Json::Arr) { s.hosts.clear(); for (const Json& h : j["hosts"].a) s.hosts.push_back(ParseHost(h)); }
    if (j["host"].kind == Json::Num) s.host = j["host"].Int();
    s.state = j["state"].Text().empty() ? "offline" : j["state"].Text();
    s.reason = Reason(j["reason"].Text());
    s.room = j["room"].Text();
    s.lobby = j["lobby"].Text();
    s.disc = j["disc"].Text();
    s.rule = j["rule"].Int(-1);
    s.map = j["map"].Int(-1);
    s.round = j["round"].Int();
    s.rounds = j["rounds"].Int();
    s.timeLeftS = j["time_left_s"].Int(-1);
    s.gameAgeS = j["game_age_s"].Int(-1);
    s.maxPlayers = j["max_players"].Int(6);
    s.start = j["start"];
    s.pace = j["pace"];
    s.ranked = j["ranked"].Truthy();
    s.players.clear();
    for (const Json& p : j["players"].a) s.players.push_back(ParsePlayer(p));
    const Json& d = j["dolls"];
    s.dollsSet = d["set"].Int(-1);
    s.dollsRunning = d["running"].Int(-1);
    s.dollsInRoom = d["in_room"].Int(-1);
    s.dollsWaitCode = d["waiting_code"].Text();
    s.dollsWaitWhy = d["waiting_why"].Text();
    const Json& c = j["cpu"];
    s.hostPct = c["host_pct"].kind == Json::Num ? c["host_pct"].Dbl() : -1;
    s.dollsPct = c["dolls_pct"].kind == Json::Num ? c["dolls_pct"].Dbl() : -1;
    if (j["black"].kind == Json::Arr) s.black = Strings(j["black"]);
    if (j["white"].kind == Json::Arr) s.white = Strings(j["white"]);
    if (j["white_only"].kind != Json::Null) s.whiteOnly = j["white_only"].Truthy();
    s.kickOk = j["kick_ok"].Truthy();             // (this host's disc; the version's own kick_ok says only that one host may)
    s.kickWhy = s.kickOk ? "" : j["kick_why"].Text();
    s.listsOk = j["lists_ok"].Truthy();
    s.whiteOk = j["white_ok"].Truthy();
    s.locked = j.Has("locked") ? (int)j["locked"].Truthy() : -1;
    s.listsAuto = j.Has("lists_auto") ? (int)j["lists_auto"].Truthy() : -1;
    if (j["schedule"].kind == Json::Str) s.schedule = j["schedule"].Text();
    ParseServer(j["server"], s);
}

// THE list of the systems the game program was built and played on ("<ID> <VERSION_ID>" of /etc/os-release). Ubuntu 22.04 and Debian 12
// join when that was done there; the installation, the services, a restart and updates were tested on them (the server tests, 22/12). Any other system is refused before
// anything is sent (the project, 22/12). Another processor cannot run the game's program.
bool ServerFits(const std::string& arch, const std::string& system, std::string& err, std::string& warning) {
    static const char* const kSystems[] = {"ubuntu 24.04"};      // ("ubuntu 22.04" and "debian 12" join when a run there has passed)
    static const char* const kUntried[] = {"ubuntu 22.04", "debian 12"};      // a word, and the installation goes on; any other is refused, as install.sh does
    if (arch != "x86_64") { err = "@ie_arch|" + arch; return false; }
    for (const char* s : kSystems) if (system == s) return true;
    bool known = false;
    for (const char* s : kUntried) known = known || system == s;
    if (!known) { err = "@ie_os|" + system; return false; }
    warning = "@il_os_new|" + system;
    return true;
}

std::string InstallRoot() { return "/opt"; }
std::string StageDir(const std::string& home) { return home + "/mpohost-install"; }
// without the agent (a new server, or MPO Host taken off with KEEP): the discs and saves that lie there, in the agent's own form
std::string InstallCheckLine() {
    return R"~(sh -c 'command -v mpohost-agent >/dev/null 2>&1 && exec mpohost-agent install-check
D="${MPOHOST_ROOT:-}/var/lib/mpohost"; s=
printf "{\"ok\":true,\"installed\":false,\"discs\":["
for f in "$D"/discs/*.iso; do [ -f "$f" ] || continue; printf "%s{\"id\":\"%s\",\"size\":%s}" "$s" "$(basename "$f" .iso)" "$(stat -c %s "$f")"; s=,; done
printf "],\"saves\":["; s=
for f in "$D"/saves/*/template.json; do [ -f "$f" ] || continue; d=${f%/template.json}; printf "%s{\"disc\":\"%s\"}" "$s" "${d##*/}"; s=,; done
printf "]}\n"')~";
}

std::string Mgo1Line(const std::string& script) { return "env MPOHOST_MARKS=1 bash -c " + ShellQuote(script) + " mgo1 look"; }

std::string Mgo1Question(const std::string& answer) {
    // the script's line "mgo1|on|<hosts running>|<dolls running>|<services that start with the server>|<UDP ports>|<MB>|<version>" (the project's notes)
    const size_t at = answer.rfind(std::string("@") + "mgo1|");
    if (at == std::string::npos) return "";
    std::vector<std::string> v;
    std::istringstream in(answer.substr(at, answer.find_first_of("\r\n", at) - at));
    for (std::string x; std::getline(in, x, '|');) v.push_back(x);
    return v.size() >= 6 && v[1] == "on" ? "@q_mgo1|" + v[2] + "|" + v[3] + "|" + (v[5].empty() ? "5730" : v[5]) : "";
}

std::string InstallLine(const std::string& stage, const std::vector<std::pair<std::string, std::string>>& discs,
                        const std::vector<std::string>& saves) {
    // install.sh from the package, the disc images and the owner's saves sent beside it (the project's notes)
    std::string l = "env MPOHOST_MARKS=1 bash " + ShellQuote(stage + "/server/install.sh");
    for (const auto& d : discs) l += " --disc " + ShellQuote(stage + "/discs/" + d.first + ".iso");
    for (const auto& s : saves) l += " --save " + ShellQuote(stage + "/saves/" + s);
    return l;
}

}  // namespace agent
