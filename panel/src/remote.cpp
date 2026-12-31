// SshServer (server_api.h): the real server, MGO1 Host's remote layer ported (hostpanel/remote.cpp): two SSH
// connections, one for the watch (the agent's `watch`: the host shown every second and its Game Report's events) and one for the
// commands (a worker thread, answers handed to the UI thread by Pump); the installation sends the server package and
// the owner's disc image, then runs install.sh with its output shown live. Every MPO host command is a call of the
// server's agent, `mpohost-agent` (the project's notes "Agent commands"); agent_map.cpp turns the pages' commands into
// its command lines and its answers into the pages' shapes.
#include "remote.h"
#include "applog.h"
#include "disc.h"
#include "packstream.h"
#include "platform.h"
#include "savezip.h"
#include <openssl/evp.h>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <deque>
#include <map>
#include <set>
#include <sstream>

namespace {

void SleepStop(const std::atomic<bool>& stop, int ms) { for (int t = 0; t < ms && !stop; t += 100) plat::SleepMs(100); }

// the agent's answer: the first line that is a JSON object. A line before it is the server's own (a user's shell start-up
// file that says hello), never taken for "not installed"
bool Answered(const std::string& out, Json& j) {
    for (size_t a = 0; a < out.size();) {
        size_t e = out.find('\n', a);
        if (e == std::string::npos) e = out.size();
        const size_t b = out.find_first_not_of(" \t\r", a);
        if (b < e && out[b] == '{') {
            Json x;
            if (Json::Parse(out.substr(b, e - b), x) && x.kind == Json::Obj) { j = std::move(x); return true; }
        }
        a = e + 1;
    }
    return false;
}

// a shell's or Python's last words when the agent did not answer in JSON: one line, no '|', as a message
std::string LastWords(const std::string& raw) {
    std::string last;
    for (size_t a = 0; a < raw.size();) {
        size_t e = raw.find('\n', a);
        if (e == std::string::npos) e = raw.size();
        std::string l = raw.substr(a, e - a);
        while (!l.empty() && (l.back() == '\r' || l.back() == ' ')) l.pop_back();
        if (!l.empty()) last = l;
        a = e + 1;
    }
    for (auto& c : last) if (c == '|') c = ' ';
    return last.substr(0, 200);
}

// SHA-256 of the last megabyte (or less) before byte `end` of a disc image, a CSO as the plain image it holds; "" when it cannot be read
std::string ImageSum(const std::string& path, bool cso, uint64_t end) {
    const uint64_t at = end > (1 << 20) ? end - (1 << 20) : 0;
    std::vector<uint8_t> b((size_t)(end - at));
    bool ok = false;
    if (cso) {
        disc::Image im;
        ok = im.Open(path, nullptr) && im.ReadAt(at, b.data(), b.size());
    } else if (FILE* f = plat::Open(path, "rb")) {
        ok = plat::Seek(f, at) && fread(b.data(), 1, b.size(), f) == b.size();
        fclose(f);
    }
    unsigned char md[EVP_MAX_MD_SIZE];
    unsigned int len = 0;
    if (!ok || EVP_Digest(b.data(), b.size(), md, &len, EVP_sha256(), nullptr) != 1) return {};
    std::string hex;
    char h[3];
    for (unsigned int i = 0; i < len; ++i) { snprintf(h, sizeof h, "%02x", md[i]); hex += h; }
    return hex;
}

class SshServer : public ServerApi {
public:
    ~SshServer() override { Stop(); }
    bool IsStub() const override { return false; }
    bool HasSsh() const override { return true; }
    bool NewPasswordTaken() const override { return newPw_; }
    void Start(const SshConfig& cfg) override {
        Stop();
        cfg_ = cfg;
        sudo_ = SUDO_UNKNOWN;
        newPw_ = false;
        stop_ = false;
        cancelInstall_ = false;
        running_ = true;
        {
            std::lock_guard<std::mutex> g(mu_);
            link_ = Link::Connecting; msg_.clear(); fp_.clear();
            st_ = HostStatus(); agentOk_ = false;
        }
        watch_ = std::thread([this] { WatchLoop(); });
        work_ = std::thread([this] { WorkLoop(); });
    }
    void Stop() override {
        if (!running_) return;
        stop_ = true;
        cancelInstall_ = true;
        cv_.notify_all();
        if (watch_.joinable()) watch_.join();
        if (work_.joinable()) work_.join();
        running_ = false;
        std::lock_guard<std::mutex> g(mu_);
        link_ = Link::Idle;
        jobs_.clear();
    }
    bool Running() const override { return running_; }
    Link link(std::string* msg) const override { std::lock_guard<std::mutex> g(mu_); if (msg) *msg = msg_; return link_; }
    std::string pendingFingerprint() const override { std::lock_guard<std::mutex> g(mu_); return fp_; }
    HostStatus status() const override {
        std::lock_guard<std::mutex> g(mu_);
        if (link_ != Link::Connected) return HostStatus();
        HostStatus s = st_;
        s.valid = true;
        s.host = host_;
        if (haveFacts_) {        // the server's own facts, read over SSH (the agent's when it gives them)
            if (s.os.empty()) s.os = os_;
            if (s.arch.empty()) s.arch = arch_;
            if (s.firewall.empty()) s.firewall = fw_;
            if (!s.cores) s.cores = cores_;
            if (!s.memTotalMb) { s.memTotalMb = memTotal_; s.memAvailMb = memAvail_; }
            if (s.diskFreeGb <= 0) s.diskFreeGb = diskGb_;
            if (!s.uptimeS) s.uptimeS = uptime_;
            if (s.load.empty()) s.load = load_;
        }
        if (s.cpu < 0 && !s.load.empty() && s.cores > 0) s.cpu = std::min(100.0, 100.0 * s.load[0] / s.cores);
        return s;
    }
    void SetHost(int id) override {
        if (id < 1 || id == host_) return;
        host_ = id;
        reWatch_ = true;
        std::lock_guard<std::mutex> g(mu_);
        // until the new host's watch answers: the server's part stays, the host's own from the list of hosts (feed stays
        // empty until that answer)
        HostStatus s;
        s.host = id;
        s.valid = st_.valid; s.agent = st_.agent; s.package = st_.package; s.program = st_.program; s.unitsOff = st_.unitsOff; s.hosts = st_.hosts; s.hostsRead = st_.hostsRead; s.black = st_.black; s.white = st_.white; s.whiteOnly = st_.whiteOnly; s.kickOk = st_.kickOk;
        s.schedule = st_.schedule; s.budget = st_.budget; s.os = st_.os; s.arch = st_.arch; s.firewall = st_.firewall; s.cores = st_.cores; s.memTotalMb = st_.memTotalMb;
        s.memAvailMb = st_.memAvailMb; s.diskFreeGb = st_.diskFreeGb; s.uptimeS = st_.uptimeS; s.load = st_.load; s.cpu = st_.cpu;
        for (const auto& h : st_.hosts) if (h.id == id) { s.state = h.state; s.reason = h.reason; s.room = h.name; s.maxPlayers = h.maxPlayers; }
        st_ = std::move(s);
    }
    int Host() const override { return host_; }

    void Call(const std::string& cmd, const Json& args, Done done) override {
        AgentCall c;
        std::string err;
        if (!agent::Map(cmd, args, host_, c, err)) {
            std::lock_guard<std::mutex> g(mu_);
            results_.push_back({std::move(done), cmd, Json(), false, err, Json()});
            return;
        }
        std::lock_guard<std::mutex> g(mu_);
        if (link_ != Link::Connected) { results_.push_back({std::move(done), cmd, Json(), false, "@e_notconnected", Json()}); return; }
        if (!agentOk_ && cmd != "install-check") { results_.push_back({std::move(done), cmd, Json(), false, "@e_notinstalled", Json()}); return; }
        Job j;
        j.cmd = cmd; j.call = std::move(c); j.done = std::move(done);
        jobs_.push_back(std::move(j));
        cv_.notify_all();
    }

    void Install(bool update) override {
        std::lock_guard<std::mutex> g(mu_);
        if (inst_.running) return;
        inst_ = InstallProgress();
        inst_.running = true;
        inst_.phase = update ? "@i_update" : "@i_check";
        inst_.steps = 6;
        cancelInstall_ = false;
        Job j;
        j.install = true;
        jobs_.push_back(std::move(j));
        cv_.notify_all();
    }
    void CancelInstall() override { cancelInstall_ = true; }
    InstallProgress install() const override {
        std::lock_guard<std::mutex> g(mu_);
        InstallProgress p = inst_;
        if (p.running && !p.buildStage.empty())
            p.phase = "@i_building|" + std::to_string(p.buildPct) + "|" + std::to_string((plat::TickMs() - p.buildSince) / 60000) + "|@mb_" + p.buildStage;
        return p;
    }
    std::vector<Json> TakeEvents() override { std::lock_guard<std::mutex> g(mu_); std::vector<Json> v; v.swap(events_); return v; }
    void Pump() override {
        std::deque<Result> rs;
        { std::lock_guard<std::mutex> g(mu_); rs.swap(results_); }
        for (auto& r : rs) {
            if (!r.done) continue;
            if (r.ok && agent::Writes(r.cmd)) applog::Line('I', "done: " + r.cmd);
            if (!r.ok) { applog::Failed(r.cmd, r.error); r.done(false, r.answer.kind == Json::Obj ? r.answer : Json::Object(), r.error); continue; }
            Json out;
            std::string err;
            if (agent::Answer(r.cmd, r.answer, r.ctx, out, err)) r.done(true, out, "");
            else r.done(false, Json::Object(), err);
        }
    }
    void SetPackage(const InstallSources& src) override { std::lock_guard<std::mutex> g(mu_); src_ = src; }

private:
    struct Job { std::string cmd; AgentCall call; Done done; bool install = false; };
    struct Result { Done done; std::string cmd; Json answer; bool ok; std::string error; Json ctx; };

    void Set(Link l, const std::string& m) { { std::lock_guard<std::mutex> g(mu_); link_ = l; msg_ = m; } plat::Wake(); }
    // Everything on the server runs as root: a user of another name (ubuntu, debian: what rented servers often give) goes
    // through sudo, without a password when the server allows it, else with his: the first line of the command's input
    // (-k: a password given a moment ago is not remembered, so the line is always read, never left to the command)
    enum { SUDO_UNKNOWN, SUDO_ROOT, SUDO_FREE, SUDO_ASKS };
    bool FindSudo(Ssh& ssh, std::string& why);
    std::string Root(const std::string& cmd) const { return sudo_ == SUDO_FREE ? "sudo -n " + cmd : sudo_ == SUDO_ASKS ? "sudo -k -S -p '' " + cmd : cmd; }
    std::string RootIn(const std::string& input = "") const { return sudo_ == SUDO_ASKS ? cfg_.password + "\n" + input : input; }
    void Facts(Ssh& ssh);
    void WatchLoop();
    void WorkLoop();
    void DoInstall(Ssh& ssh);
    void ILog(const std::string& line) {
        std::lock_guard<std::mutex> g(mu_);
        inst_.lines.push_back(line);
        if (inst_.lines.size() > 400) inst_.lines.erase(inst_.lines.begin());
    }

    SshConfig cfg_;
    InstallSources src_;
    std::thread watch_, work_;
    std::atomic<bool> stop_{false}, running_{false}, cancelInstall_{false}, reWatch_{false}, installDone_{false};
    std::atomic<int> host_{1};
    std::atomic<int> sudo_{SUDO_UNKNOWN};
    std::atomic<bool> newPw_{false};
    mutable std::mutex mu_;
    std::condition_variable cv_;
    Link link_ = Link::Idle;
    std::string msg_, fp_;
    HostStatus st_;
    bool agentOk_ = false;
    std::deque<Job> jobs_;
    std::deque<Result> results_;
    std::vector<Json> events_;
    InstallProgress inst_;
    bool haveFacts_ = false;
    std::string os_, arch_, fw_;
    int cores_ = 0, memTotal_ = 0, memAvail_ = 0, uptime_ = 0;
    double diskGb_ = 0;
    std::vector<double> load_;
};

bool SshServer::FindSudo(Ssh& ssh, std::string& why) {
    if (sudo_ != SUDO_UNKNOWN) return true;
    if (cfg_.user == "root") { sudo_ = SUDO_ROOT; return true; }
    std::string out;
    int rc = ssh.Exec("sudo -k -n true", "", out, nullptr, 20000);
    if (rc == 0) { sudo_ = SUDO_FREE; return true; }
    if (rc < 0) { why = ssh.errText(); return false; }
    if (rc == 127) { why = "@e_sudo_none|" + cfg_.user; return false; }
    if (cfg_.password.empty()) { why = "@e_sudo_ask|" + cfg_.user; return false; }
    rc = ssh.Exec("sudo -k -S -p '' true", cfg_.password + "\n", out, nullptr, 20000);
    if (rc == 0) { sudo_ = SUDO_ASKS; return true; }
    why = rc < 0 ? ssh.errText() : "@e_sudo_refused|" + cfg_.user;
    return false;
}

// the server's facts in one command (any Linux): its system, processors, memory, disk, load, firewall
void SshServer::Facts(Ssh& ssh) {
    std::string out;
    const char* cmd =
        "sh -c '. /etc/os-release 2>/dev/null; echo \"os=$PRETTY_NAME\"; echo \"arch=$(uname -m)\"; echo \"cores=$(nproc)\";"
        " awk \"/MemTotal/{print \\\"memtotal=\\\"int(\\$2/1024)} /MemAvailable/{print \\\"memavail=\\\"int(\\$2/1024)}\" /proc/meminfo;"
        " echo \"disk=$(df -Pk / | awk \"NR==2{print \\$4}\")\"; echo \"uptime=$(cut -d. -f1 /proc/uptime)\"; echo \"load=$(cut -d\" \" -f1-3 /proc/loadavg)\";"
        " if command -v ufw >/dev/null; then echo fw=ufw; elif command -v firewall-cmd >/dev/null; then echo fw=firewalld; else echo fw=none; fi'";
    if (ssh.Exec(Root(cmd), RootIn(), out, nullptr, 15000) != 0) return;
    std::istringstream in(out);
    std::string line;
    std::lock_guard<std::mutex> g(mu_);
    while (std::getline(in, line)) {
        const size_t eq = line.find('=');
        if (eq == std::string::npos) continue;
        const std::string k = line.substr(0, eq), v = line.substr(eq + 1);
        if (k == "os") os_ = v;
        else if (k == "arch") arch_ = v;
        else if (k == "cores") cores_ = atoi(v.c_str());
        else if (k == "memtotal") memTotal_ = atoi(v.c_str());
        else if (k == "memavail") memAvail_ = atoi(v.c_str());
        else if (k == "disk") diskGb_ = atof(v.c_str()) / 1048576.0;
        else if (k == "uptime") uptime_ = atoi(v.c_str());
        else if (k == "fw") fw_ = v;
        else if (k == "load") { load_.clear(); std::istringstream l(v); double x; while (l >> x) load_.push_back(x); }
    }
    haveFacts_ = !arch_.empty();
}

void SshServer::WatchLoop() {
    Ssh ssh;
    uint64_t factsAt = 0, evAt = 0;
    int evHost = 0;
    double since = -1;                           // the server's clock (ms): the newest event seen
    std::set<std::string> atSince;               // the events seen at that very time (no event twice)
    // A busy server that lets one answer wait too long is not lost: this loop's link is made again without a word for a
    // minute, and the pages and the orders (they have their own link) go on. A server that cannot be reached is said at once.
    uint64_t goodAt = 0;                         // its last answer, 0 none yet
    int ended = 0;                               // sign-ins in a row whose connection ended without an answer
    const auto lost = [&](const std::string& why, int waitMs) {
        const bool quiet = goodAt && plat::TickMs() - goodAt < 60000;
        if (!quiet) { goodAt = 0; Set(Link::Error, why); }
        SleepStop(stop_, quiet ? 500 : waitMs);
    };
    while (!stop_) {
        if (!ssh.IsOpen()) {
            if (!goodAt) Set(Link::Connecting, "");
            if (!ssh.Open(cfg_, 10000)) {
                const SshErr e = ssh.err();
                if (e == SshErr::HostKeyUnknown || e == SshErr::HostKeyChanged) {
                    { std::lock_guard<std::mutex> g(mu_); fp_ = ssh.fingerprint(); }
                    Set(e == SshErr::HostKeyUnknown ? Link::NeedTrust : Link::KeyChanged, ssh.errText());
                    return;                               // the page asks, then starts again
                }
                if (e == SshErr::Auth) { Set(Link::AuthFailed, ssh.errText()); return; }
                if (e == SshErr::AuthEnded) {             // once more by itself, not for ever: a server bans who knocks again and again
                    const bool wasIn = goodAt && plat::TickMs() - goodAt < 60000;
                    if (!wasIn && ++ended > 1) { Set(Link::AuthFailed, ssh.errText()); return; }
                    SleepStop(stop_, wasIn ? 5000 : 3000);
                    continue;
                }
                if (e != SshErr::Resolve && e != SshErr::Connect) { lost(ssh.errText(), 5000); continue; }
                goodAt = 0;
                Set(Link::Unreachable, ssh.errText());
                SleepStop(stop_, 5000);
                continue;
            }
            ended = 0;
            std::string why;
            if (ssh.PasswordExpired()) {
                if (cfg_.useKey || cfg_.newPassword.empty()) { Set(Link::AuthFailed, cfg_.useKey ? "@e_pw_console" : "@e_pw_expired"); return; }
                if (!ssh.ChangePassword(cfg_.password, cfg_.newPassword, why)) { Set(Link::AuthFailed, "@e_pw_change|" + why); return; }
                { std::lock_guard<std::mutex> g(mu_); cfg_.password = cfg_.newPassword; cfg_.newPassword.clear(); }
                newPw_ = true;
                ssh.Close();                              // (signed in again with it)
                continue;
            }
            if (!FindSudo(ssh, why)) {
                if (!ssh.IsOpen()) { lost(why, 3000); continue; }
                Set(Link::AuthFailed, why);               // (signed in, but not as root: nothing can be done there)
                return;
            }
            Facts(ssh);
            factsAt = plat::TickMs();
        }
        // the agent installed? (not yet: connected all the same, the pages offer INSTALL)
        std::string out;
        const int rc = ssh.Exec(Root(agent::VersionLine()), RootIn(), out, nullptr, 20000);
        if (rc < 0) { lost(ssh.errText(), 3000); continue; }
        Json v;
        const bool have = rc == 0 && Answered(out, v) && v["ok"].Truthy();
        // (it was there a moment ago and failed now, on a server short of memory for instance: asked again, not "not installed")
        if (!have && agentOk_ && rc != 127 && goodAt && plat::TickMs() - goodAt < 60000) { SleepStop(stop_, 1000); continue; }
        goodAt = plat::TickMs();
        {
            std::lock_guard<std::mutex> g(mu_);
            agentOk_ = have;
            link_ = Link::Connected; msg_.clear();
            if (!have) { st_ = HostStatus(); st_.valid = true; }
            else agent::Version(v, st_);
        }
        if (!have) {
            // look again in 8 s, at once when our installation ends (the same connection)
            for (int i = 0; i < 80 && !stop_ && ssh.IsOpen() && !installDone_; ++i) SleepStop(stop_, 100);
            installDone_ = false;
            if (plat::TickMs() - factsAt > 60000 && ssh.IsOpen()) { Facts(ssh); factsAt = plat::TickMs(); }
            continue;
        }
        // the host shown and the server: the agent's watch (the project's notes: one line a second on one channel, the
        // status and the Game Report's new events), MGO1 Host's way; again at once for another host, and every minute
        // (the agent's version: an update from elsewhere). An agent before the contract's version 1.2 has no watch: the
        // status is then asked for every second and the events every 2 s.
        uint64_t versionAt = plat::TickMs();
        bool canWatch = true;
        while (!stop_ && ssh.IsOpen()) {
            const int host = host_;
            reWatch_ = false;
            if (host != evHost) { evHost = host; since = -1; atSince.clear(); evAt = 0; }
            if (canWatch) {
                Json bad;
                bool first = since < 0;
                ssh.Stream(Root(agent::WatchLine(host, since)), [&](const std::string& line) {
                    Json j;
                    if (!Json::Parse(line, j)) return !stop_ && !reWatch_;          // (not the agent's: a shell's line)
                    goodAt = plat::TickMs();
                    if (!j["ok"].Truthy()) { bad = j; return false; }
                    std::lock_guard<std::mutex> g(mu_);
                    if (host == host_) {
                        HostStatus st = st_;
                        agent::Status(j["status"], st);
                        st.feed = "watch";
                        const bool news = st.state != st_.state || st.reason != st_.reason || st.players.size() != st_.players.size() || !st_.hostsRead || j["events"].Size() > 0;
                        st_ = std::move(st);
                        if (news) plat::Wake();
                    }
                    // the events: none twice (a new watch starts at the newest one seen), none older than the first line's
                    // second (the page reads the older ones itself)
                    if (first) since = j["t"].Dbl() - 1000;
                    for (const Json& ev : j["events"].a) {
                        const double t = ev["t"].Dbl();
                        const std::string id = ev.Dump();
                        if (!first && (t < since || (t == since && atSince.count(id)))) continue;
                        if (t > since) { since = t; atSince.clear(); }
                        atSince.insert(id);
                        if (host == host_) events_.push_back(ev);
                    }
                    first = false;
                    if (events_.size() > 20000) events_.erase(events_.begin(), events_.begin() + 10000);
                    link_ = Link::Connected; msg_.clear();
                    return !stop_ && !reWatch_ && !installDone_ && plat::TickMs() - versionAt < 60000;
                }, stop_, 20000, RootIn());
                if (bad.kind != Json::Null) {
                    if (bad["code"].Text() == "unknown_cmd") { canWatch = false; continue; }      // an older agent: polled
                    // the agent refused (not installed any more, no such host ...): the list of hosts, its words shown
                    std::string hout;
                    Json hl;
                    if (ssh.Exec(Root(agent::HostsLine()), RootIn(), hout, nullptr, 20000) < 0) break;
                    {
                        std::lock_guard<std::mutex> g(mu_);
                        HostStatus st = st_;
                        st.valid = true;
                        if (Answered(hout, hl) && hl["ok"].Truthy()) agent::Hosts(hl, st);
                        st.state = "offline"; st.reason.clear(); st.players.clear(); st.room.clear();
                        st_ = std::move(st);
                        msg_ = agent::Error(bad);
                    }
                    SleepStop(stop_, 2000);
                    break;                                                            // the agent's version again
                }
                if (!ssh.IsOpen()) break;
            } else {
                const uint64_t t0 = plat::TickMs();
                std::string sout;
                if (ssh.Exec(Root(agent::StatusLine(host)), RootIn(), sout, nullptr, 20000) < 0) break;
                goodAt = plat::TickMs();
                Json j;
                if (Answered(sout, j)) {
                    if (j["ok"].Truthy()) {
                        std::lock_guard<std::mutex> g(mu_);
                        if (host == host_) {
                            HostStatus st = st_;
                            agent::Status(j, st);
                            st.feed = "poll";
                            st_ = std::move(st);
                        }
                        link_ = Link::Connected; msg_.clear();
                    } else {
                        std::string hout;
                        Json hl;
                        if (ssh.Exec(Root(agent::HostsLine()), RootIn(), hout, nullptr, 20000) < 0) break;
                        std::lock_guard<std::mutex> g(mu_);
                        HostStatus st = st_;
                        st.valid = true;
                        if (Answered(hout, hl) && hl["ok"].Truthy()) agent::Hosts(hl, st);
                        st.state = "offline"; st.reason.clear(); st.players.clear(); st.room.clear();
                        st_ = std::move(st);
                        msg_ = agent::Error(j);
                    }
                }
                if (plat::TickMs() - evAt >= 2000) {
                    evAt = plat::TickMs();
                    Json req = Json::Object();
                    req.Set("since", since < 0 ? 9.0e15 : since).Set("limit", since < 0 ? 1 : 500);
                    std::string eout;
                    if (ssh.Exec(Root(agent::EventsLine(host)), RootIn(req.Dump()), eout, nullptr, 20000) < 0) break;
                    Json e;
                    if (Answered(eout, e) && e["ok"].Truthy()) {
                        if (since < 0) since = e["now"].Dbl();          // from now on (the page reads the older ones itself)
                        else {
                            std::lock_guard<std::mutex> g(mu_);
                            for (const Json& ev : e["events"].a) {
                                const double t = ev["t"].Dbl();
                                const std::string id = ev.Dump();
                                if (t < since || (t == since && atSince.count(id))) continue;
                                if (t > since) { since = t; atSince.clear(); }
                                atSince.insert(id);
                                if (host == host_) events_.push_back(ev);
                            }
                            if (events_.size() > 20000) events_.erase(events_.begin(), events_.begin() + 10000);
                        }
                    }
                }
                const uint64_t spent = plat::TickMs() - t0;
                for (uint64_t w = spent; w < 1000 && !stop_ && !reWatch_; w += 100) plat::SleepMs(100);
            }
            bool needFacts;
            { std::lock_guard<std::mutex> g(mu_); needFacts = st_.os.empty(); }
            if (needFacts && plat::TickMs() - factsAt > 60000) { Facts(ssh); factsAt = plat::TickMs(); }
            // the agent's version again now and then (an update from elsewhere), at once after our installation
            if (installDone_ || plat::TickMs() - versionAt > 60000) { installDone_ = false; break; }
        }
        if (!stop_ && !ssh.IsOpen()) lost(ssh.errText(), 2000);
    }
}

void SshServer::WorkLoop() {
    Ssh ssh;
    uint64_t lastUse = 0;
    while (!stop_) {
        Job job;
        {
            std::unique_lock<std::mutex> g(mu_);
            cv_.wait_for(g, std::chrono::milliseconds(500), [this] { return stop_ || !jobs_.empty(); });
            if (stop_) break;
            if (jobs_.empty()) continue;
            job = std::move(jobs_.front());
            jobs_.pop_front();
        }
        // a link quiet for a minute may be gone without a word (a router's NAT): a new one
        if (ssh.IsOpen() && plat::TickMs() - lastUse > 60000) ssh.Close();
        lastUse = plat::TickMs();
        std::string why;
        if (!ssh.IsOpen() && !ssh.Open(cfg_, 10000)) why = ssh.errText();
        if (why.empty()) FindSudo(ssh, why);
        if (!why.empty()) {
            std::lock_guard<std::mutex> g(mu_);
            if (job.install) { inst_.running = false; inst_.done = true; inst_.ok = false; inst_.error = why; }
            else results_.push_back({std::move(job.done), job.cmd, Json(), false, why, Json()});
            plat::Wake();
            continue;
        }
        if (job.install) {
            DoInstall(ssh);
            lastUse = plat::TickMs();
            continue;
        }
        const std::string line = Root(job.call.line), input = RootIn(job.call.input);
        std::string out, err;
        int rc = ssh.Exec(line, input, out, &err, job.call.timeoutMs);
        // not run (the link was gone): once more on a new link; a command that ran is not run twice
        if (rc == -1 && !ssh.IsOpen() && ssh.Open(cfg_, 10000)) rc = ssh.Exec(line, input, out, &err, job.call.timeoutMs);
        lastUse = plat::TickMs();
        Result r{std::move(job.done), job.cmd, Json(), true, "", job.call.ctx};
        Json j;
        if (rc < 0) { r.ok = false; r.error = ssh.errText(); }
        else if (!Answered(out, j)) {
            const std::string last = LastWords(out.empty() ? err : out);
            r.ok = false;
            r.error = last.empty() ? "@ae_noanswer" : "@ae_answer|" + last;
        } else if (!j["ok"].Truthy()) {
            r.ok = false;
            r.error = agent::Error(j);
            r.answer = j;                                // (its code and arguments, for a page that has a question for the owner)
        } else r.answer = j;
        std::lock_guard<std::mutex> g(mu_);
        results_.push_back(std::move(r));
        plat::Wake();
    }
}

// ---- installation (MGO1 Host's, for MPO Host's package): the server program's files, the owner's disc image (only when the
// server does not hold the same one), then install.sh with its output live ------------------------------------------------
void SshServer::DoInstall(Ssh& ssh) {
    auto phase = [&](const char* p, int step) { std::lock_guard<std::mutex> g(mu_); inst_.phase = p; inst_.step = step; };
    auto fail = [&](const std::string& e) {
        std::lock_guard<std::mutex> g(mu_);
        inst_.running = false; inst_.done = true; inst_.ok = false; inst_.error = e;
    };
    InstallSources src;
    { std::lock_guard<std::mutex> g(mu_); src = src_; }
    // 1. the server
    phase("@i_check", 0);
    // (what follows a line of our own: a shell's start-up file may print before it)
    auto after = [](const std::string& text, const char* mark) {
        const size_t at = text.rfind(mark);
        return at == std::string::npos ? std::string() : text.substr(at + strlen(mark));
    };
    std::string out;
    int rc = ssh.Exec("sh -c 'echo \"MPOHOST_HOME=$HOME\"'", "", out, nullptr, 20000);
    std::string home = after(out, "MPOHOST_HOME=");
    home = home.substr(0, home.find_first_of("\r\n"));
    if (rc < 0) { fail("@ie_checks|" + ssh.errText()); return; }
    if (home.size() < 2 || home[0] != '/') { fail("@ie_prepare|" + home); return; }
    rc = ssh.Exec(Root("sh -c " + ShellQuote("echo MPOHOST_CHECK; uname -m; id -u; . /etc/os-release; echo \"$ID $VERSION_ID\"; df -Pk " + agent::InstallRoot() + " " +
                                             ShellQuote(home) + " /tmp 2>/dev/null | awk \"NR>1{print \\$4}\" | sort -n | head -1")),
                  RootIn(), out, nullptr, 20000);
    if (rc != 0) { fail("@ie_checks|" + ssh.errText()); return; }
    std::vector<std::string> v;
    { std::istringstream in(after(out, "MPOHOST_CHECK\n")); std::string l; while (std::getline(in, l)) v.push_back(l); }
    if (v.size() < 4) { fail("@ie_answer"); return; }
    ILog("@il_server|" + v[0] + "|" + v[2] + "|" + std::to_string(atoll(v[3].c_str()) / 1024));
    std::string unfit, untried;
    if (!agent::ServerFits(v[0], v[2], unfit, untried)) { fail(unfit); return; }      // (before the disc image is sent)
    if (!untried.empty()) ILog(untried);
    if (v[1] != "0") { fail("@ie_root"); return; }
    // MGO1 Host runs there: asked before anything is sent, while the owner is still in front of it
    if (!src.stopMgo1 && !src.serverDir.empty())
        if (const std::string look = PackFile(src.serverDir, "mgo1.sh"); !look.empty()) {
            out.clear();
            if (ssh.Exec(Root(agent::Mgo1Line(look)), RootIn(), out, nullptr, 30000) == 0)
                if (const std::string q = agent::Mgo1Question(out); !q.empty()) {
                    fail("@mgo1_kept");
                    std::lock_guard<std::mutex> g(mu_);
                    inst_.ask = q;
                    return;
                }
        }
    // 2. the files: the server package (install.sh and the rest of the folder) and the disc images given
    phase("@i_files", 1);
    PackStream pack;
    if (src.serverDir.empty() || !pack.Open(src.serverDir)) { fail("@ie_package"); return; }
    struct Up { std::string local, remote; int mode; std::string data; bool cso = false; uint64_t size = 0, from = 0;   // from: so much of it is there
        uint64_t Size() const { return cso ? size : local.empty() ? data.size() : plat::FileSize(local); } };
    std::vector<Up> ups;
    const std::string stage = agent::StageDir(home);
    // 3. the disc images: sent only when the server does not hold that disc already (install-check: the same id and size)
    phase("@i_compare", 2);
    out.clear();
    std::map<std::string, uint64_t> remoteSize;               // disc id -> its size on the server
    if (ssh.Exec(Root(agent::InstallCheckLine()), RootIn(), out, nullptr, 120000) == 0) {
        Json ic;
        if (Answered(out, ic) && ic["ok"].Truthy())
            for (const Json& d : ic["discs"].a) remoteSize[d["id"].Text()] = (uint64_t)d["size"].Dbl();
    }
    std::vector<std::pair<std::string, std::string>> discs;    // (id, local path) sent
    for (const auto& d : src.discs) {
        if (d.second.empty() || !plat::IsFile(d.second)) continue;
        // the server's tools read a plain ISO only: a CSO goes up unpacked (its size: the disc's)
        disc::Image im;
        const bool cso = im.Open(d.second, nullptr) && im.IsCso();
        const uint64_t size = cso ? im.Size() : plat::FileSize(d.second);
        if (remoteSize.count(d.first) && remoteSize[d.first] == size) { ILog("@il_disc_same|" + d.first); continue; }
        discs.push_back(d);
        ups.push_back({d.second, stage + "/discs/" + d.first + ".iso", 0644, "", cso, size});
    }
    // what an attempt that was stopped has left of them: their first bytes, sent in order. The last megabyte there is compared with
    // the same place of the image here; then only the rest is sent
    std::string keep;
    out.clear();
    if (!ups.empty() && ssh.Exec("sh -c " + ShellQuote("cd " + ShellQuote(stage + "/discs") + " 2>/dev/null || exit 0; for f in *.iso; do [ -f \"$f\" ] || continue; "
                                 "echo \"MPOHOST_PART $f $(wc -c < \"$f\") $(tail -c 1048576 \"$f\" | sha256sum | cut -c1-64)\"; done"), "", out, nullptr, 60000) == 0) {
        std::istringstream in(out);
        std::string l;
        while (std::getline(in, l)) {
            char name[64], sum[65];
            unsigned long long n = 0;
            if (sscanf(l.c_str(), "MPOHOST_PART %63s %llu %64[0-9a-f]", name, &n, sum) != 3 || !n) continue;
            for (Up& u : ups)
                if (u.remote == stage + "/discs/" + name && n <= u.size && ImageSum(u.local, u.cso, n) == sum) {
                    u.from = n;
                    keep += std::string(keep.empty() ? "" : "|") + name;
                }
        }
    }
    if (src.discs.empty()) ILog("@il_no_disc");
    // the owner's saves, each folder as a .zip made in memory: install.sh --save makes each the host's save of its disc once
    // the server's build is there (the project's notes)
    std::vector<std::string> saveNames;
    for (const auto& sv : src.saves) {
        std::string disc = sv.first, zip, why;
        if (!ZipSave(sv.second, disc, zip, why)) { ILog(why); continue; }
        saveNames.push_back(disc + ".zip");
        ups.push_back({"", stage + "/saves/" + disc + ".zip", 0600, std::move(zip), false, 0});
    }
    uint64_t total = pack.Total();
    for (const auto& u : ups) total += u.Size();
    // 4. the upload
    phase("@i_send", 3);
    // the folder is the user's own (the files are sent as him), for him only; an earlier one goes as root (install.sh ran in it)
    if (keep.empty()) ssh.Exec(Root("rm -rf " + ShellQuote(stage)), RootIn(), out, nullptr, 60000);
    else ssh.Exec(Root("sh -c " + ShellQuote("rm -rf " + ShellQuote(stage + "/server") + " " + ShellQuote(stage + "/saves") + "; cd " + ShellQuote(stage + "/discs") +
                                             " && for f in *; do case \"$f\" in " + keep + ") ;; *) rm -rf \"./$f\" ;; esac; done")), RootIn(), out, nullptr, 60000);
    std::string mk = "umask 077; mkdir -p";
    for (const char* d : {"/server", "/discs", "/saves"}) mk += " " + ShellQuote(stage + d);
    rc = ssh.Exec("sh -c " + ShellQuote(mk), "", out, nullptr, 60000);
    if (rc != 0) { fail("@ie_prepare|" + stage); return; }
    auto sent = [&](uint64_t base, uint64_t d) {
        std::lock_guard<std::mutex> g(mu_);
        inst_.fraction = 0.05f + 0.65f * (total ? (float)(base + d) / (float)total : 1.0f);
    };
    // the package in one stream, unpacked as it comes with its files' own modes; the server counts what it has
    ILog("@il_sending|server|" + std::to_string((pack.Total() + 1023) / 1024));
    std::string words;
    const std::string dir = ShellQuote(stage + "/server");
    rc = ssh.Send("sh -c " + ShellQuote("umask 077; tar -xp" + std::string(pack.Packed() ? "z" : "") + "f - --no-same-owner -C " + dir +
                                        " && echo MPOHOST_FILES=$(find " + dir + " -type f | wc -l)"),
                  pack.Total(), [&](char* to, size_t n) { return pack.Read(to, n); }, out, words, [&](uint64_t d, uint64_t) { sent(0, d); }, cancelInstall_);
    if (rc < 0) { fail(cancelInstall_ ? std::string("@se_cancelled") : "@ie_upload|" + (pack.Error().empty() ? ssh.errText() : pack.Error())); return; }
    const int unpacked = atoi(after(out, "MPOHOST_FILES=").c_str());
    if (rc != 0 || unpacked < 1) { fail("@ie_upload|" + SshLastLine(words)); return; }
    if (pack.Files() && unpacked != pack.Files()) { fail("@ie_files|" + std::to_string(std::abs(pack.Files() - unpacked)) + "|?"); return; }
    ILog("@il_package|" + std::to_string(unpacked));
    uint64_t base = pack.Total();
    for (const auto& u : ups) {
        const uint64_t size = u.Size();
        // (a disc image takes 10 minutes to an hour on a home line: its megabytes are shown)
        const bool disc = u.remote.rfind(stage + "/discs/", 0) == 0;
        const auto went = [&](uint64_t d, uint64_t) {
            sent(base, u.from + d);
            if (!disc) return;
            std::lock_guard<std::mutex> g(mu_);
            inst_.phase = "@i_send_disc|" + std::to_string((u.from + d) >> 20) + "|" + std::to_string((size + (1 << 20) - 1) >> 20);
        };
        ILog("@il_sending|" + u.remote.substr(stage.size() + 1) + "|" + std::to_string((size + 1023) / 1024));
        if (disc && u.from == size) { ILog("@il_disc_same|" + u.remote.substr(stage.size() + 7, u.remote.size() - stage.size() - 11)); base += size; continue; }
        bool ok;
        if (u.cso) {
            disc::Image im;
            uint64_t at = u.from;
            ok = im.Open(u.local, nullptr) && ssh.UploadStream(size - u.from, [&](char* to, size_t n) -> size_t { if (!im.ReadAt(at, (uint8_t*)to, n)) return 0; at += n; return n; },
                                                               u.remote, u.mode, went, cancelInstall_, u.from);
        } else ok = u.local.empty() ? ssh.UploadData(u.data, u.remote, u.mode, cancelInstall_) : ssh.Upload(u.local, u.remote, u.mode, went, cancelInstall_, u.from);
        if (!ok) { fail(cancelInstall_ ? std::string("@se_cancelled") : "@ie_upload|" + ssh.errText()); return; }
        base += size;
    }
    ILog("@il_sent|" + std::to_string(ups.size() + unpacked) + "|" + std::to_string(total / (1024 * 1024)));
    // 5. install.sh, its output live (its "@is_..." marks: the phase; "@ie_...": why it failed)
    phase("@i_service", 4);
    int exitCode = -1;
    std::string why;
    ssh.Stream(Root(agent::InstallLine(stage, discs, saveNames) + (src.stopMgo1 ? " --stop-mgo1" : "")) + " 2>&1; echo MPOHOST_INSTALL_EXIT=$?", [&](const std::string& raw) {
        std::string line = raw;
        while (!line.empty() && (line.back() == '\r' || line.back() == ' ')) line.pop_back();
        if (line.rfind("MPOHOST_INSTALL_EXIT=", 0) == 0) { exitCode = atoi(line.c_str() + 21); return false; }
        if ((line.rfind("@ie_", 0) == 0 || line.rfind("@mgo1_still|", 0) == 0) && why.rfind("@mb_space", 0) != 0) why = line;      // (a full disk says more than "the build failed")
        if (line.rfind("@is_pct|", 0) == 0) {
            std::lock_guard<std::mutex> g(mu_);
            inst_.fraction = 0.7f + 0.3f * std::clamp(atoi(line.c_str() + 8), 0, 100) / 100.0f;
            return !cancelInstall_;
        }
        // the game program's build (tools/build/build_host.sh): its step, percent, what stopped it
        if (line.rfind("@mh_", 0) == 0) {
            const size_t bar = line.find('|');
            const std::string mark = line.substr(4, bar == std::string::npos ? std::string::npos : bar - 4), arg = bar == std::string::npos ? "" : line.substr(bar + 1);
            if (mark == "build_pct") {
                std::lock_guard<std::mutex> g(mu_);
                inst_.buildPct = std::clamp(atoi(arg.c_str()), 0, 100);
                inst_.fraction = 0.7f + 0.27f * inst_.buildPct / 100.0f;
            } else if (mark == "build") {
                {
                    std::lock_guard<std::mutex> g(mu_);
                    if (!inst_.buildSince) inst_.buildSince = plat::TickMs();
                    inst_.buildStage = arg == "done" ? "" : arg;
                }
                if (arg != "done") ILog("@mb_" + arg);
            } else if (mark == "space") {
                why = "@mb_space|" + arg;
                ILog(why);
            } else ILog("@mb_" + mark + "|" + arg);                 // (error, built)
            return !cancelInstall_;
        }
        if (line.rfind("@is_", 0) == 0) { std::lock_guard<std::mutex> g(mu_); inst_.buildStage.clear(); inst_.phase = line; }     // (what it does now: a step can take minutes)
        if (line.rfind("@iw_parts|", 0) == 0) { std::lock_guard<std::mutex> g(mu_); inst_.without = line; }
        if (!line.empty()) ILog(line);
        return !cancelInstall_;
    }, cancelInstall_, 3600000, RootIn());
    if (exitCode != 0) { fail(exitCode < 0 ? "@ie_unfinished|" + ssh.errText() : !why.empty() ? why : "@ie_failed|" + std::to_string(exitCode)); return; }
    // 6. done: the stage folder goes, the watch finds the agent
    phase("@i_done", 5);
    if (!ssh.IsOpen()) ssh.Open(cfg_, 10000);
    ssh.Exec(Root("rm -rf " + ShellQuote(stage)), RootIn(), out, nullptr, 60000);
    installDone_ = true;
    std::lock_guard<std::mutex> g(mu_);
    inst_.running = false; inst_.done = true; inst_.ok = true; inst_.fraction = 1;
}

}  // namespace

std::unique_ptr<ServerApi> MakeSshServer() { return std::make_unique<SshServer>(); }
