// MPO-Host --agent-check: the program's own server back end (SshServer, remote.cpp and agent_map.cpp: the very calls the
// pages make) run against a real server over SSH, step by step, each step's answer checked and printed. For a test
// server, or to see what a server says; it adds two hosts named PANEL TEST and removes them at the end.
//
//   MPO-Host --agent-check <user>@<address>[:<port>] (--key <file> | --password-env <VAR>) [--trust] [--install]
//
// --keep leaves the two hosts there (for the pictures of --shots --live); --update installs again over an installed one.
// --trust accepts the server's key the first time (a test server); --install installs the server program first when it is
// missing (MPOHOST_SERVER_DIR: the package folder; MPOHOST_DISC_<GAME>=<image> for the disc images). No account of the
// owner's is used: the hosts get the made-up account PANELTEST, and no password or account is printed.
#include "live_check.h"
#include "disc.h"
#include "dollprofile.h"
#include "i18n.h"
#include "platform.h"
#include "rules.h"
#include "server_api.h"
#include "version.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <string>

namespace {

int gPass = 0, gFail = 0;

void Line(bool ok, const std::string& step, const std::string& what) {
    printf("%s  %-34s %s\n", ok ? "PASS" : "FAIL", step.c_str(), what.c_str());
    fflush(stdout);
    (ok ? gPass : gFail)++;
}

// one command through the program's back end, its answer waited for (the UI thread's Pump, here)
struct Answer { bool done = false, ok = false; Json a; std::string err; };
Answer Call(ServerApi& api, const std::string& cmd, const Json& args, int timeoutMs = 120000) {
    Answer r;
    api.Call(cmd, args, [&r](bool ok, const Json& a, const std::string& err) { r.done = true; r.ok = ok; r.a = a; r.err = err; });
    for (int t = 0; t < timeoutMs && !r.done; t += 20) { api.Pump(); plat::SleepMs(20); }
    if (!r.done) r.err = "(no answer in time)";
    return r;
}

bool WaitFor(ServerApi& api, const std::function<bool()>& cond, int timeoutMs) {
    for (int t = 0; t < timeoutMs; t += 50) { api.Pump(); if (cond()) return true; plat::SleepMs(50); }
    return cond();
}

std::string Msg(const std::string& e) { return TrMsg(e); }

std::string Reasons(const std::vector<doll::Problem>& v) {
    std::string s;
    for (const auto& p : v) s += (s.empty() ? "" : ", ") + p.path + " " + p.code;
    return s.empty() ? "nothing refused" : s;
}

// the DOLL EDITOR's calls (the project's notes): the catalogue, a doll made from it, checked and given as the page does,
// a wrong one refused at the same field for the same reason as the program's own check, back to a generated unit
void CheckProfiles(ServerApi& api, int host, int g, const char* gname) {
    const std::string tail = std::string(" ") + gname;
    Answer r = Call(api, "unit-catalog", Json::Object().Set("host", host));
    const Json cat = r.a["catalog"];
    Line(r.ok && cat["types"].Size() >= 4 && cat["skills"].Size() == 11 && cat["weapons"].Size() > 0, "unit-catalog" + tail,
         r.ok ? r.a["disc"].Text() + ", " + std::to_string(cat["types"].Size()) + " characters, " + std::to_string(cat["weapons"].Size()) + " weapons, " +
                    std::to_string(cat["items"].Size()) + " items" : Msg(r.err));
    if (!r.ok) return;
    Json p = doll::NewProfile(g, "PANEL_BOT", cat);
    Json& sol = p.o["unit"].o["soldiers"];
    while (sol.Size() < 3) sol.Push(doll::NewSoldier(g, cat, sol));
    const std::vector<int> eq = doll::EquipChoices(cat);
    for (size_t i = 0; i < sol.Size(); ++i) {              // the slots: the first and the last things offered, an empty place kept
        Json e = Json::Array();
        for (int code : {eq[(i + 1) % eq.size()], 0, eq[eq.size() - 1 - i % (eq.size() - 1)], eq[(i + 7) % eq.size()]}) e.Push(Json::Of(code));
        sol.a[i].Set("equipment", e);
    }
    p.Set("level", 7);
    const auto mine = doll::Check(p, cat);
    r = Call(api, "profile-check", Json::Object().Set("host", host).Set("profile", p));
    Line(r.ok && r.a["valid"].Truthy() && mine.empty(), "profile-check" + tail, r.ok ? "server: " + Reasons(doll::ProblemsFrom(r.a["errors"])) + "; program: " + Reasons(mine) : Msg(r.err));
    r = Call(api, "doll-set", Json::Object().Set("host", host).Set("slot", 3).Set("name", std::string("PANEL_BOT")).Set("profile", p), 300000);
    const Json sl = r.a["slots"][(size_t)2];
    Line(r.ok && sl["profile"]["unit"]["soldiers"].Size() == sol.Size() && sl["name"].Text() == "PANEL_BOT" && sl["level"].Int() == 7, "doll-set profile" + tail,
         r.ok ? sl["name"].Text() + ", level " + std::to_string(sl["level"].Int()) + ", " + std::to_string(sl["profile"]["unit"]["soldiers"].Size()) + " soldiers" : Msg(r.err));
    r = Call(api, "unit-get", Json::Object().Set("host", host).Set("slot", 3));
    const Json& got = r.a["unit"]["soldiers"];
    bool same = r.ok && got.Size() == sol.Size();
    for (size_t i = 0; same && i < sol.Size(); ++i) {
        same = got[i]["type"].Int() == sol[i]["type"].Int() && got[i]["name"].Text() == sol[i]["name"].Text() && got[i]["life"].Int() == sol[i]["life"].Int();
        for (size_t k = 0; k < 4; ++k) same = same && got[i]["equipment"][k].Int() == sol[i]["equipment"][k].Int();
    }
    Line(same, "unit-get of that doll" + tail, r.ok ? same ? "the same soldiers, names, life and slots" : "NOT THE UNIT GIVEN" : Msg(r.err));
    // a wrong one: an unknown weapon, and on MPO+ a LIFE over the most
    Json bad = p;
    Json& first = bad.o["unit"].o["soldiers"].a[0];
    first.o["equipment"].a[1] = Json::Of(99);
    if (g == GAME_PLUS) first.Set("life", cat["life"]["max"].Int(400) + 1);
    const auto ours = doll::Check(bad, cat);
    r = Call(api, "profile-check", Json::Object().Set("host", host).Set("profile", bad));
    const auto theirs = doll::ProblemsFrom(r.a["errors"]);
    Line(r.ok && !r.a["valid"].Truthy() && Reasons(ours) == Reasons(theirs), "profile-check of a wrong doll" + tail,
         r.ok ? "server: " + Reasons(theirs) + "; program: " + Reasons(ours) : Msg(r.err));
    r = Call(api, "doll-set", Json::Object().Set("host", host).Set("slot", 3).Set("profile", bad), 300000);
    Line(!r.ok && r.err.rfind("@e_profile|unit.soldiers[0].", 0) == 0, "doll-set of a wrong doll" + tail, r.ok ? "accepted (should be refused)" : "refused: " + Msg(r.err));
    // MPO+: a soldier with the most of everything becomes each character in turn: its values come down to that character's
    // limits (the server's from the disc; made up here when it has none), and nothing of them is refused then
    if (g == GAME_PLUS) {
        Json lim = cat;
        const bool real = cat["types"][(size_t)0]["life_max"].kind == Json::Num;
        int n = 0, bad = 0;
        for (Json& t : lim.o["types"].a) {
            ++n;
            if (!real) {
                Json caps = Json::Object();
                for (size_t k = 0; k < cat["skills"].Size(); ++k) caps.Set(cat["skills"][k].Text(), cat["grades"][(k + (size_t)n) % cat["grades"].Size()].Text());
                t.Set("life_max", 200 + n % 20 * 10).Set("stamina_max", 40000 + n * 37).Set("grade_caps", caps).Set("perks_max", n % 3 + 1);
            }
        }
        Json q = p;
        Json& s = q.o["unit"].o["soldiers"].a[0];
        for (const Json& t : lim["types"].a) {
            Json gr = Json::Object(), perks = Json::Array();
            for (const Json& k : lim["skills"].a) gr.Set(k.Text(), lim["grades"][lim["grades"].Size() - 1].Text());
            for (size_t k = 0; k < 4 && k < lim["perks"].Size(); ++k) perks.Push(lim["perks"][k]["id"]);
            s.Set("life", lim["life"]["max"].Int(400)).Set("stamina", lim["stamina"]["max"].Int(99900)).Set("grades", gr).Set("perks", perks);
            doll::SetRecruit(lim, q.o["unit"].o["soldiers"], 0, t["type"].Int());
            doll::FitToCharacter(lim, s);
            for (const auto& pr : doll::Check(q, lim))
                if (pr.path.rfind("unit.soldiers[0].", 0) == 0 && pr.path != "unit.soldiers[0].type" && pr.path.rfind("unit.soldiers[0].equipment", 0) != 0) { ++bad; break; }
        }
        Line(n > 0 && bad == 0, "each character's own limits" + tail, std::to_string(n) + " characters, " + (real ? "limits of the server's disc" : "made-up limits") + ", refused after the fit: " + std::to_string(bad));
    }
    // one of the game's own characters: taken when the server has read them from its disc, else said to be missing
    if (const Json* c = cat["characters"].Size() ? &cat["characters"][cat["characters"].Size() - 1] : nullptr) {
        Json q = p;
        doll::SetCharacter(q.o["unit"].o["soldiers"], 0, *c);
        const auto here = doll::Check(q, cat);
        r = Call(api, "profile-check", Json::Object().Set("host", host).Set("profile", q));
        const auto there = doll::ProblemsFrom(r.a["errors"]);
        Line(r.ok && Reasons(here) == Reasons(there), "profile-check of a character" + tail,
             r.ok ? (*c)["name"].Text() + (cat["characters_ok"].Truthy() ? "" : " (not read from the disc)") + ": server: " + Reasons(there) + "; program: " + Reasons(here) : Msg(r.err));
        // his values the owner's (A57): the most of everything is taken by both, one more LIFE by none
        if (Json& s = q.o["unit"].o["soldiers"].a[0]; doll::OwnOpen(cat, s)) {
            doll::OwnValues(cat, s);
            Json gr = Json::Object(), perks = Json::Array();
            for (const Json& k : cat["skills"].a) gr.Set(k.Text(), cat["grades"][cat["grades"].Size() - 1].Text());
            for (size_t k = 10; k < 14 && k < cat["perks"].Size(); ++k) perks.Push(cat["perks"][k]["id"]);
            s.Set("edited", true).Set("life", cat["life"]["max"].Int(449)).Set("stamina", cat["stamina"]["max"].Int(99900)).Set("grades", gr).Set("perks", perks);
            for (int more = 0; more < 2; ++more) {
                s.Set("life", cat["life"]["max"].Int(449) + more);
                r = Call(api, "profile-check", Json::Object().Set("host", host).Set("profile", q));
                const auto a = doll::Check(q, cat), b = doll::ProblemsFrom(r.a["errors"]);
                Line(r.ok && a.empty() == !more && Reasons(a) == Reasons(b), std::string("a character with the owner's values") + (more ? ", one LIFE too many" : "") + tail, r.ok ? "server: " + Reasons(b) + "; program: " + Reasons(a) : Msg(r.err));
            }
        }
    }
    r = Call(api, "doll-set", Json::Object().Set("host", host).Set("slot", 3).Set("profile", Json()), 300000);
    Line(r.ok && r.a["slots"][(size_t)2]["profile"].kind != Json::Obj, "doll-set back to generated" + tail, r.ok ? "a generated unit" : Msg(r.err));
}

}  // namespace

int AgentCheck(int argc, char** argv) {
    std::string target, key, pwEnv;
    bool trust = false, install = false, keep = false, update = false;
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--agent-check") && i + 1 < argc) target = argv[++i];
        else if (!strcmp(argv[i], "--key") && i + 1 < argc) key = argv[++i];
        else if (!strcmp(argv[i], "--password-env") && i + 1 < argc) pwEnv = argv[++i];
        else if (!strcmp(argv[i], "--trust")) trust = true;
        else if (!strcmp(argv[i], "--install")) install = true;
        else if (!strcmp(argv[i], "--keep")) keep = true;
        else if (!strcmp(argv[i], "--update")) update = true;
    }
    SshConfig c;
    const size_t at = target.find('@');
    if (target.empty() || at == std::string::npos) { fprintf(stderr, "usage: MPO-Host --agent-check <user>@<address>[:<port>] (--key <file> | --password-env <VAR>) [--trust] [--install] [--update] [--keep]\n"); return 2; }
    c.user = target.substr(0, at);
    std::string hostPort = target.substr(at + 1);
    const size_t colon = hostPort.rfind(':');
    if (colon != std::string::npos) { c.port = atoi(hostPort.c_str() + colon + 1); hostPort.resize(colon); }
    c.host = hostPort;
    if (!key.empty()) { c.useKey = true; c.keyPath = key; }
    else if (!pwEnv.empty() && getenv(pwEnv.c_str())) c.password = getenv(pwEnv.c_str());
    else { fprintf(stderr, "--key <file> or --password-env <VAR>\n"); return 2; }
    SetLang(L_EN);
    printf("MPO Host %s: agent check of %s@%s:%d\n", MPOHOST_VERSION, c.user.c_str(), c.host.c_str(), c.port);

    // 1. the connection: the server's key, the sign-in
    std::unique_ptr<ServerApi> api = MakeSshServer();
    api->Start(c);
    WaitFor(*api, [&] { const Link l = api->link(); return l != Link::Connecting && l != Link::Idle; }, 30000);
    std::string msg;
    Link l = api->link(&msg);
    if (l == Link::NeedTrust && trust) {
        c.trustedFp = api->pendingFingerprint();
        Line(true, "connect: server key", "trusted " + c.trustedFp);
        api->Start(c);
        WaitFor(*api, [&] { const Link x = api->link(); return x != Link::Connecting && x != Link::Idle; }, 30000);
        l = api->link(&msg);
    }
    if (l != Link::Connected) { Line(false, "connect", "link " + std::to_string((int)l) + " " + Msg(msg)); return 1; }
    Line(true, "connect: SSH signed in", c.useKey ? "key" : "password");
    WaitFor(*api, [&] { return api->status().valid; }, 30000);
    HostStatus st = api->status();
    Line(st.valid, "server facts", st.os + ", " + st.arch + ", " + std::to_string(st.cores) + " cores, " + std::to_string(st.memTotalMb) + " MB");

    // 2. the server program (installed, or installed now)
    if ((st.agent.empty() && install) || update) {
        // the package: MPOHOST_SERVER_DIR, else the folder "server" next to this program (as the pages take it)
        InstallSources src;
        if (const char* d = getenv("MPOHOST_SERVER_DIR")) src.serverDir = d;
        else if (plat::IsFile(plat::Join(plat::ProgramDir(), "server", "install.sh"))) src.serverDir = plat::Join(plat::ProgramDir(), "server");
        else if (plat::IsFile(plat::Join(plat::ProgramDir(), "server.tar.gz"))) src.serverDir = plat::Join(plat::ProgramDir(), "server.tar.gz");
        printf("      package: %s\n", src.serverDir.empty() ? "(none)" : plat::HideHome(src.serverDir).c_str());
        for (int g = 0; g < GAME_COUNT; ++g) {
            const char* e = getenv(g == GAME_MPO ? "MPOHOST_DISC_MPO" : "MPOHOST_DISC_PLUS");
            disc::Image im;
            if (e && im.Open(e, nullptr)) src.discs.push_back({im.DiscId(), e});
        }
        api->SetPackage(src);
        api->Install(update && !st.agent.empty());
        size_t shown = 0;
        WaitFor(*api, [&] {
            const InstallProgress ip = api->install();
            for (; shown < ip.lines.size(); ++shown) printf("      | %s\n", Msg(ip.lines[shown]).c_str());
            return ip.done && !ip.running;
        }, 3600000);
        const InstallProgress ip = api->install();
        Line(ip.ok, "install", ip.ok ? "done" : Msg(ip.error));
        WaitFor(*api, [&] { return !api->status().agent.empty(); }, 30000);
        plat::SleepMs(1500);
        st = api->status();
    }
    Line(!st.agent.empty(), "agent installed", st.agent.empty() ? "no mpohost-agent on the server" : st.agent + " (" + st.program + ")");
    if (st.agent.empty()) return 1;

    // 3. a host of each game (made-up account), its settings, its dolls and their units
    int hostOf[GAME_COUNT] = {0, 0};
    for (int g : {GAME_PLUS, GAME_MPO}) {
        const char* gname = g == GAME_MPO ? "mpo" : "plus";
        Json a = Json::Object();
        a.Set("game", std::string(gname)).Set("account", std::string("PANELTEST")).Set("password", std::string("panel1test"));
        Answer r = Call(*api, "host-add", a);
        hostOf[g] = r.a["host"].Int();
        Line(r.ok && hostOf[g] > 0, std::string("host-add ") + gname, r.ok ? "host " + std::to_string(hostOf[g]) + ", UDP port " + std::to_string(r.a["port"].Int()) +
                                                                        ", firewall " + r.a["firewall"].Text() : Msg(r.err));
        if (!r.ok) continue;
        const Json host = Json::Object().Set("host", hostOf[g]);
        // the settings: every row of the table for that game, read, changed, written, read back
        r = Call(*api, "settings-get", host);
        GameSettings gs;
        gs.FromJson(r.a["settings"]);
        int rows = 0, want = 0;
        for (const SettingDef& d : Settings()) if (SettingFor(d, g) && d.kind != SK_TEXT) { ++want; if (r.a["settings"]["values"].Has(d.key)) ++rows; }
        Line(r.ok && rows == want, std::string("settings-get ") + gname, r.ok ? std::to_string(rows) + " of " + std::to_string(want) + " rows, version " + r.a["version"].Text() +
                                                                           ", rows " + r.a["rows"]["decoded"].Dump() + "/" + r.a["rows"]["total"].Dump() : Msg(r.err));
        const std::string v0 = r.a["version"].Text();
        gs.game = g;
        gs.name = "PANEL TEST";
        gs.comment = "HELLO";
        ApplyPreset(gs, 2);                                           // REAL BATTLE: a ranked room (A11)
        gs.rotation = g == GAME_PLUS ? std::vector<std::pair<int, int>>{{1, 1}, {0, 0x13}, {3, 17}} : std::vector<std::pair<int, int>>{{1, 1}, {3, 4}};
        gs.Set("ff", 0);
        gs.Set("max_players", 5);
        gs.Set("w_snipers", 1);
        if (g == GAME_PLUS) { gs.Set("fulton", 0); gs.Set("recovery", 4); }
        Json sa = Json::Object();
        sa.Set("host", hostOf[g]).Set("settings", gs.ToJson(false)).Set("base", v0);
        r = Call(*api, "settings-set", sa);
        Line(r.ok, std::string("settings-set ") + gname + " (ranked)", r.ok ? "version " + r.a["version"].Text() + ", takes effect " + r.a["takes_effect"].Text() +
                                                                          ", warnings " + std::to_string(r.a["warnings"].Size()) : Msg(r.err));
        r = Call(*api, "settings-get", host);
        GameSettings back;
        back.FromJson(r.a["settings"]);
        back.game = g;
        int same = 0, diff = 0;
        std::string firstDiff;
        for (const SettingDef& d : Settings())
            if (SettingFor(d, g) && d.kind != SK_TEXT) { if (back.Get(d.key) == gs.Get(d.key)) ++same; else { ++diff; if (firstDiff.empty()) firstDiff = d.key; } }
        const bool rotSame = back.rotation == gs.rotation;
        const std::string rc = r.a["settings"]["room_comment"].Text();
        Line(r.ok && !diff && rotSame && back.name == gs.name, std::string("settings round trip ") + gname,
             std::to_string(same) + " rows the same" + (diff ? ", first different: " + firstDiff : "") + (rotSame ? ", rotation the same" : ", ROTATION DIFFERS"));
        Line(rc == RoomComment(gs), std::string("room comment ") + gname, "\"" + rc + "\"");
        // the sync rule: a write from an old version is refused
        sa.Set("base", v0);
        r = Call(*api, "settings-set", sa);
        Line(!r.ok, std::string("settings-set stale base ") + gname, r.ok ? "accepted (should be refused)" : "refused: " + Msg(r.err));
        // the dolls: names (one without BOT: a warning), each doll's level, a unit
        r = Call(*api, "dolls-get", host);
        Line(r.ok && r.a["names"].Size() == (size_t)kDollsMax, std::string("dolls-get ") + gname,
             r.ok ? "count " + std::to_string(r.a["count"].Int()) + ", names " + r.a["names"][(size_t)0].Text() + " .. " + r.a["names"][(size_t)5].Text() +
                        ", slots " + std::to_string(r.a["slots"].Size()) + ", most " + std::to_string(r.a["most"].Int()) : Msg(r.err));
        Json da = Json::Object();
        Json names = Json::Array(), slots = Json::Array();
        for (int i = 0; i < kDollsMax; ++i) names.Push(Json::Of(i == 1 ? std::string("FOXHOUND_BOT") : i == 2 ? std::string("OCELOT") : DefaultDollName(i)));
        slots.Push(Json::Object().Set("slot", 1).Set("auto", true));
        slots.Push(Json::Object().Set("slot", 2).Set("auto", false).Set("level", 7)
                       .Set("unit", g == GAME_PLUS ? Json::Object().Set("profile", std::string("veteran")).Set("seed", 9).Set("count", 4) : Json::Object().Set("seed", 9).Set("count", 4)));
        slots.Push(Json::Object().Set("slot", 3).Set("auto", false).Set("level", 3));
        da.Set("host", hostOf[g]).Set("count", 3).Set("names", names).Set("slots", slots).Set("ranked_floor", 4).Set("seat_for_player", true).Set("team", 0)
            .Set("auto_min", 2).Set("auto_max", 9);
        r = Call(*api, "dolls-set", da, 300000);
        std::string lv;
        for (const Json& s : r.a["slots"].a) lv += (lv.empty() ? "" : ", ") + s["name"].Text() + " " + s["effective_level"].Text();
        std::string warns;
        for (const Json& w : r.a["warnings"].a) warns += " " + Msg(w.Text());
        Line(r.ok && r.a["count"].Int() == 3 && r.a["names"][(size_t)2].Text() == "OCELOT", std::string("dolls-set ") + gname, r.ok ? lv : Msg(r.err));
        Line(r.ok && r.a["warnings"].Size() > 0, std::string("no-BOT warning ") + gname, warns.empty() ? "none" : warns);
        // names the game refuses: 17 bytes, twice the same
        Json bad = Json::Object();
        bad.Set("host", hostOf[g]).Set("names", Json::Array().Push(Json::Of(DefaultDollName(12344))));
        r = Call(*api, "dolls-set", bad);
        Line(!r.ok, std::string("dolls-set 17-byte name ") + gname, r.ok ? "accepted (should be refused)" : "refused: " + Msg(r.err));
        bad.Set("names", Json::Array().Push(Json::Of("TWIN_BOT")).Push(Json::Of("twin_bot")));
        r = Call(*api, "dolls-set", bad);
        Line(!r.ok, std::string("dolls-set same name twice ") + gname, r.ok ? "accepted (should be refused)" : "refused: " + Msg(r.err));
        // the unit of doll 2, as the server made it, against Snake's caps
        r = Call(*api, "unit-get", Json::Object().Set("host", hostOf[g]).Set("slot", 2));
        if (r.ok && r.a["unit"].kind == Json::Obj) { const bool w = r.a["written"].Truthy(); r.a = r.a["unit"]; r.a.Set("written", w); }
        int n = 0, lifeMax = 0;
        bool capsOk = r.ok;
        std::string perks, best;
        for (const Json& s : r.a["soldiers"].a) {
            const bool first = n == 0;
            ++n;
            const int life = s["life_max"].Int(s["life"].Int());
            lifeMax = std::max(lifeMax, life);
            if (g == GAME_MPO && (life < 1 || life > 210)) capsOk = false;   // (the game fixes it by character: UNITS.md 4)
            if (g == GAME_PLUS && life > 400) capsOk = false;
            for (const auto& gr : s["grades"].o) {
                const std::string x = gr.second.Text();
                if (g == GAME_MPO && x != "C" && x != "B" && x != "A" && x != "S") capsOk = false;
                if (g == GAME_PLUS && x != "C" && x != "B" && x != "A" && x != "S" && x != "S2" && x != "S3") capsOk = false;
                if (x > best) best = x;
            }
            if (first) for (const Json& p : s["perks"].a) perks += (perks.empty() ? "" : ", ") + PerkName(p.Text());
        }
        if (n < 1 || n > 4) capsOk = false;
        Line(capsOk, std::string("unit-get doll 2 ") + gname, r.ok ? std::to_string(n) + " soldiers, life up to " + std::to_string(lifeMax) + ", first: " + perks +
                                                                  ", written " + (r.a["written"].Truthy() ? "yes" : "no") : Msg(r.err));
        CheckProfiles(*api, hostOf[g], g, gname);
        // a doll is not kicked
        r = Call(*api, "kick", Json::Object().Set("host", hostOf[g]).Set("name", std::string("FOXHOUND_BOT")));
        Line(!r.ok, std::string("kick a doll ") + gname, r.ok ? "accepted (should be refused)" : "refused: " + Msg(r.err));
        // a disc the kick is not open for (kick_ok of the host's lists): nobody is kicked by the agent, and it says why
        r = Call(*api, "lists", Json::Object().Set("host", hostOf[g]));
        const bool kickOk = r.a["kick_ok"].Truthy();
        Line(r.ok && (kickOk || !r.a.Has("kick_why") || !r.a["kick_why"].Text().empty()), std::string("kick open ") + gname,
             kickOk ? "yes, on this disc" : "no: " + (r.a["kick_why"].Text().empty() ? std::string("(no reason said)") : Msg(r.a["kick_why"].Text())));
        if (!kickOk) {
            r = Call(*api, "kick", Json::Object().Set("host", hostOf[g]).Set("name", std::string("PLAYER_ONE")));
            Line(!r.ok, std::string("kick while kick_ok is false ") + gname, r.ok ? "accepted (should be refused)" : "refused: " + Msg(r.err));
        }
    }

    // 4. the status of a host, as the pages read it
    if (hostOf[GAME_PLUS]) {
        api->SetHost(hostOf[GAME_PLUS]);
        WaitFor(*api, [&] { const HostStatus s = api->status(); return s.host == hostOf[GAME_PLUS] && s.hosts.size() >= 2 && !s.feed.empty(); }, 60000);       // (each start of the agent: 5 s on a loaded machine)
        st = api->status();
        std::string hs;
        for (const auto& h : st.hosts) hs += (hs.empty() ? "" : "; ") + std::to_string(h.id) + " " + (h.game == GAME_MPO ? "MPO" : "MPO+") + " " + h.name + " " + h.state + " port " + std::to_string(h.port);
        Line(st.hosts.size() >= 2, "status: hosts", hs);
        Line(!st.state.empty(), "status: host shown", st.state + " " + Msg(st.reason) + ", CPU " + std::to_string((int)st.cpu) + " %, disk " + std::to_string((int)st.diskFreeGb) + " GB");
        // the status comes by the agent's watch (contract 1.2: one channel, a line a second), the events with it
        Line(st.feed == "watch", "status: by the agent's watch", st.feed.empty() ? std::string("no status yet") : st.feed);
    }

    // 5. the server's other pages: network, lists, schedule, logs, Game Report, problem reports, account
    Answer r = Call(*api, "network-get", Json::Object());
    Line(r.ok && r.a["savemgo"].kind == Json::Obj, "network-get", r.ok ? (r.a["custom"].Truthy() ? "custom " : "SaveMGO ") + r.a["gate"].Text() + ":" + std::to_string(r.a["gate_port"].Int()) +
                                                                      ", STUN " + r.a["stun"].Text() + ", web " + r.a["web"].Text() + ":" + std::to_string(r.a["web_port"].Int()) : Msg(r.err));
    Json na = Json::Object();
    na.Set("custom", true).Set("gate", std::string("gate.example")).Set("gate_port", 70000).Set("stun", std::string("stun.example")).Set("stun_port", 3478)
        .Set("web", std::string("web.example")).Set("web_port", 80);
    r = Call(*api, "network-set", na);
    Line(!r.ok, "network-set bad port", r.ok ? "accepted (should be refused)" : "refused: " + Msg(r.err));
    r = Call(*api, "list-add", Json::Object().Set("list", std::string("black")).Set("name", std::string("CHEATER_99")));
    // (an agent of 3b73dbe refuses it while kicking is off: lists_off)
    Line(r.ok ? r.a["black"].Size() > 0 : r.err.rfind("@e_lists_off", 0) == 0, "list-add black",
         r.ok ? std::to_string(r.a["black"].Size()) + " on the blacklist" : "refused: " + Msg(r.err));
    r = Call(*api, "list-remove", Json::Object().Set("list", std::string("black")).Set("name", std::string("CHEATER_99")));
    Line(r.ok, "list-remove black", r.ok ? std::to_string(r.a["black"].Size()) + " on the blacklist" : Msg(r.err));
    r = Call(*api, "schedule-set", Json::Object().Set("value", std::string("4")));
    Line(r.ok, "schedule-set 4", r.ok ? r.a["schedule"].Text() : Msg(r.err));
    Call(*api, "schedule-set", Json::Object().Set("value", std::string("off")));
    const int h1 = hostOf[GAME_PLUS] ? hostOf[GAME_PLUS] : hostOf[GAME_MPO];
    r = Call(*api, "account-get", Json::Object().Set("host", h1));
    Line(r.ok && r.a["password_set"].Truthy(), "account-get", r.ok ? "account of " + std::to_string(r.a["account"].Text().size()) + " characters, password set" : Msg(r.err));
    r = Call(*api, "host-restart", Json::Object().Set("host", h1));
    Line(r.ok, "host-restart", r.ok ? r.a["state"].Text() : Msg(r.err));
    r = Call(*api, "host-stop", Json::Object().Set("host", h1));
    Line(r.ok, "host-stop", r.ok ? r.a["state"].Text() : Msg(r.err));
    r = Call(*api, "host-start", Json::Object().Set("host", h1));
    Line(r.ok, "host-start", r.ok ? r.a["state"].Text() : Msg(r.err));
    r = Call(*api, "log", Json::Object().Set("host", h1));
    std::string last = r.a["lines"].Size() ? r.a["lines"][r.a["lines"].Size() - 1].Text() : "";
    if (last.find('\t') != std::string::npos) last = Msg(last.substr(last.find('\t') + 1));
    Line(r.ok, "log", r.ok ? std::to_string(r.a["lines"].Size()) + " lines, last: " + last : Msg(r.err));
    // the log holds no account and no password (the made-up ones of this check)
    bool clean = true;
    for (const Json& x : r.a["lines"].a) if (x.Text().find("PANELTEST") != std::string::npos || x.Text().find("panel1test") != std::string::npos) clean = false;
    Line(clean, "log masked", clean ? "no account id, no password" : "THE ACCOUNT OR PASSWORD IS IN THE LOG");
    r = Call(*api, "events", Json::Object().Set("host", h1));
    Line(r.ok, "events", r.ok ? std::to_string(r.a["events"].Size()) + " events" : Msg(r.err));
    r = Call(*api, "reports", Json::Object());
    Line(r.ok, "reports", r.ok ? std::to_string(r.a["reports"].Size()) + " problem reports" : Msg(r.err));

    // 6. away again
    for (int g : {GAME_PLUS, GAME_MPO}) {
        if (!hostOf[g] || keep) continue;
        r = Call(*api, "host-remove", Json::Object().Set("host", hostOf[g]));
        Line(r.ok, "host-remove " + std::to_string(hostOf[g]), r.ok ? "removed" : Msg(r.err));
    }
    api->Stop();
    printf("summary: %d passed, %d failed\n", gPass, gFail);
    return gFail ? 1 : 0;
}
