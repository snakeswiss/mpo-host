// MPO Host: the window's frame (the launcher's theme), the menu, the pages over ServerApi (server_api.h), the
// dialogs. Pages: QUICK SETUP (quick.cpp), DASHBOARD, HOSTS, PLAYERS (pages_main.cpp), DOLLS (pages_dolls.cpp),
// CREATE GAME (pages_game.cpp), GAME REPORT, LOG (pages_logs.cpp), HOST ACCOUNT, NETWORK, SERVER, OPTIONS, ABOUT
// (pages_setup.cpp). the project's notes says what each one does.
#pragma once
#include "assets.h"
#include "config.h"
#include "dollart.h"
#include "dollprofile.h"
#include "rules.h"
#include "server_api.h"
#include "ui.h"
#include "imgui.h"
#include <cstring>
#include <deque>
#include <functional>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <vector>

enum Page { PG_QUICK, PG_DASHBOARD, PG_HOSTS, PG_PLAYERS, PG_DOLLS, PG_EDITOR, PG_GAME, PG_REPORT, PG_LOG, PG_ACCOUNT, PG_NETWORK, PG_SERVER, PG_OPTIONS, PG_ABOUT,
           PG_COUNT };

enum { PICK_KEY = 1, PICK_DISC_MPO, PICK_DISC_PLUS, PICK_DOLL_FILE, PICK_QS_DISC, PICK_QS_SAVE, PICK_QS_KEY, PICK_MAPS_DIR, PICK_MAPS_ZIP };   // the file boxes (plat::Pick)

// QUICK SETUP's steps
enum QsStep { QS_CONNECT, QS_SIGNIN, QS_INSTALL, QS_HOST, QS_SAVE, QS_GAME, QS_DOLLS, QS_START, QS_ONLINE, QS_COUNT };
enum QsState { QS_WAIT, QS_RUN, QS_DONE, QS_FAIL };
struct QuickRun {
    int state[QS_COUNT] = {};
    std::string note[QS_COUNT];
    std::string hint;                  // the failed step's "what to do" (a string key)
    int step = -1, failed = -1, resumeAt = 0;
    bool running = false, done = false;
    double stepAt = 0, doneAt = -1;
    unsigned gen = 0;
    int hostId = 0;
    bool fresh = false;                // the host was made by this setup and has not been given its settings and dolls yet: a host that
                                       // was on the server before keeps its own
    bool restart = false;              // it must start again to use what was typed
    bool oldRefusal = false;           // SaveMGO had refused the host before its restart: that answer stays shown for a moment
    bool installing = false;           // this GO has begun its install (what install() says before is an earlier one's)
    bool away = false;                 // all is installed, SaveMGO (or the port's test server) does not answer: the host tries by itself
    int mgo1 = 0;                      // MGO1 Host runs on the server: 1 the owner is asked, 2 yes, 3 no
    int update = 0;                    // the server's program is another one: 1 asked for (the server who is in its rooms, then the owner), 2 yes, 3 no
    std::string save;                  // the save folder the server was given last
    std::string sent;                  // the account and password lock the server was given last (memory only)
};

struct GameReportLine { long long t = 0; int cat = 0; std::string text; bool kick = false; };   // cat: 1 fights, 2 players, 3 game, 4 the host, 5 reports

const char* ProgramVersion();          // "build 1.00" (version.h)

class App {
public:
    void Init(const std::string& exeDir);
    void Frame(float width, float height);
    void Shutdown();
    bool fontsDirty = true;            // the language or the scale changed: the fonts are built again
    Config cfg;
    std::string exeDir;
    void SetLogo(ImTextureID tex, float w, float h) { logoTex_ = tex; logoW_ = w; logoH_ = h; }
    bool Animating() const;
    bool Busy() const;                          // work under way: a setup, an install, the discs, a report
    int PictureWait(bool used, bool inFront, bool minimised) const;

    // the screenshots and the layout check (gui.cpp): every page with the stub's made-up server, no network
    void InitDemo(const std::string& exeDir, const std::string& discCache = "");   // discCache: its disc folders' art and sounds
    enum { DEMO_TRUST = PG_COUNT, DEMO_CONFIRM, DEMO_ADDHOST, DEMO_QS_RUN, DEMO_QS_DONE, DEMO_QS_FAIL, DEMO_OPTIONS_EXTRACT, DEMO_REPORT_OPEN, DEMO_PLAYER_MENU,
           DEMO_MPO_DASHBOARD, DEMO_MPO_DOLLS, DEMO_MPO_GAME, DEMO_DOLLS_TEAM, DEMO_GAME_DETAILED, DEMO_GAME_BASIC, DEMO_GAME_WEAPONS, DEMO_SERVER_OLD, DEMO_QS_NEWPW, DEMO_SERVER_MAPS, DEMO_SERVER_CHECK, DEMO_SERVER_END,
           DEMO_EDITOR_UNIT, DEMO_EDITOR_FACES, DEMO_EDITOR_SLOTS, DEMO_EDITOR_MPO, DEMO_DOLLS_OUT, DEMO_COUNT };
    ImVec2 DemoMouse(int page) const;  // where the pointer rests in a page's picture (a row in red, its help in the strip)
    void SetDemoPage(int page);
    bool DemoScrolls() const { return demoScroll_ != 0; }
    void SetDemoGame(int game) { demoGame_ = game; }   // the game of the host the pages show (both themes: MPO red, MPO+ green)
    // states drawn once, whatever the host's game (the self-test, the pictures)
    static bool DemoOnce(int page) { return page >= DEMO_EDITOR_UNIT && page <= DEMO_DOLLS_OUT; }
    static bool DemoMpoOnly(int page) { return page == DEMO_MPO_DASHBOARD || page == DEMO_MPO_DOLLS || page == DEMO_MPO_GAME; }
    static const char* DemoName(int page);
    struct Drawn { const ImDrawList* page = nullptr; float top = 0, bottom = 0; };
    void ScrollDemo(float y) { demoScroll_ = y; }

    // the real server's pictures (gui.cpp LiveShots: --shots <folder> --live <user>@<address>[:<port>]): every page of a
    // host of each game, the program's real back end (remote.cpp) against the server; nothing of this PC's settings is used
    void InitLive(const std::string& exeDir, const SshConfig& c, bool trust);
    // QUICK SETUP run as the owner runs it, with no one at the screen (--shots <folder> --quick ...: the proof of GO)
    struct QuickInput { std::string address, keyPath, password, account, accountPassword, disc, save, roomPassword, user; int game = GAME_PLUS; bool trust = false, yes = false;   // yes: the answer to its questions
        int againAfter = 0, onlineWait = 0;                         // GO AGAIN once, that many seconds after a failed step, with
        std::string account2, accountPassword2; };                  // this account when given; how long ONLINE waits (0: as the page)
    void InitQuick(const std::string& exeDir, const QuickInput& q);
    bool QuickProofTick(std::string& report);   // trusts the key when asked; true once QUICK SETUP ended (report: its steps)
    bool QuickProofOk() const { return qs_.done; }
    int QuickProofHost() const { return qs_.hostId; }
    bool LiveReady(std::string* why);       // connected, the agent answering, the hosts listed (trusts the key if asked)
    std::vector<std::pair<int, int>> LiveHosts() const;   // (host id, game)
    void SetLivePage(int page, int host, int tab, float scroll, int unitSlot);
    static const char* PageName(int page);
    // SAVE A PROBLEM REPORT (pages_report.cpp); folder "": Documents/MPO Host/Reports
    void SaveReport(const std::string& folder = "");
    bool ReportBusy() const { return rzAsking_ || rzJob_; }
    const std::string& ReportPath() const { return rzPath_; }    // the report written last ("" none)
    std::string ReportNote() const { return rzError_.empty() ? rzNote_ : rzError_; }

private:
    // the frame
    void Chrome(float w, float h);
    void Menu(float x0, float y0, float x1, float y1);
    void Panel(float x0, float y0, float x1, float y1);
    void HostPicker(float x0, float y, float x1);
    void StatusBlock(float x0, float y0, float x1, float y1);
    void Dialogs();
    void Toast(const std::string& text, bool error = false);
    double ToastSeconds() const;
    int drawnPage_ = -1;               // the page the last frame showed
    void Ask(const std::string& text, std::function<void()> yes, std::function<void()> no = nullptr);
    void Call(const std::string& cmd, const Json& args, const std::string& okText = "",
              std::function<void(bool ok, const Json& answer, const std::string& error)> done = nullptr);
    Json HostArgs() const;             // {"host": the host shown}
    void SelectHost(int id);
    int CurGame() const;               // the game of the host shown (GAME_PLUS when none)
    const HostEntry* CurHost() const;
    void PickHost(int id, std::function<void()> then = nullptr);   // SelectHost by the owner: asks first when edits would be lost
    bool HostEdits() const;
    HostStatus Status() const { return server_ ? server_->status() : HostStatus(); }
    Link LinkState(std::string* msg = nullptr) const { return server_ ? server_->link(msg) : Link::Idle; }
    bool Connected() const { return LinkState() == Link::Connected; }
    void Connect();
    void ConnectTo(int server);
    void Disconnect();
    void TrustAnswer(bool trust);
    std::string ServerName() const;
    void AssetsTick();                 // the disc's art and sounds: textures when they change
    // what an installation sends: the server package (MPOHOST_SERVER_DIR, else "server" beside the program, else the source
    // tree's host/) and the owner's disc images (OPTIONS, QUICK SETUP), each with its disc id
    InstallSources Sources() const;
    std::string DiscIdOf(int game) const;   // the disc id of the image given for that game ("" none or unreadable)
    void StartInstall(bool update, bool stopMgo1 = false);
    bool CustomMaps();                 // the server's game program can load SaveMGO's custom maps (before an installation: the package's)
    bool mgo1Asked_ = false;           // the question of the last installation (install().ask) was put to the owner
    bool ServerOld(std::string& has, std::string& mine);      // the server runs another package than this program's (both by name)
    void ServerOldBlock(bool dashboard);                        // said when it is so; on DASHBOARD with its button
    void AskUpdate();
    void GuideButton();                                         // the guide beside this program, when it is there
    int RealPlayers() const;                                    // in every room of the server

    // pages
    void PageQuick();
    void PageDashboard();
    void PageHosts();
    void PagePlayers();
    void PageDolls();
    void PageEditor();
    void PageGame();
    void PageReport();
    void PageLog();
    void PageAccount();
    void PageNetwork();
    void PageServer();
    void PageOptions();
    void PageAbout();
    void NotConnected();               // a page that needs the server, without it
    bool NeedServer();                 // says why the server cannot be used yet (not connected, our program not there, its hosts not read)
    bool NeedHost();                   // a page for the host shown, without any host: says so (true: nothing more to draw)
    void StubNote();                   // the line that says the server side is the stub

    // QUICK SETUP (quick.cpp)
    void QuickGo();
    void QuickCancel();
    void QuickTick();
    void QuickStep(int step);
    std::string QuickTyped() const { return std::string(qsId_) + "\n" + qsPw_ + "\n" + qsRoomPw_; }
    void QuickRestart(int step);
    struct QuickHost { int id = 0, players = 0; std::string state, disc, reason; };
    void QuickAskHost(std::function<void(bool ok, const QuickHost& h, const std::string& error)> then);   // the host of that game (the one of
                                       // this setup first); id 0: none. Asked of the server: the status may not have come yet
    void QuickCheckFiles();            // the disc image and the save folder typed or chosen: right for the game, or why not
    std::string qsChecked_, qsDiscNote_, qsSaveNote_;   // what was checked (the paths), the two results
    int qsToSteps_ = 0;                                 // QUICK SETUP scrolls to its steps (some frames: the page grows first)
    bool qsDiscOk_ = false, qsSaveOk_ = false;
    double restartedAt_ = -100;        // the host was told to start again
    bool SudoUser() const { return fUser_[0] && strcmp(fUser_, "root") != 0; }
    // a refused sign-in in words: signed in but no sudo ("@e_sudo_..."), else the user or the password
    static std::string SignInError(const std::string& msg) { return msg.rfind("@e_sudo_", 0) == 0 || msg.rfind("@e_pw_", 0) == 0 || msg == "@se_key_file" || msg == "@se_auth_ended" ? msg : "@e_auth"; }
    static const char* SignInHint(const std::string& msg) { return msg.rfind("@e_sudo_", 0) == 0 ? "qh_sudo" : msg.rfind("@e_pw_", 0) == 0 ? nullptr : "qh_password"; }
    void NewPasswordTick();
    void NewPasswordRow(const char* id);                        // the field, when the server asked for a new password
    bool NewPasswordOk() const;
    void QuickDone(int step, const std::string& note);
    void QuickFail(int step, const std::string& why, const char* hint);
    void QuickSteps();
    void QuickDemo(int state);

    // CREATE GAME (pages_game.cpp)
    void LoadSettings();
    void SaveSettings(bool restart);
    void RemoveRoomPassword();
    void GameRotation();
    void GameRows(int rule);
    void GamePresets();
    int gameTab_ = 0;                  // 0 BASIC INFO, 1 RULES AND MAP LIST, 2 DETAILED SETTINGS, 3 WEAPON / ITEM LIMITS
    GameSettings gs_, gsServer_;
    bool gsLoaded_ = false, gsLoading_ = false, gsRunningSame_ = true, gsPwSet_ = false;
    int gsFor_ = 0;                    // the host the form holds
    int gsPending_ = 0;                // settings saved that the running room does not play yet (settings-get's pending)
    std::string gsNotApplied_;         // what the running room's menus could not set (settings-get's room_plan), in words
    std::string gsVersion_, gsError_;
    char gName_[16] = "", gComment_[129] = "", gPass_[16] = "", gPreset_[32] = "";   // (the room's name and password: 15 characters)
    int rotPick_ = 0;                  // the rotation row the rule / map arrows act on
    int presetPick_ = 0;                              // the preset the row on CREATE GAME shows

    // DOLLS (pages_dolls.cpp): host-wide rows, then each doll's name, level (1 to 10 or AUTO) and unit
    void LoadDolls();
    void SaveDolls();
    void LoadUnit(int slot);
    void DollEditsFrom(const Json& dolls);
    void DollsTake(const Json& a, int slot);          // the answer to a call on one doll: other rows' unsaved edits stay
    Json dolls_, dollsServer_;
    bool dollsLoaded_ = false, dollsLoading_ = false;
    int dollsFor_ = 0;
    double dollsAt_ = -100;
    char dNames_[kDollsMax][kDollNameMax + 1] = {};   // the dolls' names being edited (rules.h)
    int dLevel_[kDollsMax] = {};                      // each doll's level: 0 AUTO, 1 to 10
    int dLevelServer_[kDollsMax] = {};
    int dProfile_[kDollsMax] = {}, dSeed_[kDollsMax] = {};   // its unit request (MPO+ profile: kUnitProfiles; the seed)
    bool dUnitDirty_[kDollsMax] = {};                 // a new unit asked for (made on the server when saved)
    int unitSlot_ = 0;                                // the doll whose unit TEAM SELECT shows (1 to 6, 0 none)
    Json unit_;                                       // its unit (unit-get)
    bool unitLoading_ = false;
    bool NoRealPlayer() const;
    const char* NoRoomText(const HostStatus& st) const;
    std::string WithPlayers(const char* question, int host) const;
    std::string DollsWait(const std::string& code, const std::string& why) const;
    bool NamesDirty() const;
    bool DollEditsDirty() const;

    // GAME REPORT and LOG (pages_logs.cpp)
    void LoadLog();
    void LoadReports();
    void LoadEvents();
    void EventsTick();
    void LastKicks();                  // on PLAYERS: the last day's
    void KickNews(const Json& e);      // an event: a kick ordered, or ended
    std::map<std::string, long long> kicking_;   // the players an ejection is under way for: when it was ordered
    void TechnicalRow(const char* id);
    std::string EventText(const Json& e, int* cat, int ofGame = -1) const;      // (ofGame: the event's host's game; -1: the host shown's)
    // gamefiles.cpp: the Game Report written on this PC, one file a day for each host
    struct GameFile { bool busy = false, more = false; std::set<std::string> atCursor; };
    std::map<std::string, GameFile> gameFiles_;                 // by "host:port#host"
    double gameFilesAt_ = -100;
    void GameFilesTick();
    int WriteGameFile(const std::string& key, const std::string& dir, long long since, const std::vector<Json>& events, int game);
    std::string GameFilesDir(int host) const;
    int logView_ = 0;                  // 0 the host's log, 1 problem reports, 2 the server's daily logs (logs, logs-get)
    void PageDailyLogs();
    Json logSources_;                  // {"bot1": [days], "doll3": [...], "manager": [...]}
    bool logSourcesLoaded_ = false;
    int logSrc_ = 0, logDay_ = 0, logLevel_ = 0;   // the source, the day (0 the newest), 0 all lines, 1 errors and warnings, 2 errors
    std::string dailyKey_;             // the source / day / level the lines are of
    std::vector<std::string> dailyLines_;
    int dailyTotal_ = 0, dailyFrom_ = 0;   // how many lines there are; the first one loaded
    bool dailyBusy_ = false, dayBusy_ = false;
    Json dailyAsk_;                    // the request the lines answer (source, day, level, find)
    bool logTech_ = false;             // LOG: the lines the program has no words for too (TECHNICAL LINES)
    char logFind_[64] = "", reportFind_[64] = "";
    std::string logFindOn_, logFindSeen_;  // the search in use; the text seen last, since logFindAt_
    double logFindAt_ = 0;
    std::vector<std::string> dayLines_;    // a day being saved
    void LoadDailyBefore(const std::string& key);
    void SaveDay(const std::string& src, const std::string& day, int from);
    void WriteLog(const std::string& name, const std::vector<std::string>& lines);
    std::vector<std::string> log_;
    bool logLoading_ = false;
    int logFor_ = 0;
    double logAt_ = -100;
    std::vector<Json> reports_;
    long long reportsNow_ = 0;
    bool reportsLoaded_ = false;
    std::string reportOpen_;
    std::vector<std::string> reportLines_;
    std::deque<GameReportLine> events_;
    int eventsFor_ = 0, reportFilter_ = 0;
    bool eventsLoaded_ = false;

    // HOSTS, PLAYERS, ACCOUNT, NETWORK, SERVER (pages_main.cpp, pages_setup.cpp)
    int nhGame_ = GAME_PLUS, nhPort_ = 0, nhSaved_ = 0;
    char nhId_[17] = "", nhPw_[17] = "";
    bool nhBusy_ = false, addHostOpen_ = false;
    int hostMenuFor_ = 0;
    std::string menuPlayer_;
    bool playerMenuOpen_ = false;
    char blackName_[17] = "", whiteName_[17] = "";
    char aId_[17] = "", aPw_[17] = "";
    bool aShow_ = false;               // SHOW WHAT I TYPE: the account's password in clear (HOST ACCOUNT, QUICK SETUP)
    bool aLoaded_ = false, aPwSet_ = false, aKeep_ = true;
    std::string aIdSet_;           // the account the server has for this host
    int aFor_ = 0;
    Json net_;
    bool netLoaded_ = false;
    char nGate_[64] = "", nStun_[64] = "", nWeb_[96] = "", nGatePort_[8] = "", nStunPort_[8] = "", nWebPort_[8] = "";
    char fLabel_[64] = "", fHost_[256] = "", fUser_[64] = "root", fPort_[8] = "22", fPass_[128] = "", fNewPass_[128] = "", fKey_[520] = "", fKeyPass_[128] = "";
    bool fUseKey_ = false, fRemember_ = true;
    int schedWant_ = -2;             // the daily restart chosen (minutes of the day here, -1 off), -2: as the server says
    double schedAt_ = 0;             // when it was chosen
    bool schedSent_ = false;
    int membersWant_ = -1;           // hosts and dolls at most as chosen (0 automatic), -1: as the server says
    double membersAt_ = 0;
    bool membersSent_ = false;
    void CheckBlock();                 // SERVER CHECK of SERVER (pages_check.cpp)
    bool checkOpen_ = false;
    Json sysinfo_;                     // the agent's `sysinfo`, asked at the press: the system's updates (1.21)
    bool EveryHostRead();              // server-get, asked every 30 s; false: not known (yet)
    void EveryHostBlock();             // the switches of every host (server-get, server-set), NETWORK's neighbours
    Json everyHost_;
    double everyAt_ = -100;            // when it was asked last
    void WholeServerBlock();           // RESTART THE SERVER, REMOVE MPO HOST
    void RebootServer(bool force);
    void Uninstall(bool force);
    double rebootAt_ = 0;              // the restart asked for (0 none), and the boot before it
    std::string rebootBoot_;
    bool uninstallKeep_ = true, uninstallBusy_ = false;
    bool uninstallGone_ = false;
    struct ServerHas { bool known = false; std::string disc[GAME_COUNT]; bool save[GAME_COUNT] = {}; } serverHas_;      // its discs and saves
    double serverHasAt_ = -1;
    bool serverHasBusy_ = false;
    void LookServerHas();
    std::string uninstallNote_;        // MPO Host was removed: what stayed
    // CUSTOM MAPS of SERVER (pages_maps.cpp)
    void MapsBlock();
    void MapsDemo(bool on);            // the pictures' state: his own maps in play, a refusal, a map not taken
    void MapsLoad(bool now);           // the agent's `maps`: every 30 s while the page is shown, every 2 s while it downloads
    Json maps_;
    double mapsAt_ = -100;             // when it was asked last
    bool mapsAsked_ = false, mapsSending_ = false, mapsBad_ = false;
    char mapsPath_[520] = "";          // the owner's folder or .zip
    std::string mapsNote_, mapsLeft_;  // what came of sending it, the maps not taken
    int aKept_ = 0;                  // HOST ACCOUNT's kept account shown
    char disc_[GAME_COUNT][520] = {};
    char save_[GAME_COUNT][520] = {};
    int orderDoll_ = 0, orderKind_ = 0, orderPlayer_ = 0;   // DOLLS, ORDERS TO A DOLL: the doll, the order, the player   // the owner's save folder of each game (QUICK SETUP gives it to the server)

    // ---- PANEL: the problem report (pages_report.cpp)
    struct ReportJob;
    void MakeReport(const std::string& server, const std::string& note);
    void ReportTick();                 // every frame: a finished report is said
    void ReportStop();
    void ReportBlock();                // the section of LOG and ABOUT
    std::shared_ptr<ReportJob> rzJob_;
    bool rzAsking_ = false;            // the server was asked for its part
    std::string rzDir_, rzPath_, rzNote_, rzError_;   // the folder, the last report, what is missing in it, why none was written
    Link loggedLink_ = Link::Idle;     // applog: the connection and the page noted last
    int loggedPage_ = -1;
    void LogTick();
    // ---- end PANEL

    // DOLL EDITOR (pages_editor.cpp): the dolls kept on this PC, the one edited, its soldier and slot
    void EditorLoad();
    void EditorSelect(int i);
    void EditorChanged();              // the doll edited changed: saved to its file
    std::string EditorDir() const;
    const Json& EditorCatalogue(int game);
    const dollart::Art& EditorArt(int game);
    const ui::ArtTex* EditorTex(const std::string& file);
    const ui::ArtTex* EditorFace(int game, const Json& cat, int type);
    const ui::ArtTex* EditorGear(int game, int code);
    void EditorUnitScreen(Json& p, int game, const Json& cat, const std::vector<doll::Problem>& probs);
    void EditorCharacters(Json& soldiers, int game, const Json& cat);
    void EditorSoldier(int si, int game, const Json& cat, const std::vector<doll::Problem>& probs, Json& soldiers);
    void EditorEquipment(Json& s, int si, int game, const Json& cat, const std::vector<doll::Problem>& probs);
    void EditorGive(const Json& p);
    int EditorGiveSlot(const Json& p) const;
    void DemoDollsOut();               // the picture of a doll put out of the room, of one its rules keep out
    void DollBackToGenerated(int slot);   // doll-set {slot, profile: null}: the DOLLS page's GENERATED UNIT
    std::vector<doll::Entry> edDolls_;
    bool edLoaded_ = false;
    int edSel_ = 0, edSoldier_ = 0, edSkill_ = 0, edSlot_ = -1, edGiveSlot_ = 1;
    std::string edGiveFor_;                    // the host and the doll that edGiveSlot_ was chosen for
    int edGivenSlot_ = 0;                      // a doll in the room that was given a unit under the name it has (PLAY IT NOW), 0 none
    int edGivenHost_ = 0;
    bool edGivenNew_ = false;
    int edPick_ = 0;                   // 1: the characters are open
    int edGroup_ = 0;                  // of them: 0 all, 1 the same on every disc, 2 this region's, 3 the game's own
    char edName_[kDollNameMax + 1] = {}, edSoldierName_[16] = {};
    std::string edNameOf_, edSoldierNameOf_;   // the doll / soldier those fields were filled from
    Json edWant_;                              // that soldier's LIFE, stamina, grades and skills as the owner set them: a
    std::string edWantOf_;                     // character with lower limits shows less, the next one gets them back
    void EditorRecruit(Json& soldiers, size_t i, int type, const Json& cat, int game);
    Json edCat_[GAME_COUNT];           // the server's unit-catalog for each game (Null: the program's own copy)
    std::string edCatFor_[GAME_COUNT]; // the server and host it came from
    bool edCatAsked_[GAME_COUNT] = {};
    double edCatAt_[GAME_COUNT] = {};
    std::vector<doll::Problem> edServer_;      // the server's reasons (profile-check, a refused give) for edServerKey_
    Json edFit_;                       // profile-check's fit: the profile in the room of the host shown
    std::string edServerKey_, edAskedKey_, edChangedKey_;
    double edChangedAt_ = -100;
    bool edCheckMissing_ = false;      // an agent without profile-check: the program's own check only
    dollart::Art edArt_[GAME_COUNT];
    std::string edArtDisc_[GAME_COUNT];
    std::map<std::string, ui::ArtTex> edTex_;  // the disc's pictures shown so far, by file
    unsigned edArtGen_ = ~0u;

    // QUICK SETUP's fields and run
    QuickRun qs_;
    char qsId_[17] = "", qsPw_[17] = "";
    bool newPwWanted_ = false;         // the server runs nothing before it has a new password
    bool packRead_ = false;
    std::string packVersion_;          // the server package beside this program (PackVersion, read once)
    int packMaps_ = -1;                // the package beside this program brings the custom maps' part (-1: not read yet)
    char qsRoomPw_[16] = "";           // the room's password lock, sent with the CREATE GAME settings (empty: not sent)
    int qsGame_ = GAME_PLUS;

    // the frame's state
    std::unique_ptr<ServerApi> server_;
    int page_ = PG_QUICK;
    std::string askText_;
    std::function<void()> askYes_, askNo_;
    QuickInput quickIn_;               // --quick: what it was given, the first try's steps when it pressed GO AGAIN
    std::string quickFirst_;
    double quickFailedAt_ = -1;
    std::string QuickReport() const;
    bool askOpen_ = false, trustShown_ = false;
    std::string toast_;
    bool toastErr_ = false;
    double toastAt_ = -100;
    ImTextureID logoTex_ = 0;
    float logoW_ = 0, logoH_ = 0;
    unsigned assetsGen_ = ~0u;
    int artGame_ = -1;
    ImTextureID artTex_[assets::ART_COUNT] = {};
    ImTextureID fontTex_ = 0;
    std::vector<std::pair<int, std::string>> pendingDisc_;   // (game, image) to load from the cache at start
    std::vector<std::pair<int, std::string>> refreshDisc_;   // of these, caches of an older version, to be taken again

    // the made-up server of the screenshots; the real one of the live pictures
    bool demo_ = false, live_ = false, liveTrust_ = false;
    int demoGame_ = GAME_PLUS;
    SshConfig liveCfg_;
    int demoDialog_ = 0;
    float demoScroll_ = 0;
};
