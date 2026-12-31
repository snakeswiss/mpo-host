// The doll editor's pictures and screen placement, read from the owner's disc (REQUIREMENTS A22, A23; the project's notes,
// where every link below is proven): each soldier type's portrait (the stage script's type records, solface.txp), each
// weapon's and item's picture (the main program's tables, menubox_test.txp), the unit list's marks, and where the game's own
// unit, equipment and list screens place them (their LA2 layouts). Taken with the menu art (assets::Extract) into the
// disc's cache folder, <cache>/<DISC>/editor/ on this PC only; nothing of the games ships with the program.
#pragma once
#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace disc { class Image; }

namespace dollart {

struct Rect { float x = 0, y = 0, w = 0, h = 0; };

// a weapon's or an item's record in the main program: its picture, the second one (a suppressor), its size class
struct Gear { uint32_t tex = 0, alt = 0; int size = 0; };

// the game's screens, in its 480 x 272 pixels
struct Layout {
    bool ok = false;
    // the unit list (lay_partyedit): the portrait, the header's cells, the 11 skills' cells and marks, the rows
    Rect portrait, name, life, stamina, sense, info;
    std::vector<Rect> skills;
    std::vector<uint32_t> skillTex;
    float rowY = 0, rowH = 0;
    // the four equipment slots (lay_itemchange2; MPO lay_itemchange), in the order of the record's slots: up, right, down,
    // left; where a picture of each size class goes in each
    Rect slot[4], slotPic[4][3];
    // the list of weapons and items (lay_itemlist): a row, the picture's box, where a picture of each size class goes
    Rect listRow, listBox, listPic[3];
};

struct Art {
    bool ok = false;
    std::string dir;                         // <cache>/<DISC>/editor
    std::map<int, uint32_t> face;            // soldier type -> its portrait
    std::vector<Gear> weapons, items;        // by id
    int langs = 1;                           // the gear pictures' languages (the EU discs: EN, FR, DE, IT, ES)
    uint32_t background = 0;                 // the unit screen's background (lay_brf_bg), a mark
    Layout lay;
    int faces = 0, gear = 0, marks = 0;      // pictures written
};

// from the disc into <folder>/editor; false: nothing taken; notes: what was not found ("@key|arg")
bool Take(disc::Image& img, const std::string& folder, Art& out, std::vector<std::string>& notes);
bool Load(const std::string& folder, Art& out);           // taken before
std::string FaceFile(const Art& a, int type);             // its PNG ("" none)
std::string GearFile(const Art& a, int code, int lang);   // a weapon id, or 0x4000 | item id; lang: 0 EN, 1 FR, 2 DE, 3 IT, 4 ES
std::string MarkFile(const Art& a, uint32_t tex);         // a mark of the unit list
const Gear* GearOf(const Art& a, int code);

}  // namespace dollart
