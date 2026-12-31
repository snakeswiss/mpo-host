// SERVER's section SERVER CHECK: one press, and what an owner is asked for when something does not work stands there, each line good or
// not and why: the system, processor, memory, disk, each host's UDP port, how many games run and may run, the game's speed. Made of what the
// server's watch already brings (sysinfo, status), so it also works before anything is installed there.
#include "app.h"
#include "i18n.h"
#include "startway.h"
#include "ui.h"
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <utility>

using namespace ui;

void App::CheckBlock() {
    Section(T("l_check"));
    if (Button("scheck", T("b_check"), T("b_check"), T("h_check"), Connected())) {
        checkOpen_ = !checkOpen_ || demo_;
        sysinfo_ = Json();
        if (checkOpen_ && !Status().agent.empty()) server_->Call("sysinfo", Json::Object(), [this](bool ok, const Json& a, const std::string&) { if (ok) sysinfo_ = a; });
    }
    if (!checkOpen_ || !Connected()) return;
    const HostStatus st = Status();
    struct Row { std::string label, value; ImU32 ink; };
    std::vector<Row> rows;
    std::vector<std::pair<std::string, ImU32>> why;                      // what is not good, in words
    const auto row = [&rows](const std::string& label, const std::string& value, ImU32 ink) { rows.push_back({label, value, ink}); };
    // the system: the one the game program was played on, one of the two it was not, or another
    const auto is = [&st](const char* name) { return st.os.compare(0, strlen(name), name) == 0; };
    const bool x86 = st.arch == "x86_64", tried = is("Ubuntu 24.04"), near_ = is("Ubuntu 22.04") || is("Debian GNU/Linux 12");
    row(T("l_system"), st.os + "  " + st.arch, !x86 || (!tried && !near_) ? kErrInk : tried ? kOk : kWarnInk);
    if (!x86) why.push_back({TF("ie_arch", st.arch.c_str()), kErrInk});
    else if (!tried) why.push_back({TF(near_ ? "il_os_new" : "ie_os", st.os.c_str()), near_ ? kWarnInk : kErrInk});
    // how many games it carries: the server's own number, else as it would count it (4 a core, 215 MB each, 400 MB kept)
    const Json& b = st.budget;
    const int carries = b["members_max"].Int(b["plan"].Int(std::max(0, std::min(4 * st.cores, (st.memTotalMb - 400) / 215))));
    const bool small = carries < 5;
    char t[160];
    snprintf(t, sizeof t, "%d %s  (%s %%)", st.cores, T("u_cores"), st.cpu < 0 ? "-" : Dec(st.cpu, 0).c_str());
    row(T("l_cpu"), t, small && st.cores < 2 ? kWarnInk : st.cpu > 90 ? kSubtitle : kOk);         // (fully used: neither good nor bad, the game's speed tells)
    snprintf(t, sizeof t, "%d / %d %s", std::max(0, st.memTotalMb - st.memAvailMb), st.memTotalMb, T("u_mb"));
    row(T("l_memory"), t, small && st.memTotalMb < 1300 ? kWarnInk : kOk);
    row(T("l_disk"), Dec(st.diskFreeGb, 1) + " " + T("u_gb"), st.diskFreeGb < 1 ? kErrInk : st.diskFreeGb < 4 ? kWarnInk : kOk);
    if (st.diskFreeGb < 4) why.push_back({TF("chk_disk", Dec(st.diskFreeGb, 1).c_str()), st.diskFreeGb < 1 ? kErrInk : kWarnInk});
    row(T("l_members"), TF("v_check_members", std::to_string(b["members"].Int(0)).c_str(), std::to_string(carries).c_str()), small ? kWarnInk : kOk);
    if (small) why.push_back({TF("chk_small", std::to_string(carries).c_str()), kWarnInk});
    // each host's port: tested by the server before a room is made, so a room in the lobby has an open one
    for (const auto& h : st.hosts) {
        const bool port = h.reason.rfind("@st_port_", 0) == 0;
        const std::string label = TF("l_check_port", std::to_string(h.id).c_str(), std::to_string(h.port).c_str());
        if (h.state == "online") row(label, T("v_port_open"), kOk);
        else if (port || (h.state == "offline" && !h.reason.empty())) {
            row(label, T("s_offline"), port ? kErrInk : kWarnInk);
            why.push_back({label + ": " + TrMsg(h.reason), port ? kErrInk : kWarnInk});
        }
        else row(label, h.state == "starting" ? T("s_starting") : T("v_port_untested"), kSubtitle);
    }
    // the speed of the shown host's room
    if (st.state == "online") {
        const std::string slow = PaceLine(st.pace);
        row(T("l_check_speed"), slow.empty() ? std::string(T("v_speed_ok")) : st.pace["percent"].kind == Json::Num ? std::to_string(st.pace["percent"].Int()) + " %" : std::string("-"), slow.empty() ? kOk : kWarnInk);
        if (!slow.empty()) why.push_back({slow, kWarnInk});
    }
    // the system's own updates, by its lists (a server program before 1.21 does not say)
    if (const Json& u = sysinfo_["updates"]; u.kind == Json::Obj) {
        const int n = u["waiting"].Int(0);
        row(T("l_updates"), n ? TF("v_updates", std::to_string(n).c_str(), std::to_string(u["security"].Int(0)).c_str()) : std::string(T("v_updates_none")), sysinfo_["reboot_required"].Truthy() ? kWarnInk : kOk);
    }
    if (sysinfo_["reboot_required"].Truthy()) why.push_back({T("chk_reboot"), kWarnInk});
    if (const Json& au = sysinfo_["auto_updates"]; au["reboot"].Truthy()) why.push_back({au["at"].Text() == "now" ? std::string(T("chk_auto_reboot_now")) : TF("chk_auto_reboot", au["at"].Text().c_str()), kWarnInk});
    for (const Row& r : rows) InfoRow(r.label.c_str(), r.value.c_str(), r.ink);
    Para(T(why.empty() ? "chk_good" : "chk_look"), why.empty() ? kOk : kWarnInk);
    for (const auto& w : why) Para(w.first, w.second);
    if (Button("scheckcopy", T("b_check_copy"), T("b_check_copy"), T("h_check_copy"))) {
        std::string all = std::string("MPO Host ") + ProgramVersion() + ", " + (st.package.empty() ? std::string("-") : st.package) + "\n";
        for (const Row& r : rows) all += r.label + ": " + r.value + "\n";
        for (const auto& w : why) all += w.first + "\n";
        ImGui::SetClipboardText(all.c_str());
        Toast(T("ok_copied"));
    }
}

// ---- the switches of every host -------------------------------------------------------------------------------------------------------------
bool App::EveryHostRead() {
    if (!Connected() || Status().agent.empty()) { everyHost_ = Json(); everyAt_ = -100; return false; }
    if (ImGui::GetTime() - everyAt_ > 30) {
        everyAt_ = ImGui::GetTime();
        server_->Call("server-get", Json::Object(), [this](bool ok, const Json& a, const std::string&) { everyHost_ = ok ? a : Json(); });
    }
    return everyHost_["host_only"].kind == Json::Bool;                // (not with a server program before 1.21)
}

void App::EveryHostBlock() {
    if (!EveryHostRead()) return;
    Section(T("l_every_host_set"));
    Para(T("p_every_host_set"));
    const std::pair<const char*, std::pair<const char*, const char*>> kRows[] = {
        {"hold_slow", {"l_hold_slow", "h_hold_slow"}}, {"doll_wait", {"l_dolls_wait", "h_dolls_wait"}}, {"host_only", {"sl_host_only", "h_host_only_set"}}};
    for (const auto& [key, words] : kRows) {
        const Json& v = everyHost_[key];
        if (v.kind != Json::Bool) continue;
        if (ValueRow(key, T(words.first), v.b ? T("v_on") : T("v_off"), T(words.first), T(words.second)))
            Call("server-set", Json::Object().Set(key, !v.b), T("ok_saved"), [this](bool ok, const Json& a, const std::string&) { if (ok) everyHost_ = a; });
    }
}

// ---- the whole server -------------------------------------------------------------------------------------------------------------------------
static int rebootSeen = 0;               // pictures since the server is back that brought the text about it into view
void App::RebootServer(bool force) {
    server_->Call("server-reboot", Json::Object().Set("force", force), [this](bool ok, const Json& a, const std::string& err) {
        if (ok) { rebootAt_ = ImGui::GetTime(); rebootBoot_ = a["boot_id"].Text(); rebootSeen = 0; return; }
        if (a["code"].Text() == "players") { Ask(TF("q_reboot_players", a["args"][(size_t)0].Text().c_str()), [this] { RebootServer(true); }); return; }
        Toast(TrMsg(err), true);
        ErrorSound();
    });
}

void App::Uninstall(bool force) {
    Json keep = Json::Array();
    if (uninstallKeep_) keep.Push(Json::Of("accounts")).Push(Json::Of("saves")).Push(Json::Of("logs")).Push(Json::Of("discs"));
    uninstallBusy_ = true;
    server_->Call("uninstall", Json::Object().Set("keep", keep).Set("force", force), [this](bool ok, const Json& a, const std::string& err) {
        uninstallBusy_ = false;
        if (ok) {
            std::string left;                            // ("packages": the system's own stay, always)
            for (const Json& l : a["left"].a) if (l.Text() != "packages") left += (left.empty() ? "" : ", ") + l.Text();
            uninstallGone_ = false;
            serverHasAt_ = -1;
            uninstallNote_ = T("ok_uninstalled") + (uninstallKeep_ ? "  " + std::string(T("p_uninstall_kept")) : std::string()) + (left.empty() ? std::string() : "  " + TF("p_uninstall_left", left.c_str()));
            return;
        }
        if (a["code"].Text() == "players") { Ask(TF("q_uninstall_players", a["args"][(size_t)0].Text().c_str()), [this] { Uninstall(true); }); return; }
        Toast(TrMsg(err), true);
        ErrorSound();
    });
}

void App::WholeServerBlock() {
    const HostStatus st = Status();
    const bool there = Connected() && !st.agent.empty() && !st.bootId.empty();         // (a server program before 1.21 cannot)
    // (the watch still shows the old agent for a moment after the removal; there again after it was gone: installed anew)
    if (!there) uninstallGone_ = true;
    else if (uninstallGone_) { uninstallGone_ = false; uninstallNote_.clear(); }
    if (!there && rebootAt_ <= 0 && uninstallNote_.empty()) return;
    const float top = ImGui::GetCursorScreenPos().y;
    Section(T("l_whole_server"));
    if (!uninstallNote_.empty()) { Para(uninstallNote_, kOk); return; }
    if (rebootAt_ > 0) {
        const int age = (int)(ImGui::GetTime() - rebootAt_);
        if (!there || st.bootId == rebootBoot_) Para(age > 360 ? TF("p_reboot_long", std::to_string(age / 60).c_str()) : std::string(T("p_rebooting")), age > 360 ? kErrInk : kInfoInk);
        else {
            int on = 0, all = 0;
            for (const auto& h : st.hosts) if (h.enabled) { ++all; on += h.state == "online"; }
            if (on == all) { rebootAt_ = 0; Toast(T("ok_reboot_done")); }
            Para(TF("p_reboot_back", std::to_string(on).c_str(), std::to_string(all).c_str()), on == all ? kOk : kInfoInk);
            if (rebootSeen < 5) { ++rebootSeen; ScrollInView(top); }         // (the page's other sections came back above it: in view again)
        }
    }
    if (Button("sreboot", T("b_reboot"), T("b_reboot"), T("h_reboot"), there && rebootAt_ <= 0 && !uninstallBusy_, true)) Ask(T("q_reboot"), [this] { RebootServer(false); });
    if (ValueRow("skeep", T("l_uninstall_keep"), uninstallKeep_ ? T("v_yes") : T("v_no"), T("l_uninstall_keep"), T("h_uninstall_keep"), there)) uninstallKeep_ = !uninstallKeep_;
    if (Button("sremove", T("b_uninstall"), T("b_uninstall"), T("h_uninstall"), there && rebootAt_ <= 0 && !uninstallBusy_, true))
        Ask(T(uninstallKeep_ ? "q_uninstall_keep" : "q_uninstall_all"), [this] { Uninstall(false); });
    if (uninstallBusy_) Para(T("p_uninstalling"), kInfoInk);
}
