// shotargs.h
#include "shotargs.h"
#include "assets.h"
#include "i18n.h"
#include "platform.h"
#include "rules.h"
#include <cstdio>
#include <cstdlib>

ShotArgs ParseShotArgs(const std::vector<std::string>& v) {
    ShotArgs a;
    for (size_t i = 1; i < v.size(); ++i) {
        const std::string& o = v[i];
        if (o == "--all-languages") { a.allLangs = true; continue; }
        if (o == "--trust") { a.trust = true; continue; }
        if (o == "--no-pictures") { a.noPictures = true; continue; }
        if (o == "--qs-yes") { a.q.yes = true; continue; }
        if (i + 1 >= v.size()) break;
        const std::string& x = v[i + 1];
        bool took = true;
        if (o == "--selftest") a.selftest = x;
        else if (o == "--shots") a.shots = x;
        else if (o == "--size") sscanf(x.c_str(), "%dx%d", &a.w, &a.h);
        else if (o == "--lang") a.onlyLang = LangFromCode(x.c_str());
        else if (o == "--disc-cache") a.discCache = x;
        else if (o == "--live") a.live = x;
        else if (o == "--quick") a.quick = x;
        else if (o == "--key") a.key = x;
        else if (o == "--password-env") a.passwordEnv = x;
        else if (o == "--qs-account") a.q.account = x;
        else if (o == "--qs-password-env") a.quickPasswordEnv = x;
        else if (o == "--qs-room-password-env") a.roomPasswordEnv = x;
        else if (o == "--qs-again") a.q.againAfter = atoi(x.c_str());
        else if (o == "--qs-account2") a.q.account2 = x;
        else if (o == "--qs-password2-env") a.quickPassword2Env = x;
        else if (o == "--qs-online-wait") a.q.onlineWait = atoi(x.c_str());
        else if (o == "--qs-game") a.q.game = x == "mpo" ? GAME_MPO : GAME_PLUS;
        else if (o == "--qs-disc") a.q.disc = x;
        else if (o == "--qs-save") a.q.save = x;
        else took = false;
        if (took) ++i;
    }
    return a;
}

static std::string Env(const std::string& name) {
    if (name.empty()) return {};
#ifdef _WIN32
    const wchar_t* w = _wgetenv(Wide(name).c_str());
    return w ? Narrow(w) : std::string();
#else
    const char* e = getenv(name.c_str());
    return e ? e : "";
#endif
}

int RunShots(App& app, const ShotArgs& a, const std::string& dir, gui::Target& target) {
    if (a.shots.empty()) {
        app.InitDemo(dir, a.discCache);
        target.layoutOnly = a.noPictures;
        return gui::SelfTest(app, a.selftest, target, a.onlyLang);
    }
    if (!a.live.empty()) {
        // the pages against a real server: <user>@<address>[:<port>]
        SshConfig c;
        const size_t at = a.live.find('@');
        c.user = at == std::string::npos ? "root" : a.live.substr(0, at);
        std::string hp = at == std::string::npos ? a.live : a.live.substr(at + 1);
        const size_t colon = hp.rfind(':');
        if (colon != std::string::npos) { c.port = atoi(hp.c_str() + colon + 1); hp.resize(colon); }
        c.host = hp;
        if (!a.key.empty()) { c.useKey = true; c.keyPath = a.key; }
        else c.password = Env(a.passwordEnv);
        if (!a.discCache.empty())
            for (const std::string& d : plat::List(a.discCache, true)) assets::Get().LoadFolder(plat::Join(a.discCache, d));
        app.InitLive(dir, c, a.trust);
        app.cfg.reportDir = plat::Join(a.shots, "Game Report");       // (the Game Report's files with the pictures, not in Documents)
        const int rc = gui::LiveShots(app, a.shots, target, a.w, a.h);
        app.Shutdown();
        return rc;
    }
    if (!a.quick.empty()) {
        // QUICK SETUP's GO (the address may carry the SSH port: address:port)
        App::QuickInput q = a.q;
        const size_t at = a.quick.find('@');
        q.address = at == std::string::npos ? a.quick : a.quick.substr(at + 1);
        if (at != std::string::npos) q.user = a.quick.substr(0, at);
        q.keyPath = a.key;
        q.password = Env(a.passwordEnv);
        q.accountPassword = Env(a.quickPasswordEnv);
        q.roomPassword = Env(a.roomPasswordEnv);
        if (!RoomPasswordOk(q.roomPassword)) { fprintf(stderr, "--qs-room-password-env: %s\n", TF("p_room_password_bad", kRoomPasswordMax).c_str()); return 2; }
        q.accountPassword2 = Env(a.quickPassword2Env);
        q.trust = a.trust;
        app.InitQuick(dir, q);
        const int rc = gui::QuickProof(app, a.shots, target, a.w, a.h);
        app.Shutdown();
        return rc;
    }
    app.InitDemo(dir, a.discCache);
    return gui::Shots(app, a.shots, target, a.w, a.h, a.allLangs, a.onlyLang);
}
