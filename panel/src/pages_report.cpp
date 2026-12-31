// SAVE A PROBLEM REPORT (app.h), on LOG and ABOUT: this program's part, the server's when it is connected
// (the agent's support-bundle, the project's notes), masked, checked (report.cpp) and written in Documents/MPO Host/Reports.
// Nothing is sent anywhere.
#include "app.h"
#include "applog.h"
#include "i18n.h"
#include "platform.h"
#include "report.h"
#include "ui.h"
#include <atomic>
#include <ctime>
#include <thread>

using namespace ui;

static constexpr int kDays = 3;                              // the server's logs asked for (1 to 7)

struct App::ReportJob {                                      // masking and packing, off the window's thread
    std::thread th;
    std::atomic<bool> done{false};
    std::string path, why, note;
    int files = 0;
};

static std::string Utc(const char* f) {
    char b[40] = "";
    const time_t s = time(nullptr);
    if (const struct tm* u = gmtime(&s)) strftime(b, sizeof b, f, u);
    return b;
}

// this program's files: about.json (versions, system, connection, the hosts' state, the dolls' levels; no name, no address), its
// log, the last installation's lines, Dear ImGui's failed checks
static std::string ReportAbout(const App& app, const HostStatus& st, Link link, const std::string& note, const std::string& discs) {
    static const char* const kLinks[] = {"not connected", "connecting", "connected", "the server's key not trusted yet", "the server's key changed",
                                         "sign-in refused", "unreachable", "error"};
    Json j = Json::Object();
    j.Set("program", std::string("MPO Host ") + ProgramVersion()).Set("made", Utc("%Y-%m-%dT%H:%M:%SZ")).Set("system", report::System());
    j.Set("language", app.cfg.language).Set("size", (double)app.cfg.scale).Set("server_link", kLinks[(int)link]).Set("server_part", note);
    j.Set("discs_given", discs);
    Json sv = Json::Object();
    sv.Set("version", st.agent).Set("game_program", st.program).Set("system", st.os).Set("arch", st.arch).Set("cores", st.cores).Set("memory_mb", st.memTotalMb)
        .Set("memory_free_mb", st.memAvailMb).Set("disk_free_gb", st.diskFreeGb).Set("cpu_pct", st.cpu).Set("uptime_s", st.uptimeS).Set("firewall", st.firewall)
        .Set("kick_ok", st.kickOk);
    j.Set("server", sv);
    Json hosts = Json::Array();
    for (const HostEntry& h : st.hosts)
        hosts.Push(Json::Object().Set("host", h.id).Set("game", h.game == GAME_MPO ? "MPO" : "MPO+").Set("disc", h.disc).Set("state", h.state).Set("reason", h.reason)
                       .Set("ranked", h.ranked).Set("real_players", h.players).Set("dolls", h.dolls).Set("problem_reports_24h", h.reports24h));
    j.Set("hosts", hosts);
    Json dolls = Json::Array();
    for (const PlayerEntry& p : st.players)
        if (p.doll) dolls.Push(Json::Object().Set("doll", p.dollSlot).Set("level_now", (double)p.level).Set("team", p.team).Set("kills", p.kills).Set("deaths", p.deaths));
    j.Set("dolls_in_the_room", dolls).Set("dolls_set", st.dollsSet).Set("dolls_running", st.dollsRunning).Set("dolls_waiting", st.dollsWaitCode);
    return j.Dump() + "\n";
}

void App::SaveReport(const std::string& folder) {
    if (ReportBusy()) return;
    rzDir_ = folder.empty() ? plat::Join(Config::DocumentsDir(), "MPO Host", "Reports") : folder;
    rzPath_.clear();
    rzNote_.clear();
    rzError_.clear();
    applog::Line('I', "problem report asked for");
    if (!Connected() || Status().agent.empty()) { rzNote_ = T("p_rz_alone"); MakeReport("", "none: not connected"); return; }
    rzAsking_ = true;
    server_->Call("support-bundle", Json::Object().Set("days", kDays), [this](bool ok, const Json& a, const std::string& err) {
        rzAsking_ = false;
        const std::string data = ok ? FromBase64Text(a["data"].Text()) : std::string();
        if (data.empty()) rzNote_ = TF("p_rz_noserver", TrMsg(err.empty() ? std::string("@ae_noanswer") : err).c_str());
        MakeReport(data, data.empty() ? "none: " + (err.empty() ? std::string("no answer") : err) : "yes");
    });
}

void App::MakeReport(const std::string& server, const std::string& note) {
    const HostStatus st = Status();
    // what is known to be private: hidden in every file (report.h); the players' names the server's files tell come on top
    report::Private p;
    for (const ServerEntry& e : cfg.servers) { p.passwords.push_back(e.password); p.words.push_back(e.host); p.words.push_back(e.user); }
    for (const AccountEntry& a : cfg.accounts) { p.passwords.push_back(a.password); p.words.push_back(a.id); }
    for (const GamePreset& g : cfg.presets) p.passwords.push_back(g.password);
    for (const GamePreset& g : cfg.lastGame) p.passwords.push_back(g.password);
    for (const char* s : {fPass_, fNewPass_, fKeyPass_, qsPw_, nhPw_, aPw_, gPass_}) p.passwords.push_back(s);
    for (const std::string& s : {liveCfg_.password, liveCfg_.keyPass}) p.passwords.push_back(s);
    for (const char* s : {qsId_, nhId_, aId_, fHost_, fUser_}) p.words.push_back(s);
    p.soft = {report::UserName(), report::ComputerName()};
    for (const PlayerEntry& x : st.players) if (!x.doll && !x.host) p.names.push_back(x.name);
    for (const auto* l : {&st.black, &st.white}) p.names.insert(p.names.end(), l->begin(), l->end());
    for (const char* s : {blackName_, whiteName_}) p.names.push_back(s);
    std::string discs;
    for (int g = 0; g < GAME_COUNT; ++g) { const std::string id = DiscIdOf(g); if (!id.empty()) discs += (discs.empty() ? "" : " ") + id; }
    FileList own{{"program/about.json", ReportAbout(*this, st, LinkState(), note, discs)}, {"program/program.log", applog::Text()}};
    if (server_) {
        std::string lines;
        const InstallProgress ip = server_->install();
        for (const auto& l : ip.lines) lines += l + "\n";
        if (!ip.error.empty()) lines += "failed: " + ip.error + "\n";
        if (!lines.empty()) own.push_back({"program/install.log", lines});
    }
    if (FILE* f = live_ ? nullptr : plat::Open(plat::Join(Config::Dir(), "checks.log"), "rb")) {
        std::string t(65536, 0);
        t.resize(fread(&t[0], 1, t.size(), f));
        fclose(f);
        own.push_back({"program/checks.log", t});
    }
    rzJob_ = std::make_shared<ReportJob>();
    ReportJob* job = rzJob_.get();
    job->path = plat::Join(rzDir_, Utc("MPO_Host_report_%Y%m%d-%H%M%S.zip"));
    job->th = std::thread([job, own, server, p, dir = rzDir_] {
        std::string zip;
        if (report::Build(own, server, p, zip, job->why, &job->files)) {
            FILE* f = plat::MakeDirs(dir) ? plat::Open(job->path, "wb") : nullptr;
            bool ok = f && fwrite(zip.data(), 1, zip.size(), f) == zip.size();
            if (f && fclose(f) != 0) ok = false;
            if (!ok) job->why = "@e_write";
        }
        job->done = true;
    });
}

void App::ReportTick() {
    if (!rzJob_ || !rzJob_->done) return;
    if (rzJob_->th.joinable()) rzJob_->th.join();
    if (rzJob_->why.empty()) {
        rzPath_ = rzJob_->path;
        applog::Line('I', "problem report written, " + std::to_string(rzJob_->files) + " files");
        Toast(TF("ok_rz", plat::HideHome(rzPath_).c_str()));
    } else {
        rzError_ = rzJob_->why;
        applog::Line('E', "problem report: " + rzError_);
        Toast(TrMsg(rzError_), true);
        ErrorSound();
    }
    rzJob_.reset();
}

void App::ReportStop() { if (rzJob_ && rzJob_->th.joinable()) rzJob_->th.join(); rzJob_.reset(); }

void App::ReportBlock() {
    Section(T("l_rz"));
    Para(T("p_rz"));
    Para(T("p_rz_hidden"));
    Gap(4);
    // (the example server's pictures: ABOUT shows a report just written)
    const std::string path = demo_ && page_ == PG_ABOUT ? "~/Documents/MPO Host/Reports/MPO_Host_report_20261221-204022.zip" : plat::HideHome(rzPath_);
    if (Button("rzsave", T("b_rz_save"), T("b_rz_save"), T("h_rz_save"), !ReportBusy()) && !demo_) SaveReport();
    SameLineFit(ButtonWidth(T("b_open_folder")));
    if (Button("rzfolder", T("b_open_folder"), T("b_open_folder"), T("h_open_folder"), !path.empty()) && !demo_) plat::OpenFolder(rzDir_);
    if (ReportBusy()) Para(T(rzAsking_ ? "p_rz_asking" : "p_rz_making"), kInfoInk);
    else if (!rzError_.empty()) Para(TrMsg(rzError_), kErrInk);
    else if (!path.empty()) Para(TF("ok_rz", path.c_str()), kOk);
    const std::string note = demo_ && page_ == PG_ABOUT ? std::string(T("p_rz_alone")) : rzNote_;
    if (!note.empty() && !ReportBusy() && rzError_.empty()) Para(note, kWarnInk);
    Gap(4);
}
