// QUICK SETUP (app.h): rent a server, give its address and password, GO. The steps, each with its state:
// connect (SSH), the server's key and the sign-in, install the host program (the package and the disc image), the host and
// its SaveMGO account, the owner's save of that disc (the host's save on the server), the CREATE GAME settings, the dolls,
// start, online. A failed step says why and what to do; GO again starts at that step, or at the host's when its account or
// password lock was typed again since. A host of that game already on the server keeps its settings and its dolls: it gets the
// account and the password lock typed here, and starts again only when it needs to, after a question when players are in its room.
#include "app.h"
#include "applog.h"
#include "disc.h"
#include "i18n.h"
#include "platform.h"
#include "rules.h"
#include "savezip.h"
#include "ssh.h"
#include "startway.h"
#include "ui.h"
#include <cctype>
#include <cmath>
#include <cstring>

using namespace ui;

static const char* const kSteps[QS_COUNT] = {"qs_connect", "qs_signin", "qs_install", "qs_host", "qs_save", "qs_game", "qs_dolls", "qs_start", "qs_online"};

static bool LoginRefused(const std::string& reason) { return reason.rfind("@st_login", 0) == 0; }

// the disc's game by its id (US, EU, JP)
static int GameOfDisc(const std::string& id) {
    if (id == "ULUS10202" || id == "ULES00645" || id == "ULJM05193") return GAME_MPO;
    return id == "ULUS10290" || id == "ULES01003" || id == "ULJM05261" ? GAME_PLUS : -1;
}

// what the server keeps from an installation before: a disc and a save are given once and never asked for again
void App::LookServerHas() {
    if (demo_) return;
    if (!Connected()) { serverHas_ = ServerHas(); serverHasAt_ = -1; serverHasBusy_ = false; return; }
    const double now = ImGui::GetTime();
    if (serverHasBusy_ || !server_ || server_->IsStub() || server_->install().running || (serverHasAt_ >= 0 && now - serverHasAt_ < 30)) return;
    serverHasBusy_ = true;
    serverHasAt_ = now;
    server_->Call("install-check", Json::Object(), [this](bool ok, const Json& r, const std::string&) {
        serverHasBusy_ = false;
        if (!ok) { serverHasAt_ = ImGui::GetTime() + 270; return; }
        serverHas_ = ServerHas();
        serverHas_.known = true;
        for (const Json& d : r["discs"].a) if (const int g = GameOfDisc(d["id"].Text()); g >= 0 && serverHas_.disc[g].empty()) serverHas_.disc[g] = d["id"].Text();
        for (const Json& s : r["saves"].a) if (const int g = GameOfDisc(s["disc"].Text()); g >= 0) serverHas_.save[g] = true;
    });
}

void App::QuickGo() {
    serverHas_ = ServerHas();
    serverHasAt_ = -1;
    const unsigned gen = qs_.gen + 1;
    int from = qs_.failed >= 0 ? qs_.resumeAt : 0;
    const QuickRun last = qs_;
    qs_ = QuickRun();
    qs_.gen = gen;
    if (from >= QS_HOST) {
        // the host is the one of the last try; a mistyped account is found at the end only (the host cannot sign in), so what
        // was typed again goes to the server first
        qs_.hostId = last.hostId;
        qs_.fresh = last.fresh;
        qs_.restart = last.restart;
        qs_.sent = last.sent;
        if (qs_.sent != QuickTyped()) from = QS_HOST;
        else if (from == QS_ONLINE) {                     // (it stopped since: started again)
            from = QS_START;
            for (const auto& h : Status().hosts) if (h.id == qs_.hostId && h.state != "offline") from = QS_ONLINE;
        }
    }
    for (int i = 0; i < from; ++i) qs_.state[i] = QS_DONE;
    qs_.running = true;
    qsToSteps_ = 4;
    QuickStep(from);
}

void App::QuickCancel() {
    if (!qs_.running) return;
    ++qs_.gen;
    qs_.running = false;
    if (qs_.step >= 0) { qs_.state[qs_.step] = QS_FAIL; qs_.note[qs_.step] = "@qs_cancelled"; qs_.failed = qs_.step; qs_.resumeAt = qs_.step; }
    if (server_) server_->CancelInstall();
}

void App::QuickDone(int step, const std::string& note) {
    qs_.state[step] = QS_DONE;
    qs_.note[step] = note;
    if (!demo_) applog::Line('I', std::string("quick setup: ") + (kSteps[step] + 3) + " done " + note);
    QuickStep(step + 1);
}

void App::QuickFail(int step, const std::string& why, const char* hint) {
    qs_.state[step] = QS_FAIL;
    qs_.note[step] = why;
    if (!demo_) applog::Failed(std::string("quick setup: ") + (kSteps[step] + 3), why);
    qs_.hint = hint ? hint : "";
    qs_.failed = step;
    qs_.resumeAt = step <= QS_SIGNIN ? 0 : step;
    qs_.running = false;
    qsToSteps_ = 4;
    ErrorSound();
}

// the host cannot use the save that it has (a page of the game that wants an answer, too few recruits): only the owner can help
static bool SaveRefused(const std::string& reason) { return reason.rfind("@st_save_page", 0) == 0 || reason.rfind("@w_unique_team", 0) == 0 || reason.rfind("@w_member_restrict", 0) == 0; }

void App::QuickStep(int step) {
    qs_.step = step;
    qs_.stepAt = ImGui::GetTime();
    qsToSteps_ = 4;                                    // (a row more above them moves them: in view again at each step)
    if (step >= QS_COUNT) { qs_.running = false; qs_.done = true; qs_.doneAt = ImGui::GetTime(); ClickSound("ok"); return; }
    qs_.state[step] = QS_RUN;
    const unsigned gen = qs_.gen;
    auto alive = [this, gen] { return qs_.gen == gen && qs_.running; };
    switch (step) {
    case QS_CONNECT:
        if (!fHost_[0]) { QuickFail(step, "@e_noaddress", "qh_address"); return; }
        // (this page has no field for the port: the kept one of this address, else 22; "address:port" is taken apart by Connect)
        if (cfg.FindServer(fHost_, atoi(fPort_)) < 0) snprintf(fPort_, sizeof fPort_, "22");
        if (!fUser_[0]) snprintf(fUser_, sizeof fUser_, "root");
        Connect();
        break;
    case QS_SIGNIN: case QS_INSTALL: case QS_ONLINE: break;   // (QuickTick watches them)
    case QS_HOST: {
        if (qsId_[0] && qsPw_[0]) { cfg.KeepAccount(qsId_, qsPw_); if (!demo_) cfg.Save(); }
        const std::string typed = QuickTyped();
        QuickAskHost([this, alive, step, typed](bool listed, const QuickHost& h, const std::string& why) {
            if (!alive()) return;
            if (!listed) { QuickFail(step, why, "qh_retry"); return; }
            if (h.id) {
                // its account as it is, then the one typed: another one is used from its next start
                const int id = h.id;
                const bool online = h.state == "online";
                if (id != qs_.hostId) qs_.fresh = false;
                qs_.hostId = id;
                SelectHost(id);
                server_->Call("account-get", Json::Object().Set("host", id), [this, alive, step, id, online, typed](bool ok, const Json& r, const std::string& err) {
                    if (!alive()) return;
                    if (!ok) { QuickFail(step, err, "qh_retry"); return; }
                    // (online with this account: its password is right, no need to throw anyone out)
                    qs_.restart = !online || r["account"].Text() != qsId_;
                    Json a = Json::Object().Set("host", id).Set("account", std::string(qsId_)).Set("password", std::string(qsPw_));
                    server_->Call("account-set", a, [this, alive, step, id, typed](bool ok2, const Json&, const std::string& err2) {
                        if (!alive()) return;
                        if (!ok2) { QuickFail(step, err2, "qh_account"); return; }
                        qs_.sent = typed;
                        QuickDone(step, "@qs_host_account|" + std::to_string(id));
                    });
                });
                return;
            }
            Json a = Json::Object();
            a.Set("game", std::string(qsGame_ == GAME_MPO ? "mpo" : "plus")).Set("account", std::string(qsId_)).Set("password", std::string(qsPw_));
            const std::string disc = DiscIdOf(qsGame_);
            if (!disc.empty()) a.Set("disc", disc);
            server_->Call("host-add", a, [this, alive, step, typed](bool ok, const Json& r, const std::string& err) {
                if (!alive()) return;
                if (!ok) { QuickFail(step, err, "qh_account"); return; }
                qs_.hostId = r["host"].Int();
                qs_.fresh = qs_.restart = true;
                qs_.sent = typed;
                SelectHost(qs_.hostId);
                QuickDone(step, "@qs_host_added|" + std::to_string(qs_.hostId) + "|" + std::to_string(r["port"].Int()));
            });
        });
        break;
    }
    case QS_SAVE: {
        // the host plays its disc's template, made from a save of the owner's own game (the agent's save-add, the project's notes
        // 4.2): kept when the server already holds one for that disc, else the save folder given above is sent
        QuickAskHost([this, alive, step](bool listed, const QuickHost& h, const std::string& why) {
            if (!alive()) return;
            if (!listed) { QuickFail(step, why, "qh_retry"); return; }
            const std::string disc = h.disc.empty() ? DiscIdOf(qsGame_) : h.disc;
            // the host stands still because of its save: the owner's folder takes its place (his save, played on since)
            const bool bad = SaveRefused(h.reason);
            if (bad && h.reason.rfind("@w_", 0) != 0 && !plat::IsDir(save_[qsGame_])) { QuickFail(step, h.reason, "qh_save"); return; }
            server_->Call("saves", Json::Object(), [this, alive, step, disc, bad](bool ok, const Json& r, const std::string& err) {
                if (!alive()) return;
                if (!ok) { QuickFail(step, err, "qh_retry"); return; }
                // (`old`: made ready by an older version and not again since: the owner's folder, when he gives it, takes its place)
                for (const Json& s : r["saves"].a)
                    if (!disc.empty() && s["disc"].Text() == disc && !((s["old"].Truthy() || bad) && plat::IsDir(save_[qsGame_]))) { QuickDone(step, "@qs_save_kept|" + disc); return; }
                if (!plat::IsDir(save_[qsGame_])) { QuickFail(step, "@qs_save_none|" + (disc.empty() ? std::string("?") : disc), "qh_save"); return; }
                std::string d = disc, zip, why;
                if (!ZipSave(save_[qsGame_], d, zip, why)) { QuickFail(step, why, "qh_save"); return; }
                cfg.save[qsGame_] = save_[qsGame_];
                if (!demo_) cfg.Save();
                Json a = Json::Object().Set("disc", d).Set("archive", Base64((const unsigned char*)zip.data(), zip.size()));
                server_->Call("save-add", a, [this, alive, step, d](bool ok2, const Json& r2, const std::string& err2) {
                    if (!alive()) return;
                    if (!ok2) QuickFail(step, err2, err2 == "@e_build_missing" ? "qh_build" : "qh_save");
                    else if (const Json& w = r2["warnings"]; w.kind == Json::Arr && !w.a.empty()) QuickDone(step, w.a[0].Text());
                    else QuickDone(step, "@qs_save_added|" + (r2["save"]["disc"].Text().empty() ? d : r2["save"]["disc"].Text()));
                });
            });
        });
        break;
    }
    case QS_GAME: {
        if (!qs_.fresh) {
            // a host that was there: its own settings, with the password lock when one was typed; the room it has now was made
            // without it when the agent says so (running_same)
            if (!qsRoomPw_[0]) { QuickDone(step, "@qs_game_kept"); return; }
            Json a = Json::Object().Set("host", qs_.hostId).Set("settings", Json::Object().Set("password", std::string(qsRoomPw_)));
            server_->Call("settings-set", a, [this, alive, step](bool ok, const Json&, const std::string& err) {
                if (!alive()) return;
                if (!ok) { QuickFail(step, err, "qh_retry"); return; }
                server_->Call("settings-get", Json::Object().Set("host", qs_.hostId), [this, alive, step](bool ok2, const Json& r, const std::string&) {
                    if (!alive()) return;
                    if (!ok2 || !r["running_same"].Truthy()) qs_.restart = true;
                    QuickDone(step, "@qs_game_kept_pw");
                });
            });
            return;
        }
        GameSettings g;
        g.game = qsGame_;
        if (!cfg.lastGame[qsGame_].settings.empty()) { Json j; if (Json::Parse(cfg.lastGame[qsGame_].settings, j)) g.FromJson(j); g.game = qsGame_; }
        Json a = Json::Object().Set("host", qs_.hostId);
        Json set = g.ToJson(false);
        // the room is private before the host's first start; empty: nothing sent, so a host kept keeps its password
        const bool locked = qsRoomPw_[0] != 0;
        if (locked) set.Set("password", std::string(qsRoomPw_));
        a.Set("settings", set);
        server_->Call("settings-set", a, [this, alive, step, locked](bool ok, const Json&, const std::string& err) {
            if (!alive()) return;
            if (!ok) QuickFail(step, err, "qh_retry");
            else QuickDone(step, locked ? "@qs_game_done_pw" : "@qs_game_done");
        });
        break;
    }
    case QS_DOLLS: {
        if (!qs_.fresh) { QuickDone(step, "@qs_dolls_kept"); return; }
        Json a = Json::Object().Set("host", qs_.hostId);
        // (four play beside one real player: 6 seats, the host bot takes none, less his and the one kept free; the project's notes seats_plan; one
        // processor core carries about 4 games, the host's among them. The level: strong from the start, adaptive between 6, where QHS begins, and 10: A58)
        a.Set("count", Status().cores == 1 ? 3 : 4).Set("level", 9).Set("auto", true).Set("auto_min", 6).Set("auto_max", 10).Set("seat_for_player", true);
        server_->Call("dolls-set", a, [this, alive, step](bool ok, const Json& r, const std::string& err) {
            if (!alive()) return;
            if (!ok) QuickFail(step, err, "qh_retry");
            else { qs_.fresh = false; QuickDone(step, "@qs_dolls_done|" + std::to_string(r["count"].Int())); }
        });
        break;
    }
    case QS_START:
        QuickAskHost([this, alive, step](bool listed, const QuickHost& h, const std::string& why) {
            if (!alive()) return;
            if (!listed || !h.id) { QuickFail(step, listed ? "@e_no_host|" + std::to_string(qs_.hostId) : why, "qh_retry"); return; }
            if (h.state == "online" && !qs_.restart) { QuickDone(step, "@qs_start_kept"); return; }
            if (h.players > 0) {                          // they would lose the room: the owner says
                Ask(TF("q_qs_players", h.players), [this, alive, step] { if (alive()) QuickRestart(step); },
                    [this, alive, step] { if (alive()) QuickDone(step, "@qs_start_later"); });
                return;
            }
            QuickRestart(step);
        });
        break;
    }
}

void App::QuickAskHost(std::function<void(bool, const QuickHost&, const std::string&)> then) {
    server_->Call("hosts", Json::Object(), [this, then](bool ok, const Json& r, const std::string& err) {
        QuickHost found;
        for (const Json& h : r["hosts"].a) {
            const int id = h["id"].Int();
            if ((h["game"].Text() == "mpo" ? GAME_MPO : GAME_PLUS) != qsGame_ || (found.id && id != qs_.hostId)) continue;
            found.id = id;
            found.players = h["players"].Int();
            found.state = h["state"].Text();
            found.disc = h["disc"].Text();
            found.reason = h["reason"].Text();
        }
        then(ok, found, err);
    });
}

void App::QuickRestart(int step) {
    const unsigned gen = qs_.gen;
    for (const auto& h : Status().hosts) if (h.id == qs_.hostId) qs_.oldRefusal = LoginRefused(h.reason);
    server_->Call("host-restart", Json::Object().Set("host", qs_.hostId), [this, gen, step](bool ok, const Json&, const std::string& err) {
        if (qs_.gen != gen || !qs_.running) return;
        if (!ok) { QuickFail(step, err, "qh_retry"); return; }
        qs_.restart = false;
        restartedAt_ = ImGui::GetTime();
        QuickDone(step, "");
    });
}

void App::QuickTick() {
    if (!qs_.running || !server_ || demo_) return;
    const double age = ImGui::GetTime() - qs_.stepAt;
    std::string msg;
    const Link l = server_->link(&msg);
    switch (qs_.step) {
    case QS_CONNECT:
        if (l == Link::NeedTrust || l == Link::KeyChanged || l == Link::Connected) QuickDone(QS_CONNECT, "@qs_reached|" + std::string(fHost_));
        else if (l == Link::Unreachable && age > 12) QuickFail(QS_CONNECT, "@e_unreachable|" + msg, "qh_address");
        else if (l == Link::AuthFailed) { qs_.state[QS_CONNECT] = QS_DONE; QuickFail(QS_SIGNIN, SignInError(msg), SignInHint(msg)); }
        else if (l == Link::Error && age > 45) QuickFail(QS_CONNECT, msg, "qh_address");          // (reached, but it does not speak SSH, or breaks off each time)
        break;
    case QS_SIGNIN:
        if (l == Link::Connected) QuickDone(QS_SIGNIN, "@qs_signed_in");
        else if (l == Link::AuthFailed) QuickFail(QS_SIGNIN, SignInError(msg), SignInHint(msg));
        else if (l == Link::Idle && age > 1) QuickFail(QS_SIGNIN, "@qs_not_trusted", "qh_trust");
        else if (l == Link::Error && age > 45) QuickFail(QS_SIGNIN, msg, "qh_retry");
        break;
    case QS_INSTALL: {
        const InstallProgress ip = server_->install();
        if (ip.running) { qs_.note[QS_INSTALL] = ip.phase; qs_.installing = true; }      // (or SERVER's INSTALL, begun before)
        if (!ip.running && !qs_.installing) {
            const bool there = !Status().agent.empty();
            // the disc: this PC's, else the one that the server keeps
            LookServerHas();
            if (!serverHas_.known && age < 20) break;
            if (!there && quickIn_.address.empty() && PackPublic()) { QuickFail(QS_INSTALL, "@p_no_part", nullptr); break; }      // (said before a disc is sent; --quick tests go on)
            const bool lacks = serverHas_.known ? serverHas_.disc[qsGame_].empty() : !there;
            if (lacks && DiscIdOf(qsGame_).empty()) { QuickFail(QS_INSTALL, "@qs_disc_none", "qh_disc"); break; }
            std::string has, mine;
            if (there) {
                // the server's program is another one than this program's, or this game's disc is not there yet: brought up to date, after a
                // question when players are in
                if (!ServerOld(has, mine) && !lacks) { QuickDone(QS_INSTALL, "@qs_install_kept"); break; }
                if (qs_.update == 3 && lacks) { QuickFail(QS_INSTALL, "@qs_disc_later", "qh_retry"); break; }       // (a host without its disc could never start)
                if (qs_.update == 3) { QuickDone(QS_INSTALL, "@qs_install_old"); break; }
                if (qs_.update == 0) {
                    // who is in its rooms: asked now (just signed in, the status does not have the hosts yet)
                    const unsigned gen = qs_.gen;
                    qs_.update = 1;
                    server_->Call("hosts", Json::Object(), [this, gen](bool, const Json& r, const std::string&) {
                        if (qs_.gen != gen || !qs_.running) return;
                        int n = 0;
                        for (const Json& h : r["hosts"].a) n += h["players"].Int();
                        if (!n) { qs_.update = 2; return; }
                        Ask(TF("q_update_players", n), [this, gen] { if (qs_.gen == gen) qs_.update = 2; }, [this, gen] { if (qs_.gen == gen) qs_.update = 3; });
                    });
                }
                if (qs_.update != 2) break;
            }
            qs_.installing = true;
            StartInstall(there);
        } else if (ip.done && !ip.running) {
            // installed: on once the server's agent answers (the watch looks again at once, within a second)
            if (ip.ok) { if (!Status().agent.empty()) QuickDone(QS_INSTALL, "@qs_install_done"); }
            else if (!ip.ask.empty() && qs_.mgo1 != 3) {
                // MGO1 Host runs there: stopped on yes, and the installation begins again; on no nothing is changed
                if (qs_.mgo1 == 0) {
                    const unsigned gen = qs_.gen;
                    qs_.mgo1 = 1;
                    mgo1Asked_ = true;
                    Ask(TrMsg(ip.ask), [this, gen] { if (qs_.gen == gen) { qs_.mgo1 = 2; StartInstall(false, true); } }, [this, gen] { if (qs_.gen == gen) qs_.mgo1 = 3; });
                }
            }
            else QuickFail(QS_INSTALL, ip.error, "qh_retry");
        }
        break;
    }
    case QS_ONLINE: {
        const HostStatus st = Status();
        for (const auto& h : st.hosts)
            if (h.id == qs_.hostId) {
                // (a host told to start again a moment ago may still show the room it is leaving)
                if (h.state == "online" && ImGui::GetTime() - restartedAt_ > 5) { QuickDone(QS_ONLINE, "@qs_now_online|" + h.name); return; }
                qs_.note[QS_ONLINE] = h.state == "online" ? std::string() : h.reason;    // why it is not there yet
                // on its way: where its game stands (contract 1.15)
                if (const std::string way = st.host == h.id && h.state == "starting" ? StartLine(st.start) : std::string(); !way.empty()) qs_.note[QS_ONLINE] = way;
                // SaveMGO does not answer (busy or down): nothing of the setup has failed, so it waits as long as it takes and says so
                if (h.reason == "@st_no_lobby" || h.reason.rfind("@st_no_stun|", 0) == 0) { qs_.away = true; qs_.stepAt = ImGui::GetTime(); return; }
                // SaveMGO refused the account: nothing to wait for (the host would try twice more), so on again from the account
                if (!LoginRefused(h.reason)) qs_.oldRefusal = false;
                else if (!qs_.oldRefusal || age > 60) {
                    QuickFail(QS_ONLINE, h.reason, h.reason.rfind("@st_login_banned", 0) == 0 ? nullptr : "qh_login");
                    qs_.resumeAt = QS_HOST;
                    return;
                }
                // a closed UDP port, or a team that the room's settings refuse (the server's checks before a start): no room will come, so the
                // owner is told at once
                if (h.state == "offline" && age > 5 && SaveRefused(h.reason)) { QuickFail(QS_ONLINE, h.reason, "qh_save"); qs_.resumeAt = QS_SAVE; return; }
                // a public package on a server without the private part: no room will come
                if (const std::string w = server_->install().without; h.state == "offline" && age > 5 && (w.find("program") != std::string::npos || w.find("cipher") != std::string::npos)) {
                    QuickFail(QS_ONLINE, w, nullptr);
                    return;
                }
                if (h.state == "offline" && age > 5 && h.reason.rfind("@st_port_", 0) == 0) { QuickFail(QS_ONLINE, h.reason, "qh_retry"); return; }
            }
        if (age > (quickIn_.onlineWait > 0 ? quickIn_.onlineWait : 600)) QuickFail(QS_ONLINE, "@qs_not_online", "qh_log");   // (a start takes about a minute, more when the lobby answers slowly)
        break;
    }
    }
    if (qs_.done && qs_.doneAt > 0 && ImGui::GetTime() - qs_.doneAt > 2.5 && page_ == PG_QUICK) { page_ = PG_DASHBOARD; qs_.doneAt = -1; }
}

void App::QuickSteps() {
    ImDrawList* dl = ImGui::GetWindowDrawList();
    int done = 0;
    for (int i = 0; i < QS_COUNT; ++i) if (qs_.state[i] == QS_DONE) ++done;
    // (the install, the longest step, moves the bar too)
    const float part = qs_.running && qs_.step == QS_INSTALL && server_ && !demo_ && qs_.installing ? std::min(server_->install().fraction, 0.99f) : 0.0f;
    Progress(((float)done + part) / QS_COUNT, qs_.done ? T("qs_all_done") : qs_.failed >= 0 && !qs_.running ? T("qs_stopped") : T("qs_progress"));
    for (int i = 0; i < QS_COUNT; ++i) {
        const int s = qs_.state[i];
        static const char* const kState[4] = {"qs_wait", "qs_run", "qs_done", "qs_fail"};
        const ImU32 ink = s == QS_DONE ? C(0xB6F5B6) : s == QS_RUN ? C(0xFFE08A) : s == QS_FAIL ? C(0xFFB0A8) : C(0xD0D0D0);
        const std::string label = std::to_string(i + 1) + ".  " + T(kSteps[i]);
        const ImVec2 a = ImGui::GetCursorScreenPos();
        TableRow(("qs" + std::to_string(i)).c_str(), {label, T(kState[s]), qs_.note[i].empty() ? std::string() : TrMsg(qs_.note[i])}, {0.40f, 0.14f, 0.46f},
                 {0, ink, C(0xE0E0E0)}, true, nullptr, T(kSteps[i]), T((std::string(kSteps[i]) + "_h").c_str()));
        if (s == QS_RUN) {
            const float t = (float)ImGui::GetTime();
            dl->AddRectFilled(a, ImVec2(a.x + 5 * S, a.y + 24 * S), Alpha(kCursor, 0.6f + 0.4f * std::sin(t * 6)));
        }
    }
    if (qs_.failed >= 0 && !qs_.running) {
        // the reason once more when its cell cut it, then what to do
        const std::string why = TrMsg(qs_.note[qs_.failed]);
        if (F.body->CalcTextSizeA(F.body->FontSize, 1e6f, 0, why.c_str()).x > ImGui::GetContentRegionAvail().x * 0.46f - 14 * S) Para(why, kErrInk);
        if (!qs_.hint.empty()) Para(T(qs_.hint.c_str()), kErrInk);
    }
    if (qs_.step == QS_ONLINE && qs_.running && qs_.away) Para(T("p_qs_away"), kInfoInk);
    if (qs_.step == QS_INSTALL && qs_.running && (demo_ || (server_ && !server_->install().buildStage.empty()))) Para(T("p_building"), kInfoInk);
    if (qs_.failed < 0 && server_ && !demo_) if (const InstallProgress ip = server_->install(); ip.ok && !ip.without.empty()) Para(TrMsg(ip.without), kInfoInk);
}

// a path as Windows copies it ("Copy as path"): without its quotes and spaces
static void Unquote(char* path) {
    std::string s = path;
    while (!s.empty() && (s.back() == '"' || s.back() == ' ')) s.pop_back();
    size_t a = 0;
    while (a < s.size() && (s[a] == '"' || s[a] == ' ')) ++a;
    if (s.size() - a != strlen(path)) strcpy(path, s.c_str() + a);       // (never longer)
}

void App::QuickCheckFiles() {
    const std::string now = std::to_string(CurLang()) + "|" + std::to_string(qsGame_) + "|" + disc_[qsGame_] + "|" + save_[qsGame_] + "|" + serverHas_.disc[qsGame_];
    if (now == qsChecked_) return;
    qsChecked_ = now;
    qsDiscNote_.clear(); qsSaveNote_.clear();
    qsDiscOk_ = qsSaveOk_ = false;
    std::string id = serverHas_.disc[qsGame_];
    if (disc_[qsGame_][0]) {
        disc::Image im;
        if (im.Open(disc_[qsGame_], nullptr) && im.Game() == qsGame_) { qsDiscOk_ = true; id = im.DiscId(); qsDiscNote_ = id + "  " + im.Title(); }
        else qsDiscNote_ = T(qsGame_ == GAME_MPO ? "qs_disc_bad_mpo" : "qs_disc_bad_plus");
    }
    if (save_[qsGame_][0]) {
        std::string why;
        qsSaveOk_ = CheckSave(save_[qsGame_], id, why);
        qsSaveNote_ = qsSaveOk_ ? TF("qs_save_ok", id.c_str()) : TrMsg(why);
    }
}

void App::PageQuick() {
    Para(T("p_quick"));
    GuideButton();
    Section(T("l_quick_server"));
    TextRow("qhost", T("l_address"), fHost_, sizeof fHost_, T("l_address"), T("h_address"));
    TextRow("quser", T("l_user"), fUser_, sizeof fUser_, T("l_user"), T("h_user"));
    if (ValueRow("qkey", T("l_signin"), fUseKey_ ? T("v_ssh_key") : T("v_password"), T("l_signin"), T("h_signin"))) fUseKey_ = !fUseKey_;
    if (fUseKey_) {
        if (FileRow("qkeyfile", T("l_key_file"), fKey_, sizeof fKey_, T("b_choose_file"), T("l_key_file"), T("h_key_file"))) plat::Pick(PICK_QS_KEY, true, T("l_key_file"));
        std::string picked;
        if (plat::Picked(PICK_QS_KEY, picked)) snprintf(fKey_, sizeof fKey_, "%s", picked.c_str());
        if (SudoUser()) TextRow("qsudo", T("l_sudo_pw"), fPass_, sizeof fPass_, T("l_sudo_pw"), T("h_sudo_pw"), true);
    } else TextRow("qpass", T("l_password"), fPass_, sizeof fPass_, T("l_password"), T("h_qs_password"), true);
    NewPasswordRow("qnewpw");
    Section(T("l_quick_host"));
    if (ValueRow("qgame", T("l_game"), qsGame_ == GAME_MPO ? T("v_game_mpo") : T("v_game_plus"), T("l_game"), T("h_nh_game"))) qsGame_ = 1 - qsGame_;
    // an account this PC keeps already: picked, not typed
    if (!cfg.accounts.empty()) {
        int at = 0;
        for (size_t i = 0; i < cfg.accounts.size(); ++i) if (cfg.accounts[i].id == qsId_) at = (int)i + 1;
        const int n = (int)cfg.accounts.size() + 1;
        if (const int d = ValueRow("qkept", T("l_kept_account"), at ? cfg.accounts[at - 1].id.c_str() : T("v_new_account"), T("l_kept_account"), T("h_kept_account"))) {
            at = (at + d + n) % n;
            snprintf(qsId_, sizeof qsId_, "%s", at ? cfg.accounts[at - 1].id.c_str() : "");
            snprintf(qsPw_, sizeof qsPw_, "%s", at ? cfg.accounts[at - 1].password.c_str() : "");
        }
    }
    TextRow("qid", T("l_account_id"), qsId_, sizeof qsId_, T("l_account_id"), T("h_account_id"), false, 0.5f, ImGuiInputTextFlags_CharsUppercase);
    TextRow("qpw", T("l_account_pw"), qsPw_, sizeof qsPw_, T("l_account_pw"), T("h_account_pw"), !aShow_);
    if (ValueRow("qshow", T("a_show"), aShow_ ? T("v_on") : T("v_off"), T("a_show"), T("h_a_show"))) aShow_ = !aShow_;
    if (!qsId_[0] && !qs_.running) Para(T("p_qs_account"), kInfoInk);          // where an account comes from: the game, not a website
    TextRow("qroompw", T("l_qs_room_pw"), qsRoomPw_, sizeof qsRoomPw_, T("l_qs_room_pw"), T("h_qs_room_password"), false, 0.5f, ImGuiInputTextFlags_CharsUppercase);
    if (!RoomPasswordOk(qsRoomPw_)) Para(TF("p_room_password_bad", kRoomPasswordMax), kErrInk);
    // the disc and the save: right or wrong, each said under its own row before GO
    if (demo_) { qsDiscNote_ = "ULUS10290  EXAMPLE DISC"; qsSaveNote_ = TF("qs_save_ok", "ULUS10290"); qsDiscOk_ = qsSaveOk_ = true; }
    else if (!ImGui::IsAnyItemActive()) { Unquote(disc_[qsGame_]); Unquote(save_[qsGame_]); QuickCheckFiles(); }
    const char* discLabel = qsGame_ == GAME_MPO ? T("l_disc_mpo") : T("l_disc_plus");
    std::string file;
    // what the server keeps is not asked for, and a file of it that is gone from this PC is no fault
    LookServerHas();
    const bool keptDisc = !serverHas_.disc[qsGame_].empty() && !plat::IsFile(disc_[qsGame_]), keptSave = serverHas_.save[qsGame_] && !plat::IsDir(save_[qsGame_]);
    if (keptDisc) InfoRow(discLabel, T("v_server_has_disc"), kOk, 0.5f, discLabel, T("h_server_has"));
    else if (FileRow("qdisc", discLabel, disc_[qsGame_], sizeof disc_[qsGame_], T("b_choose_file"), discLabel, T("h_qs_disc"))) plat::Pick(PICK_QS_DISC, true, discLabel);
    if (plat::Picked(PICK_QS_DISC, file)) snprintf(disc_[qsGame_], sizeof disc_[qsGame_], "%s", file.c_str());
    if (!keptDisc && !qsDiscNote_.empty()) Para(qsDiscNote_, qsDiscOk_ ? kOk : kErrInk);
    if (keptSave) InfoRow(T("l_save_folder"), T("v_server_has_save"), kOk, 0.5f, T("l_save_folder"), T("h_server_has"));
    else if (FileRow("qsave", T("l_save_folder"), save_[qsGame_], sizeof save_[qsGame_], T("b_choose_folder"), T("l_save_folder"), T("h_qs_save"))) plat::Pick(PICK_QS_SAVE, false, T("l_save_folder"));
    if (plat::Picked(PICK_QS_SAVE, file)) snprintf(save_[qsGame_], sizeof save_[qsGame_], "%s", file.c_str());
    if (!keptSave && !qsSaveNote_.empty()) Para(qsSaveNote_, qsSaveOk_ ? kOk : kErrInk);
    if (!keptDisc || !keptSave) Para(T("p_given_once"), kInfoInk);
    Gap(6);
    // what GO still waits for, by its rows' names
    std::string missing;
    const auto need = [&](const char* key, bool ok) { if (!ok) missing += (missing.empty() ? "" : ", ") + std::string(T(key)); };
    need("l_address", fHost_[0]);
    if (fUseKey_) need("l_key_file", fKey_[0]); else need("l_password", fPass_[0]);
    need("l_account_id", qsId_[0]);
    need("l_account_pw", qsPw_[0]);
    if (qs_.running) {
        if (ActionRow("qcancel", T("b_cancel"), T("b_cancel"), T("h_qs_cancel"))) QuickCancel();
    } else if (ActionRow("qgo", qs_.failed >= 0 ? T("b_go_again") : T("b_go"), T("b_go"), T("h_go"), missing.empty() && RoomPasswordOk(qsRoomPw_) && NewPasswordOk())) {
        if (disc_[qsGame_][0]) { cfg.disc[qsGame_] = disc_[qsGame_]; assets::Get().Start(qsGame_, disc_[qsGame_], cfg.CacheDir()); }
        cfg.save[qsGame_] = save_[qsGame_];               // (the install sends it: install.sh --save)
        if (!demo_) cfg.Save();
        QuickGo();
    }
    if (!qs_.running && quickIn_.address.empty() && Status().agent.empty() && PackPublic()) Para(T("p_no_part"), kWarnInk);
    if (!qs_.running && !missing.empty()) Para(TF("p_qs_missing", missing.c_str()), kInfoInk);
    if (!qs_.running && !qs_.done && missing.empty()) {
        need(qsGame_ == GAME_MPO ? "l_disc_mpo" : "l_disc_plus", keptDisc || disc_[qsGame_][0]);
        need("l_save_folder", serverHas_.save[qsGame_] || save_[qsGame_][0]);
        if (!missing.empty()) Para(TF("p_qs_new_needs", missing.c_str()), kInfoInk);
    }
    if (qs_.running || qs_.done || qs_.failed >= 0) {
        const float top = ImGui::GetCursorScreenPos().y;
        Section(T("l_quick_steps"));
        QuickSteps();
        if (qsToSteps_ > 0) { --qsToSteps_; ScrollInView(top); }     // (GO, or a step that failed: the steps in view)
    }
    Section(T("l_quick_rent"));
    Para(T("p_quick_rent"));
    StubNote();
}

void App::QuickDemo(int state) {
    qs_ = QuickRun();
    snprintf(fHost_, sizeof fHost_, "203.0.113.24");
    snprintf(qsId_, sizeof qsId_, "EXAMPLEHOST1");
    snprintf(qsPw_, sizeof qsPw_, "xxxxxxxx");
    snprintf(disc_[GAME_PLUS], sizeof disc_[GAME_PLUS], "D:\\Games\\PSP\\MPO_PLUS_US.iso");
    snprintf(save_[GAME_PLUS], sizeof save_[GAME_PLUS], "D:\\Games\\PSP\\SAVEDATA\\ULUS10290001");
    const char* notes[QS_COUNT] = {"@qs_reached|203.0.113.24", "@qs_signed_in", "@qs_install_done", "@qs_host_added|1|5730", "@qs_save_added|ULUS10290", "@qs_game_done",
                                   "@qs_dolls_done|3", "", "@qs_now_online|MPO HOST"};
    if (state == DEMO_QS_RUN) {
        for (int i = 0; i < QS_INSTALL; ++i) { qs_.state[i] = QS_DONE; qs_.note[i] = notes[i]; }
        qs_.state[QS_INSTALL] = QS_RUN;
        qs_.note[QS_INSTALL] = "@i_building|42|18|@mb_compile";
        qs_.step = QS_INSTALL;
        qs_.running = true;
        qs_.gen = 0;
    } else if (state == DEMO_QS_DONE) {
        for (int i = 0; i < QS_COUNT; ++i) { qs_.state[i] = QS_DONE; qs_.note[i] = notes[i]; }
        qs_.done = true;
    } else if (state == DEMO_QS_NEWPW) {
        qs_.state[QS_CONNECT] = QS_DONE; qs_.note[QS_CONNECT] = notes[0];
        qs_.state[QS_SIGNIN] = QS_FAIL; qs_.note[QS_SIGNIN] = "@e_pw_expired";
        qs_.failed = QS_SIGNIN; qs_.resumeAt = 0;
        newPwWanted_ = true;
        snprintf(fNewPass_, sizeof fNewPass_, "EXAMPLE7password");
    } else if (state == DEMO_QS_FAIL) {
        qs_.state[QS_CONNECT] = QS_DONE; qs_.note[QS_CONNECT] = notes[0];
        qs_.state[QS_SIGNIN] = QS_DONE; qs_.note[QS_SIGNIN] = notes[1];
        qs_.state[QS_INSTALL] = QS_DONE; qs_.note[QS_INSTALL] = notes[2];
        qs_.state[QS_HOST] = QS_FAIL; qs_.note[QS_HOST] = "@e_account";
        qs_.failed = QS_HOST; qs_.resumeAt = QS_HOST; qs_.hint = "qh_account";
    }
}
