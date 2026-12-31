#include "config.h"
#include "i18n.h"
#include "platform.h"
#include <algorithm>
#include <cstdio>
#include <vector>

std::string Config::Dir() { return plat::ConfigDir(); }
std::string Config::DocumentsDir() { return plat::DocumentsDir(); }

std::string Config::ReportDir() const {
    if (!reportDir.empty()) return reportDir;
    return plat::Join(DocumentsDir(), "MPO Host", "Game Report");
}

std::string Config::CacheDir() const { return plat::Join(Dir(), "cache"); }

using plat::Protect;
using plat::Unprotect;

// "a|b|c" -> {a, b, c} (the values never hold '|': addresses, names, paths)
static std::vector<std::string> Split(const std::string& s) {
    std::vector<std::string> v;
    size_t a = 0;
    while (true) {
        const size_t e = s.find('|', a);
        v.push_back(s.substr(a, e == std::string::npos ? std::string::npos : e - a));
        if (e == std::string::npos) break;
        a = e + 1;
    }
    return v;
}

void Config::Load() {
    language = "en";                                    // (the first start is in English, whatever the system speaks)
    FILE* f = plat::Open(plat::Join(Dir(), "config.ini"), "rb");
    if (!f) return;
    char line[8192];
    std::map<std::string, std::string> kv;
    std::vector<std::pair<std::string, std::string>> multi;          // server.N, account.N, report.K, preset.N.field
    while (fgets(line, sizeof line, f)) {
        std::string l = line;
        while (!l.empty() && (l.back() == '\n' || l.back() == '\r')) l.pop_back();
        const size_t eq = l.find('=');
        if (eq == std::string::npos || l[0] == '#') continue;
        const std::string k = l.substr(0, eq), v = l.substr(eq + 1);
        if (k.rfind("server.", 0) == 0 || k.rfind("account.", 0) == 0 || k.rfind("report.", 0) == 0 || k.rfind("preset.", 0) == 0)
            multi.push_back({k, v});
        else kv[k] = v;
    }
    fclose(f);
    auto get = [&](const char* k, const std::string& d) { auto it = kv.find(k); return it == kv.end() ? d : it->second; };
    language = get("language", language);
    scale = (float)atof(get("scale", "1.0").c_str());
    if (scale < 0.75f || scale > 2.5f) scale = 1.0f;
    fingerprints = get("fingerprints", "");
    disc[GAME_MPO] = get("disc_mpo", "");
    disc[GAME_PLUS] = get("disc_plus", "");
    save[GAME_MPO] = get("save_mpo", "");
    save[GAME_PLUS] = get("save_plus", "");
    discArt = get("disc_art", "1") == "1";
    sound = get("sound", "1") == "1";
    soundVolume = std::clamp(atoi(get("sound_volume", "60").c_str()), 0, 100);
    lastPage = get("page", "");
    reportDir = get("report_dir", "");
    reportFilter = atoi(get("report_filter", "0").c_str());
    current = atoi(get("current", "-1").c_str());
    std::map<int, GamePreset> preset;                                 // preset.<n>.name / settings / password
    for (const auto& [k, v] : multi) {
        if (k.rfind("preset.", 0) == 0) {
            const size_t dot = k.find('.', 7);
            if (dot == std::string::npos) continue;
            GamePreset& g = preset[atoi(k.substr(7, dot - 7).c_str())];
            const std::string field = k.substr(dot + 1);
            if (field == "name") g.name = v;
            else if (field == "settings") g.settings = v;
            else if (field == "game") g.game = v == "mpo" ? GAME_MPO : GAME_PLUS;
            else if (field == "password") g.password = Unprotect(v);
            continue;
        }
        const std::vector<std::string> p = Split(v);
        if (k.rfind("server.", 0) == 0 && p.size() >= 9) {
            ServerEntry s;
            s.label = p[0]; s.host = p[1]; s.port = atoi(p[2].c_str()); s.user = p[3]; s.useKey = p[4] == "key"; s.keyPath = p[5];
            s.remember = p[6] == "1"; s.password = s.remember ? Unprotect(p[7]) : ""; s.hostId = std::max(1, atoi(p[8].c_str()));
            if (s.port <= 0 || s.port > 65535) s.port = 22;
            if (!s.host.empty()) servers.push_back(s);
        } else if (k.rfind("account.", 0) == 0 && p.size() >= 2 && !p[0].empty()) {
            // the ID encrypted too ("dp:"): an older file keeps it in the clear
            const std::string id = p[0].rfind("dp:", 0) == 0 ? Unprotect(p[0].substr(3)) : p[0];
            if (!id.empty()) accounts.push_back({id, Unprotect(p[1])});
        } else if (k.rfind("report.", 0) == 0) {
            reportAt[k.substr(7)] = atoll(v.c_str());
        }
    }
    for (const auto& [n, g] : preset)
        if (!g.name.empty() && !g.settings.empty() && (int)presets.size() < kMaxPresets && FindPreset(g.name) < 0) presets.push_back(g);
    for (int g = 0; g < GAME_COUNT; ++g) {
        const std::string k = g == GAME_MPO ? "game_last_mpo" : "game_last_plus";
        lastGame[g].game = g;
        lastGame[g].settings = get((k + ".settings").c_str(), "");
        lastGame[g].password = lastGame[g].settings.empty() ? "" : Unprotect(get((k + ".password").c_str(), ""));
    }
    if (current >= (int)servers.size()) current = servers.empty() ? -1 : 0;
}

void Config::Save() const {
    if (proof) return;
    FILE* f = plat::OpenPrivate(plat::Join(Dir(), "config.ini"), "wb");
    if (!f) return;
    fprintf(f, "# MPO Host\nlanguage=%s\nscale=%.2f\ncurrent=%d\nfingerprints=%s\ndisc_mpo=%s\ndisc_plus=%s\ndisc_art=%d\nsound=%d\nsound_volume=%d\npage=%s\nreport_dir=%s\nreport_filter=%d\n",
            language.c_str(), scale, current, fingerprints.c_str(), disc[GAME_MPO].c_str(), disc[GAME_PLUS].c_str(), discArt ? 1 : 0, sound ? 1 : 0,
            soundVolume, lastPage.c_str(), reportDir.c_str(), reportFilter);
    fprintf(f, "save_mpo=%s\nsave_plus=%s\n", save[GAME_MPO].c_str(), save[GAME_PLUS].c_str());
    for (size_t i = 0; i < servers.size(); ++i) {
        const ServerEntry& s = servers[i];
        fprintf(f, "server.%zu=%s|%s|%d|%s|%s|%s|%d|%s|%d\n", i, s.label.c_str(), s.host.c_str(), s.port, s.user.c_str(), s.useKey ? "key" : "password",
                s.keyPath.c_str(), s.remember ? 1 : 0,       // (with a key: the user's password only when sudo may ask for it)
                s.remember && (!s.useKey || s.user != "root") ? Protect(s.password).c_str() : "", s.hostId);
    }
    for (size_t i = 0; i < accounts.size(); ++i)        // no account in the clear in the file, its ID included
        fprintf(f, "account.%zu=dp:%s|%s\n", i, Protect(accounts[i].id).c_str(), Protect(accounts[i].password).c_str());
    // the game settings kept: their password locks encrypted, never in the settings' JSON
    for (int g = 0; g < GAME_COUNT; ++g)
        if (!lastGame[g].settings.empty())
            fprintf(f, "%s.settings=%s\n%s.password=%s\n", g == GAME_MPO ? "game_last_mpo" : "game_last_plus", lastGame[g].settings.c_str(),
                    g == GAME_MPO ? "game_last_mpo" : "game_last_plus", Protect(lastGame[g].password).c_str());
    for (size_t i = 0; i < presets.size(); ++i)
        fprintf(f, "preset.%zu.name=%s\npreset.%zu.game=%s\npreset.%zu.settings=%s\npreset.%zu.password=%s\n", i, presets[i].name.c_str(), i,
                presets[i].game == GAME_MPO ? "mpo" : "plus", i, presets[i].settings.c_str(), i, Protect(presets[i].password).c_str());
    for (const auto& [k, t] : reportAt) fprintf(f, "report.%s=%lld\n", k.c_str(), t);
    fclose(f);
}

int Config::FindPreset(const std::string& name) const {
    auto up = [](std::string s) { for (auto& c : s) c = (char)toupper((unsigned char)c); return s; };
    for (size_t i = 0; i < presets.size(); ++i) if (up(presets[i].name) == up(name)) return (int)i;
    return -1;
}

int Config::FindServer(const std::string& h, int p) const {
    for (size_t i = 0; i < servers.size(); ++i) if (servers[i].host == h && servers[i].port == p) return (int)i;
    return -1;
}

void Config::KeepAccount(const std::string& id, const std::string& password) {
    for (auto& a : accounts) if (a.id == id) { if (!password.empty()) a.password = password; return; }
    accounts.push_back({id, password});
}

void Config::ForgetAccount(const std::string& id) {
    accounts.erase(std::remove_if(accounts.begin(), accounts.end(), [&](const AccountEntry& a) { return a.id == id; }), accounts.end());
}

void Config::ForgetServer(int i) {
    if (i < 0 || i >= (int)servers.size()) return;
    servers.erase(servers.begin() + i);
    if (current == i) current = -1;
    else if (current > i) --current;
}

std::string Config::TrustedFp(const std::string& h, int p) const {
    const std::string key = h + ":" + std::to_string(p) + "=";
    size_t at = 0;
    while (at < fingerprints.size()) {
        size_t e = fingerprints.find(';', at);
        if (e == std::string::npos) e = fingerprints.size();
        const std::string item = fingerprints.substr(at, e - at);
        if (item.compare(0, key.size(), key) == 0) return item.substr(key.size());
        at = e + 1;
    }
    return {};
}

void Config::Trust(const std::string& h, int p, const std::string& fp) {
    const std::string key = h + ":" + std::to_string(p) + "=";
    std::string out;
    size_t at = 0;
    while (at < fingerprints.size()) {
        size_t e = fingerprints.find(';', at);
        if (e == std::string::npos) e = fingerprints.size();
        const std::string item = fingerprints.substr(at, e - at);
        if (!item.empty() && item.compare(0, key.size(), key) != 0) out += item + ";";
        at = e + 1;
    }
    fingerprints = out + key + fp;
}
