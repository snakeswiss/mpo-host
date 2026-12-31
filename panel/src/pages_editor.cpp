// DOLL EDITOR (app.h, REQUIREMENTS A22, the project's notes): the host builds each doll completely (its soldiers, their
// grades, skills and equipment, its name, level and fit rule), keeps it on this PC (<config>/dolls/*.json; no server needed),
// imports or exports it as a file and gives it to a doll of the host shown (doll-set {slot, profile}).
// The unit and the four slots stand as on the games' own screens: the unit list (portrait, NAME, LIFE, STMN and the 11
// skills), the equipment cross (up, right, down, left) and the list of weapons. With the owner's disc the portraits, the
// weapon and item pictures, the skills' marks and the places come from it, read at run time (dollart.h, the project's notes);
// without a disc the program draws its own plain figure and the weapons' names at the same places.
// The forms only offer what the catalogue allows (the server's unit-catalog, else the program's own copy); a refused value is
// marked with its reason (the program's check, then the server's profile-check when the agent has it).
#include "app.h"
#include "gui.h"
#include "i18n.h"
#include "platform.h"
#include "ui.h"
#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstring>

using namespace ui;

static const char* const kLevelKeys[11] = {"", "lv1", "lv2", "lv3", "lv4", "lv5", "lv6", "lv7", "lv8", "lv9", "lv10"};
static const ImU32 kSelRed = C(0xD01010), kCell = C(0x0A0C08, 0xB8), kPlate = C(0x0A0C08, 0x90), kBad = C(0xFFD24A);

static std::string LevelOf(int l) {
    l = std::clamp(l, 1, 10);
    return std::to_string(l) + "  " + T(kLevelKeys[l]);
}

static const char* RegionOf(const std::string& disc) {
    return disc.rfind("ULUS", 0) == 0 ? "US" : disc.rfind("ULES", 0) == 0 ? "EU" : disc.rfind("ULJM", 0) == 0 ? "JP" : "";
}

std::string App::EditorDir() const { return plat::Join(Config::Dir(), "dolls"); }

// the demo's dolls (the screenshots, the self-test): two made in memory, nothing read or written on this PC
static std::vector<doll::Entry> DemoDolls() {
    std::vector<doll::Entry> v;
    const Json& cat = doll::BuiltinCatalogue(GAME_PLUS, "US");
    Json p = doll::NewProfile(GAME_PLUS, DefaultDollName(0), cat);
    Json& sol = p.o["unit"].o["soldiers"];
    while (sol.Size() < 4) sol.Push(doll::NewSoldier(GAME_PLUS, cat, sol));      // (a new profile holds a whole unit already)
    sol.a[1].Set("type", 34);
    sol.a[3].Set("type", 46);                                    // twice the same recruit, each a soldier of its own (A30)
    sol.a[2].Set("type", 46);                                    // a character of the US disc: the others see another one
    sol.a[0].Set("life", 400);                                   // S3 at any LIFE (A57)
    sol.a[0].o["grades"].Set("assault_rifle", std::string("S3"));
    sol.a[0].Set("perks", Json::Array().Push(Json::Of("athlete")).Push(Json::Of("ball_game_player")));
    Json eq = Json::Array();
    for (int w : {34, 5, 16, 21}) eq.Push(Json::Of(w));
    sol.a[0].Set("equipment", eq);
    v.push_back({"", p});
    v.push_back({"", doll::NewProfile(GAME_MPO, DefaultDollName(1), doll::BuiltinCatalogue(GAME_MPO))});
    v[1].profile.Set("level", 7);
    return v;
}

void App::EditorLoad() {
    edLoaded_ = true;
    edDolls_ = demo_ ? DemoDolls() : doll::LoadAll(EditorDir());
    edSel_ = std::clamp(edSel_, 0, std::max(0, (int)edDolls_.size() - 1));
}

void App::EditorChanged() {
    if (edSel_ < 0 || edSel_ >= (int)edDolls_.size() || demo_) return;
    if (!doll::Save(EditorDir(), edDolls_[(size_t)edSel_], edSel_)) Toast(T("e_write"), true);
}

void App::EditorSelect(int i) {
    edSel_ = i;
    edSoldier_ = 0;
    edSkill_ = 0;
    edPick_ = 0;
    edSlot_ = -1;
    edNameOf_.clear();
    edSoldierNameOf_.clear();
    edServer_.clear();
    edFit_ = Json();
}

// the catalogue the forms follow: the server's (unit-catalog for the host shown's disc) when the agent has it, else the
// program's own copy for the game, with the characters of the owner's disc when the program has read one
const Json& App::EditorCatalogue(int game) {
    const HostEntry* h = server_ && Connected() ? CurHost() : nullptr;
    if (h && h->game == game) {
        // (asked again after an update of the server, and every 30 s while it has not read the disc's characters: an install does)
        const HostStatus st = Status();
        const std::string key = ServerName() + "#" + std::to_string(server_->Host()) + "#" + st.agent + "#" + st.package;
        if (edCatFor_[game] != key) { edCatFor_[game] = key; edCatAsked_[game] = false; edCat_[game] = Json(); edCheckMissing_ = false; }
        if (!edCatAsked_[game] || (edCat_[game].kind == Json::Obj && !edCat_[game]["characters_ok"].Truthy() && ImGui::GetTime() - edCatAt_[game] > 30)) {
            edCatAsked_[game] = true;
            edCatAt_[game] = ImGui::GetTime();
            server_->Call("unit-catalog", HostArgs(), [this, game, key](bool ok, const Json& a, const std::string&) {
                const Json& c = a["catalog"];
                if (ok && edCatFor_[game] == key && c["types"].kind == Json::Arr && c["skills"].kind == Json::Arr) edCat_[game] = c;
            });
        }
        if (edCat_[game].kind == Json::Obj) return edCat_[game];
    }
    EditorArt(game);                                             // (edArtDisc_: the disc the pictures come from)
    return doll::BuiltinCatalogue(game, RegionOf(edArtDisc_[game]));
}

// ---- the disc's pictures -------------------------------------------------------------------------------------------------
const dollart::Art& App::EditorArt(int game) {
    const unsigned gen = assets::Get().Gen();
    if (gen != edArtGen_) {
        edArtGen_ = gen;
        for (auto& kv : edTex_) if (kv.second.tex && gui::FreeTexture) gui::FreeTexture(kv.second.tex);
        edTex_.clear();
        for (int g = 0; g < GAME_COUNT; ++g) {
            const assets::GameAssets a = assets::Get().Assets(g);
            edArt_[g] = dollart::Art();
            edArtDisc_[g] = a.discId;
            if (!a.folder.empty()) dollart::Load(a.folder, edArt_[g]);
        }
    }
    static const dollart::Art none;
    return cfg.discArt ? edArt_[game] : none;
}

const ArtTex* App::EditorTex(const std::string& file) {
    if (file.empty() || !gui::MakeTexture) return nullptr;
    auto it = edTex_.find(file);
    if (it == edTex_.end()) {
        ArtTex t;
        assets::Rgba img;
        if (assets::ReadPng(file, img) && !img.Empty()) t = ArtTex{gui::MakeTexture(img.px.data(), img.w, img.h), (float)img.w, (float)img.h};
        it = edTex_.insert({file, t}).first;
    }
    return it->second.tex ? &it->second : nullptr;
}

// the portrait of a type. From 0x2E up a type is another character on each region's disc: when the catalogue is of another
// region than the disc on this PC, the same character is looked for there under its own number (its name; none: no portrait)
const ArtTex* App::EditorFace(int game, const Json& cat, int type) {
    const dollart::Art& art = EditorArt(game);
    const std::string mine = RegionOf(edArtDisc_[game]), theirs = cat["region"].Text();
    if (!theirs.empty() && !mine.empty() && theirs != mine) {
        // the same id where this PC's disc shows the same character, else the character's own id there
        const Json* te = doll::TypeEntry(cat, type);
        for (const Json& c : cat["characters"].a) if (!te && c["type"].Int(-1) == type) te = &c;
        if (!te) return nullptr;
        if ((*te)["seen"][mine.c_str()]["state"].Text() != "same") {
            const std::string name = (*te)["name"].Text();
            type = -1;
            const Json& own = doll::BuiltinCatalogue(game, mine);
            for (const char* list : {"types", "characters"})
                for (const Json& t : own[list].a) if (type < 0 && !name.empty() && t["name"].Text() == name) type = t["type"].Int(-1);
            if (type < 0) return nullptr;
        }
    }
    return EditorTex(dollart::FaceFile(art, type));
}

const ArtTex* App::EditorGear(int game, int code) {
    const int l = CurLang();
    return EditorTex(dollart::GearFile(EditorArt(game), code, l == L_FR ? 1 : l == L_DE ? 2 : l == L_IT ? 3 : l == L_ES ? 4 : 0));
}

// the places when no disc gives them: the same grid, in the games' 480 x 272 pixels (measured, the project's notes)
static const dollart::Layout& PlainLayout() {
    static dollart::Layout l;
    if (!l.ok) {
        l.portrait = {8, 8, 140, 95}; l.info = {152, 72, 267, 15};
        l.name = {8, 108, 139, 15}; l.life = {152, 108, 55, 15}; l.stamina = {208, 108, 55, 15}; l.sense = {264, 108, 27, 15};
        for (int i = 0; i < 11; ++i) { l.skills.push_back({292.0f + 16 * i, 108, 16, 16}); l.skillTex.push_back(0); }
        l.rowY = 124; l.rowH = 16;
        const float sx[4] = {160, 320, 160, 0}, sy[4] = {0, 64, 128, 64};
        for (int s = 0; s < 4; ++s) {
            l.slot[s] = {sx[s], sy[s], 160, 144};
            l.slotPic[s][0] = {sx[s], sy[s] + 20, 160, 104}; l.slotPic[s][1] = {sx[s], sy[s] + 2, 160, 140}; l.slotPic[s][2] = {sx[s] - 16, sy[s] - 16, 192, 176};
        }
        l.ok = true;
    }
    return l;
}

namespace {
// a game screen's pixels on the page
struct Screen {
    ImVec2 o; float k;
    ImVec2 At(float x, float y) const { return ImVec2(std::floor(o.x + x * k), std::floor(o.y + y * k)); }
    ImVec2 A(const dollart::Rect& r) const { return At(r.x, r.y); }
    ImVec2 B(const dollart::Rect& r) const { return At(r.x + r.w, r.y + r.h); }
};
}

static ImFont* CellFont(float h) { return F.row->FontSize <= h ? F.row : F.body->FontSize <= h ? F.body : F.small; }

static void CellText(ImDrawList* dl, ImVec2 a, ImVec2 b, const char* text, ImU32 col, bool left = false) {
    ImFont* f = CellFont(b.y - a.y - 2 * S);
    const float room = b.x - a.x - (left ? 14 : 6) * S, w = FitWidth(f, text, room, 0);
    FitText(dl, f, ImVec2(left ? a.x + 7 * S : std::floor((a.x + b.x - w) * 0.5f), std::floor((a.y + b.y - f->FontSize) * 0.5f)), room, col, text, 0);
}

// the program's own plain figure, where the disc has no portrait to show
static void PlainFigure(ImDrawList* dl, ImVec2 a, ImVec2 b) {
    const float w = b.x - a.x, h = b.y - a.y, cx = a.x + w * 0.5f, r = std::min(w, h) * 0.17f;
    const ImU32 ink = C(0xB8B8B0, 0x78);
    dl->PushClipRect(a, b, true);
    dl->AddCircleFilled(ImVec2(cx, a.y + h * 0.36f), r, ink);
    dl->AddRectFilled(ImVec2(cx - r * 2.1f, a.y + h * 0.62f), ImVec2(cx + r * 2.1f, b.y + r), ink, r);
    dl->PopClipRect();
}

// a picture in a cell, its proportions kept
static void PictureIn(ImDrawList* dl, const ArtTex* t, ImVec2 a, ImVec2 b, ImU32 tint) {
    if (!t || t->w <= 0 || t->h <= 0) return;
    const float k = std::min((b.x - a.x) / t->w, (b.y - a.y) / t->h), w = t->w * k, h = t->h * k;
    const ImVec2 p(std::floor((a.x + b.x - w) * 0.5f), std::floor((a.y + b.y - h) * 0.5f));
    dl->AddImage(t->tex, p, ImVec2(p.x + w, p.y + h), ImVec2(0, 0), ImVec2(1, 1), tint);
}

static std::string SkillName(const std::string& id) {
    const std::string k = "sk_" + id;
    return HasKey(k.c_str()) ? T(k.c_str()) : id;
}

// the help at a grade; on MPO+ what S3 does in a weapon's skill, handgun to trap (the project's notes: damage x (1 + his kills / 20))
static std::string GradeHelp(const std::string& skill, const char* key, bool plus) {
    std::string h = T(key);
    if (plus && skill != "equipment" && skill != "medicine") h += std::string("  ") + T("h_ed_grade_s3");
    return h;
}

// what the grade in a skill changes online, on MPO+ (tools/units/grades.tsv); the last sentence: S3 (GradeHelp above says it as well)
static void GradeLine(const std::string& skill) {
    const bool gun = skill == "handgun" || skill == "smg" || skill == "assault_rifle" || skill == "sniper_rifle";
    const std::string key = gun ? "gk_gun" : "gk_" + skill;
    const bool own = HasKey(key.c_str()), s3 = skill != "equipment" && skill != "medicine";        // (a trap's grade: nothing but S3's)
    std::string line = std::string(T("l_grade_online")) + (own || !s3 ? std::string(" ") + T(own ? key.c_str() : "pk_none") : std::string());
    if (s3) line += std::string(own ? "  " : " ") + T("h_ed_grade_s3");
    Para(line, kInfoInk);
}

// what each of a soldier's fixed skills does, a line each
static void PerkLines(const Json& perks, int game) {
    for (const Json& x : perks.a)
        if (const std::string help = PerkHelp(x.Text(), game); !help.empty()) Para(PerkName(x.Text()) + ": " + help, kInfoInk);
}

static void Reason(const std::vector<doll::Problem>& probs, const std::string& path, const Json& cat) {
    for (const doll::Problem& p : probs) if (p.path == path) { Para(doll::ProblemText(p, cat), kErrInk); return; }
}

static bool Refused(const std::vector<doll::Problem>& probs, const std::string& path) {
    for (const doll::Problem& p : probs) if (p.path == path) return true;
    return false;
}

static int Next(const std::vector<int>& choice, int have, int d) {       // the next value of a list, round
    if (choice.empty()) return have;
    const auto it = std::find(choice.begin(), choice.end(), have);
    const int n = (int)choice.size(), k = it == choice.end() ? 0 : (int)(it - choice.begin()) + d;
    return choice[(size_t)((k % n + n) % n)];
}

// which rooms take one of the game's own characters, with the setting as CREATE GAME names it
static std::string UniqueRule() { return std::string(T("h_ed_unique")) + "  (" + TF("v_pair", T("sl_unique"), T("sv_unique_1")) + ")"; }

static std::string TypeName(const Json& cat, int type) {
    const Json* te = doll::TypeEntry(cat, type);
    char n[16];
    snprintf(n, sizeof n, "0x%02X", type);
    return te && !(*te)["name"].Text().empty() ? doll::CharacterName((*te)["name"].Text()) : TF("v_ed_type", n);
}

// ---- the unit screen -----------------------------------------------------------------------------------------------------------
// the games' unit list: the selected soldier's portrait, the doll's name and its soldiers, a row a soldier; a click on a row
// takes the soldier, on a skill that skill too (again: one grade up, right click: one down)
void App::EditorUnitScreen(Json& p, int game, const Json& cat, const std::vector<doll::Problem>& probs) {
    const bool plus = game == GAME_PLUS;
    const dollart::Art& art = EditorArt(game);
    const dollart::Layout& l = art.lay.ok ? art.lay : PlainLayout();
    Json& sol = p.o["unit"].o["soldiers"];
    const int n = (int)sol.Size(), most = std::min(4, cat["soldiers"]["max"].Int(4)), rows = plus ? std::max(most, n) : std::max(n, 1);
    const float avail = ImGui::GetContentRegionAvail().x;
    const Screen s{ImGui::GetCursorScreenPos(), avail / 480};
    const float height = (l.rowY + l.rowH * rows + 8) * s.k;
    const ImVec2 end(s.o.x + avail, s.o.y + height);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    dl->PushClipRect(s.o, end, true);
    if (const ArtTex* bg = EditorTex(dollart::MarkFile(art, art.background))) {
        dl->AddImage(bg->tex, s.o, end, ImVec2(0, 0), ImVec2(1, std::min(1.0f, height / s.k / 272)));
        dl->AddRectFilled(s.o, end, C(0x000000, 0x60));
    } else {
        const ImU32 a = plus ? C(0x5C5140) : C(0x4A1A12), b = plus ? C(0x2E281E) : C(0x1C0806);
        dl->AddRectFilledMultiColor(s.o, end, a, a, b, b);
        for (int i = 0; i < 5; ++i) Cross(dl, ImVec2(s.o.x + avail * (0.12f + 0.2f * i), s.o.y + height * (i % 2 ? 0.7f : 0.25f)), 22 * S, C(0x000000, 0x28));
    }
    const int type = sol[(size_t)edSoldier_]["type"].Int(-1);
    const Json& uq = sol[(size_t)edSoldier_]["unique"];
    const Json* own = uq.kind == Json::Num ? doll::CharacterEntry(cat, uq.Int()) : nullptr;
    const std::string who = Upper(own ? doll::CharacterName((*own)["name"].Text()) : TypeName(cat, type));
    // the portrait: a click opens the characters
    ImVec2 a = s.A(l.portrait), b = s.B(l.portrait);
    dl->AddRectFilled(a, b, C(0x000000, 0x90));
    if (const ArtTex* f = EditorFace(game, cat, type)) dl->AddImage(f->tex, a, b, ImVec2(0, 0), ImVec2(1, std::min(1.0f, l.portrait.h / f->h)));
    else PlainFigure(dl, a, b);
    ImGui::SetCursorScreenPos(a);
    if (ImGui::InvisibleButton("edface", ImVec2(b.x - a.x, b.y - a.y))) { edPick_ = edPick_ == 1 ? 0 : 1; CursorSound(); }
    if (ImGui::IsItemHovered()) { Brackets(dl, a, b, Pal().frame, 12 * S, 2 * S); SetHelp(who, T("h_ed_face")); }
    // the doll's name and the character's, then the line "unit, soldiers / most"
    const ImVec2 t0(s.At(l.info.x, 0).x, s.At(0, l.portrait.y).y);
    FitText(dl, F.title, t0, avail * 0.6f, kWhite, p["name"].Text().c_str(), 0);
    FitText(dl, F.body, ImVec2(t0.x, t0.y + F.title->FontSize + 4 * S), avail * 0.6f, C(0xE8E4D8), who.c_str(), 0);
    const float right = l.skills[10].x + 15;
    a = s.A(l.info);
    b = ImVec2(s.At(right, 0).x, s.B(l.info).y);
    dl->AddRectFilled(a, b, kCell);
    CellText(dl, a, ImVec2(b.x - 52 * s.k, b.y), T("l_ed_unit"), kWhite, true);
    CellText(dl, ImVec2(b.x - 52 * s.k, a.y), b, (std::to_string(n) + "/" + std::to_string(most)).c_str(), kWhite);
    // the header (the games' SNS column: a doll's profile has no sense, its place stays empty)
    const ImU32 head = C(0xF4F4F4), ink = C(0x101010);
    const std::pair<const dollart::Rect*, const char*> hs[3] = {{&l.name, T("c_name")}, {&l.life, T("c_life")}, {&l.stamina, T("c_ed_stamina")}};
    for (const auto& h : hs) { a = s.A(*h.first); b = s.B(*h.first); dl->AddRectFilled(a, b, head); CellText(dl, a, b, h.second, ink); }
    const Json& skills = cat["skills"];
    const int ns = std::min(11, (int)skills.Size());
    for (int i = 0; i < ns; ++i) {
        a = s.At(l.skills[(size_t)i].x, l.name.y); b = s.At(l.skills[(size_t)i].x + 15, l.name.y + l.name.h);
        dl->AddRectFilled(a, b, head);
        if (const ArtTex* m = EditorTex(dollart::MarkFile(art, l.skillTex[(size_t)i]))) PictureIn(dl, m, a, b, ink);
        else CellText(dl, a, b, std::to_string(i + 1).c_str(), ink);
        if (ImGui::IsMouseHoveringRect(a, b)) SetHelp(SkillName(skills[(size_t)i].Text()), GradeHelp(skills[(size_t)i].Text(), plus ? "h_ed_grade" : "h_ed_fixed", plus));
    }
    // the rows
    bool changed = false;
    for (int r = 0; r < rows; ++r) {
        const float y = l.rowY + l.rowH * r, h = l.rowH - 1;
        const ImVec2 na = s.At(l.name.x, y), nb = s.At(l.name.x + l.name.w, y + h);
        const std::string sp = "unit.soldiers[" + std::to_string(r) + "]";
        const bool open = r >= n, sel = r == edSoldier_ && !open;
        const ImU32 bg = sel ? kSelRed : kCell;
        auto cell = [&](const char* id, ImVec2 ca, ImVec2 cb) {
            ImGui::SetCursorScreenPos(ca);
            ImGui::PushID(r);
            const bool click = ImGui::InvisibleButton(id, ImVec2(cb.x - ca.x, cb.y - ca.y));
            ImGui::PopID();
            dl->AddRectFilled(ca, cb, ImGui::IsItemHovered() && !sel ? Mix(kCell, kSelRed, 0.45f) : bg);
            return click;
        };
        if (open) {                                    // (OPEN): another soldier
            const bool click = cell("open", na, s.At(right, y + h));
            if (ImGui::IsItemHovered()) SetHelp(T("v_ed_open"), T("h_ed_add_soldier"));
            CellText(dl, na, nb, T("v_ed_open"), C(0xD8D4C8), true);
            if (click) { sol.Push(doll::NewSoldier(game, cat, sol)); edSoldier_ = (int)sol.Size() - 1; edPick_ = 0; edSlot_ = -1; CursorSound(); changed = true; break; }
            continue;
        }
        Json& so = sol.a[(size_t)r];
        auto take = [&] { if (edSoldier_ != r) { edSoldier_ = r; edSlot_ = -1; edPick_ = 0; CursorSound(); } };
        if (cell("name", na, nb)) take();
        if (ImGui::IsItemHovered()) SetHelp(TF("l_ed_soldier", r + 1), T("h_ed_soldier_row"));
        CellText(dl, na, nb, so["name"].Text().c_str(), Refused(probs, sp + ".name") || Refused(probs, sp + ".type") ? kBad : kWhite, true);
        if (doll::FirstAt(probs, sp)) dl->AddRectFilled(na, ImVec2(na.x + 3 * S, nb.y), kBad);
        const ImVec2 la = s.At(l.life.x, y), lb = s.At(l.life.x + l.life.w, y + h), ta = s.At(l.stamina.x, y), tb = s.At(l.stamina.x + l.stamina.w, y + h);
        if (cell("life", la, lb)) take();
        const doll::Values val = doll::ValuesOf(game, cat, so);                    // (the game's fixed ones on MPO and for its own characters)
        const bool ownOpen = plus && doll::OwnOpen(cat, so);                       // ... until the owner changes one (A57)
        const std::string life = std::to_string(val.life);
        CellText(dl, la, lb, val.known ? (life + "/" + life).c_str() : "-", Refused(probs, sp + ".life") ? kBad : kWhite);
        if (cell("st", ta, tb)) take();
        const std::string st = std::to_string(val.stamina / 100);                  // as the game shows it: the record's value / 100
        CellText(dl, ta, tb, val.known && val.stamina >= 0 ? (st + "/" + st).c_str() : "-", Refused(probs, sp + ".stamina") ? kBad : kWhite);
        for (int i = 0; i < ns; ++i) {
            const std::string sk = skills[(size_t)i].Text();
            const ImVec2 ga = s.At(l.skills[(size_t)i].x, y), gb = s.At(l.skills[(size_t)i].x + 15, y + h);
            const std::string g = val.grades[sk.c_str()].Text();
            const bool click = cell(("g" + std::to_string(i)).c_str(), ga, gb), down = ImGui::IsItemClicked(ImGuiMouseButton_Right);
            if (ImGui::IsItemHovered()) SetHelp(SkillName(sk), GradeHelp(sk, !val.fixed || ownOpen ? "h_ed_grade" : so["unique"].kind == Json::Num ? "h_ed_fixed_character" : "h_ed_fixed", plus));
            if (click || down) {
                if ((!val.fixed || ownOpen) && sel && edSkill_ == i) {     // the skill already taken: its grade changes
                    if (val.fixed) { doll::OwnValues(cat, so); so.Set("edited", true); }      // (his other values stay the game's)
                    const int top = doll::GradeTopFor(cat, so, sk), gi = doll::GradeIndex(cat, g);
                    so.o["grades"].Set(sk, cat["grades"][(size_t)(down ? (gi <= 0 ? top : gi - 1) : gi >= top ? 0 : gi + 1)].Text());
                    changed = true;
                    edWantOf_.clear();
                    CursorSound();
                } else take();
                edSkill_ = i;
            }
            CellText(dl, ga, gb, g.empty() ? "-" : g.c_str(), Refused(probs, sp + ".grades." + sk) ? kBad : kWhite);
            if ((!val.fixed || ownOpen) && sel && edSkill_ == i) dl->AddRect(ga, gb, kWhite, 0, 0, 2 * S);
        }
    }
    dl->PopClipRect();
    ImGui::SetCursorScreenPos(ImVec2(s.o.x, end.y + 6 * S));
    ImGui::Dummy(ImVec2(avail, 1));
    if (changed) EditorChanged();
}

// soldier i becomes that recruit; on MPO+ its values come down to what that character may have, and are the owner's again
// with the next character that may have them
void App::EditorRecruit(Json& sol, size_t i, int type, const Json& cat, int game) {
    static const char* const kKeys[] = {"life", "stamina", "grades", "perks"};
    Json& s = sol.a[i];
    const std::string key = std::to_string(edSel_) + "/" + std::to_string(i);
    if (edWantOf_ != key) { edWantOf_ = key; edWant_ = Json::Object(); for (const char* k : kKeys) edWant_.Set(k, s[k]); }
    doll::SetRecruit(cat, sol, i, type);
    if (game != GAME_PLUS) return;
    for (const char* k : kKeys) if (edWant_[k].kind != Json::Null) s.Set(k, edWant_[k]);
    if (doll::FitToCharacter(cat, s)) Toast(T("ok_ed_lowered"));
}

// the characters (a click on the portrait): every type the catalogue offers, its portrait and name; MPO+: each once in a unit
void App::EditorCharacters(Json& sol, int game, const Json& cat) {
    const bool plus = game == GAME_PLUS;
    const float avail = ImGui::GetContentRegionAvail().x, gap = 6 * S;
    const int cols = std::max(3, (int)((avail + gap) / (128 * S)));
    const float cw = std::floor((avail - gap * (cols - 1)) / cols), ph = std::floor(cw * 95 / 140), ch = ph + F.small->FontSize + 8 * S;
    // the groups, each with its count: all, the recruits that are the same on every disc, this region's own, the game's own
    // characters (Gene, Raiden ...: rooms admit them or not)
    std::vector<const Json*> group[4];
    for (const Json& t : cat["types"].a) {
        bool same = true;
        for (const auto& kv : t["seen"].o) same = same && kv.second["state"].Text() == "same";
        group[same ? 1 : 2].push_back(&t);
    }
    for (const Json& t : cat["characters"].a) group[3].push_back(&t);
    for (int g : {1, 3, 2}) group[0].insert(group[0].end(), group[g].begin(), group[g].end());
    if (group[std::clamp(edGroup_, 0, 3)].empty()) edGroup_ = 0;
    static const char* const kGroups[4] = {"v_ed_group_all", "v_ed_group_common", "v_ed_group_region", "v_ed_group_unique"};
    int shownGroups = 0, at = 0;
    for (const auto& g : group) shownGroups += !g.empty();
    const float tabW = std::floor((avail - (shownGroups - 1) * 4 * S) / std::max(1, shownGroups));      // (tabs, as CREATE GAME's)
    for (int g = 0; g < 4 && shownGroups > 1; ++g) {
        if (group[g].empty()) continue;
        if (at++) ImGui::SameLine(0, 4 * S);
        const std::string label = TF(kGroups[g], (int)group[g].size());
        const ImVec2 a = ImGui::GetCursorScreenPos();
        ImGui::PushID(1000 + g);
        const bool click = ImGui::InvisibleButton("edgroup", ImVec2(tabW, 30 * S)), hov = ImGui::IsItemHovered();
        ImGui::PopID();
        ImDrawList* tl = ImGui::GetWindowDrawList();
        tl->AddRectFilled(a, ImVec2(a.x + tabW, a.y + 30 * S), edGroup_ == g ? kCursor : hov ? C(0x7A7A7A) : kStrip);
        const float tw = FitWidth(F.small, label.c_str(), tabW - 8 * S, RowSpacing());
        FitText(tl, F.small, ImVec2(std::floor(a.x + (tabW - tw) * 0.5f), a.y + (30 * S - F.small->FontSize) * 0.5f), tabW - 8 * S, kWhite, label.c_str(), RowSpacing());
        if (hov) SetHelp(label, T("h_ed_group"));
        if (click && edGroup_ != g) { edGroup_ = g; TabSound(); }
    }
    Gap(4);
    const ImVec2 o = ImGui::GetCursorScreenPos();
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const bool once = plus && !doll::DoublesOk(cat);             // (an older server: each recruit once in a unit)
    int k = 0, picked = -1;
    // first the characters a doll can be, then those the game of another region's players does not know (shown, refused)
    std::vector<const Json*> list;
    for (int pass = 0; pass < 2; ++pass)
        for (const Json* t : group[edGroup_]) if (doll::CrashRegions(cat, *t).empty() == (pass == 0)) list.push_back(t);
    const bool read = !cat.Has("characters_ok") || cat["characters_ok"].Truthy();   // (a server reads their values from its disc)
    const Json* pickedChar = nullptr;
    for (const Json* tp : list) {
        const Json& t = *tp;
        const int type = t["type"].Int(-1);
        bool used = false;
        for (size_t j = 0; j < sol.Size(); ++j) used = used || (once && (int)j != edSoldier_ && sol[j]["type"].Int(-2) == type);
        const std::vector<std::string> crashes = doll::CrashRegions(cat, t);
        const bool character = t["unique"].Truthy(), missing = character && !read;
        if (character) for (size_t j = 0; j < sol.Size(); ++j) used = used || ((int)j != edSoldier_ && sol[j]["unique"].Int(-2) == t["id"].Int(-1));
        const Json& me = sol[(size_t)edSoldier_];
        const bool crash = !crashes.empty(), off = used || crash || missing, cur = me["type"].Int(-1) == type && (me["unique"].kind == Json::Num) == character;
        const ImVec2 a(o.x + (k % cols) * (cw + gap), o.y + (k / cols) * (ch + gap)), b(a.x + cw, a.y + ch);
        ++k;
        if (!ImGui::IsRectVisible(a, b)) continue;                  // (98 and more characters: only the pictures on screen are read)
        ImGui::SetCursorScreenPos(a);
        ImGui::PushID(type);
        const bool click = ImGui::InvisibleButton("ch", ImVec2(cw, ch));
        ImGui::PopID();
        const bool hov = ImGui::IsItemHovered();
        dl->AddRectFilled(a, b, cur ? kSelRed : hov && !off ? C(0x6A6A62) : C(0x34342E));
        const ImVec2 pb(b.x, a.y + ph);
        if (const ArtTex* f = EditorFace(game, cat, type)) dl->AddImage(f->tex, a, pb, ImVec2(0, 0), ImVec2(1, std::min(1.0f, 95.0f / f->h)), off ? C(0xFFFFFF, 0x50) : kWhite);
        else PlainFigure(dl, a, pb);
        const std::string name = character ? doll::CharacterName(t["name"].Text()) : TypeName(cat, type);
        // a long name keeps what tells it apart ("OCELOT UNIT FEMALE A", "SOLDAT DE L'UNIT... A"); the help below has it whole
        std::string card = Upper(name);
        const auto wide = [&] { return SpacedWidth(F.small, F.small->FontSize, card.c_str(), 0) > cw - 6 * S; };
        if (wide()) if (const size_t at = card.find(" SOLDIER"); at != std::string::npos) card.erase(at, 8);
        if (wide()) if (const size_t at = card.find(" /"); at != std::string::npos) card.erase(at);
        if (wide() && card.size() > 2 && card[card.size() - 2] == ' ') {
            const std::string letter = card.substr(card.size() - 2);
            std::string head = card.substr(0, card.size() - 2);
            do {
                do head.pop_back(); while (!head.empty() && ((unsigned char)head.back() & 0xC0) == 0x80);      // (a whole letter)
                if (!head.empty() && (unsigned char)head.back() >= 0xC0) head.pop_back();
                card = head + "..." + letter;
            } while (!head.empty() && wide());
        }
        const float tw = FitWidth(F.small, card.c_str(), cw - 6 * S, 0);
        FitText(dl, F.small, ImVec2(std::floor((a.x + b.x - tw) * 0.5f), a.y + ph + 3 * S), cw - 6 * S, off ? C(0x9A9A92) : kWhite, card.c_str(), 0);
        // the regions whose players see another character, or that refuse it
        std::string regions;
        if (crash) for (const std::string& r : crashes) regions += (regions.empty() ? "" : " ") + r;
        else for (const auto& kv : t["seen"].o) if (kv.second["state"].Text() == "other") regions += (regions.empty() ? "" : " ") + kv.first;
        if (!regions.empty() || character) {
            const std::string mark = regions.empty() ? std::string(T("v_ed_unique")) : (character ? T("v_ed_unique") + std::string("  ") : std::string()) + TF(crash ? "v_ed_refused_in" : "v_ed_other_in", regions.c_str());
            const float mw = FitWidth(F.small, mark.c_str(), cw - 10 * S, 0);
            dl->AddRectFilled(ImVec2(a.x, a.y), ImVec2(a.x + mw + 10 * S, a.y + F.small->FontSize + 4 * S), C(0x000000, 0xA0));
            FitText(dl, F.small, ImVec2(a.x + 5 * S, a.y + 2 * S), cw - 10 * S, crash ? kBad : C(0xD8E8C8), mark.c_str(), 0);
        }
        // the character already in the unit: how many times
        int here = 0;
        for (const Json& x : sol.a) here += x["type"].Int(-2) == type && (x["unique"].kind == Json::Num) == character;
        if (here > 1 || (here == 1 && !cur)) {
            const std::string n = "x" + std::to_string(here);
            const float nw = FitWidth(F.body, n.c_str(), cw * 0.3f, 0);
            dl->AddRectFilled(ImVec2(b.x - nw - 12 * S, pb.y - F.body->FontSize - 6 * S), pb, kSelRed);
            FitText(dl, F.body, ImVec2(b.x - nw - 6 * S, pb.y - F.body->FontSize - 3 * S), cw * 0.3f, kWhite, n.c_str(), 0);
        }
        if (hov || (click && off)) {
            std::string note = used ? T(character ? "dp_character_twice" : "p_ed_type_used") : missing ? T("dp_characters_missing") : character ? UniqueRule() : "";
            if (crash) { std::string r; for (const std::string& x : crashes) r += (r.empty() ? "" : "/") + x; note = TF("dp_type_crashes_region", r.c_str()); }
            if (click && off) { ErrorSound(); Toast(name + ": " + note, true); }
            for (const auto& kv : t["seen"].o)
                if (!crash && kv.second["state"].Text() == "other") note += (note.empty() ? "" : "  ") + TF("dp_type_other_character", kv.first.c_str(), kv.second["name"].Text().empty() ? "?" : doll::CharacterName(kv.second["name"].Text()).c_str());
            SetHelp(name, note.empty() ? T("h_ed_pick_face") : note);
        }
        if (click && !off) { picked = type; pickedChar = character ? &t : nullptr; }
    }
    const int lines = (k + cols - 1) / cols;
    ImGui::SetCursorScreenPos(ImVec2(o.x, o.y + lines * (ch + gap)));
    ImGui::Dummy(ImVec2(avail, 1));
    if (picked >= 0) {
        if (pickedChar) doll::SetCharacter(sol, (size_t)edSoldier_, *pickedChar);
        else EditorRecruit(sol, (size_t)edSoldier_, picked, cat, game);
        edSoldierNameOf_.clear();
        edPick_ = 0; CursorSound(); EditorChanged(); }
}

// ---- the equipment ------------------------------------------------------------------------------------------------------------------
// the games' equipment cross (the four slots: up, right, down, left) and, beside it, the list for the slot taken
void App::EditorEquipment(Json& s, int si, int game, const Json& cat, const std::vector<doll::Problem>& probs) {
    const std::string sp = "unit.soldiers[" + std::to_string(si) + "]";
    const dollart::Art& art = EditorArt(game);
    const dollart::Layout& l = art.lay.ok ? art.lay : PlainLayout();
    Json& eq = s.o["equipment"];
    if (eq.kind != Json::Arr) eq = Json::Array();
    while (eq.Size() < (size_t)doll::kSlots) eq.Push(Json::Of(0));
    const float avail = ImGui::GetContentRegionAvail().x, listW = std::floor(avail * 0.32f), crossW = avail - listW - 8 * S;
    const Screen c{ImGui::GetCursorScreenPos(), crossW / 480};
    const ImVec2 end = c.At(480, 272), la(c.o.x + crossW + 8 * S, c.o.y);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    dl->AddRectFilledMultiColor(c.o, end, C(0x2A2C26), C(0x2A2C26), C(0x10110E), C(0x10110E));
    const int own = doll::OwnWeapon(cat, s);            // the weapon that stays with one of the game's own characters
    int shown = -1;                                     // the list's entry under the pointer: drawn in the slot
    bool changed = false;
    // the list of the slot taken: empty, then the weapons and items by the room's WEAPON / ITEM LIMITS rows
    ImGui::SetCursorScreenPos(la);
    ImGui::PushStyleColor(ImGuiCol_ChildBg, C(0x24261F));
    ImGui::BeginChild("##edlist", ImVec2(listW, end.y - c.o.y), ImGuiChildFlags_None);
    ImDrawList* cl = ImGui::GetWindowDrawList();
    if (edSlot_ < 0) Wrapped(cl, F.body, ImVec2(la.x + 10 * S, la.y + 10 * S), listW - 20 * S, C(0xD8D4C8), T("p_ed_pick_slot"));
    else {
        std::vector<int> all = doll::EquipChoices(cat);
        if (own && std::find(all.begin(), all.end(), own) == all.end()) all.insert(all.begin() + 1, own);
        const float rh = std::floor(24 * S), rw = ImGui::GetContentRegionAvail().x;
        std::string cls;
        for (size_t i = 0; i < all.size(); ++i) {
            const int w = all[i];
            const Json* we = w ? doll::WeaponEntry(cat, w) : nullptr;
            const std::string wc = we ? (*we)["class"].Text() : "";
            if (we && wc != cls) {
                cls = wc;
                const ImVec2 h = ImGui::GetCursorScreenPos();
                cl->AddRectFilled(h, ImVec2(h.x + rw, h.y + rh - 1 * S), C(0xF4F4F4));
                CellText(cl, h, ImVec2(h.x + rw, h.y + rh - 1 * S), doll::ClassName(wc).c_str(), C(0x101010), true);
                ImGui::Dummy(ImVec2(rw, rh));
                ImGui::SetCursorScreenPos(ImVec2(h.x, h.y + rh));
            }
            bool used = false;
            for (int j = 0; j < doll::kSlots; ++j) used = used || (j != edSlot_ && w && w != own && eq[(size_t)j].Int(0) == w);
            const ImVec2 r = ImGui::GetCursorScreenPos(), rb(r.x + rw, r.y + rh - 1 * S);
            ImGui::PushID((int)i);
            const bool click = ImGui::InvisibleButton("w", ImVec2(rw, rh)), hov = ImGui::IsItemHovered(), cur = eq[(size_t)edSlot_].Int(0) == w;
            ImGui::PopID();
            ImGui::SetCursorScreenPos(ImVec2(r.x, r.y + rh));
            const std::string name = w ? doll::EquipName(cat, w) : std::string(T("v_ed_none"));
            cl->AddRectFilled(r, rb, cur ? kSelRed : hov && !used ? Mix(C(0x34362E), kSelRed, 0.45f) : C(0x34362E));
            CellText(cl, r, rb, name.c_str(), used ? C(0x8A8A82) : kWhite, true);
            if (hov) { if (!used) shown = w; SetHelp(name, T(used ? "dp_equipment_twice" : w && w == own ? "p_ed_own_weapon" : w & doll::kItemFlag ? "p_ed_items" : "h_ed_slot")); }
            if (click && !used && !cur) {
                const int here = eq[(size_t)edSlot_].Int(0);
                if (own && here == own) { ErrorSound(); Toast(T("p_ed_own_weapon"), true); }   // (it moves when it is taken for another place)
                else {
                    if (w && w == own) for (int j = 0; j < doll::kSlots; ++j) if (eq[(size_t)j].Int(0) == own) eq.a[(size_t)j] = Json::Of(here);
                    eq.a[(size_t)edSlot_] = Json::Of(w);
                    CursorSound();
                    changed = true;
                }
            }
        }
        ImGui::Dummy(ImVec2(1, 1));
    }
    ImGui::EndChild();
    ImGui::PopStyleColor();
    // the cross
    dl->PushClipRect(c.o, end, true);
    for (int k = 0; k < doll::kSlots; ++k) {
        const ImVec2 a = c.A(l.slot[k]), b = c.B(l.slot[k]);
        ImGui::SetCursorScreenPos(a);
        ImGui::PushID(k);
        if (ImGui::InvisibleButton("slot", ImVec2(b.x - a.x, b.y - a.y))) { edSlot_ = edSlot_ == k ? -1 : k; CursorSound(); }
        ImGui::PopID();
        const bool hov = ImGui::IsItemHovered(), sel = edSlot_ == k;
        const int have = sel && shown >= 0 ? shown : eq[(size_t)k].Int(0);
        dl->AddRectFilled(ImVec2(a.x + 2 * S, a.y + 2 * S), ImVec2(b.x - 2 * S, b.y - 2 * S), sel ? Alpha(kSelRed, 0.55f) : hov ? C(0xFFFFFF, 0x30) : kPlate);
        const std::string name = have ? doll::EquipName(cat, have) : std::string(T("v_ed_none"));
        const dollart::Gear* g = have ? dollart::GearOf(art, have) : nullptr;
        const ArtTex* pic = g ? EditorGear(game, have) : nullptr;
        if (pic) {
            // the layout's own place for the picture's size class. The games push the outer slots' pictures over the screen's
            // edge (8 pixels, the largest size 16): here the picture is made to fit its slot and moved into it, nothing is cut
            dollart::Rect r = l.slotPic[k][std::clamp(g->size, 0, 2)];
            const float fit = std::min(1.0f, std::min(l.slot[k].w / r.w, l.slot[k].h / r.h)), cx = l.slot[k].x + l.slot[k].w / 2, cy = l.slot[k].y + l.slot[k].h / 2;
            if (fit < 1) { r.w *= fit; r.h *= fit; r.x = cx - r.w / 2; r.y = cy - r.h / 2; }
            r.x = std::clamp(r.x, l.slot[k].x, l.slot[k].x + l.slot[k].w - r.w);
            r.y = std::clamp(r.y, l.slot[k].y, l.slot[k].y + l.slot[k].h - r.h);
            dl->AddImage(pic->tex, c.A(r), c.B(r));
        }
        else CellText(dl, ImVec2(a.x, (a.y + b.y) * 0.5f - 14 * S), ImVec2(b.x, (a.y + b.y) * 0.5f + 14 * S), name.c_str(), have ? kWhite : C(0x9A9A92));
        if (Refused(probs, sp + ".equipment[" + std::to_string(k) + "]")) dl->AddRect(a, b, kBad, 0, 0, 3 * S);
        if (sel) Brackets(dl, a, b, Pal().frame, 14 * S, 2 * S);
        if (hov) SetHelp(TF("l_ed_slot", k + 1) + "   " + name, T("h_ed_slot"));
    }
    dl->PopClipRect();
    ImGui::SetCursorScreenPos(ImVec2(c.o.x, end.y + 6 * S));
    ImGui::Dummy(ImVec2(avail, 1));
    for (int k = 0; k < doll::kSlots; ++k) Reason(probs, sp + ".equipment[" + std::to_string(k) + "]", cat);
    // items: what the game removes online is not in the catalogue (BUILD); the brain uses none yet
    bool item = false;
    for (int k = 0; k < doll::kSlots; ++k) item = item || (eq[(size_t)k].Int(0) & doll::kItemFlag);
    if (item) Para(T("p_ed_items"), kInfoInk);
    bool armed = false;
    for (int k = 0; k < doll::kSlots; ++k) { const int w = eq[(size_t)k].Int(0); armed = armed || (w && !(w & doll::kItemFlag)); }
    if (!armed) Para(T("p_ed_unarmed"), kWarnInk);
    Para(T("p_ed_medicine"));
    if (changed) EditorChanged();
}

// ---- the soldier's rows ------------------------------------------------------------------------------------------------------------
void App::EditorSoldier(int si, int game, const Json& cat, const std::vector<doll::Problem>& probs, Json& sol) {
    const std::string sp = "unit.soldiers[" + std::to_string(si) + "]";
    const bool plus = game == GAME_PLUS;
    Json& s = sol.a[(size_t)si];
    bool changed = false, byHand = false;
    SubTitle(TF("l_ed_soldier", si + 1).c_str());
    // the character: the catalogue's, MPO+ each once in the unit
    std::vector<int> types;
    for (const Json& t : cat["types"].a) {
        const int ty = t["type"].Int(-1);
        bool other = false;
        if (plus && !doll::DoublesOk(cat)) for (size_t j = 0; j < sol.Size(); ++j) other = other || ((int)j != si && sol[j]["type"].Int(-2) == ty);
        if (!other && !t["unique"].Truthy() && doll::CrashRegions(cat, t).empty()) types.push_back(ty);
    }
    const int cur = s["type"].Int(-1);
    const Json* own = s["unique"].kind == Json::Num ? doll::CharacterEntry(cat, s["unique"].Int()) : nullptr;
    const doll::Values val = doll::ValuesOf(game, cat, s);
    if (const int d = ValueRow("edtype", T("l_ed_type"), Upper(own ? doll::CharacterName((*own)["name"].Text()) : TypeName(cat, cur)).c_str(), T("l_ed_type"), T(plus ? "h_ed_type_plus" : "h_ed_type_mpo"), !types.empty())) {
        EditorRecruit(sol, (size_t)si, Next(types, cur, d), cat, game);
        edSoldierNameOf_.clear();
        changed = true;
    }
    Reason(probs, sp + ".type", cat);
    for (const doll::Problem& n : doll::Notes(edDolls_[(size_t)edSel_].profile, cat)) if (n.path == sp + ".type") Para(doll::ProblemText(n, cat), kInfoInk);
    if (Button("edfaces", T("b_ed_characters"), T("b_ed_characters"), T("h_ed_face"))) edPick_ = edPick_ == 1 ? 0 : 1;
    if (plus) {
        SameLineFit(ButtonWidth(T("b_ed_remove_soldier")));
        if (Button("edremsol", T("b_ed_remove_soldier"), T("b_ed_remove_soldier"), T("h_ed_remove_soldier"), (int)sol.Size() > std::max(1, cat["soldiers"]["min"].Int(1)), true)) {
            sol.a.erase(sol.a.begin() + si);
            edSoldier_ = std::max(0, si - 1);
            edSoldierNameOf_.clear();
            edPick_ = 0;
            EditorChanged();
            return;                                     // (s is gone)
        }
    }
    if (edPick_ == 1) { Gap(4); EditorCharacters(sol, game, cat); }
    // the name: the catalogue's letters, upper case, "BOT " first
    const std::string key = std::to_string(edSel_) + "/" + std::to_string(si);
    if (edSoldierNameOf_ != key) { edSoldierNameOf_ = key; snprintf(edSoldierName_, sizeof edSoldierName_, "%s", s["name"].Text().c_str()); }
    const int nmax = std::min((int)sizeof edSoldierName_ - 1, cat["names"]["soldier_max"].Int(15));
    if (own && (*own)["name_fixed"].Truthy()) ValueRow("edsname", T("l_ed_soldier_name"), edSoldierName_, T("l_ed_soldier_name"), T("h_ed_fixed_character"), false);
    else TextRow("edsname", T("l_ed_soldier_name"), edSoldierName_, (size_t)nmax + 1, T("l_ed_soldier_name"), TF("h_ed_soldier_name", nmax, cat["names"]["soldier_prefix"].Text().c_str()), false,
                 0.5f, ImGuiInputTextFlags_CharsUppercase);
    if (s["name"].Text() != edSoldierName_) { s.Set("name", std::string(edSoldierName_)); changed = true; }
    Reason(probs, sp + ".name", cat);
    const bool ownOpen = plus && doll::OwnOpen(cat, s);
    if (own && !ownOpen) {                              // his own values and skills: the game's, not to be changed (an older server)
        Para(UniqueRule(), kInfoInk);
        Para(T(val.known || !cat.Has("characters_ok") ? "h_ed_fixed_character" : "dp_characters_missing"), kInfoInk);
        std::string perks;
        for (const Json& x : val.perks.a) perks += (perks.empty() ? "" : ", ") + PerkName(x.Text());
        if (!perks.empty()) Para(perks);
        PerkLines(val.perks, game);
        if (!val.known && !cat.Has("characters_ok")) Para(T("p_ed_values_server"));
    } else if (!plus) {                                 // MPO: the most the game allows this character, and why no more
        std::string low;
        for (const Json& k : cat["skills"].a) {
            const std::string g = val.grades[k.Text().c_str()].Text();
            if (g != "S") low += (low.empty() ? "" : ", ") + SkillName(k.Text()) + " " + g;
        }
        Para(TF("p_ed_mpo_values", val.life, val.stamina >= 0 ? std::to_string(val.stamina / 100).c_str() : "-", low.empty() ? "S" : ("S (" + low + ")").c_str()), kInfoInk);
    } else {
        // one of the game's own: its values stand here until the owner changes one, then they are his ("edited")
        const bool gameOwn = ownOpen && !doll::Edited(s);
        const Json before = gameOwn ? s : Json();
        if (gameOwn) doll::OwnValues(cat, s);
        if (ownOpen) {
            Para(UniqueRule(), kInfoInk);
            Para(T(gameOwn ? "p_ed_own_open" : "p_ed_own_edited"), kInfoInk);
            if (!gameOwn && Button("edownreset", T("b_ed_own_reset"), T("b_ed_own_reset"), T("h_ed_own_reset"))) { s.o.erase("edited"); EditorChanged(); return; }
        }
        const int lmin = std::max(10, cat["life"]["min"].Int(1)), lmax = doll::LifeMax(cat, s), life = s["life"].Int(lmax);
        const bool highLife = cat["grade_max_high_life"].kind == Json::Str;       // (a server from before 23/12)
        if (const int d = ValueRow("edlife", T("l_ed_life"), std::to_string(life).c_str(), T("l_ed_life"), highLife ? TF("h_ed_life", lmax, cat["grade_max_high_life"].Text().c_str()) : TF("h_ed_life_free", lmax))) {
            s.Set("life", std::clamp((life / 10 + d) * 10, std::min(lmin, lmax), lmax));
            changed = byHand = true;
        }
        Reason(probs, sp + ".life", cat);
        const int smax = doll::StaminaMax(cat, s), st = s["stamina"].Int(smax / 2);
        if (const int d = ValueRow("edst", T("l_ed_stamina"), std::to_string(st / 100).c_str(), T("l_ed_stamina"), TF("h_ed_stamina", smax / 100))) {
            s.Set("stamina", std::clamp((st / 1000 + d) * 1000, std::min(1000, smax), smax));
            changed = byHand = true;
        }
        Reason(probs, sp + ".stamina", cat);
        Para(std::string(T("l_perk_online")) + " " + T("gk_stamina"), kInfoInk);
        // the skill taken on the unit screen and its grade
        const Json& skills = cat["skills"];
        const int ns = std::max(1, (int)skills.Size());
        edSkill_ = std::clamp(edSkill_, 0, ns - 1);
        if (const int d = ValueRow("edskill", T("l_ed_skill"), SkillName(skills[(size_t)edSkill_].Text()).c_str(), T("l_ed_skill"), GradeHelp(skills[(size_t)edSkill_].Text(), "h_ed_grade", true))) edSkill_ = (edSkill_ + d + ns) % ns;
        const std::string sk = skills[(size_t)edSkill_].Text(), g = s["grades"][sk.c_str()].Text();
        const int top = doll::GradeTopFor(cat, s, sk), gi = std::max(0, doll::GradeIndex(cat, g));
        if (const int d = ValueRow("edgrade", T("l_ed_grade"), g.empty() ? "-" : g.c_str(), SkillName(sk), GradeHelp(sk, "h_ed_grade", true))) {
            s.o["grades"].Set(sk, cat["grades"][(size_t)std::clamp(gi + d, 0, top)].Text());
            changed = byHand = true;
        }
        for (const Json& k : skills.a) for (const doll::Problem& p : probs)     // every refused grade, with its skill
            if (p.path == sp + ".grades." + k.Text()) Para(SkillName(k.Text()) + ": " + doll::ProblemText(p, cat), kErrInk);
        GradeLine(sk);
        // the soldier skills (perks): none, or one the catalogue allows, each once
        const Json* te = doll::TypeEntry(cat, s["type"].Int(-1));
        const int pmax = doll::PerksMax(cat, s);
        std::vector<std::string> allowed;
        for (const Json& x : cat["perks"].a) {
            bool ok = !te || (*te)["perks"].kind != Json::Arr;
            if (!ok) for (const Json& y : (*te)["perks"].a) ok = ok || y.Text() == x["id"].Text();
            if (ok) allowed.push_back(x["id"].Text());
        }
        Json& perks = s.o["perks"];
        if (perks.kind != Json::Arr) perks = Json::Array();
        for (int k = 0; k < std::max(pmax, (int)perks.Size()); ++k) {
            const std::string pp = sp + ".perks[" + std::to_string(k) + "]", have = k < (int)perks.Size() ? perks[(size_t)k].Text() : std::string();
            std::vector<std::string> choice = {""};
            for (const std::string& id : allowed) {
                bool used = false;
                for (size_t j = 0; j < perks.Size(); ++j) used = used || ((int)j != k && perks[j].Text() == id);
                if (!used) choice.push_back(id);
            }
            const std::string shown = have.empty() ? std::string(T("v_ed_no_perk")) : PerkName(have);
            if (const int d = ValueRow(("edp" + std::to_string(k)).c_str(), TF("l_ed_perk", k + 1).c_str(), shown.c_str(), TF("l_ed_perk", k + 1), TF("h_ed_perk", pmax), k <= (int)perks.Size())) {
                const auto it = std::find(choice.begin(), choice.end(), have);
                const int m = (int)choice.size(), c = ((it == choice.end() ? 0 : (int)(it - choice.begin())) + d + m) % m;
                if (k < (int)perks.Size()) {
                    if (choice[(size_t)c].empty()) perks.a.erase(perks.a.begin() + k);
                    else perks.a[(size_t)k] = Json::Of(choice[(size_t)c]);
                } else if (!choice[(size_t)c].empty()) perks.Push(Json::Of(choice[(size_t)c]));
                changed = byHand = true;
            }
            Reason(probs, pp, cat);
            if (const std::string help = have.empty() ? std::string() : PerkHelp(have, game); !help.empty()) Para(help, kInfoInk);
        }
        Reason(probs, sp + ".perks", cat);
        if (gameOwn) { if (byHand) s.Set("edited", true); else s = before; }
    }
    if (byHand) edWantOf_.clear();                      // (the owner's values now)
    if (changed) EditorChanged();
    SubTitle(T("l_ed_equipment"));
    EditorEquipment(s, si, game, cat, probs);
}

// "@key|a|b" in its parts
static std::vector<std::string> Fields(const std::string& m) {
    std::vector<std::string> v;
    for (size_t at = 0;;) {
        const size_t bar = m.find('|', at);
        v.push_back(m.substr(at, bar == std::string::npos ? std::string::npos : bar - at));
        if (bar == std::string::npos) return v;
        at = bar + 1;
    }
}

// ---- give it to a doll of the host -----------------------------------------------------------------------------------------------
// doll-set {slot, profile}; a refusal ("@e_profile|<path>|<code>|<args>") goes to its field
// The host's doll a unit is meant for when its doll is chosen: the one of the same name, else the one of its number, else the first
// that no other doll of the library is named after (a quick GIVE after another gave both to doll 1).
int App::EditorGiveSlot(const Json& p) const {
    const Json& names = dollsServer_["names"];
    const std::string own = p["name"].Text();
    const int count = std::clamp(dollsServer_["count"].Int(kDollsMax), 0, kDollsMax), game = doll::GameOf(p);
    for (int k = 0; k < kDollsMax; ++k) if (names[(size_t)k].Text() == own) return k + 1;
    if (const int n = DefaultDollNumber(own); n >= 1 && n <= count) return n;
    for (int k = 0; k < count; ++k) {
        bool taken = false;
        for (size_t i = 0; i < edDolls_.size(); ++i)
            taken = taken || ((int)i != edSel_ && doll::GameOf(edDolls_[i].profile) == game && edDolls_[i].profile["name"].Text() == names[(size_t)k].Text());
        if (!taken) return k + 1;
    }
    return 1;
}

void App::EditorGive(const Json& p) {
    const int game = doll::GameOf(p);
    Section(T("l_ed_give"));
    const HostEntry* h = server_ && Connected() ? CurHost() : nullptr;
    if (!h) { Para(T("p_ed_give_none"), kInfoInk); return; }
    if (h->game != game) { Para(TF("p_ed_give_other_game", h->name.c_str(), game == GAME_MPO ? "MPO" : "MPO+"), kInfoInk); return; }
    if (!dollsLoaded_ || dollsFor_ != server_->Host()) LoadDolls();
    if (dollsLoaded_ && dollsFor_ == server_->Host()) {          // once for each doll chosen; the row's arrows after that are the owner's
        const std::string key = std::to_string(server_->Host()) + "/" + std::to_string(edSel_) + "/" + std::to_string(edDolls_.size());
        if (edGiveFor_ != key) { edGiveFor_ = key; edGiveSlot_ = EditorGiveSlot(p); }
    }
    edGiveSlot_ = std::clamp(edGiveSlot_, 1, kDollsMax);
    const std::string cur = dollsServer_["names"][(size_t)(edGiveSlot_ - 1)].Text();
    const std::string sv = TF("v_ed_give_slot", edGiveSlot_, cur.empty() ? DefaultDollName(edGiveSlot_ - 1).c_str() : cur.c_str());
    if (const int d = ValueRow("edslot", T("l_ed_give_slot"), sv.c_str(), T("l_ed_give_slot"), T("h_ed_give"))) edGiveSlot_ = (edGiveSlot_ - 1 + d + kDollsMax) % kDollsMax + 1;
    // a doll over NUMBER OF DOLLS does not play: said here, with the way there
    const int count = dollsServer_["count"].Int(kDollsMax);
    const bool give = Button("edgive", T("b_ed_give"), T("b_ed_give"), T("h_ed_give"));
    if (edGiveSlot_ > count) {
        SameLineFit(ButtonWidth(T("m_dolls")));
        if (Button("edtodolls", T("m_dolls"), T("m_dolls"), T("mh_dolls"))) { page_ = PG_DOLLS; TabSound(); }
        Para(TF("p_ed_give_unused", edGiveSlot_, count), kInfoInk);
    }
    // given to a doll that plays: it keeps the unit it plays with until its next start, or starts again now
    if (edGivenSlot_ && edGivenHost_ == server_->Host()) {
        const std::string who = dollsServer_["names"][(size_t)(edGivenSlot_ - 1)].Text();
        const float top = ImGui::GetCursorScreenPos().y;
        Para(TF("p_ed_play_now", who.c_str()), kInfoInk);
        if (Button("edplaynow", T("b_ed_play_now"), T("b_ed_play_now"), T("h_order_again"))) {
            Call("doll-order", HostArgs().Set("slot", edGivenSlot_).Set("order", std::string("leave")), TF("ok_order_again", who.c_str()));
            edGivenSlot_ = 0;
        }
        if (edGivenNew_) { edGivenNew_ = false; ScrollInView(top); }      // (it comes under GIVE: brought into view once)
    }
    if (!give) return;
    const int slot = edGiveSlot_;
    // a default name goes to its own doll only: this one gets its own ("<prefix>_4" for doll 4); any other name is the profile's
    const std::string own = p["name"].Text(), name = DefaultDollNumber(own) ? DefaultDollName(slot - 1) : own, key = p.Dump();
    server_->Call("doll-set", HostArgs().Set("slot", slot).Set("name", name).Set("profile", p), [this, slot, name, key, game, was = DollNameShown(cur, slot - 1)](bool ok, const Json& a, const std::string& err) {
        if (ok) {
            edServer_.clear();
            edServerKey_ = key;
            // (another name starts the doll again by itself)
            edGivenSlot_ = 0;
            for (const Json& d : a["live"].a)
                if (d["slot"].Int() == slot && d["state"].Text() == "in_room" && was == name) { edGivenSlot_ = slot; edGivenHost_ = server_->Host(); edGivenNew_ = true; }
            DollsTake(a, slot);
            Toast(TF("ok_ed_given", name.c_str(), slot));
            bool dropped = false;
            // "@w_doll_unit_out|<slot>|<path>|<code>|<args>": the reason in words, as beside the field
            for (const Json& w : a["warnings"].a) {
                const std::vector<std::string> f = Fields(w.Text());
                if (f[0] == "@w_doll_unit_out" && f.size() > 3)
                    Toast(TF("w_doll_unit_out", f[1].c_str(), doll::ProblemText({f[2], f[3], std::vector<std::string>(f.begin() + 4, f.end()), ""}, EditorCatalogue(game)).c_str()), true);
                else if (f[0].find("item_dropped") != std::string::npos) { if (!dropped) Toast(T("p_ed_medicine")); dropped = true; }
                else Toast(TrMsg(w.Text()));
            }
            return;
        }
        ErrorSound();
        if (err.rfind("@e_profile|", 0) != 0) { Toast(TrMsg(err), true); return; }
        const std::vector<std::string> f = Fields(err);
        doll::Problem pr;
        if (f.size() > 1) pr.path = f[1];
        if (f.size() > 2) pr.code = f[2];
        if (f.size() > 3) pr.args.assign(f.begin() + 3, f.end());
        edServer_ = {pr};
        edServerKey_ = key;
        Toast(TF("e_ed_given", doll::ProblemText(pr, doll::BuiltinCatalogue(game)).c_str()), true);
    });
}

// ---- the page ---------------------------------------------------------------------------------------------------------------------------
void App::PageEditor() {
    if (!edLoaded_) EditorLoad();
    Para(T("p_ed_intro"));
    if (server_ && Connected() && Status().unitsOff) Para(T("iw_units"), kWarnInk);       // (said before a unit is built, not after)
    Section(T("l_ed_library"));
    if (edDolls_.empty()) Para(T("p_ed_none"), kInfoInk);
    else {
        const std::vector<float> fr = {0.40f, 0.14f, 0.26f, 0.20f};
        TableHeader({{T("c_name"), fr[0]}, {T("c_ed_game"), fr[1]}, {T("c_ed_level"), fr[2]}, {T("c_ed_unit"), fr[3]}});
        for (int i = 0; i < (int)edDolls_.size(); ++i) {
            const Json& p = edDolls_[(size_t)i].profile;
            const Json& lv = p["level"];
            const std::string level = lv.kind == Json::Num ? LevelOf(lv.Int()) : TF("v_level_auto", p["auto_min"].Int(1), p["auto_max"].Int(10));
            bool click = false;
            TableRow(("edrow" + std::to_string(i)).c_str(),
                     {(i == edSel_ ? "> " : "") + p["name"].Text(), doll::GameOf(p) == GAME_MPO ? "MPO" : "MPO+", level, TF("v_ed_soldiers", (int)p["unit"]["soldiers"].Size())},
                     fr, {}, false, &click, T("l_ed_library"), T("h_ed_select"));
            if (click && i != edSel_) EditorSelect(i);
        }
    }
    Gap(4);
    auto add = [this](const Json& p) { edDolls_.push_back({"", p}); EditorSelect((int)edDolls_.size() - 1); EditorChanged(); };
    // a name no doll on this PC has: the default name <n>, or the given one with _<n>
    auto freeName = [this](const std::string& base) {
        for (int k = 1; k < 1000; ++k) {
            const std::string tail = "_" + std::to_string(k);
            const std::string n = base.empty() || DefaultDollNumber(base) ? DefaultDollName(k - 1) : k == 1 ? base : base.substr(0, (size_t)kDollNameMax - tail.size()) + tail;
            bool used = false;
            for (const auto& e : edDolls_) used = used || e.profile["name"].Text() == n;
            if (!used) return n;
        }
        return DefaultDollName(0);
    };
    if (Button("ednewplus", T("b_ed_new_plus"), T("b_ed_new_plus"), T("h_ed_new"))) add(doll::NewProfile(GAME_PLUS, freeName(""), EditorCatalogue(GAME_PLUS)));
    SameLineFit(ButtonWidth(T("b_ed_new_mpo")));
    if (Button("ednewmpo", T("b_ed_new_mpo"), T("b_ed_new_mpo"), T("h_ed_new"))) add(doll::NewProfile(GAME_MPO, freeName(""), EditorCatalogue(GAME_MPO)));
    bool any = !edDolls_.empty();
    SameLineFit(ButtonWidth(T("b_ed_duplicate")));
    if (Button("eddup", T("b_ed_duplicate"), T("b_ed_duplicate"), T("h_ed_duplicate"), any)) {
        Json p = edDolls_[(size_t)edSel_].profile;
        p.Set("name", freeName(p["name"].Text()));
        add(p);
    }
    SameLineFit(ButtonWidth(T("b_ed_remove")));
    if (Button("edremove", T("b_ed_remove"), T("b_ed_remove"), T("h_ed_remove"), any, true)) {
        const int i = edSel_;
        Ask(TF("q_ed_remove", edDolls_[(size_t)i].profile["name"].Text().c_str()), [this, i] {
            if (i >= (int)edDolls_.size()) return;
            if (!demo_ && !doll::Remove(EditorDir(), edDolls_[(size_t)i])) { Toast(T("e_write"), true); return; }
            edDolls_.erase(edDolls_.begin() + i);
            EditorSelect(std::clamp(i, 0, std::max(0, (int)edDolls_.size() - 1)));
            if (!demo_) for (int k = 0; k < (int)edDolls_.size(); ++k) doll::Save(EditorDir(), edDolls_[(size_t)k], k);   // the order kept
        });
    }
    SameLineFit(ButtonWidth(T("b_ed_import")));
    if (Button("edimport", T("b_ed_import"), T("b_ed_import"), T("h_ed_import")) && !plat::Pick(PICK_DOLL_FILE, true, T("b_ed_import"))) {
        // a Linux without zenity or kdialog: the file is copied into the dolls' folder, which IMPORT reads again
        const size_t had = edDolls_.size();
        edDolls_ = doll::LoadAll(EditorDir());
        if (edDolls_.size() > had) EditorSelect((int)edDolls_.size() - 1);
        else { EditorSelect(std::clamp(edSel_, 0, std::max(0, (int)edDolls_.size() - 1))); Toast(TF("e_ed_no_picker", plat::HideHome(EditorDir()).c_str()), true); }
    }
    std::string picked;
    if (plat::Picked(PICK_DOLL_FILE, picked)) {
        Json p;
        std::string why;
        if (!doll::ReadFile(picked, p, why)) { Toast(TrMsg(why), true); ErrorSound(); }
        else {
            // an item the catalogue does not offer (medicine: the game removes it online) is dropped, and said
            const int dropped = doll::DropItems(p, EditorCatalogue(doll::GameOf(p)));
            p.o.erase("order");
            p.Set("name", freeName(p["name"].Text()));
            add(p);
            Toast(dropped ? TF("ok_ed_imported_items", p["name"].Text().c_str(), dropped) : TF("ok_ed_imported", p["name"].Text().c_str()));
        }
    }
    any = !edDolls_.empty();
    const std::string outDir = plat::Join(Config::DocumentsDir(), "MPO Host", "Dolls");
    SameLineFit(ButtonWidth(T("b_ed_export")));
    if (Button("edexport", T("b_ed_export"), T("b_ed_export"), T("h_ed_export"), any)) {
        const std::string path = plat::Join(outDir, doll::FileName(edDolls_[(size_t)edSel_].profile["name"].Text()));
        plat::MakeDirs(outDir);
        if (doll::WriteFile(path, edDolls_[(size_t)edSel_].profile)) Toast(TF("ok_written", plat::HideHome(path).c_str()));
        else { Toast(T("e_write"), true); ErrorSound(); }
    }
    SameLineFit(ButtonWidth(T("b_open_folder")));
    if (Button("edfolder", T("b_open_folder"), T("b_open_folder"), T("h_ed_export"))) { plat::MakeDirs(outDir); plat::OpenFolder(outDir); }
    if (!any) { StubNote(); return; }

    // the doll edited
    doll::Entry& e = edDolls_[(size_t)edSel_];
    Json& p = e.profile;
    const int game = doll::GameOf(p);
    const Json& cat = EditorCatalogue(game);
    Json& sol = p.o["unit"].o["soldiers"];
    if (sol.kind != Json::Arr) sol = Json::Array();
    if (!sol.Size()) sol.Push(doll::NewSoldier(game, cat, sol));      // (a file made by hand)
    edSoldier_ = std::clamp(edSoldier_, 0, (int)sol.Size() - 1);
    std::vector<doll::Problem> probs = doll::Check(p, cat);
    // the server's check of this very profile, a second after the last change
    const std::string pkey = p.Dump();
    if (pkey != edChangedKey_) { edChangedKey_ = pkey; edChangedAt_ = ImGui::GetTime(); }
    if (server_ && Connected() && CurHost() && CurHost()->game == game && !edCheckMissing_ && probs.empty() && pkey != edAskedKey_ && ImGui::GetTime() - edChangedAt_ > 1.0) {
        edAskedKey_ = pkey;
        server_->Call("profile-check", HostArgs().Set("profile", p), [this, pkey](bool ok, const Json& a, const std::string& err) {
            if (!ok) { if (err.find("unknown") != std::string::npos) edCheckMissing_ = true; return; }
            edServer_ = doll::ProblemsFrom(a["errors"]);
            edFit_ = a["fit"];
            edServerKey_ = pkey;
        });
    }
    const bool byServer = edServerKey_ == pkey;
    if (byServer) probs.insert(probs.end(), edServer_.begin(), edServer_.end());
    Section(TF("l_ed_doll", p["name"].Text().c_str()).c_str());
    bool changed = false;
    const std::string nk = e.file + "#" + std::to_string(edSel_);
    if (edNameOf_ != nk) { edNameOf_ = nk; snprintf(edName_, sizeof edName_, "%s", p["name"].Text().c_str()); }
    TextRow("edname", T("l_doll_name"), edName_, sizeof edName_, T("l_doll_name"), T("h_ed_name"));
    if (p["name"].Text() != edName_) { p.Set("name", std::string(edName_)); changed = true; }
    Reason(probs, "name", cat);
    if (ScoreTableName(edName_) != edName_) Para(TF("p_name_score_table", edName_, ScoreTableName(edName_).c_str()), kInfoInk);
    if (edName_[0] && !DollNameSaysBot(edName_)) Para(TF("p_doll_name_nobot", edName_), kWarnInk);
    // the level: AUTO between its bounds, or 1 to 10
    const bool autoOn = p["level"].kind != Json::Num;
    const int lv = autoOn ? 0 : std::clamp(p["level"].Int(5), 1, 10), lo = std::clamp(p["auto_min"].Int(1), 1, 10), hi = std::clamp(p["auto_max"].Int(10), lo, 10);
    const std::string lt = autoOn ? TF("v_level_auto", lo, hi) : LevelOf(lv);
    if (const int d = ValueRow("edlevel", T("l_level"), lt.c_str(), T("l_level"), std::string(T("h_level")) + "  " + T("h_level_auto"))) {
        const int nl = (lv + d + 11) % 11;
        if (nl == 0) p.Set("level", std::string("auto")); else p.Set("level", nl);
        changed = true;
    }
    Reason(probs, "level", cat);
    if (autoOn) {
        if (const int d = ValueRow("edmin", T("l_auto_min"), LevelOf(lo).c_str(), T("l_auto_min"), T("h_auto_min"))) { p.Set("auto_min", std::clamp(lo + d, 1, hi)); changed = true; }
        if (const int d = ValueRow("edmax", T("l_auto_max"), LevelOf(hi).c_str(), T("l_auto_max"), T("h_auto_max"))) { p.Set("auto_max", std::clamp(hi + d, lo, 10)); changed = true; }
        Reason(probs, "auto_min", cat);
    }
    // a weapon the room prohibits: the doll stays out, or its weapons are drawn again for the room (D9)
    const bool derive = p["fit"].Text() == "derive";
    if (ValueRow("edfit", T("l_ed_fit"), T(derive ? "v_ed_fit_derive" : "v_ed_fit_refuse"), T("l_ed_fit"), T("h_ed_fit"))) { p.Set("fit", std::string(derive ? "refuse" : "derive")); changed = true; }
    if (changed) EditorChanged();
    // what was checked, and by whom; the room of the host shown
    if (probs.empty()) Para(T(byServer ? "p_ed_ok_server" : "p_ed_ok"), kOk);
    else Para(TF("p_ed_problems", (int)probs.size()), kErrInk);
    if (byServer && edFit_.kind == Json::Obj && !edFit_["fits"].Truthy()) {
        Para(T(edFit_["derived"].Truthy() ? "p_ed_room_derived" : "p_ed_room_out"), kWarnInk);
        for (const doll::Problem& r : doll::ProblemsFrom(edFit_["reasons"])) Para(doll::ProblemText(r, cat), kWarnInk);
    }
    // the unit
    Section(T("l_ed_unit"));
    if (game == GAME_PLUS) {
        bool own = false;               // the server has read each character's own limits
        for (const Json& t : cat["types"].a) own = own || t["life_max"].kind == Json::Num;
        if (cat["grade_max_high_life"].kind != Json::Str) Para(TF("p_ed_unit_free", cat["life"]["max"].Int(449), cat["stamina"]["max"].Int(99900) / 100, doll::GradeTop(cat, 0).c_str(), cat["perks_max"].Int(4)));
        else Para(TF("p_ed_unit_plus", cat["life"]["max"].Int(400), doll::GradeTop(cat, 300).c_str(), cat["grade_max_high_life"].Text().c_str(), cat["perks_max"].Int(4)) + (own ? "  " + std::string(T("p_ed_own_limits")) : std::string()));
    } else {
        std::string perks;
        for (const Json& x : cat["fixed"]["perks"].a) perks += (perks.empty() ? "" : ", ") + PerkName(x.Text());
        Para(TF("p_ed_unit_mpo", perks.c_str()));
        PerkLines(cat["fixed"]["perks"], game);
    }
    if (!EditorArt(game).ok) Para(T("p_ed_no_disc"), kInfoInk);
    else if (!cat["region"].Text().empty() && cat["region"].Text() != RegionOf(edArtDisc_[game])) Para(TF("p_ed_other_disc", edArtDisc_[game].c_str(), cat["region"].Text().c_str()), kInfoInk);
    EditorUnitScreen(p, game, cat, probs);
    edSoldier_ = std::clamp(edSoldier_, 0, (int)sol.Size() - 1);
    Reason(probs, "unit.soldiers", cat);
    EditorSoldier(edSoldier_, game, cat, probs, sol);
    EditorGive(p);
    StubNote();
}
