// The doll editor's data: a doll profile (format mpohost-doll/1, BUILD's schema in
// tools/units/dollprofile.py): its name, level, the taste options, the fit rule and its unit (each soldier's type, name,
// life, stamina, grades, perks and the 4 equipment slots). The program keeps every profile as a file in its settings
// (<config>/dolls/*.json) and imports or exports one as a file; the catalogue (the server's unit-catalog, or the copy
// built into the program) says which choices the forms offer; Check() is the program's copy of BUILD's validator, field
// by field, with the same codes, so a form shows the reason beside the field before the server is asked.
#pragma once
#include "json.h"
#include <string>
#include <vector>

namespace doll {

constexpr const char* kFormat = "mpohost-doll/1";
constexpr int kSlots = 4;            // equipment slots of a soldier
constexpr int kItemFlag = 0x4000;    // an item's equipment code: 0x4000 | its id

// GAME_MPO / GAME_PLUS: the copy built into the program; region "US", "EU", "JP": with the characters of that region's own
// disc; "": only those that are the same on the three discs of the game
const Json& BuiltinCatalogue(int game, const std::string& region = "");
const char* GameId(int game);                 // "mpo" / "mpoplus"
int GameOf(const Json& profile);              // GAME_MPO / GAME_PLUS (MPO+ when not said)

// a new profile: one soldier (MPO: the 4 the game asks), its name, the first free types, the catalogue's caps
Json NewProfile(int game, const std::string& name, const Json& cat);
// a soldier for the unit: the first type no other soldier has, a free BOT name, the catalogue's defaults
Json NewSoldier(int game, const Json& cat, const Json& soldiers);

// one reason a profile is refused: its field ("unit.soldiers[1].grades.shotgun"), the validator's code, its arguments,
// the English text the server gave (empty for the program's own check)
struct Problem {
    std::string path, code;
    std::vector<std::string> args;
    std::string text;
};
std::vector<Problem> Check(const Json& profile, const Json& cat, int maxSoldiers = 4);
// not errors: what players on another region's disc see instead of a character (the catalogue's types[].seen)
std::vector<Problem> Notes(const Json& profile, const Json& cat);
std::vector<Problem> ProblemsFrom(const Json& errors);          // profile-check's errors [{path, code, args, text}]
// a character's name in the program's language from the catalogue's English one: the generic ones ("USSR male soldier A") in
// the owner's European MPO+ disc's own words where it is read (SetDiscSoldierNames), else the program's; proper names stay
std::string CharacterName(const std::string& english);
constexpr int kDiscSoldierNames = 25;                          // ntmenu2 minifont.fcx 0x2FF on, 871 texts a language
void SetDiscSoldierNames(const std::vector<std::string>& names);   // kDiscSoldierNames of each of EN, FR, DE, IT, ES; {} none
std::string ProblemText(const Problem& p, const Json& cat);     // in the program's language ("dp_<code>"), else English
const Problem* FirstAt(const std::vector<Problem>& list, const std::string& path);   // the first reason for a field or under it

// the items the catalogue does not offer (what the game removes online: medicine ...) taken out of every slot, as the
// server's clean(); how many
int DropItems(Json& profile, const Json& cat);

// files: a profile alone, as exported; why: "@key|arg" (the program's strings)
bool ReadFile(const std::string& path, Json& out, std::string& why);
bool WriteFile(const std::string& path, const Json& profile);
std::string FileName(const std::string& dollName);              // "FOX_BOT.json": a name the file systems take

// the profiles kept on this PC: <dir>/<file>.json, the order of their "order" field
struct Entry {
    std::string file;                // its file name in dir ("" until saved)
    Json profile;
};
std::vector<Entry> LoadAll(const std::string& dir);
bool Save(const std::string& dir, Entry& e, int order);         // a new entry gets a free file name
bool Remove(const std::string& dir, const Entry& e);

// the catalogue's helpers
const Json* TypeEntry(const Json& cat, int type);               // types[] entry of that type, or null
const Json* WeaponEntry(const Json& cat, int code);             // weapons[] (code < 0x4000) or items[] entry
// the regions whose game has no such character (it would crash there), of those that can join (the catalogue's "regions")
std::vector<std::string> CrashRegions(const Json& cat, const Json& type);
// a character of the game's own ("characters": Gene, Raiden ...; the project's notes) by the soldier's "unique", or null
const Json* CharacterEntry(const Json& cat, int id);
// what the soldier really has in the game: his own values, or the game's fixed ones (MPO: by character, else the
// catalogue's `fixed`; a character of the game's own: his), which a form shows read-only
struct Values {
    bool fixed = false, known = true;   // known: false when the server has not read them from its disc
    int life = 0, stamina = -1;         // stamina -1: not said
    Json grades, perks;
};
Values ValuesOf(int game, const Json& cat, const Json& soldier);
// (A57) one of the game's own characters whose values the server lets the owner change: "edited" in the profile once he did
bool OwnOpen(const Json& cat, const Json& soldier);
bool Edited(const Json& soldier);
void OwnValues(const Json& cat, Json& soldier);                 // the game's values of that character put in the soldier's fields
// soldier i becomes that character of the game's own (its name, its weapon in one of the 4 places), or a recruit again
void SetCharacter(Json& soldiers, size_t i, const Json& entry);
void SetRecruit(const Json& cat, Json& soldiers, size_t i, int type);
bool DoublesOk(const Json& cat);                               // the same recruit several times in an MPO+ unit (A30): unless the
                                                                // catalogue still has the code that refuses it
int OwnWeapon(const Json& cat, const Json& soldier);            // the weapon that stays with the character, 0: none
std::vector<int> EquipChoices(const Json& cat);                 // 0 (empty) and every weapon / item a soldier may carry
std::string EquipName(const Json& cat, int code);               // in the program's language where the name is a word, else the
                                                                // catalogue's; "-" for an empty slot
std::string ClassName(const std::string& id);                   // a weapon class: the WEAPON / ITEM LIMITS row's label
int GradeIndex(const Json& cat, const std::string& letter);    // its place in cat.grades, -1 when not there
std::string GradeTop(const Json& cat, int life);                // the best grade a soldier of that LIFE may have
// the most an MPO+ recruit may have: the catalogue's limits and, where the server has read them from the disc, its
// character's own
int LifeMax(const Json& cat, const Json& soldier);
int StaminaMax(const Json& cat, const Json& soldier);
int PerksMax(const Json& cat, const Json& soldier);
int GradeTopFor(const Json& cat, const Json& soldier, const std::string& skill);   // (its place in cat.grades)
bool FitToCharacter(const Json& cat, Json& soldier);           // what is over them comes down to them; true when something was

}  // namespace doll
