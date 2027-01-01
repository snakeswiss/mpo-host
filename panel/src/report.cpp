// report.h: the masking, the .zip, its check, the test's invented report.
#include "report.h"
#include "json.h"
#include "platform.h"
#include "version.h"
#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstring>
#include <functional>

namespace report {
namespace {

bool Alnum(char c) { return isalnum((unsigned char)c) != 0; }
bool Word(char c) { return Alnum(c) || c == '_'; }
bool Hex(char c) { return isxdigit((unsigned char)c) != 0; }
bool Digit(char c) { return c >= '0' && c <= '9'; }
std::string Low(std::string s) { for (char& c : s) c = (char)tolower((unsigned char)c); return s; }

// where what stands in low (its lower case when any case counts), from at on; whole: not inside a longer word
size_t Find(const std::string& hay, const std::string& what, size_t at, bool whole) {
    for (size_t p = hay.find(what, at); p != std::string::npos; p = hay.find(what, p + 1)) {
        if (!whole) return p;
        const size_t e = p + what.size();
        if ((p == 0 || !Word(hay[p - 1]) || !Word(what.front())) && (e >= hay.size() || !Word(hay[e]) || !Word(what.back()))) return p;
    }
    return std::string::npos;
}

void Replace(std::string& t, const std::string& what, const char* mask, bool whole, bool anyCase) {
    if (what.empty()) return;
    const std::string low = anyCase ? Low(t) : std::string(), w = anyCase ? Low(what) : what;
    const std::string& hay = anyCase ? low : t;
    size_t p = Find(hay, w, 0, whole);
    if (p == std::string::npos) return;
    std::string o;
    o.reserve(t.size());
    size_t from = 0;
    for (; p != std::string::npos; p = Find(hay, w, from, whole)) {
        o.append(t, from, p - from);
        o += mask;
        from = p + w.size();
    }
    o.append(t, from, std::string::npos);
    t.swap(o);
}

// A short word is hidden as a word only (hiding "abc" inside other words would eat the text); from 5 characters on, wherever
// it stands ("BOT MYACCOUNT_2").
bool Whole(const std::string& s) { return s.size() < 5; }

// a password as it stands in a JSON text too
std::vector<std::string> Forms(const std::string& s) {
    std::string q = Json::Of(s).Dump();
    q = q.size() >= 2 ? q.substr(1, q.size() - 2) : q;
    std::vector<std::string> v{s};
    if (q != s) v.push_back(q);
    return v;
}

// ---- patterns: each scanner gives the length of what starts at p (0: nothing) --------------------------------------------
// 2 hexadecimal digits, n times or more, a ':' (or '-') between them
size_t MacAt(const std::string& t, size_t p) {
    if (!Hex(t[p]) || (p && (Word(t[p - 1]) || t[p - 1] == ':' || t[p - 1] == '-'))) return 0;
    for (const char sep : {':', '-'}) {
        size_t e = p;
        int n = 0;
        while (e + 1 < t.size() && Hex(t[e]) && Hex(t[e + 1]) && (e + 2 >= t.size() || !Word(t[e + 2]))) {
            ++n;
            e += 2;
            if (e + 1 < t.size() && t[e] == sep && Hex(t[e + 1])) ++e; else break;
        }
        // (five: the server's MAC without its last byte, host/mpo-host-mac; with '-' six, a date and a time have five)
        if (e > p && t[e - 1] != sep && n >= (sep == ':' ? 5 : 6)) return e - p;
    }
    return 0;
}

// a MAC without separators, after the word "mac"
size_t BareMacAt(const std::string& t, size_t p) {
    if ((t[p] != 'm' && t[p] != 'M') || p + 4 >= t.size() || (p && Word(t[p - 1])) || Low(t.substr(p, 3)) != "mac") return 0;
    size_t e = p + 3;
    while (e < t.size() && e < p + 8 && strchr(" =:\"'", t[e])) ++e;
    size_t h = e;
    while (h < t.size() && Hex(t[h])) ++h;
    return e > p + 3 && h - e == 12 && (h >= t.size() || !Word(t[h])) ? h - p : 0;
}

size_t Ip4At(const std::string& t, size_t p, char sep, int* oct) {
    // (with '.', a letter may touch it: "ip198.51.100.77"; with '-' a word around it makes it something else)
    auto touches = [sep](char c) { return sep == '.' ? Digit(c) : Word(c); };
    if (!Digit(t[p]) || (p && (touches(t[p - 1]) || (t[p - 1] == sep && p > 1 && Digit(t[p - 2]))))) return 0;
    size_t e = p;
    for (int i = 0; i < 4; ++i) {
        size_t d = e;
        int v = 0;
        while (d < t.size() && Digit(t[d]) && d - e < 4) v = v * 10 + (t[d++] - '0');
        if (d == e || d - e > 3 || v > 255) return 0;
        oct[i] = v;
        e = d;
        if (i < 3) { if (e >= t.size() || t[e] != sep) return 0; ++e; }
    }
    if (e < t.size() && (touches(t[e]) || (t[e] == sep && e + 1 < t.size() && Digit(t[e + 1])))) return 0;
    return e - p;
}
bool Ip4Hidden(const int* o) { return o[0] != 127 && !(o[0] == 0 && o[1] == 0 && o[2] == 0 && o[3] == 0); }

size_t Ip6At(const std::string& t, size_t p) {
    if ((!Hex(t[p]) && t[p] != ':') || (p && (Word(t[p - 1]) || t[p - 1] == ':' || t[p - 1] == '.'))) return 0;
    size_t e = p, digits = 0, colons = 0;
    bool two = false;
    while (e < t.size() && (Hex(t[e]) || t[e] == ':')) {
        if (t[e] == ':') { ++colons; two = two || (e + 1 < t.size() && t[e + 1] == ':'); digits = 0; }
        else if (++digits > 4) return 0;
        ++e;
    }
    while (e > p && t[e - 1] == ':' && !(e > p + 1 && t[e - 2] == ':')) { --e; --colons; }   // ("2001:db8::7: refused")
    if (e < t.size() && Word(t[e])) return 0;
    if (!(two && colons >= 2 && colons <= 7) && colons != 7) return 0;
    const std::string a = t.substr(p, e - p);
    return a == "::" || a == "::1" ? 0 : e - p;
}

size_t MailAt(const std::string& t, size_t p) {
    auto local = [](char c) { return Alnum(c) || strchr("._%+-", c) != nullptr; };
    if (!Alnum(t[p]) || (p && local(t[p - 1]))) return 0;
    size_t e = p;
    while (e < t.size() && e - p < 65 && t[e] && local(t[e])) ++e;
    if (e >= t.size() || t[e] != '@') return 0;
    const size_t dom = ++e;
    size_t dot = 0;
    while (e < t.size() && (Alnum(t[e]) || t[e] == '-' || t[e] == '.')) { if (t[e] == '.') dot = e; ++e; }
    while (e > dom && t[e - 1] == '.') --e;
    dot = t.rfind('.', e - 1);
    if (dot == std::string::npos || dot <= dom || e - dot < 3) return 0;
    const std::string tld = Low(t.substr(dot + 1, e - dot - 1));
    // (systemd's units: mpohost@1.service)
    if (tld == "service" || tld == "timer" || tld == "slice" || tld == "socket" || !isalpha((unsigned char)tld[0])) return 0;
    return e - p;
}

// the user's folder: /home/<name>, /Users/<name>, C:\Users\<name> (also C:\\Users\\<name>): where the name starts and its length
size_t HomeAt(const std::string& t, size_t p, size_t& nameAt) {
    static const char* const kRoots[] = {"/home/", "/users/", "\\users\\", "\\\\users\\\\"};
    if (t[p] != '/' && t[p] != '\\') return 0;
    for (const char* r : kRoots) {
        const size_t n = strlen(r);
        if (p + n >= t.size() || Low(t.substr(p, n)) != r) continue;
        size_t e = p + n;
        while (e < t.size() && !strchr("/\\\"'\n\r|:;,", t[e]) && e - p - n < 64) ++e;
        const std::string name = t.substr(p + n, e - p - n);
        if (name.empty() || name == "***") return 0;
        nameAt = p + n;
        return e - p;
    }
    return 0;
}

// the value of a "password", "account" ... key (JSON, key=value, "key: value"): where it starts and its length
size_t SecretValueAt(const std::string& t, size_t p, size_t& valueAt) {
    if (t[p] != '=' && t[p] != ':') return 0;
    size_t k = p;
    while (k > 0 && (t[k - 1] == ' ' || t[k - 1] == '"' || t[k - 1] == '\'')) --k;
    size_t a = k;
    while (a > 0 && (Word(t[a - 1]) || t[a - 1] == '-') && k - a < 48) --a;
    const std::string key = Low(t.substr(a, k - a));
    auto ends = [&](const char* w) { const size_t n = strlen(w); return key.size() >= n && key.compare(key.size() - n, n, w) == 0; };
    const bool quotedKey = k < p && t[k] == '"';
    const bool pw = ends("password") || ends("passwd") || ends("passphrase") || ends("secret") || ends("token");
    const bool id = ends("account_id") || ends("accountid") || (ends("account") && (quotedKey || t[p] == '='));
    if (!pw && !id) return 0;
    size_t v = p + 1;
    while (v < t.size() && (t[v] == ' ' || t[v] == '\t')) ++v;
    size_t e = v;
    if (v < t.size() && t[v] == '"') {
        e = ++v;
        while (e < t.size() && t[e] != '"' && t[e] != '\n') e += t[e] == '\\' && e + 1 < t.size() ? 2 : 1;
        e = std::min(e, t.size());
    } else while (e < t.size() && !strchr(" \t\r\n,;}|", t[e])) ++e;
    const std::string val = Low(t.substr(v, e - v));
    static const char* const kPlain[] = {"", "***", "true", "false", "null", "none", "no", "yes", "0", "1", "[", "{"};
    for (const char* s : kPlain) if (val == s) return 0;
    valueAt = v;
    return e - v;
}

// what can be told without knowing it: addresses, MACs, e-mails, home folders, the values of password keys
void Patterns(std::string& t) {
    std::string o;
    o.reserve(t.size());
    for (size_t p = 0; p < t.size();) {
        size_t n, at = 0;
        int oct[4];
        if ((n = MacAt(t, p))) { o += "xx:xx:xx:xx:xx:xx"; p += n; }
        else if ((n = BareMacAt(t, p))) { o.append(t, p, n - 12); o += "xxxxxxxxxxxx"; p += n; }
        else if ((n = Ip4At(t, p, '.', oct))) { if (Ip4Hidden(oct)) o += "x.x.x.x"; else o.append(t, p, n); p += n; }
        else if ((n = Ip4At(t, p, '-', oct)) && Ip4Hidden(oct)) { o += "x-x-x-x"; p += n; }        // (a provider's name of an address)
        else if ((n = Ip6At(t, p))) { o += "x:x::x"; p += n; }
        else if ((n = MailAt(t, p))) { o += "***"; p += n; }
        else if ((n = HomeAt(t, p, at))) { o.append(t, p, at - p); o += "***"; p += n; }
        else if ((n = SecretValueAt(t, p, at))) { o.append(t, p, at - p); o += "***"; p = at + n; }
        else o += t[p++];
    }
    t.swap(o);
}

bool PatternsLeft(const std::string& t) {
    std::string c = t;
    Patterns(c);
    return c != t;
}

// a file that has no place in a report, whatever the server sent: a save, a disc image, a key, anything not text
bool Refused(const std::string& path, const std::string& text) {
    const std::string p = Low(path);
    for (const char* w : {"savedata", "param.sfo", "memstick", "/discs/", ".ssh", "id_rsa", "id_ed25519", "secret.key"})
        if (p.find(w) != std::string::npos) return true;
    const size_t dot = p.rfind('.');
    const std::string ext = dot == std::string::npos || p.find('/', dot) != std::string::npos ? "" : p.substr(dot);
    static const char* const kText[] = {".txt", ".log", ".json", ".jsonl", ".env", ".game", ".dolls", ".ini", ".csv"};
    bool known = false;
    for (const char* e : kText) known = known || ext == e;
    if (!known || text.find('\0') != std::string::npos) return true;
    for (const char* w : {"-----BEGIN OPENSSH", "-----BEGIN RSA", "-----BEGIN EC ", "-----BEGIN PRIVATE"})
        if (text.find(w) != std::string::npos) return true;
    return false;
}

const char* const kAbout =
    "MPO Host: problem report\n"
    "========================\n\n"
    "program/   this program's version, its system, its own log\n"
    "server/    what the server keeps, the last days: the logs of the host, of the dolls and of their manager, the room's\n"
    "           settings, the dolls' names and levels, the reports of games that ended badly, the versions, and the\n"
    "           host's copy of the save (its soldiers; its online accounts are emptied)\n\n"
    "Hidden before this file was written, then searched for in the finished file:\n"
    "  ***                 an account id, a password, an e-mail address, the server's address, the name of a user or a PC\n"
    "  PLAYER, PLAYER-<n>  a player's name          ID-<n>  a player's SaveMGO number (the same number, the same ID)\n"
    "  x.x.x.x             an IP address (127.x, the machine itself, is kept)\n"
    "  xx:xx:xx:xx:xx:xx   a MAC address\n"
    "Not in it: saves, disc images, keys.\n";

}  // namespace

// ---- Redactor --------------------------------------------------------------------------------------------------------------
Redactor::Redactor(const Private& p) {
    auto longer = [](const std::string& a, const std::string& b) { return a.size() != b.size() ? a.size() > b.size() : a < b; };
    for (const auto& s : p.passwords) {
        if (s.size() >= 3) for (const auto& f : Forms(s)) passwords_.push_back(f);
        else if (!s.empty()) short_.push_back(s);
    }
    // words that say nothing about anyone, and that the logs need
    static const char* const kCommon[] = {"root", "admin", "administrator", "user", "ubuntu", "debian", "localhost", "127.0.0.1", "::1"};
    for (const auto& s : p.words) {
        bool common = s.size() < 3;
        for (const char* c : kCommon) common = common || Low(s) == c;
        if (!common) words_.push_back(s);
    }
    for (const auto& s : p.soft) {
        bool common = s.size() < 3;
        for (const char* c : kCommon) common = common || Low(s) == c;
        if (!common) soft_.push_back(s);
    }
    for (auto* v : {&passwords_, &short_, &words_, &soft_}) { std::sort(v->begin(), v->end(), longer); v->erase(std::unique(v->begin(), v->end()), v->end()); }
    for (const auto& s : p.names) AddName(s);
}

void Redactor::AddName(const std::string& n) {
    // PLAYER-<n>: a name the server has masked already
    const bool masked = n.rfind("PLAYER-", 0) == 0 && n.size() > 7 && n.find_first_not_of("0123456789", 7) == std::string::npos;
    if (n.size() < 2 || n == "PLAYER" || masked || std::find(names_.begin(), names_.end(), n) != names_.end()) return;
    names_.push_back(n);
    std::sort(names_.begin(), names_.end(), [](const std::string& a, const std::string& b) { return a.size() != b.size() ? a.size() > b.size() : a < b; });
}

void Redactor::AddId(long long id) {
    // a doll's id is the program's own (0x6F000001 on, the project's notes)
    if (id <= 0 || (id >= 0x6F000000 && id <= 0x6FFFFFFF) || std::find(ids_.begin(), ids_.end(), id) != ids_.end()) return;
    ids_.push_back(id);
}

// the project's notes, HOSTOPS.md 1.8: the proxy's status (real_players {id: {name}}, host_id), its events ("real_...": id,
// name; the statistics of a real player), the Game Report's (join, leave: "PLAYER <id>"), the lists of names
void Redactor::Learn(const std::string& path, const std::string& text) {
    auto number = [](const Json& v) -> long long {
        if (v.kind == Json::Num) return (long long)v.n;
        const std::string& s = v.Text();
        return s.rfind("0x", 0) == 0 ? strtoll(s.c_str() + 2, nullptr, 16) : !s.empty() && s.find_first_not_of("0123456789") == std::string::npos ? atoll(s.c_str()) : 0;
    };
    std::function<void(const Json&)> walk = [&](const Json& j) {
        for (const auto& [k, v] : j.o) {
            if (k == "real_players" && v.kind == Json::Obj)
                for (const auto& [id, pl] : v.o) { AddId(number(Json::Of(id))); AddName(pl["name"].Text()); }
            else if (k == "real_players" && v.kind == Json::Arr)
                for (const Json& pl : v.a) { AddId(number(pl["id"])); AddName(pl["name"].Text()); }
            else if (k == "host_id") AddId(number(v));
            else if (k == "black" || k == "white") { for (const Json& n : v.a) AddName(n.Text()); }
            walk(v);
        }
        for (const Json& v : j.a) walk(v);
    };
    auto event = [&](const Json& e) {
        const std::string& ev = e["event"].Text();
        const std::string& type = e["type"].Text();
        if (ev.rfind("real_", 0) == 0) { AddId(number(e["id"])); AddName(e["name"].Text()); }
        if (ev.rfind("stats_", 0) == 0) AddId(number(e["id"]));
        if (type == "join" || type == "leave" || type == "join_refused" || type == "kick") {
            const std::string& a = e["a"].Text();
            if (a.rfind("PLAYER ", 0) == 0) AddId(atoll(a.c_str() + 7)); else AddName(a);
        }
        if (type == "report" || type == "team") AddId(number(e["a"]));
        walk(e);
    };
    // a server that masks names leaves "PLAYER-3 (162342)" where it knew the name and not the number's place: a number of
    // 4 digits or more beside such a mask is that player's, wherever else it stands
    for (size_t p = text.find("PLAYER-"); p != std::string::npos; p = text.find("PLAYER-", p + 1)) {
        size_t e = p + 7;
        while (e < text.size() && Digit(text[e])) ++e;
        if (e == p + 7) continue;
        size_t n = e;
        while (n < text.size() && n - e < 4 && strchr(" ([#=,\"", text[n])) ++n;
        size_t z = n;
        while (z < text.size() && Digit(text[z])) ++z;
        if (n > e && z - n >= 4 && z - n <= 10 && (z == text.size() || !Word(text[z]))) AddId(atoll(text.substr(n, z - n).c_str()));
    }
    const bool lines = path.size() > 6 && path.compare(path.size() - 6, 6, ".jsonl") == 0;
    Json j;
    if (!lines) { if (path.size() > 5 && path.compare(path.size() - 5, 5, ".json") == 0 && Json::Parse(text, j)) walk(j); return; }
    for (size_t a = 0; a < text.size();) {
        size_t e = text.find('\n', a);
        if (e == std::string::npos) e = text.size();
        Json l;
        if (e > a && Json::Parse(text.substr(a, e - a), l)) event(l);
        a = e + 1;
    }
}

std::string Redactor::Clean(const std::string& text) const {
    std::string t = text;
    for (const auto& s : passwords_) Replace(t, s, "***", false, true);
    for (const auto& s : short_) Replace(t, s, "***", true, false);
    for (const auto& s : words_) Replace(t, s, "***", Whole(s), true);
    for (const auto& s : soft_) Replace(t, s, "***", true, true);
    for (const auto& s : names_) Replace(t, s, "PLAYER", Whole(s), false);
    for (size_t i = 0; i < ids_.size(); ++i) {
        const std::string n = std::to_string(ids_[i]), mask = "ID-" + std::to_string(i + 1);
        char hex[24];
        snprintf(hex, sizeof hex, "0x%08llx", ids_[i]);
        Replace(t, hex, mask.c_str(), true, true);
        // a short number is an id only where one is written: "id": 102, "host_id": 102, PLAYER 102, {"102": {"team" ...
        if (n.size() >= 4) Replace(t, "\"" + n + "\"", ("\"" + mask + "\"").c_str(), false, false);
        for (const char* k : {"\"id\": ", "\"id\":", "\"host_id\": ", "\"host_id\":"}) Replace(t, k + n, (std::string(k) + "\"" + mask + "\"").c_str(), true, false);
        Replace(t, "PLAYER " + n, ("PLAYER " + mask).c_str(), true, false);
        if (n.size() >= 4) Replace(t, n, mask.c_str(), true, false);
        else for (const char* after : {"\": {\"team\"", "\":{\"team\""}) Replace(t, "\"" + n + after, ("\"" + mask + after).c_str(), false, false);
    }
    Patterns(t);
    // once more: a mask put next to a text can spell a word that was not there before
    for (const auto& s : passwords_) Replace(t, s, "***", false, true);
    for (const auto& s : short_) Replace(t, s, "***", true, false);
    for (const auto& s : words_) Replace(t, s, "***", Whole(s), true);
    for (const auto& s : soft_) Replace(t, s, "***", true, true);
    return t;
}

std::string Redactor::Left(const std::string& text) const {
    const std::string low = Low(text);
    for (const auto& s : passwords_) if (low.find(Low(s)) != std::string::npos) return "password";
    for (const auto& s : short_) if (Find(text, s, 0, true) != std::string::npos) return "password";
    for (const auto& s : words_) if (Find(low, Low(s), 0, Whole(s)) != std::string::npos) return "account, address or name";
    for (const auto& s : soft_) if (Find(low, Low(s), 0, true) != std::string::npos) return "account, address or name";
    for (const auto& s : names_) if (Find(text, s, 0, Whole(s)) != std::string::npos) return "player";
    for (long long id : ids_) {
        char hex[24];
        snprintf(hex, sizeof hex, "0x%08llx", id);
        const std::string n = std::to_string(id);
        if (Find(low, hex, 0, true) != std::string::npos || (n.size() >= 4 && Find(text, n, 0, true) != std::string::npos) ||
            Find(text, "\"id\": " + n, 0, true) != std::string::npos || Find(text, "PLAYER " + n, 0, true) != std::string::npos)
            return "id";
    }
    return PatternsLeft(text) ? "address" : "";
}

// ---- the .zip ----------------------------------------------------------------------------------------------------------------
static bool Make(const FileList& own, const std::string& server, const Private& priv, bool mask, std::string& zip, std::string& why, int* count) {
    zip.clear();
    FileList in = own, sv;
    if (!server.empty()) {
        if (!UntarGz(server, sv)) { why = "@e_rz_archive"; return false; }
        for (auto& [path, text] : sv) {
            const std::string top = "mpohost_report/";
            in.push_back({"server/" + (path.rfind(top, 0) == 0 ? path.substr(top.size()) : path), std::move(text)});
        }
    }
    Redactor r(priv);
    for (const auto& [path, text] : in) r.Learn(path, text);
    FileList out{{"MPO Host report/about.txt", kAbout}};
    std::string leftOut;
    for (const auto& [path, text] : in) {
        // (the host's save, its online accounts emptied on the server: as it is)
        if (path.rfind("server/save/", 0) == 0 && path.find("..") == std::string::npos && text.size() < 1000000) { out.push_back({"MPO Host report/" + path, text}); continue; }
        if (path.find("..") != std::string::npos || Refused(path, text)) { leftOut += "  " + path + "\n"; continue; }
        out.push_back({"MPO Host report/" + (mask ? r.Clean(path) : path), mask ? r.Clean(text) : text});
    }
    if (!leftOut.empty()) out[0].second += "\nLeft out (not a text file of the report):\n" + (mask ? r.Clean(leftOut) : leftOut);
    std::string z = ZipFiles(out, true);
    // the finished file, opened again and searched
    FileList back;
    if (!UnzipFiles(z, back) || back.size() != out.size()) { why = "@e_rz_zip"; return false; }
    if (mask)
        for (const auto& [path, text] : back) {
            if (path == out[0].first || path.rfind("MPO Host report/server/save/", 0) == 0) continue;     // (our own words above, the save)
            const std::string kind = r.Left(path + "\n" + text);
            if (!kind.empty()) { why = "@e_rz_private|" + kind; return false; }
        }
    if (count) *count = (int)back.size();
    zip.swap(z);
    return true;
}

bool Build(const FileList& own, const std::string& server, const Private& priv, std::string& zip, std::string& why, int* files) {
    return Make(own, server, priv, true, zip, why, files);
}

// ---- --report-test ------------------------------------------------------------------------------------------------------------
int Test(const std::string& folder) {
    if (!plat::MakeDirs(folder)) { printf("report-test: no folder\n"); return 2; }
    // every private thing below is invented; tests/panel/check_report.py holds the same list and searches both files for it
    Private p;
    p.passwords = {"Tr0ub4dor", "PWLOCK77", "s3rver \"pass\"", "Zk9", "K4"};
    p.words = {"SNAKETESTID", "ABC1", "mpo-owner.example.net", "bigbossuser", "203.0.113.24"};
    p.soft = {"OUTERHEAVEN-PC", "map"};                     // (a user called "map": "map" goes, "maps" stays)
    p.names = {"SOLID_EYE", "Meryl", "Ab", "PLAYERTWO"};
    const std::string own =
        "2026-12-21T20:00:00Z I MPO Host build 1.00 on Windows\n"
        "2026-12-21T20:00:01Z I link mpo-owner.example.net:22 (203.0.113.24) as bigbossuser on outerheaven-pc\n"
        "2026-12-21T20:00:02Z E call save-add: C:\\Users\\Jean Dupont\\Documents\\ULUS10290001 or /home/jeandupont/save or \"C:\\\\Users\\\\Jean Dupont\\\\x\"\n"
        "2026-12-21T20:00:03Z E account snaketestid password tr0ub4dor lock PwLock77 key s3rver \"pass\" json \"s3rver \\\"pass\\\"\" short zk9 and \"K4\", lock K4. id ABC1, not XABC1X nor XK4X\n"
        "2026-12-21T20:00:04Z I kick SOLID_EYE, then Meryl and Ab (not Abdomen); PLAYERTWO too; mail jean.dupont@example.org; ip198.51.100.78x; unit mpohost@1.service\n"
        "2026-12-21T20:00:05Z I ip 198.51.100.77:5730, lan 192.168.1.42 and 10.0.0.8, own 127.0.0.1:5820, any 0.0.0.0; user map, maps kept\n"
        "2026-12-21T20:00:06Z I host 198-51-100-77.dyn.provider.example, v6 2001:db8:85a3::8a2e:370:7334 fe80::1ff:fe23:4567:890a [::1]\n"
        "2026-12-21T20:00:07Z I mac 02:1A:2B:3C:4D:5E and 02-1a-2b-3c-4d-5e, --mac=fa:cb:e2:95:2c, mac fACBE2952C5B; time 20:55:08\n";
    FileList files{{"program/program.log", own},
                   {"program/about.json", "{\"program\": \"" MPOHOST_VERSION "\", \"password\": \"UNKNOWNPW1\", \"account\": \"UNKNOWNID1\"}\n"},
                   {"program/ULUS10290001/PARAM.SFO", "PSF SAVEFILECONTENT"},
                   {"program/id_rsa.txt", "-----BEGIN OPENSSH PRIVATE KEY-----\nKEYCONTENT\n"}};
    // the server's part as its files come (the project's notes), with what an agent that masks less would leave in them
    const FileList server{
        {"server/about.json", "{\"version\": \"build 1.00 0123456789ab\", \"hosts\": [{\"id\": 1, \"account\": \"S***\", \"name\": \"BOT SNAKETESTID_2\"}]}\n"},
        {"server/etc/bot1.env", "HOST_ACCOUNT_ID=UNKNOWNID2\nHOST_ACCOUNT_PASSWORD=UNKNOWNPW2\nPORT=5730\n"},
        {"server/etc/bot1.game", "name = MPO HOST\npassword = UNKNOWNPW3\nround_time = 10\n"},
        {"server/etc/bot1.dolls", "count = 5\nlevel = 7\nname1 = TEST_BOT_1\n"},
        {"server/etc/bot1.lists.json", "{\"black\": [\"LISTEDNAME\"], \"white\": []}\n"},
        {"server/state/bot1/proxy_status.json", "{\"host_id\": 48151, \"real_players\": {\"31337\": {\"team\": 0, \"name\": \"STATUSNAME\"}, \"102\": {\"team\": 1, \"name\": \"Q7\"}}}\n"},
        {"server/state/bot1/run_events.jsonl",
         "{\"t\": 1, \"event\": \"real_joined\", \"id\": 162342}\n{\"t\": 2, \"event\": \"real_left\", \"id\": 102}\n"
         "{\"t\": 3, \"event\": \"doll_joined\", \"id\": \"0x6F000001\", \"name\": \"TEST_BOT_1\"}\nnot json 162342\n"},
        {"server/state/bot1/events_2026-12-21.jsonl", "{\"t\":1,\"type\":\"join\",\"a\":\"PLAYER 162342\"}\n{\"t\":2,\"type\":\"kick\",\"a\":\"KICKEDNAME\"}\n"},
        {"server/logs/bot1/2026-12-21.log",
         "2026-12-21T19:46:14.000Z I host1 instance: identity inst 91 mac fa:cb:e2:95:2c:5b udp 5820 src any\n"
         "2026-12-21T19:47:00.000Z I LISTEDNAME, STATUSNAME, KICKEDNAME and Q7 joined, ids 31337, 48151, 0x00007a69 of 162342\n"
         "2026-12-21T19:47:30.000Z I PLAYER-3 (445566) left; PLAYER-3 level 12; 445566 again, KEPTNUMBER 7788990\n"
         "2026-12-21T19:48:00.000Z I level 7, maps 6, KEPTWORD, TEST_BOT_1\n"}};
    files.insert(files.end(), server.begin(), server.end());
    int rc = 0;
    for (const bool mask : {true, false}) {
        std::string zip, why;
        int n = 0;
        if (!Make(files, "", p, mask, zip, why, &n)) { printf("report-test: %s: %s\n", mask ? "report" : "raw", why.c_str()); rc = 1; continue; }
        const std::string path = plat::Join(folder, mask ? "report.zip" : "raw.zip");
        FILE* f = plat::Open(path, "wb");
        const bool ok = f && fwrite(zip.data(), 1, zip.size(), f) == zip.size();
        if (f) fclose(f);
        printf("report-test: %s, %d files, %zu bytes%s\n", mask ? "report.zip" : "raw.zip", n, zip.size(), ok ? "" : ", NOT WRITTEN");
        if (!ok) rc = 1;
    }
    // the search itself: it must see each kind of private thing in a text that has it
    Redactor r(p);
    const std::pair<const char*, const char*> kSeen[] = {{"x TR0UB4DOR x", "password"}, {"BOT SNAKETESTID_2", "account, address or name"}, {"hello Meryl", "player"},
                                                         {"at 198.51.100.77 now", "address"}, {"02:1a:2b:3c:4d:5e", "address"}, {"nothing here at 20:55:08, 127.0.0.1", ""}};
    for (const auto& [text, kind] : kSeen)
        if (r.Left(text) != kind) { printf("report-test: the search said \"%s\" of \"%s\"\n", r.Left(text).c_str(), text); rc = 1; }
    // a .zip that is damaged is not taken for a good one
    FileList back;
    std::string z = ZipFiles({{"a.txt", std::string(1000, 'a') + "b"}}, true);
    const bool good = UnzipFiles(z, back) && back.size() == 1 && back[0].second.size() == 1001;
    z[40] ^= 1;
    if (!good || UnzipFiles(z, back)) { printf("report-test: the .zip reader\n"); rc = 1; }
    printf("report-test: %s\n", rc ? "FAILED" : "PASS");
    return rc;
}

}  // namespace report
