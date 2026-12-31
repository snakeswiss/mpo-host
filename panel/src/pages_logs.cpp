// GAME REPORT and LOG (app.h): what happens in the host's game, the host's journal in the program's language, and
// the problem reports the server keeps when a host's game ended badly. SAVE writes them on this PC (no log-in data:
// the server masks the accounts and the password lock, the program writes none).
#include "app.h"
#include "i18n.h"
#include "loglines.h"
#include "platform.h"
#include "remote.h"
#include "startway.h"
#include "ui.h"
#include <algorithm>
#include <cctype>
#include <ctime>
#include <unordered_map>

using namespace ui;

std::string Report_SafeName(const std::string& s);

// a server log line's level ("I ", "W ", "E " before the text, the project's notes: mpohostlib/logs.py) taken off; its ink
static ImU32 TakeLevel(std::string& text) {
    if (text.size() >= 2 && text[1] == ' ' && (text[0] == 'I' || text[0] == 'W' || text[0] == 'E')) {
        const char l = text[0];
        text.erase(0, 2);
        return l == 'E' ? C(0xFFB0A8) : l == 'W' ? C(0xFFE08A) : kWhite;
    }
    return kWhite;
}

// a server log line (its time taken off) as LOG shows it: in the program's words when they are known (loglines.h); a technical one as
// the server wrote it, and only when asked for (tech) or when it is a warning or an error; false: not shown
static bool LogText(std::string line, bool tech, std::string& text, ImU32& ink) {
    const char level = line.size() >= 2 && line[1] == ' ' ? line[0] : 'I';
    ink = TakeLevel(line);
    static std::unordered_map<std::string, std::string> kept;      // (thousands of lines, every frame)
    if (kept.size() > 20000) kept.clear();
    const auto had = kept.find(line);
    const std::string key = had != kept.end() ? had->second : (kept[line] = LogKey(line));
    const bool known = !key.empty() && key != "-";
    text = known ? TrMsg(key) : line;
    return known || tech || (key.empty() && (level == 'W' || level == 'E'));
}

static std::string Clock(long long ms, bool date) {
    time_t t = (time_t)(ms / 1000);
    struct tm lt{};
    if (!plat::LocalTime(t, lt)) return "--:--:--";
    char b[32];
    if (date) strftime(b, sizeof b, "%Y-%m-%d %H:%M", &lt);
    else strftime(b, sizeof b, "%H:%M:%S", &lt);
    return b;
}

// an event of the Game Report (the project's notes: the proxy's room events, the doll manager's, the host's own) in the
// program's language; cat: 1 fights, 2 players, 3 the game, 4 the host, 5 statistics reports
static std::string Field(const Json& v) { return v.kind == Json::Num ? std::to_string(v.Int()) : v.Text(); }

std::string App::EventText(const Json& e, int* cat, int ofGame) const {
    const std::string type = e["type"].Text(), a = Field(e["a"]), b = Field(e["b"]), c = Field(e["c"]);
    const int game = ofGame >= 0 ? ofGame : CurGame();
    auto team = [&](const Json& v) { return v.kind == Json::Num ? (v.Int() == 0 ? T("v_red") : T("v_blue")) : (v.Text() == "RED" || v.Text() == "0") ? T("v_red") : T("v_blue"); };
    auto rule = [&](const Json& v) { return v.kind == Json::Num || (!v.Text().empty() && isdigit((unsigned char)v.Text()[0])) ? RuleName(atoi(Field(v).c_str()), game) : v.Text(); };
    int k = 3;
    std::string s;
    if (type == "join") { k = 2; s = TF("ev_join", a.c_str()); }
    else if (type == "leave") { k = 2; s = TF("ev_leave", a.c_str()); }
    // a doll's game starts (the manager's), then it is in the room, or out of it (the lobby proxy's)
    else if (type == "doll_join") { k = 2; s = TF("ev_doll_join", a.c_str()); }
    else if (type == "doll_in_room") { k = 2; s = TF("ev_doll_in", a.c_str()); }
    else if (type == "doll_out_of_room") { k = 2; s = TF("ev_doll_out", a.c_str()); }
    else if (type == "join_refused") { k = 2; s = TF("ev_join_refused", a.c_str()); }
    else if (type == "doll_leave") {
        k = 2;
        // "<reason>_forced": the doll did not leave by itself, the server ended it (contract 1.6)
        const bool forced = b.size() > 7 && b.compare(b.size() - 7, 7, "_forced") == 0;
        const std::string reason = forced ? b.substr(0, b.size() - 7) : b, why = "evw_" + reason;
        const std::string words = HasKey(why.c_str()) ? T(why.c_str()) : reason;
        s = TF("ev_doll_leave", a.c_str(), forced ? TF("evw_forced", words.c_str()).c_str() : words.c_str());
    }
    // a doll the room's rules keep out (b: the field, c: the reason's code), and one the owner brought back
    else if (type == "unit_out") { k = 2; s = TF("ev_unit_out", a.c_str(), doll::ProblemText({b, c, {}, ""}, doll::BuiltinCatalogue(game)).c_str()); }
    else if (type == "doll_again") { k = 2; s = TF("ev_doll_again", a.c_str()); }     // (contract 1.11: the owner's order leave)
    else if (type == "doll_back") { k = 2; s = TF("ev_doll_back", a.c_str()); }
    // the server's disk fills up, or has room again (contract 1.8: a: "low", "critical" or "", b: MB free)
    // the game's clock against the real one (1.18)
    else if (type == "reboot") { k = 4; s = T("ev_reboot"); }                          // (contract 1.21)
    // which STUN server the host asks: SaveMGO's does not answer every server
    else if (type == "stun") { k = 4; s = a == "second" ? TF("ev_stun_second", b.c_str()) : std::string(T("ev_stun_first")); }
    // SaveMGO's own maps before a start: the code and what it is about (1.19: "w_map_out", "19|no_mesh")
    else if (type == "maps") { k = 4; s = TrMsg("@" + a + (b.empty() ? "" : "|" + b)); }
    else if (type == "slow") { k = 4; s = a.empty() ? T("pace_ok") : PaceWords(atoi(b.c_str()), atoi(c.c_str())); }
    else if (type == "disk") { k = 4; s = TF(a == "critical" ? "ev_disk_critical" : a == "low" ? "ev_disk_low" : "ev_disk_ok", b.c_str()); }
    // the host ended its room before a stop with real players in it (contract 1.7)
    // the room against the game file, SaveMGO's refusal, the host's UDP port (contract 1.9)
    else if (type == "settings_wrong") { k = 4; s = TF(b == "stopped" ? "ev_settings_stopped" : b == "kept" ? "ev_settings_kept" : "ev_settings_closed", agent::Rows(a).c_str()); }
    else if (type == "login_refused") {
        std::string code = a;
        for (char& ch : code) ch = (char)toupper((unsigned char)ch);
        k = 4;
        s = TF(b == "stopped" ? "ev_login_stopped" : "ev_login_again", code.c_str());
    }
    else if (type == "port") { k = 4; s = a == "no_test" && b == "away" ? std::string(T("st_no_lobby")) : TF(a == "no_test" ? "st_no_stun" : a == "in_use" ? "ev_port_used" : a == "game" ? "st_port_game" : "ev_port_closed", c.c_str()); }
    else if (type == "host_leave") { k = 4; s = TF(a == "forced" ? "ev_host_forced" : "ev_host_left", b.c_str()); }
    else if (type == "team") { k = 2; s = TF("ev_team", a.c_str(), team(e["b"])); }
    else if (type == "rename") { k = 2; s = TF("ev_rename", a.c_str(), b.c_str()); }
    else if (type == "seat") { k = 2; s = TF("ev_seat", e["a"].Int(), e["b"].Int(), e["c"].Int()); }
    else if (type == "kill") { k = 1; s = TF("ev_kill", a.c_str(), b.c_str(), c.c_str()); }
    else if (type == "headshot") { k = 1; s = TF("ev_headshot", a.c_str(), b.c_str(), c.c_str()); }
    else if (type == "soldier") { k = 1; s = TF("ev_soldier", a.c_str(), b.c_str()); }
    else if (type == "fulton") { k = 1; s = TF("ev_fulton", a.c_str()); }
    // a statistics report: sent to SaveMGO (a real player's, ranked game) or kept
    else if (type == "report") { k = 5; s = TF(c == "sent" ? "ev_report_sent" : "ev_report_kept", a.c_str(), rule(e["b"]).c_str()); }
    else if (type == "round_end") { k = 3; s = TF("ev_round_end", team(e["a"]), b.c_str(), c.c_str()); }
    else if (type == "room_created") { k = 3; s = TF(b == "ranked" ? "ev_room_ranked" : "ev_room_unranked", a.c_str()); }
    else if (type == "room_ended") {
        k = 3;
        s = TF("ev_room_ended", a == "quit" ? T("rew_quit") : a.rfind("host connection closed", 0) == 0 ? T("rew_lost") : a.c_str());
    }
    else if (type == "start") { k = 4; s = T("ev_start"); }
    else if (type == "stop") { k = 4; s = T("ev_stop"); }
    else if (type == "restart") { k = 4; s = T(a == "daily" ? "ev_restart_daily" : "ev_restart"); }
    else if (type == "exit") {
        const std::string why = "exw_" + a;                      // (mpohost-run's EXIT_WORDS, by their code)
        k = 4;
        s = TF("ev_exit", a.c_str(), HasKey(why.c_str()) ? T(why.c_str()) : b.c_str());
    }
    // the owner's own actions (the agent's Game Report lines: never an account or a password)
    else if (type == "host_add") { k = 4; s = TF("ev_host_add", a == "mpo" ? "MPO" : "MPO+", b.c_str()); }
    else if (type == "account") { k = 4; s = T("ev_account"); }
    else if (type == "save") { k = 4; s = TF("ev_save", a.c_str()); }
    else if (type == "host_order") { k = 4; s = a.rfind("warn ", 0) == 0 ? TF("ev_warned", a.c_str() + 5) : T("ev_restart"); }
    else if (type == "settings") { k = 4; s = T("ev_settings"); }
    else if (type == "dolls") { k = 4; s = TF("ev_dolls", a.c_str(), b.c_str()); }
    else if (type == "doll_remove") { k = 4; s = TF("ev_doll_remove", a.c_str()); }
    else if (type == "kick") { k = 2; s = TF("ev_kick", a.c_str()); }
    // the owner's order to kick, and its end when nobody was ejected by it (contract 1.10; "kick": the game said that he was)
    else if (type == "kick_order") { k = 2; s = TF("ev_kick_order", a.c_str()); }
    else if (type == "kick_result") {
        const std::string why = "evk_" + b;
        k = 2;
        s = TF("ev_kick_result", a.c_str(), HasKey(why.c_str()) ? T(why.c_str()) : b.c_str());
    }
    else s = type + (a.empty() ? "" : " " + a) + (b.empty() ? "" : " " + b) + (c.empty() ? "" : " " + c);
    if (cat) *cat = k;
    return s;
}

void App::LoadEvents() {
    if (!server_) return;
    const int forHost = server_->Host();
    eventsLoaded_ = true;
    eventsFor_ = forHost;
    events_.clear();
    // the last day (without `since` the server gives its oldest lines first)
    server_->Call("events", HostArgs().Set("since", (double)(plat::NowMs() - 86400000LL)).Set("limit", 20000), [this, forHost](bool ok, const Json& a, const std::string&) {
        if (!ok || !server_ || forHost != server_->Host()) return;
        events_.clear();
        kicking_.clear();
        for (const Json& e : a["events"].a) {
            GameReportLine l;
            l.t = (long long)e["t"].Dbl();
            l.text = EventText(e, &l.cat);
            l.kick = e["type"].Text().rfind("kick", 0) == 0;
            KickNews(e);
            events_.push_back(l);
        }
        while (events_.size() > 5000) events_.pop_front();
    });
}

// the host shown: its last day, then what comes (GAME REPORT, and PLAYERS' last kicks)
void App::EventsTick() {
    if (!server_ || !CurHost()) return;
    if (!eventsLoaded_ || eventsFor_ != server_->Host()) LoadEvents();
    for (const Json& e : server_->TakeEvents()) {
        GameReportLine l;
        l.t = (long long)e["t"].Dbl();
        l.text = EventText(e, &l.cat);
        l.kick = e["type"].Text().rfind("kick", 0) == 0;
        KickNews(e);
        events_.push_back(l);
        while (events_.size() > 5000) events_.pop_front();
    }
}

// an ordered kick runs until "kick" (he is out) or a result other than "failed", which is followed by another try (four at
// most; 11 s and 51 s seen)
void App::KickNews(const Json& e) {
    const std::string type = e["type"].Text(), who = e["a"].Text();
    if (type == "kick_order") kicking_[who] = (long long)e["t"].Dbl();
    else if (type == "kick" || (type == "kick_result" && e["b"].Text() != "failed")) kicking_.erase(who);
}

void App::LastKicks() {
    Section(T("l_kicks"));
    int n = 0;
    for (auto it = events_.rbegin(); it != events_.rend() && n < 8; ++it)
        if (it->kick) LineRow(("lk" + std::to_string(n++)).c_str(), Clock(it->t, true), it->text, kWhite, 0.20f);
    if (!n) Para(T("p_no_kicks"));
}

void App::PageReport() {
    if (NeedHost()) return;
    static const char* const kFilters[6] = {"rf_all", "rf_fights", "rf_players", "rf_game", "rf_host", "rf_reports"};
    if (const int d = ValueRow("rfilter", T("l_show"), T(kFilters[reportFilter_]), T("l_show"), T("h_report_filter"))) reportFilter_ = (reportFilter_ + d + 6) % 6;
    Section(TF("l_report_of", CurHost()->name.c_str()).c_str());
    int shown = 0;
    for (auto it = events_.rbegin(); it != events_.rend() && shown < 400; ++it) {
        if (reportFilter_ && it->cat != reportFilter_) continue;
        ++shown;
        const ImU32 ink = it->cat == 1 ? C(0xFFD0C8) : it->cat == 2 ? C(0xC8E0FF) : it->cat == 4 ? C(0xFFE08A) : it->cat == 5 ? C(0xC8F0C0) : kWhite;
        LineRow(("ev" + std::to_string(shown)).c_str(), Clock(it->t, false), it->text, ink);
    }
    if (!shown) Para(T("p_no_events"));
    Gap(4);
    const std::string dir = GameFilesDir(server_->Host());
    Para(TF("p_report_files", demo_ ? "Documents\\MPO Host\\Game Report\\EU 1\\Host 1" : plat::HideHome(dir).c_str()), kInfoInk);
    if (Button("rfolder", T("b_open_folder"), T("b_open_folder"), T("h_open_folder"))) { plat::MakeDirs(dir); plat::OpenFolder(dir); }
    StubNote();
}

void App::LoadLog() {
    if (logLoading_ || !server_) return;
    logLoading_ = true;
    const int forHost = server_->Host();
    // (most lines are technical: enough of them for a day's worth of the others)
    server_->Call("log", HostArgs().Set("lines", logTech_ ? 400 : 1500), [this, forHost](bool ok, const Json& a, const std::string&) {
        logLoading_ = false;
        logAt_ = ImGui::GetTime();
        if (!ok || !server_ || forHost != server_->Host()) return;
        log_.clear();
        for (const Json& l : a["lines"].a) log_.push_back(l.Text());
        logFor_ = forHost;
    });
}

void App::LoadReports() {
    if (!server_) return;
    reportsLoaded_ = true;
    server_->Call("reports", Json::Object(), [this](bool ok, const Json& a, const std::string&) {
        if (!ok) return;
        reports_ = a["reports"].a;
        reportsNow_ = (long long)a["now"].Dbl();
    });
}

std::string Report_SafeName(const std::string& s) {
    std::string o;
    for (char c : s) o += (isalnum((unsigned char)c) || c == '-' || c == '_' || c == '.' || c == ' ') ? c : '_';
    return o.empty() ? "server" : o;
}

// "2026-12-15T03:38:22.283Z I text" (the server's daily logs, UTC): its time and level apart, the text left
static long long LineTime(std::string& line) {
    if (line.size() <= 25 || line[4] != '-' || line[10] != 'T' || line[23] != 'Z' || line[24] != ' ') return 0;
    int y = 0, mo = 0, d = 0, h = 0, mi = 0, se = 0;
    if (sscanf(line.c_str(), "%d-%d-%dT%d:%d:%d", &y, &mo, &d, &h, &mi, &se) != 6) return 0;
    line.erase(0, 25);
    // (days since 1970 of a date of the Gregorian calendar)
    y -= mo <= 2;
    const long long era = y / 400, yoe = y - era * 400, doy = (153 * (mo + (mo > 2 ? -3 : 9)) + 2) / 5 + d - 1, doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return ((era * 146097 + doe - 719468) * 86400 + h * 3600 + mi * 60 + se) * 1000;
}

// a whole day of one of the server's logs in a file of this PC, asked for part by part
void App::SaveDay(const std::string& src, const std::string& day, int from) {
    if (!from) { if (dayBusy_) return; dayLines_.clear(); dayBusy_ = true; }
    server_->Call("logs-get", Json::Object().Set("source", src).Set("day", day).Set("from", from).Set("lines", 10000), [this, src, day, from](bool ok, const Json& a, const std::string& err) {
        if (!ok) { dayBusy_ = false; Toast(TrMsg(err), true); return; }
        for (const Json& l : a["lines"].a) dayLines_.push_back(l.Text());
        const int next = from + (int)a["lines"].a.size();
        if (next < a["total"].Int() && !a["lines"].a.empty()) { SaveDay(src, day, next); return; }
        dayBusy_ = false;
        if (dayLines_.empty()) { Toast(T("p_no_lines"), true); return; }
        WriteLog(src + " " + day, dayLines_);
        dayLines_.clear();
    });
}

void App::WriteLog(const std::string& name, const std::vector<std::string>& lines) {
    const std::string dir = plat::Join(Config::DocumentsDir(), "MPO Host", "Logs");
    plat::MakeDirs(dir);
    const std::string path = plat::Join(dir, Report_SafeName(ServerName() + " " + name) + ".txt");
    FILE* f = plat::Open(path, "wb");
    if (!f) { Toast(T("e_write"), true); return; }
    fprintf(f, "\xEF\xBB\xBFMPO Host %s, server program %s\r\n", ProgramVersion(), Status().agent.c_str());
    for (std::string m : lines) {
        const long long t = LineTime(m);
        const char level = m.size() >= 2 && m[1] == ' ' ? m[0] : 'I';
        TakeLevel(m);
        const std::string key = LogKey(m);
        const std::string text = key.empty() || key == "-" ? m : TrMsg(key);
        if (t) fprintf(f, "%s  %c  %s\r\n", Clock(t, true).c_str(), level, text.c_str());
        else fprintf(f, "%s\r\n", text.c_str());
    }
    fprintf(f, "----\r\n");
    for (const auto& l : lines) fprintf(f, "%s\r\n", l.c_str());   // the lines as the server wrote them
    const bool ok = !ferror(f);
    fclose(f);
    if (!ok) { Toast(T("e_write"), true); return; }
    Toast(TF("ok_written", plat::HideHome(path).c_str()));
}

static bool Holds(const std::string& line, const char* what) {
    auto low = [](std::string x) { for (char& c : x) c = (char)tolower((unsigned char)c); return x; };
    return !what[0] || low(line).find(low(what)) != std::string::npos;
}

void App::TechnicalRow(const char* id) {
    if (ValueRow(id, T("lg_tech"), logTech_ ? T("v_on") : T("v_off"), T("lg_tech"), T("h_lg_tech"))) { logTech_ = !logTech_; logAt_ = -100; }
}

void App::PageLog() {
    ReportBlock();                     // (with or without a server)
    if (NeedHost()) return;
    static const char* const kViews[3] = {"lv_log", "lv_reports", "lv_daily"};
    if (const int d = ValueRow("lview", T("l_view"), T(kViews[logView_]), T("l_view"), T("h_log_view"))) { logView_ = (logView_ + d + 3) % 3; reportOpen_.clear(); }
    if (logView_ == 2) { PageDailyLogs(); StubNote(); return; }
    if (logView_ == 0) {
        if (logFor_ != server_->Host() || ImGui::GetTime() - logAt_ > (logTech_ ? 5.0 : 8.0)) LoadLog();
        TechnicalRow("ltech");
        Section(TF("l_log_of", CurHost()->name.c_str()).c_str());
        int n = 0;
        for (auto it = log_.rbegin(); it != log_.rend() && n < 300; ++it) {
            const size_t tab = it->find('\t');
            const long long t = tab == std::string::npos ? 0 : atoll(it->substr(0, tab).c_str());
            std::string text;
            ImU32 ink;
            if (!LogText(tab == std::string::npos ? *it : it->substr(tab + 1), logTech_, text, ink)) continue;
            LineRow(("lg" + std::to_string(n++)).c_str(), Clock(t, false), text, ink);
        }
        if (log_.empty()) Para(T("p_loading"));
        else if (!n) Para(T("p_lg_quiet"));
        Gap(4);
        // (the server's days are UTC)
        char today[16] = "";
        const time_t now = time(nullptr);
        if (const struct tm* u = gmtime(&now)) strftime(today, sizeof today, "%Y-%m-%d", u);
        if (Button("lsave", T("b_save"), T("b_save"), T("h_lg_day"), !log_.empty() && !dayBusy_)) SaveDay("bot" + std::to_string(server_->Host()), today, 0);
        SameLineFit(ButtonWidth(T("b_copy")));
        if (Button("lcopy", T("b_copy"), T("b_copy"), T("h_copy"), !log_.empty())) {
            std::string all;
            for (const auto& l : log_) all += l + "\n";
            ImGui::SetClipboardText(all.c_str());
            Toast(T("ok_copied"));
        }
        Para(T("p_log_private"));
    } else {
        if (!reportsLoaded_) LoadReports();
        if (!reportOpen_.empty()) {
            TextRow("rfind", T("l_lg_search"), reportFind_, sizeof reportFind_, T("l_lg_search"), T("h_lg_search"));
            Section(reportOpen_.c_str());
            for (size_t i = 0; i < reportLines_.size(); ++i) if (Holds(reportLines_[i], reportFind_)) LineRow(("rl" + std::to_string(i)).c_str(), "", TrMsg(reportLines_[i]), kWhite);
            Gap(4);
            if (Button("rback", T("b_back"), T("b_back"), T("h_back"))) reportOpen_.clear();
            SameLineFit(ButtonWidth(T("b_save")));
            if (Button("rpsave", T("b_save"), T("b_save"), T("h_lg_day"), !reportLines_.empty())) WriteLog(reportOpen_, reportLines_);
            SameLineFit(ButtonWidth(T("b_copy")));
            if (Button("rcopy", T("b_copy"), T("b_copy"), T("h_copy"))) {
                std::string all;
                for (const auto& l : reportLines_) all += TrMsg(l) + "\n";
                ImGui::SetClipboardText(all.c_str());
                Toast(T("ok_copied"));
            }
        } else {
            Section(T("l_problem_reports"));
            Para(T("p_problem_reports"));
            if (reports_.empty()) Para(T("p_no_reports"));
            else {
                const std::vector<float> fr = {0.26f, 0.14f, 0.44f, 0.16f};
                TableHeader({{T("c_when"), fr[0]}, {T("c_host"), fr[1]}, {T("c_reason"), fr[2]}, {T("c_size"), fr[3]}});
                for (const Json& r : reports_) {
                    bool click = false;
                    const std::string reason = "rp_" + r["reason"].Text();
                    TableRow(("rp" + r["name"].Text()).c_str(),
                             {Clock((long long)r["t"].Dbl(), true), std::to_string(r["host"].Int()), HasKey(reason.c_str()) ? T(reason.c_str()) : r["reason"].Text(),
                              std::to_string(r["size"].Int() / 1024) + " KB"},
                             fr, {0, 0, reportsNow_ - (long long)r["t"].Dbl() < 24LL * 3600 * 1000 ? C(0xFFB0A8) : 0}, false, &click, T("l_problem_reports"), T("h_report_open"));
                    if (click) {
                        reportOpen_ = r["name"].Text();
                        reportLines_.clear();
                        server_->Call("report", Json::Object().Set("name", reportOpen_), [this](bool ok, const Json& a, const std::string&) {
                            if (!ok) return;
                            reportLines_.clear();
                            for (const Json& l : a["lines"].a) reportLines_.push_back(l.Text());
                        });
                    }
                }
            }
        }
    }
    StubNote();
}

// a daily log's source as the owner knows it: "bot1" -> HOST 1, "doll7" -> DOLL 1 OF HOST 2 (6 slots a host), "manager"
static std::string SourceName(const std::string& src) {
    const size_t d = src.find_first_of("0123456789");
    const int n = d == std::string::npos ? 0 : atoi(src.c_str() + d);
    if (n > 0 && src.compare(0, d, "bot") == 0) return TF("v_log_host", std::to_string(n).c_str());
    if (n > 0 && src.compare(0, d, "doll") == 0) return TF("v_log_doll", std::to_string((n - 1) % 6 + 1).c_str(), std::to_string((n - 1) / 6 + 1).c_str());
    return src == "manager" ? T("v_log_manager") : src;
}

// the server's daily logs (the project's notes: logs, logs-get): each host's, each doll's, the doll manager's, by day; all
// lines, or the errors and warnings only; masked by the server (no account, no password)
void App::PageDailyLogs() {
    if (!logSourcesLoaded_) {
        logSourcesLoaded_ = true;
        server_->Call("logs", Json::Object(), [this](bool ok, const Json& a, const std::string&) { if (ok) logSources_ = a["sources"]; });
    }
    std::vector<std::string> srcs;
    for (const auto& kv : logSources_.o) srcs.push_back(kv.first);
    if (srcs.empty()) { Para(T("p_no_daily_logs")); return; }
    logSrc_ = std::clamp(logSrc_, 0, (int)srcs.size() - 1);
    const std::string src = srcs[logSrc_];
    const Json& days = logSources_[src.c_str()];
    std::vector<std::string> dl;
    for (const Json& d : days.a) dl.push_back(d.Text());
    std::sort(dl.rbegin(), dl.rend());                       // the newest first
    logDay_ = std::clamp(logDay_, 0, std::max(0, (int)dl.size() - 1));
    if (const int d = ValueRow("lsrc", T("l_log_source"), SourceName(src).c_str(), T("l_log_source"), T("h_log_source"))) { logSrc_ = (logSrc_ + d + (int)srcs.size()) % (int)srcs.size(); logDay_ = 0; }
    const std::string day = dl.empty() ? std::string("-") : dl[logDay_];
    if (const int d = ValueRow("lday", T("l_log_day"), day.c_str(), T("l_log_day"), T("h_log_day"), dl.size() > 1)) logDay_ = std::clamp(logDay_ - d, 0, (int)dl.size() - 1);
    static const char* const kLevels[3] = {"v_log_all", "v_log_ew", "v_log_e"};
    if (const int d = ValueRow("llevel", T("l_log_level"), T(kLevels[logLevel_]), T("l_log_level"), T("h_log_level"))) logLevel_ = (logLevel_ + d + 3) % 3;
    TextRow("lfind", T("l_lg_search"), logFind_, sizeof logFind_, T("l_lg_search"), T("h_lg_search"));
    // (a search starts when the typing has stopped for a moment)
    if (logFindOn_ != logFind_) { if (logFindSeen_ != logFind_) { logFindSeen_ = logFind_; logFindAt_ = ImGui::GetTime(); } else if (ImGui::GetTime() - logFindAt_ > 0.6) logFindOn_ = logFind_; }
    TechnicalRow("dltech");
    const std::string key = src + "/" + day + "/" + std::to_string(logLevel_) + "/" + logFindOn_;
    if (key != dailyKey_ && !dl.empty()) {
        dailyKey_ = key;
        dailyLines_.clear();
        dailyTotal_ = dailyFrom_ = 0;
        dailyAsk_ = Json::Object();
        dailyAsk_.Set("source", src).Set("day", day).Set("level", std::string(logLevel_ == 2 ? "E" : logLevel_ == 1 ? "EW" : "")).Set("find", logFindOn_);
        // how many there are, then the newest: the agent counts `from` from the day's first line
        Json a = dailyAsk_;
        server_->Call("logs-get", a.Set("from", 0).Set("lines", 1), [this, key](bool ok, const Json& r, const std::string&) {
            if (!ok || key != dailyKey_) return;
            dailyTotal_ = dailyFrom_ = r["total"].Int();
            LoadDailyBefore(key);
        });
    }
    Section(TF("l_daily_of", SourceName(src).c_str(), day.c_str()).c_str());
    // (a search, or the errors only: every line it found)
    const bool tech = logTech_ || !logFindOn_.empty() || logLevel_ > 0;
    int n = 0;
    for (auto it = dailyLines_.rbegin(); it != dailyLines_.rend(); ++it) {
        // "2026-12-15T03:38:22.283Z I text": the time (UTC, shown in this PC's), the level, the text
        std::string m = *it;
        const long long at = LineTime(m);
        std::string text;
        ImU32 ink;
        if (!LogText(m, tech, text, ink)) continue;
        LineRow(("dlg" + std::to_string(n++)).c_str(), at ? Clock(at, false) : std::string("-"), text, ink);
    }
    // few of the newest lines were for an owner: earlier ones come by themselves
    if (!tech && n < 20 && dailyFrom_ > 0 && !dailyBusy_ && !dailyLines_.empty() && dailyLines_.size() < 6000) LoadDailyBefore(dailyKey_);
    if (dailyLines_.empty()) Para(T("p_no_lines"));
    else if (!n) Para(dailyBusy_ ? T("p_loading") : T("p_lg_quiet"));
    else if (tech && dailyTotal_ > n) Para(TF("p_lines_shown", n, dailyTotal_), kInfoInk);
    Gap(4);
    if (dailyFrom_ > 0 && !dailyLines_.empty()) {
        if (Button("dlearlier", T("b_lg_earlier"), T("b_lg_earlier"), T("h_lg_earlier"), !dailyBusy_)) LoadDailyBefore(dailyKey_);
        SameLineFit(ButtonWidth(T("b_save")));
    }
    if (Button("dlsave", T("b_save"), T("b_save"), T("h_lg_day"), !dl.empty() && !dayBusy_)) SaveDay(src, day, 0);
    SameLineFit(ButtonWidth(T("b_copy")));
    if (Button("dlcopy", T("b_copy"), T("b_copy"), T("h_copy"), !dailyLines_.empty())) {
        std::string all;
        for (const auto& l : dailyLines_) all += l + "\n";
        ImGui::SetClipboardText(all.c_str());
        Toast(T("ok_copied"));
    }
    SameLineFit(ButtonWidth(T("b_reload")));
    if (Button("dlreload", T("b_reload"), T("b_reload"), T("h_reload"))) { logSourcesLoaded_ = false; dailyKey_.clear(); }
    Para(T("p_log_private"));
}

// the lines before those shown, 400 at a time
void App::LoadDailyBefore(const std::string& key) {
    if (dailyBusy_ || dailyFrom_ <= 0) return;
    const int from = std::max(0, dailyFrom_ - 400), count = dailyFrom_ - from;
    dailyBusy_ = true;
    Json a = dailyAsk_;
    server_->Call("logs-get", a.Set("from", from).Set("lines", count), [this, key, from](bool ok, const Json& r, const std::string&) {
        dailyBusy_ = false;
        if (key != dailyKey_) return;
        if (!ok) { dailyKey_.clear(); return; }
        std::vector<std::string> before;
        for (const Json& l : r["lines"].a) before.push_back(l.Text());
        dailyLines_.insert(dailyLines_.begin(), before.begin(), before.end());
        dailyFrom_ = from;
    });
}
