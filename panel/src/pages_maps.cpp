// SERVER's section CUSTOM MAPS (contract 1.19, the project's notes): what custom maps the server has, SaveMGO's downloaded now on a
// button, the owner's own sent from a folder or a .zip, and which of the two its hosts play. The maps are the server's, not one host's.
#include "app.h"
#include "i18n.h"
#include "platform.h"
#include "rules.h"
#include "savezip.h"
#include "ssh.h"
#include "ui.h"
#include <cstdio>
#include <initializer_list>
#include <utility>

using namespace ui;

// "AIRPORT, CITY UNDER SIEGE" of the folders (n16, n003a)
static std::string Names(const Json& folders) {
    std::string s;
    for (const Json& f : folders.a) {
        const int id = CustomMapOf(f.Text());
        s += (s.empty() ? "" : ", ") + (id ? MapName(id) : f.Text());
    }
    return s;
}

void App::MapsLoad(bool now) {
    if (mapsAsked_ || (!now && ImGui::GetTime() - mapsAt_ < (maps_["work"]["since"].kind == Json::Num && !maps_["work"]["done"].Int() ? 2.0 : 30.0))) return;
    mapsAsked_ = true;
    mapsAt_ = ImGui::GetTime();
    server_->Call("maps", Json::Object(), [this](bool ok, const Json& a, const std::string&) {
        mapsAsked_ = false;
        maps_ = ok ? a : Json();                       // (a server program before 1.19 does not know it: no section)
    });
}

void App::MapsBlock() {
    if (!Connected() || Status().agent.empty()) { maps_ = Json(); mapsAt_ = -100; return; }
    if (!CustomMaps()) {
        Section(T("l_custom_maps"));
        Para(T("p_no_maps"));
        return;
    }
    MapsLoad(false);
    if (maps_["source"].kind != Json::Str) return;
    Section(T("l_custom_maps"));
    Para(T("p_maps"));
    const bool own = maps_["source"].Text() == "own";
    Json here = own ? maps_["own"] : Json::Array();
    double made = -1;
    if (!own) for (const Json& s : maps_["sets"].a) if (s["source"].Text() != "own" && s["made"].Dbl() > made) { made = s["made"].Dbl(); here = s["maps"]; }     // (the newest)
    const std::string names = Names(here);
    // (their number in the row, the names below it: SaveMGO serves more of them than a row can hold)
    InfoRow(T("l_maps_here"), names.empty() ? T("v_maps_none") : std::to_string(here.a.size()).c_str(), names.empty() ? kSubtitle : kOk, 0.5f, T("l_maps_here"), T("h_maps_here"));
    if (!names.empty()) Para(names, kOk);
    const auto take = [this](bool ok, const Json& a, const std::string&) { if (ok) { maps_ = a; mapsAt_ = ImGui::GetTime(); } };
    if (ValueRow("mapsof", T("l_maps_source"), own ? T("v_maps_own") : "SAVEMGO", T("l_maps_source"), T("h_maps_source"), own || !maps_["own"].a.empty()))
        Call("maps-source", Json::Object().Set("source", std::string(own ? "savemgo" : "own")), T("ok_saved"), take);
    if (own) Para(T("p_maps_own"), kWarnInk);
    const Json& work = maps_["work"];
    const bool busy = work["since"].kind == Json::Num && !work["done"].Int();
    if (Button("mapsget", T("b_maps_fetch"), T("b_maps_fetch"), T("h_maps_fetch"), !busy && !mapsSending_)) Call("maps-fetch", Json::Object(), "", take);
    if (!work["said"].a.empty()) {
        // the last thing it said, by its code; a refusal or a silence stays what counts, whatever came after it
        const Json* last = &work["said"].a.back();
        for (const Json& s : work["said"].a) if (s["code"].Text() == "@w_maps_refused" || s["code"].Text() == "@w_maps_unreachable") last = &s;
        std::string m = (*last)["code"].Text();
        for (const Json& x : (*last)["args"].a) m += "|" + x.Text();
        Para(m.empty() ? (*last)["text"].Text() : TrMsg(m), m.rfind("@w_", 0) == 0 ? kWarnInk : busy ? kInfoInk : kOk);
    }
    // the second way: the owner's own maps, for a private room on maps that SaveMGO does not have
    if (FileRow("mapsdir", T("l_maps_folder"), mapsPath_, sizeof mapsPath_, T("b_choose_folder"), T("l_maps_folder"), T("h_maps_folder"))) plat::Pick(PICK_MAPS_DIR, false, T("l_maps_folder"));
    std::string picked;
    if (plat::Picked(PICK_MAPS_DIR, picked) || plat::Picked(PICK_MAPS_ZIP, picked)) { snprintf(mapsPath_, sizeof mapsPath_, "%s", picked.c_str()); mapsNote_.clear(); }
    if (Button("mapszip", T("b_choose_zip"), T("b_choose_zip"), T("h_maps_folder"), !mapsSending_)) plat::Pick(PICK_MAPS_ZIP, true, T("l_maps_folder"));
    SameLineFit(ButtonWidth(T("b_maps_send")));
    if (Button("mapssend", T("b_maps_send"), T("b_maps_send"), T("h_maps_folder"), mapsPath_[0] && !mapsSending_ && !busy)) {
        std::string pack, why;
        if (!PackMaps(mapsPath_, pack, why)) { mapsNote_ = why; mapsBad_ = true; ErrorSound(); }
        else {
            mapsSending_ = true;
            mapsBad_ = false;
            mapsNote_ = "@p_maps_sending|" + std::to_string((pack.size() + (1 << 20) - 1) >> 20);
            server_->Call("maps-add", Json::Object().Set("archive", Base64((const unsigned char*)pack.data(), pack.size())), [this, take](bool ok, const Json& a, const std::string& err) {
                mapsSending_ = false;
                mapsBad_ = !ok;
                mapsNote_ = ok ? "@ok_maps_added|" + Names(a["added"]) : err;
                mapsLeft_ = ok && !a["incomplete"].a.empty() ? "@w_maps_incomplete|" + Names(a["incomplete"]) : "";
                if (!ok) ErrorSound();
                take(ok, a, err);
            });
        }
    }
    if (!mapsNote_.empty()) Para(TrMsg(mapsNote_), mapsBad_ ? kErrInk : mapsSending_ ? kInfoInk : kOk);
    if (!mapsNote_.empty() && !mapsSending_ && !mapsLeft_.empty()) Para(TrMsg(mapsLeft_), kWarnInk);
}

void App::MapsDemo(bool on) {
    maps_ = Json();
    mapsAt_ = -100;
    mapsAsked_ = mapsBad_ = false;
    mapsNote_ = mapsLeft_ = "";
    if (!on) return;
    const auto strs = [](std::initializer_list<const char*> l) { Json x = Json::Array(); for (const char* t : l) x.Push(Json::Of(t)); return x; };
    Json said = Json::Array();
    said.Push(Json::Object().Set("code", std::string("@w_maps_refused")).Set("args", Json::Array()).Set("text", std::string()));
    maps_ = Json::Object().Set("source", std::string("own")).Set("own", strs({"n003a", "n11", "n15", "n16"})).Set("sets", Json::Array())
                .Set("work", Json::Object().Set("since", 1.0).Set("done", 2.0).Set("said", said));
    mapsAt_ = 1e12;                                    // (not asked again: the example server has SaveMGO's)
    mapsNote_ = "@ok_maps_added|" + MapName(CustomMapOf("n003a")) + ", " + MapName(CustomMapOf("n16"));
    mapsLeft_ = "@w_maps_incomplete|" + MapName(CustomMapOf("s01a"));
}
