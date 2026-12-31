// SPDX-License-Identifier: GPL-2.0-or-later
// dollart.h. What is read and why it is the right picture: the project's notes Only hashes (24-bit name codes), table
// addresses and object names are in this file: no picture, layout or text of the games.
#include "dollart.h"
#include "assets.h"
#include "config.h"
#include "disc.h"
#include "json.h"
#include "platform.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <set>

namespace dollart {

using Bytes = std::vector<uint8_t>;

static uint32_t U32(const uint8_t* d, size_t n, size_t at) { return at + 4 <= n ? (uint32_t)d[at] | (uint32_t)d[at + 1] << 8 | (uint32_t)d[at + 2] << 16 | (uint32_t)d[at + 3] << 24 : 0; }
static uint32_t U32(const Bytes& d, size_t at) { return U32(d.data(), d.size(), at); }
static uint32_t U16(const Bytes& d, size_t at) { return at + 2 <= d.size() ? (uint32_t)d[at] | (uint32_t)d[at + 1] << 8 : 0; }
static float F32(const Bytes& d, size_t at) { const uint32_t v = U32(d, at); float f; memcpy(&f, &v, 4); return std::isfinite(f) ? f : 0; }

// ---- a TXP's textures by name code: a region of one of its images (48-byte records after the image table) ---------------
static bool TextureByHash(const Bytes& t, uint32_t hash, assets::Rgba& out) {
    const uint32_t images = U32(t, 8), imageTable = U32(t, 12), count = U32(t, 16), table = U32(t, 20);
    if (!images || images > 4096 || count > 4096 || table >= t.size() || imageTable >= t.size()) return false;
    for (uint32_t i = 0; i < count; ++i) {
        const size_t r = table + 48 * (size_t)i;
        if (U32(t, r + 4) != hash) continue;
        const uint32_t w = U16(t, r + 12), h = U16(t, r + 14), rec = U32(t, r + 20);
        if (!w || !h || rec < imageTable || (rec - imageTable) % 16) return false;
        assets::Rgba img;
        if (!assets::DecodeTxp(t, (int)((rec - imageTable) / 16), img)) return false;
        const float bw = (float)(1u << (U16(t, rec) >> 12)), bh = (float)(1u << (U16(t, rec + 2) >> 12));   // the image's buffer
        const int x0 = std::max(0, (int)std::floor(F32(t, r + 28) * bw)), y0 = std::max(0, (int)std::floor(F32(t, r + 32) * bh));
        out.w = std::min((int)w, img.w - x0);
        out.h = std::min((int)h, img.h - y0);
        if (out.w <= 0 || out.h <= 0) return false;
        out.px.resize((size_t)out.w * out.h);
        for (int y = 0; y < out.h; ++y) memcpy(&out.px[(size_t)y * out.w], &img.px[(size_t)(y + y0) * img.w + x0], (size_t)out.w * 4);
        return true;
    }
    return false;
}

// ---- the stage script: the soldier types' records (command 0x082BC9 with 0xD8F933: -i the type, -T its portrait) ---------
static size_t TokenSize(const Bytes& b, size_t at, size_t& head) {      // a size-coded token's payload
    const int n = b[at] & 15;
    head = n <= 12 ? 1 : n == 13 ? 2 : 3;
    if (at + head > b.size()) { head = 0; return 0; }
    return n <= 12 ? (size_t)n : n == 13 ? (size_t)b[at + 1] : (size_t)(b[at + 1] | b[at + 2] << 8);
}

// the first constant of an option's payload (an int, a byte, a name code or a small value); false: something else
static bool Constant(const Bytes& b, size_t at, size_t end, uint32_t& v) {
    if (at >= end || at >= b.size()) return false;
    static const uint8_t kSizes[16] = {0, 2, 1, 1, 1, 0, 3, 0, 2, 4, 4, 0, 0, 4, 2, 0};
    const uint8_t t = b[at];
    if (t >= 0xC1) { v = t - 0xC1u; return true; }
    if (t > 15 || !kSizes[t] || at + 1 + kSizes[t] > end) return false;
    v = 0;
    for (int i = kSizes[t] - 1; i >= 0; --i) v = v << 8 | b[at + 1 + (size_t)i];
    return true;
}

static void Roster(const Bytes& g, bool plus, std::map<int, uint32_t>& face) {
    static const uint8_t kKey[8] = {0xC9, 0x2B, 0x08, 0x04, 0x06, 0x33, 0xF9, 0xD8};
    for (auto it = g.begin();; ++it) {
        it = std::search(it, g.end(), kKey, kKey + 8);
        if (it == g.end()) return;
        const size_t a = (size_t)(it - g.begin());
        // the command's own token, 2 or 3 bytes before its number: it holds at least -i and -T, so its size never fits the
        // 1-byte form (a size byte 0x60..0x6C read as such a token made two characters disappear)
        for (size_t back = 2; back <= 3 && back <= a; ++back) {
            const size_t cmd = a - back;
            size_t head = 0;
            if ((g[cmd] & 0xF0) != 0x60) continue;
            const size_t size = TokenSize(g, cmd, head);
            if (head != back || size < 16) continue;
            const size_t end = std::min(g.size(), cmd + head + size);
            int type = -1;
            uint32_t tex = 0;
            for (size_t o = a + 8; o < end && (g[o] & 0xF0) == 0x50;) {
                size_t h2 = 0;
                const size_t n = TokenSize(g, o, h2);
                uint32_t v = 0;
                if (!h2 || o + h2 >= end) break;
                if (Constant(g, o + h2 + 1, std::min(end, o + h2 + n), v)) {
                    if (g[o + h2] == 'i') type = (int)v - (plus ? 0x1F869 : 0);
                    else if (g[o + h2] == 'T') tex = v;
                }
                o += h2 + n;
            }
            if (type >= 0 && type < 256 && tex) face.insert({type, tex});
            break;
        }
    }
}

// ---- the main program: the weapons' and items' picture tables ---------------------------------------------------------------
struct Tables { const char* disc; uint32_t weapons, items; int langs, nWeapons, nItems; };
static const Tables kTables[] = {
    {"ULUS10290", 0x160EA8, 0x1613E8, 1, 42, 59}, {"ULES01003", 0x162FDC, 0x164A1C, 5, 42, 59}, {"ULJM05261", 0x160E7C, 0x1613BC, 1, 42, 59},
    {"ULUS10202", 0x1E0104, 0x1E0524, 1, 33, 42}, {"ULES00645", 0x1E3FB8, 0x1E5458, 5, 33, 42}, {"ULJM05193", 0x1E01B0, 0x1E05D0, 1, 33, 42}};
constexpr uint32_t kKnife = 0x9AF158, kMk22 = 0xAACA47;                 // ids 1 and 3 on every disc: the table is where it should be

static bool GearTables(const Bytes& boot, const Tables& t, std::vector<Gear>& weapons, std::vector<Gear>& items) {
    if (boot.size() < 0x54 || memcmp(boot.data(), "\x7F" "ELF", 4) != 0) return false;
    const uint32_t base = U32(boot, U32(boot, 28) + 4);                 // the first segment's offset in the file (loaded at 0)
    auto read = [&](uint32_t table, int n, std::vector<Gear>& out) {
        for (int i = 0; i < n; ++i) {
            const size_t r = (size_t)base + table + (size_t)i * t.langs * 32;    // (the same hashes in the five languages)
            out.push_back({U32(boot, r + 4), U32(boot, r + 8), (int)std::min(2u, U32(boot, r))});
        }
    };
    read(t.weapons, t.nWeapons, weapons);
    read(t.items, t.nItems, items);
    return weapons[1].tex == kKnife && weapons[3].tex == kMk22;
}

// ---- a layout (LA2 version 0x10008): where each object stands, its size, its texture --------------------------------------------
struct Obj { uint32_t hash = 0, tex = 0; int type = 0; Rect r; };

static std::vector<Obj> Objects(const uint8_t* p, size_t size) {
    std::vector<Obj> out;
    const Bytes d(p, p + size);
    if (U32(d, 0) != 0x00010008) return out;
    const size_t oObj = U32(d, 4), oStat = U32(d, 8), oTex = U32(d, 28);
    const size_t n = U16(d, oObj);
    if (!n || n > 8192) return out;
    std::vector<int> parent(n), id(n);
    std::map<int, size_t> byId;
    out.resize(n);
    size_t at = oObj + 44;
    for (size_t i = 0; i < n; ++i) {
        out[i].hash = U32(d, at);
        out[i].type = (int)(U32(d, at + 4) & 15);
        id[i] = (int)U16(d, at + 8);
        parent[i] = (int)U16(d, at + 10);
        byId[id[i]] = i;
        at += 20 + 4 * (size_t)U16(d, at + 16);
    }
    // each object's first state block: its position (added to its parent's), size, texture
    at = oStat + 4;
    for (size_t i = 0; i < n && at + 4 <= d.size(); ++i) {
        const size_t block = U16(d, at + 2);
        for (size_t k = at + 4; k + 4 <= d.size();) {
            const uint32_t type = U16(d, k), sz = U16(d, k + 2);
            if (type == 0 || sz < 4) break;
            if (type == 3) { out[i].r.x = (float)(int16_t)U16(d, k + 12) / 16; out[i].r.y = (float)(int16_t)U16(d, k + 14) / 16; }
            else if (type == 5) { out[i].r.w = (float)(int16_t)U16(d, k + 8) / 16; out[i].r.h = (float)(int16_t)U16(d, k + 10) / 16; }
            else if (type == 7) { const uint32_t x = U32(d, k + 4); if (x) out[i].tex = U32(d, oTex + 4 + 8 * (size_t)(x - 1)); }
            k += sz;
        }
        at += block ? block : 4;
    }
    std::vector<Rect> own(n);
    for (size_t i = 0; i < n; ++i) own[i] = out[i].r;
    for (size_t i = 0; i < n; ++i) {
        int guard = 0;
        for (auto it = byId.find(parent[i]); parent[i] && it != byId.end() && guard < 64; ++guard) {
            out[i].r.x += own[it->second].x;
            out[i].r.y += own[it->second].y;
            const int up = parent[it->second];
            if (!up) break;
            it = byId.find(up);
        }
    }
    return out;
}

static const Obj* Named(const std::vector<Obj>& v, uint32_t hash) {
    for (const Obj& o : v) if (o.hash == hash) return &o;
    return nullptr;
}

static bool UnitScreen(const std::vector<Obj>& v, Layout& l) {
    const Obj *name = Named(v, 0x5AE776), *life = Named(v, 0x5AEB76), *stamina = Named(v, 0x5AEF76), *sense = Named(v, 0x5AF376), *face = Named(v, 0x84A624),
              *info = Named(v, 0x828994), *row1 = Named(v, 0x81A680), *row2 = Named(v, 0x81A681);
    if (!name || !life || !stamina || !sense || !face || !info || !row1 || !row2) return false;
    l.name = name->r; l.life = life->r; l.stamina = stamina->r; l.sense = sense->r; l.portrait = face->r; l.info = info->r;
    l.rowY = row1->r.y;
    l.rowH = row2->r.y - row1->r.y;
    // the 11 skills: the marks of the header's line, left to right (the record's order of the grades)
    std::vector<const Obj*> marks;
    for (const Obj& o : v) if (o.type == 3 && o.tex && o.r.y == name->r.y && o.r.w == 16 && o.r.x > sense->r.x) marks.push_back(&o);
    std::sort(marks.begin(), marks.end(), [](const Obj* a, const Obj* b) { return a->r.x < b->r.x; });
    l.skills.clear(); l.skillTex.clear();
    for (const Obj* o : marks) if (l.skills.empty() || o->r.x > l.skills.back().x) { l.skills.push_back(o->r); l.skillTex.push_back(o->tex); }
    return l.skills.size() == 11 && l.rowH > 0;
}

static bool SlotScreen(const std::vector<Obj>& v, Layout& l) {
    // the pictures' places by slot (up, right, down, left: the program's own table) and size class
    static const uint32_t kPic[4][3] = {{0x2109FD, 0x1E09FD, 0x1D89FD}, {0x2109F7, 0x1E09F7, 0x1D89F7}, {0x2109DB, 0x1E09DB, 0x1D89DB}, {0x2109EB, 0x1E09EB, 0x1D89EB}};
    static const float kW[3] = {160, 160, 192}, kH[3] = {104, 140, 176};
    for (int s = 0; s < 4; ++s)
        for (int c = 0; c < 3; ++c) {
            const Obj* o = Named(v, kPic[s][c]);
            if (!o) return false;
            l.slotPic[s][c] = {o->r.x, o->r.y, o->r.w > 0 ? o->r.w : kW[c], o->r.h > 0 ? o->r.h : kH[c]};
        }
    // the slots themselves: the four 160 x 144 plates, each the one its small picture stands in
    for (int s = 0; s < 4; ++s) {
        const Rect& p = l.slotPic[s][0];
        const float cx = p.x + p.w / 2, cy = p.y + p.h / 2;
        float best = 1e9f;
        for (const Obj& o : v) {
            if (o.type != 3 || o.r.w != 160 || o.r.h != 144) continue;
            const float d = std::fabs(o.r.x + 80 - cx) + std::fabs(o.r.y + 72 - cy);
            if (d < best) { best = d; l.slot[s] = o.r; }
        }
        if (best > 80) return false;
    }
    return true;
}

static bool ListScreen(const std::vector<Obj>& v, Layout& l) {
    const Obj *r1 = Named(v, 0x6C4BC9), *box = Named(v, 0x9923C9), *p0 = Named(v, 0xE0A0F6), *p1 = Named(v, 0xE0A0F0), *p2 = Named(v, 0xE0A0EF);
    if (!r1 || !box || !p0 || !p1 || !p2) return false;
    l.listRow = r1->r; l.listBox = box->r;
    l.listPic[0] = p0->r; l.listPic[1] = p1->r; l.listPic[2] = p2->r;
    return true;
}

// ---- the files of <cache>/<DISC>/editor --------------------------------------------------------------------------------------------
static std::string Hex(uint32_t v) { char b[16]; snprintf(b, sizeof b, "%06x", v & 0xFFFFFF); return b; }
static std::string FaceName(uint32_t t) { return "face_" + Hex(t) + ".png"; }
static std::string GearName(uint32_t t, int lang) { return "gear_" + Hex(t) + (lang > 0 ? "_" + std::to_string(lang) : "") + ".png"; }
static std::string MarkName(uint32_t t) { return "mark_" + Hex(t) + ".png"; }

static Json Of(const Rect& r) { return Json::Array().Push(Json::Of((double)r.x)).Push(Json::Of((double)r.y)).Push(Json::Of((double)r.w)).Push(Json::Of((double)r.h)); }
static Rect RectOf(const Json& j) { return {(float)j[(size_t)0].Dbl(), (float)j[(size_t)1].Dbl(), (float)j[(size_t)2].Dbl(), (float)j[(size_t)3].Dbl()}; }

static Json ToJson(const Art& a) {
    Json j = Json::Object();
    j.Set("format", 1).Set("langs", a.langs).Set("faces", a.faces).Set("gear", a.gear).Set("marks", a.marks).Set("background", (int)a.background);
    Json f = Json::Object();
    for (const auto& kv : a.face) f.Set(std::to_string(kv.first), (int)kv.second);
    j.Set("face", f);
    auto list = [](const std::vector<Gear>& v) {
        Json l = Json::Array();
        for (const Gear& g : v) l.Push(Json::Array().Push(Json::Of((int)g.tex)).Push(Json::Of((int)g.alt)).Push(Json::Of(g.size)));
        return l;
    };
    j.Set("weapons", list(a.weapons)).Set("items", list(a.items));
    if (a.lay.ok) {
        const Layout& l = a.lay;
        Json y = Json::Object();
        y.Set("portrait", Of(l.portrait)).Set("name", Of(l.name)).Set("life", Of(l.life)).Set("stamina", Of(l.stamina)).Set("sense", Of(l.sense)).Set("info", Of(l.info));
        y.Set("rowY", (double)l.rowY).Set("rowH", (double)l.rowH).Set("listRow", Of(l.listRow)).Set("listBox", Of(l.listBox));
        Json sk = Json::Array(), st = Json::Array(), sl = Json::Array(), sp = Json::Array(), lp = Json::Array();
        for (const Rect& r : l.skills) sk.Push(Of(r));
        for (uint32_t t : l.skillTex) st.Push(Json::Of((int)t));
        for (int s = 0; s < 4; ++s) { sl.Push(Of(l.slot[s])); for (int c = 0; c < 3; ++c) sp.Push(Of(l.slotPic[s][c])); }
        for (int c = 0; c < 3; ++c) lp.Push(Of(l.listPic[c]));
        y.Set("skills", sk).Set("skillTex", st).Set("slot", sl).Set("slotPic", sp).Set("listPic", lp);
        j.Set("layout", y);
    }
    return j;
}

bool Load(const std::string& folder, Art& a) {
    a = Art();
    const std::string dir = plat::Join(folder, "editor");
    Bytes d;
    Json j;
    if (!assets::ReadFile(plat::Join(dir, "editor.json"), d, 4u << 20) || !Json::Parse(std::string(d.begin(), d.end()), j) || j["format"].Int() != 1) return false;
    a.dir = dir;
    a.langs = std::clamp(j["langs"].Int(1), 1, 5);
    a.faces = j["faces"].Int(); a.gear = j["gear"].Int(); a.marks = j["marks"].Int(); a.background = (uint32_t)j["background"].Int();
    for (const auto& kv : j["face"].o) a.face[atoi(kv.first.c_str())] = (uint32_t)kv.second.Int();
    auto list = [](const Json& l, std::vector<Gear>& v) {
        for (const Json& g : l.a) v.push_back({(uint32_t)g[(size_t)0].Int(), (uint32_t)g[(size_t)1].Int(), std::clamp(g[(size_t)2].Int(), 0, 2)});
    };
    list(j["weapons"], a.weapons);
    list(j["items"], a.items);
    const Json& y = j["layout"];
    if (y.kind == Json::Obj && y["skills"].Size() == 11 && y["skillTex"].Size() == 11 && y["slot"].Size() == 4 && y["slotPic"].Size() == 12 && y["listPic"].Size() == 3) {
        Layout& l = a.lay;
        l.portrait = RectOf(y["portrait"]); l.name = RectOf(y["name"]); l.life = RectOf(y["life"]); l.stamina = RectOf(y["stamina"]);
        l.sense = RectOf(y["sense"]); l.info = RectOf(y["info"]); l.listRow = RectOf(y["listRow"]); l.listBox = RectOf(y["listBox"]);
        l.rowY = (float)y["rowY"].Dbl(); l.rowH = (float)y["rowH"].Dbl();
        for (const Json& r : y["skills"].a) l.skills.push_back(RectOf(r));
        for (const Json& t : y["skillTex"].a) l.skillTex.push_back((uint32_t)t.Int());
        for (size_t s = 0; s < 4; ++s) { l.slot[s] = RectOf(y["slot"][s]); for (size_t c = 0; c < 3; ++c) l.slotPic[s][c] = RectOf(y["slotPic"][s * 3 + c]); }
        for (size_t c = 0; c < 3; ++c) l.listPic[c] = RectOf(y["listPic"][c]);
        l.ok = l.rowH > 0;
    }
    a.ok = !a.face.empty() || !a.weapons.empty();
    return a.ok;
}

const Gear* GearOf(const Art& a, int code) {
    const std::vector<Gear>& v = code & 0x4000 ? a.items : a.weapons;
    const int id = code & 0x3FFF;
    return id >= 0 && id < (int)v.size() && v[(size_t)id].tex ? &v[(size_t)id] : nullptr;
}

std::string FaceFile(const Art& a, int type) {
    const auto it = a.face.find(type);
    return !a.ok || it == a.face.end() ? std::string() : plat::Join(a.dir, FaceName(it->second));
}

std::string GearFile(const Art& a, int code, int lang) {
    const Gear* g = GearOf(a, code);
    return !a.ok || !g ? std::string() : plat::Join(a.dir, GearName(g->tex, a.langs > 1 ? std::clamp(lang, 0, a.langs - 1) : 0));
}

std::string MarkFile(const Art& a, uint32_t tex) { return a.ok && tex ? plat::Join(a.dir, MarkName(tex)) : std::string(); }

// ---- from the disc -----------------------------------------------------------------------------------------------------------------
bool Take(disc::Image& img, const std::string& folder, Art& a, std::vector<std::string>& notes) {
    a = Art();
    a.dir = plat::Join(folder, "editor");
    plat::MakeDirs(a.dir);
    const Tables* tables = nullptr;
    for (const Tables& t : kTables) if (img.DiscId() == t.disc) tables = &t;
    const bool plus = img.Game() == GAME_PLUS;
    auto missing = [&](const char* what) { notes.push_back(std::string("@x_note_missing|") + what); };
    auto stage = [&](const char* name, Bytes& dar) {
        Bytes zar;
        return img.Read(std::string("PSP_GAME/USRDIR/stage/") + name + "/_zar", zar) && assets::ZarToDar(zar, dar);
    };
    auto put = [&](const Bytes& txp, uint32_t tex, const std::string& file) {
        assets::Rgba pic;
        return TextureByHash(txp, tex, pic) && assets::WritePng(plat::Join(a.dir, file), pic);
    };

    // 1. the briefing stage: the types' portraits, the unit list, the list of weapons and items
    Bytes dar, qar, gcx, txp, la2;
    bool unit = false, list = false, slots = false;
    if (stage("briefing", dar)) {
        if (assets::DarMember(dar, "scenerio.gcx", gcx)) Roster(gcx, plus, a.face);
        const bool haveQar = assets::DarMember(dar, "cache.qar", qar);
        if (haveQar && assets::QarBlock(qar, "solface.txp", txp)) {
            std::set<uint32_t> done, none;
            for (const auto& kv : a.face) if (!done.count(kv.second) && !none.count(kv.second)) (put(txp, kv.second, FaceName(kv.second)) ? done : none).insert(kv.second);
            a.faces = (int)done.size();
            for (auto it = a.face.begin(); it != a.face.end();) it = none.count(it->second) ? a.face.erase(it) : std::next(it);
        } else missing("solface.txp");
        Bytes cache;
        if (assets::DarMember(dar, "cache.dar", cache)) {
            if (assets::DarMember(cache, "lay_partyedit.la2", la2)) unit = UnitScreen(Objects(la2.data(), la2.size()), a.lay);
            if (assets::DarMember(cache, "lay_itemlist.la2", la2)) list = ListScreen(Objects(la2.data(), la2.size()), a.lay);
            if (haveQar && assets::DarMember(cache, "lay_brf_bg.la2", la2) && assets::QarBlock(qar, "lay_brf_bg_0.txp", txp)) {
                const std::vector<Obj> v = Objects(la2.data(), la2.size());
                const Obj* bg = Named(v, 0xF663E3);
                if (bg && put(txp, bg->tex, MarkName(bg->tex))) { a.background = bg->tex; ++a.marks; }
            }
        }
        if (unit && haveQar && assets::QarBlock(qar, "lay_partyedit_0.txp", txp))
            for (uint32_t t : a.lay.skillTex) if (put(txp, t, MarkName(t))) ++a.marks;
    } else missing("stage/briefing/_zar");

    // 2. the main program's tables, then the weapons' and items' pictures and the four slots' layout: in r_main01's resident
    // files, on the EU discs in one page of slot.dat a language (r_main01's script: 0x082BC9 with 0x8669F8, -s the five pages)
    Bytes boot;
    std::vector<Gear> w, it;
    if (tables && img.Read("PSP_GAME/SYSDIR/BOOT.BIN", boot) && GearTables(boot, *tables, w, it)) { a.weapons = w; a.items = it; }
    else missing("BOOT.BIN (weapon and item pictures)");
    auto takeGear = [&](const Bytes& t, int lang) {
        std::set<uint32_t> done;
        for (const auto* v : {&a.weapons, &a.items})
            for (const Gear& g : *v)
                for (uint32_t tex : {g.tex, g.alt})
                    if (tex && !done.count(tex)) { done.insert(tex); if (put(t, tex, GearName(tex, lang))) ++a.gear; }
    };
    if (stage("r_main01", dar)) {
        Bytes res;
        if (assets::DarMember(dar, "resident.qar", qar) && assets::QarBlock(qar, "menubox_test.txp", txp)) {
            takeGear(txp, 0);
            if (assets::DarMember(dar, "resident.dar", res) && (assets::DarMember(res, "lay_itemchange2.la2", la2) || assets::DarMember(res, "lay_itemchange.la2", la2)))
                slots = SlotScreen(Objects(la2.data(), la2.size()), a.lay);
        } else if (tables && tables->langs > 1 && assets::DarMember(dar, "scenerio.gcx", gcx)) {
            static const uint8_t kKey[11] = {0xC9, 0x2B, 0x08, 0x04, 0x06, 0xF8, 0x69, 0x86, 0x5D, 0x1A, 0x73};
            const auto at = std::search(gcx.begin(), gcx.end(), kKey, kKey + 11);
            size_t p = (size_t)(at - gcx.begin()) + 11;
            for (int lang = 0; lang < tables->langs && at != gcx.end() && p + 5 <= gcx.size() && gcx[p] == 0x0A; ++lang, p += 5) {
                const uint32_t key = U32(gcx, p + 1);
                Bytes page(0x800, 0), body;                     // SlotMembers skips slot.dat's own first sector
                if (!img.ReadPart("PSP_GAME/USRDIR/slot.dat", (uint64_t)(key & 0xFFFFF) * 0x800, (size_t)(key >> 20) * 0x800, body)) break;
                page.insert(page.end(), body.begin(), body.end());
                std::vector<assets::SlotMember> members;
                assets::SlotMembers(page, members);
                for (const auto& m : members) {
                    if (m.page != 0) break;
                    if (m.key == 0x146407AC) { takeGear(Bytes(page.begin() + (long)m.offset, page.begin() + (long)(m.offset + m.size)), lang); a.langs = lang + 1; }
                    else if (!slots && U32(page, m.offset) == 0x00010008) slots = SlotScreen(Objects(&page[m.offset], m.size), a.lay);
                }
            }
        }
        if (!a.gear) missing("menubox_test.txp");
    } else missing("stage/r_main01/_zar");
    a.lay.ok = unit && list && slots;
    if (!a.lay.ok) missing("lay_partyedit, lay_itemlist, lay_itemchange");
    const std::string s = ToJson(a).Dump();
    a.ok = (!a.face.empty() || a.gear) && assets::WriteFile(plat::Join(a.dir, "editor.json"), s.data(), s.size());
    return a.ok;
}

}  // namespace dollart
