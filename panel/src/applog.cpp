// applog.h
#include "applog.h"
#include "platform.h"
#include <cstdio>
#include <ctime>
#include <mutex>
#include <set>

namespace applog {
namespace {
constexpr size_t kMax = 512 * 1024;
std::mutex gMu;
std::string gPath, gText;
FILE* gFile = nullptr;

// the newest half, from the start of a line
void Trim() {
    if (gText.size() <= kMax) return;
    const size_t nl = gText.find('\n', gText.size() - kMax / 2);
    gText.erase(0, nl == std::string::npos ? gText.size() - kMax / 2 : nl + 1);
    if (!gFile) return;
    fclose(gFile);
    gFile = plat::OpenPrivate(gPath, "wb");
    if (gFile) { fwrite(gText.data(), 1, gText.size(), gFile); fflush(gFile); }
}
}  // namespace

void Open(const std::string& dir) {
    std::lock_guard<std::mutex> g(gMu);
    if (gFile || !plat::MakeDirs(dir)) return;
    gPath = plat::Join(dir, "program.log");
    std::string old;
    if (FILE* f = plat::Open(gPath, "rb")) {
        char buf[65536];
        size_t n;
        while (old.size() < 4 * kMax && (n = fread(buf, 1, sizeof buf, f)) > 0) old.append(buf, n);
        fclose(f);
    }
    const std::string now = gText;
    gText = old + now;
    gFile = plat::OpenPrivate(gPath, "ab");
    if (gFile) { fwrite(now.data(), 1, now.size(), gFile); fflush(gFile); }
    Trim();
}

void Line(char level, const std::string& text) {
    std::string t = text;
    for (char& c : t) if (c == '\n' || c == '\r') c = ' ';
    if (t.size() > 600) t.resize(600);
    std::lock_guard<std::mutex> g(gMu);                     // (gmtime's result is shared: inside the lock)
    char at[40] = "";
    const time_t s = time(nullptr);
    if (const struct tm* u = gmtime(&s)) strftime(at, sizeof at, "%Y-%m-%dT%H:%M:%SZ", u);
    const std::string l = std::string(at) + " " + level + " " + t + "\n";
    gText += l;
    if (gFile) { fwrite(l.data(), 1, l.size(), gFile); fflush(gFile); }
    Trim();
}

void Failed(const std::string& cmd, const std::string& error) {
    // names of players, an account, an address stand in the arguments of these
    static const std::set<std::string> kPrivate = {"kick", "list-add", "list-remove", "host-order", "doll-order", "account-set", "account-get", "host-add", "network-set"};
    std::string e = error;
    if (kPrivate.count(cmd)) {
        const size_t bar = e.find('|');
        if (bar != std::string::npos) e.resize(bar);
        if (e.empty() || e[0] != '@') e = "(refused)";       // (the agent's own sentence may hold them)
    }
    Line('E', "call " + cmd + ": " + e);
}

std::string Text() { std::lock_guard<std::mutex> g(gMu); return gText; }

}  // namespace applog
