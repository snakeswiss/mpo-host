// The Game Report kept on this PC by itself, as MGO1 Host keeps it (app.h): one file a day for each host of the server,
// <Documents>/MPO Host/Game Report/<server>/Host <N>/<YYYY-MM-DD>.log (this PC's dates), in the program's language. Every
// 30 s each host is asked for what came since the last line written (Config::reportAt, kept over a restart of the
// program); the server keeps 31 days, so the days missed while the program was closed are written at the next connection.
#include "app.h"
#include "i18n.h"
#include "platform.h"
#include <algorithm>
#include <cstring>
#include <ctime>

std::string Report_SafeName(const std::string& s);

static std::string Stamp(long long ms) {
    struct tm lt{};
    char b[32] = "";
    if (plat::LocalTime((time_t)(ms / 1000), lt)) strftime(b, sizeof b, "%Y-%m-%d %H:%M:%S", &lt);
    return b;
}

std::string App::GameFilesDir(int host) const { return plat::Join(cfg.ReportDir(), Report_SafeName(ServerName()), "Host " + std::to_string(host)); }

// the time of the last line in a folder's newest file (a program installed anew does not write the same days again); 0: none
static long long LastWritten(const std::string& dir) {
    std::string newest;
    for (const std::string& n : plat::List(dir, false)) if (n.size() == 14 && n.compare(10, 4, ".log") == 0) newest = std::max(newest, n);
    FILE* f = newest.empty() ? nullptr : plat::Open(plat::Join(dir, newest), "rb");
    if (!f) return 0;
    long long t = 0;
    char line[2048];
    while (fgets(line, sizeof line, f)) {
        struct tm lt{};
        const char* p = !strncmp(line, "\xEF\xBB\xBF", 3) ? line + 3 : line;
        if (sscanf(p, "%d-%d-%d %d:%d:%d", &lt.tm_year, &lt.tm_mon, &lt.tm_mday, &lt.tm_hour, &lt.tm_min, &lt.tm_sec) != 6) continue;
        lt.tm_year -= 1900; lt.tm_mon -= 1; lt.tm_isdst = -1;
        const time_t s = mktime(&lt);
        if (s > 0) t = (long long)s * 1000 + 999;
    }
    fclose(f);
    return t;
}

void App::GameFilesTick() {
    if (demo_ || !server_ || server_->IsStub() || (cfg.proof && cfg.reportDir.empty()) || !Connected()) return;
    const ServerEntry* e = cfg.Current();
    const HostStatus st = Status();
    if (!e || st.agent.empty()) return;
    const double now = ImGui::GetTime();
    const bool all = now - gameFilesAt_ > 30;
    if (all) gameFilesAt_ = now;
    for (const HostEntry& h : st.hosts) {
        const std::string key = e->Key() + "#" + std::to_string(h.id);
        GameFile& g = gameFiles_[key];
        if (g.busy || !(all || g.more)) continue;
        g.busy = true;
        g.more = false;
        const std::string dir = GameFilesDir(h.id);
        long long since = cfg.reportAt.count(key) ? cfg.reportAt[key] : LastWritten(dir);
        if (!since) since = plat::NowMs() - 32LL * 86400 * 1000;
        server_->Call("events", Json::Object().Set("host", h.id).Set("since", (double)since).Set("limit", 2000), [this, key, dir, since, game = h.game](bool ok, const Json& r, const std::string&) {
            GameFile& f = gameFiles_[key];
            f.busy = false;
            if (!ok) return;
            // a line is written up to a second after its moment: the last 3 s wait for the next time, so that none comes too late
            const long long settled = (long long)r["now"].Dbl() - 3000;
            std::vector<Json> list;
            for (const Json& ev : r["events"].a) if ((long long)ev["t"].Dbl() <= settled) list.push_back(ev);
            const int n = WriteGameFile(key, dir, since, list, game);
            f.more = n > 0 && r["more"].Truthy();
            if (n > 0) cfg.Save();
        });
    }
}

int App::WriteGameFile(const std::string& key, const std::string& dir, long long since, const std::vector<Json>& events, int game) {
    GameFile& g = gameFiles_[key];
    // (an answer that comes late, after a new connection asked again: only what is not written yet)
    long long cursor = cfg.reportAt.count(key) ? std::max(since, cfg.reportAt[key]) : since;
    FILE* f = nullptr;
    std::string day;
    int n = 0;
    for (const Json& e : events) {
        const long long t = (long long)e["t"].Dbl();
        const std::string same = e.Dump();
        // (the server gives the events of the cursor's own millisecond again: those written are known, or, after a restart, skipped)
        if (t < cursor || (t == cursor && (g.atCursor.empty() || g.atCursor.count(same)))) continue;
        const std::string at = Stamp(t);
        if (!f || at.compare(0, 10, day) != 0) {
            if (f) fclose(f);
            day = at.substr(0, 10);
            plat::MakeDirs(dir);
            const std::string path = plat::Join(dir, day + ".log");
            const bool fresh = !plat::IsFile(path);
            f = plat::Open(path, "ab");
            if (!f) break;
            if (fresh) fputs("\xEF\xBB\xBF", f);          // (UTF-8, for Notepad)
        }
        if (fprintf(f, "%s  %s\r\n", at.c_str(), EventText(e, nullptr, game).c_str()) < 0) break;      // (a full disk: from here again next time)
        if (t > cursor) { cursor = t; g.atCursor.clear(); }
        g.atCursor.insert(same);
        ++n;
    }
    if (f) fclose(f);
    if (n) cfg.reportAt[key] = cursor;
    return n;
}
