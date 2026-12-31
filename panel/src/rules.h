// The games' rules, maps and CREATE GAME settings: the one table the pages take them from (CREATE GAME, the
// dashboard, the players, the Game Report). Sources (the project's notes):
//  - option names and their help: the games' own "VIEW RULE SETTINGS" text, stage minifont.fcx of MPO+ US
//    (strings 0x0e7 to 0x15c); rule names 0x0c3 to 0x0c9;
//  - the settings the server keeps (name 3 to 15 characters, comment 128, password 1 to 15, dedicated,
//    16 rule:map pairs, weapon flags, max players, per rule tickets / round time / win count / keep time, common
//    flags, MPO+ fulton, white flag, member restriction, recovery);
//  - stock map ids: COMM BASE 1, HOSPITAL 5, REX HANGAR 0x11, the others until the disc's
//    ntmenu2 strings 0x2B4.. are read (assets.h: the names by string id replace ours);
//  - SaveMGO custom maps: ids 0x12 to 0x26, MPO+ only.
#pragma once
#include "config.h"
#include "json.h"
#include <map>
#include <string>
#include <utility>
#include <vector>

struct GameRule {
    int id;                          // the lobby's rule number (0 DM, 1 TDM, 2 CM / CM+, 3 TCM, 4 SR, 6 CR)
    const char* prefix;              // its settings' keys: "tdm" (tdm_time, tdm_rounds, ...)
    const char* nameMpo;             // its name's string key on MPO
    const char* namePlus;            // on MPO+
    bool teams;                      // played in two teams
    bool dolls;                      // the dolls play it (not in the chat room)
    int games;                       // 1 MPO, 2 MPO+, 3 both; 4: in MPO's EU disc only (not listed for MPO hosts) (MPO's CREATE GAME has DM, TDM, CM, TCM only)
};

struct GameMap {
    int id;                          // the lobby's map number
    int stringId;                    // its name in ntmenu2's minifont.fcx (0: a custom map)
    const char* stage;               // its stage folder
    const char* name;                // our name for it (the disc's replaces it when known)
    int games;                       // 1 MPO, 2 MPO+, 3 both; 4: in MPO's EU disc only (not listed for MPO hosts)
    bool custom;                     // a SaveMGO custom map (MPO+)
    bool final;                      // in the final map set (mapsfinal/final)
};

// a CREATE GAME setting: a row of the page and a key of the settings file. The table is i18n/settings_table.py
// (the project's notes: one data table; a field decoded later is changed there, no page code)
enum SetKind { SK_CHOICE, SK_NUMBER, SK_TEXT, SK_FIXED };
struct SettingDef {
    const char* key;                 // "ff", "tdm_time"
    const char* section;             // basic, detailed, common, rule, weapons
    int rule;                        // section rule: its rule id (else -1)
    SetKind kind;
    int lo, hi, def, step;           // SK_NUMBER: the range; SK_CHOICE: 0 .. count-1; SK_TEXT: hi = the longest text
    std::vector<const char*> choices;   // SK_CHOICE, SK_FIXED: the values' string keys
    const char* unit;                // the unit's string key ("" none)
    int games;                       // 1 MPO, 2 MPO+, 3 both; 4: in MPO's EU disc only (not listed for MPO hosts)
    bool decoded;                    // where it lives is known: the server applies it (to the bots as to the players)
    bool seen;                       // its name is in the games' own text
    const char* where;               // that place, or why not yet
    const char* label;               // string keys
    const char* help;
    const char* zero = nullptr;      // SK_NUMBER: the word shown for 0 (string key), if any
    std::vector<int> steps;          // the values in the game's RIGHT order (they wrap); empty: lo..hi by step
};

// a row a preset writes (Select Detailed Settings: FIRST BATTLE 0, MOCK BATTLE 1, REAL BATTLE 2; CUSTOMIZE 3 writes none)
struct SettingPreset { int preset; const char* key; int value; };
constexpr int kPresetCustomize = 3;

const std::vector<GameRule>& GameRules();
const std::vector<GameMap>& GameMaps();
const std::vector<SettingDef>& Settings();
const GameRule* FindRule(int id);
const GameMap* FindMap(int id);
const SettingDef* FindSetting(const std::string& key);
// the row's next value one LEFT (dir -1) or RIGHT (+1) press away, as the game steps: through its option list, wrapping
// (a value that is not in the list goes to the nearest one that way); a number with no list: by step, within lo..hi
int SettingStep(const SettingDef& d, int v, int dir);
std::string RuleName(int rule, int game);                    // in the program's language
extern const char* const kPspPlugin;                        // the SaveMGO plugin the players have on PSP and PPSSPP
bool PspLacks(int map);                                     // it has no row for this map: those players load another one
int CustomMapOf(const std::string& stage);                  // the number of SaveMGO's custom map in that folder (n16), 0 none
std::string MapName(int map);                                // the disc's name when read, else ours
void SetDiscMapNames(int game, const std::vector<std::string>& byString);   // the disc's ntmenu2 strings 0x2B4 on
std::vector<int> GameMapIds(int game);                       // the maps a game offers, in the menu's order
std::vector<int> GameRuleIds(int game);
bool SettingFor(const SettingDef& d, int game);

constexpr int kRotationMax = 16;                // the 16 {map, rule} records of the room

struct GameSettings;
void ApplyPreset(GameSettings& gs, int preset);          // the rows the game's preset writes; sets "preset"
bool MpoRowsMapped();                                    // MPO's rows checked on an MPO disc (else from MPO+'s map)

// the CREATE GAME settings of a host
struct GameSettings {
    int game = GAME_PLUS;
    std::string name = "MPO HOST", comment = "BOTS (DOLLS) FILL THE EMPTY SEATS. GOOD LUCK.", password;   // comment: what the players read (RoomComment)
    std::vector<std::pair<int, int>> rotation{{1, 1}, {3, 2}, {1, 5}};   // rule:map, kRotationMax at most
        std::map<std::string, int> values;                       // every SettingDef by its key
    GameSettings() { Defaults(); }
    void Defaults();
    int Get(const std::string& key) const;
    void Set(const std::string& key, int v);
    Json ToJson(bool withPassword) const;
    void FromJson(const Json& j);
    bool operator==(const GameSettings& o) const { return ToJson(true).Dump() == o.ToJson(true).Dump(); }
};

// the bots' team rules, read-only on the DOLLS page (Snake's brief: MPO 4 soldiers, 210 HP, grade S; MPO+ 4 characters,
// up to 400 HP, grades S2 / S3)
struct TeamRule { int members; int life; const char* grades; };
TeamRule DollTeamRule(int game);

// The dolls' names (Snake): SAVEMGO_BOT_1, SAVEMGO_BOT_2... by default, freely renamable before the
// game or live. The only limits are the game's: the display name is 16 bytes and the
// menus draw printable ASCII (the ntmenu2 font sheet's 0x20..0x7E); two dolls never share a name. A name without "BOT"
// is allowed with a warning: the players then do not read in it that it is a bot.
constexpr int kDollsMax = 6;          // 6 players at most; the host (HOST-ONLY) takes no seat
constexpr int kDollNameMax = 16;
constexpr const char* kDollPrefix = "SAVEMGO_BOT_";      // the default name's one spelling (hostnet/names.py DEFAULT_PREFIX)
std::string DefaultDollName(int index);                 // index 0 -> SAVEMGO_BOT_1
int DefaultDollNumber(const std::string& name);         // k when the name is doll k's default in any case (an older version's
                                                         // spelling), else 0
std::string DollNameShown(const std::string& name, int index);   // doll k's own default in its one spelling, else the name
bool DollNameOk(const std::string& name, int index = -1);   // 1 to 16 printable ASCII bytes, no space at either end;
                                                         // SAVEMGO_BOT_<k>, in any case, only for doll k (index k - 1)
// The room's name and password as the game takes them (the project's notes, NET 21/12, read on the six discs): a name of 3 to
// 15 characters, else the room gets the account's; a password of 1 to 15, or none. A player can type only capitals, digits
// and these signs, and SaveMGO compares letter by letter: any other character would keep every player out.
constexpr int kRoomNameMin = 3, kRoomNameMax = 15, kRoomPasswordMax = 15;
bool RoomPasswordOk(const std::string& p);              // empty (an open room), or 1 to 15 of those characters

std::string ScoreTableName(const std::string& name);    // as the game's score table draws it (UTF-8): its font has accented
                                                         // capitals in the lowercase letters' places
bool DollNameSaysBot(const std::string& name);          // "BOT" in it, any case (else the page warns)

// The dolls' units: one save per doll, made on the server by tools/units within Snake's caps (the project's notes,
// the project's notes): MPO 4 soldiers, 210 life, S everywhere, Athlete, Artist, Quarterback, Scout; MPO+ up to 4 different
// plausible characters, 400 life at most, grades up to S2 / S3, a profile (rookie .. max) and a seed.
constexpr int kUnitProfiles = 5, kUnitProfileDefault = 4;    // rookie, regular, veteran, elite, max
const char* UnitProfileId(int index);                     // "rookie" ... "max"
int UnitProfileIndex(const std::string& id);              // -1 when unknown
constexpr int kDiscPerkNames = 21;
void SetDiscPerkNames(const std::vector<std::string>& names);   // of each of EN, FR, DE, IT, ES, from the owner's European MPO+ disc; {} none
// the game's name of a soldier skill: QUARTERBACK; in French, German, Italian and Spanish as that disc writes it, where it is read
std::string PerkName(const std::string& id);
// what it does, "ONLINE: ...  OFFLINE: ..." (REQUIREMENTS A49, tools/units/perks.tsv); "" when the program has no line for it
std::string PerkHelp(const std::string& id, int game);
std::string UnitLine(int game, const Json& unit);         // one line: profile, soldiers, life, best grade (the program's language)

// Ranked rooms (REAL COMBAT, REQUIREMENTS.md A11): the dolls play with the automatic level, never below a
// floor the host sets (default 5, never below 3), so a doll is never a free kill.
constexpr int kRankedFloorMin = 3, kRankedFloorDefault = 5;

// The room's comment as sent (0x80 bytes: 127 characters here): first a notice the host cannot remove saying the room
// has bots (and is ranked or not), then the host's own comment, then the real names of the rounds whose map id is above
// 16 (the room list shows COMM BASE for them). Cut at the end.
constexpr int kCommentMax = 127;
std::string RoomCommentNotice(bool ranked);
std::string RoomComment(const GameSettings& gs);
