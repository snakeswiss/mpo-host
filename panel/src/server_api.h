// Every call MPO Host makes to its server goes through ServerApi (the project's notes: the commands and their answers).
// Two implementations: SshServer (remote.cpp), the real server over SSH, whose every MPO host command is a call of the
// server's agent `mpohost-agent` (agent_map.cpp, the project's notes "Agent commands"); StubServer (server_stub.cpp), a
// made-up server kept in this program's memory, for the screenshots and the layout check only (--shots, --selftest).
#pragma once
#include "json.h"
#include "ssh.h"
#include <functional>
#include <memory>
#include <string>
#include <vector>

struct HostEntry {                 // one host of the server: one game in SaveMGO's lobby, run by a host bot
    int id = 0, game = 1, port = 0;   // game: 0 MPO, 1 MPO+; port: its UDP port (5730 on)
    std::string account, name, state = "offline", reason;   // state: online, starting, offline
    int players = 0, maxPlayers = 6, dolls = 0, reports24h = 0;
    bool enabled = false, ranked = false;
    std::string disc;              // the disc image it runs (ULUS10290 ...)
};

struct PlayerEntry {
    int slot = 0;
    std::string name;
    bool doll = false, host = false;
    int dollSlot = 0;              // a doll's slot (1 to 6), 0 not a doll or not known
    int team = -1, ping = -1, kills = 0, deaths = 0, points = 0;
    float level = 0;               // a doll's level now (its automatic level), 0 not known
    int soldiersLeft = -1;         // of the 4 the player brought (Team Select), -1 not known
};

struct HostStatus {
    bool valid = false;
    std::string agent;             // the server program's version ("build 1.00 <12 hex>"; the stub's "stub build 1.00")
    std::string package;           // the version line of the server package it was installed from ("": before the agent's contract 1.9)
    std::string program;           // the host program it runs (mpo-host, or mpo-test on a test server)
    bool unitsOff = false;         // its package cannot write the dolls' own units (version: features.unit false; an older agent says nothing)
    bool mapsOff = false;          // its game program cannot load SaveMGO's custom maps (version: features.custom_maps false)
    std::string feed;              // how the host's status came: "watch" (the agent's stream), "poll" (an older agent), "" (none yet, or the example)
    std::vector<HostEntry> hosts;
    bool hostsRead = false;        // the server has answered with its hosts (until then: not known, not "none")
    int host = 1;                  // the host shown
    // the host shown, its game now
    std::string state = "offline", reason, room, lobby;
    int rule = -1, map = -1, round = 0, rounds = 0, timeLeftS = -1, gameAgeS = -1, maxPlayers = 6;
    std::string bootId;            // another one after every restart of the server (contract 1.21)
    Json pace;                     // the game's clock against the real one (PaceLine)
    Json budget;                   // of the server: how many hosts and dolls it holds (contract 1.18; empty: an older agent)
    Json start;                    // while it starts: where its game stands on its way into the room (startway.h), else empty
    bool ranked = false;           // the game type: REAL COMBAT (RC) is ranked, VR unranked (the default when dolls play)
    int locked = -1;               // the running room asks for a password: 1 yes, 0 no, -1 an agent that does not say it
    std::string disc;
    std::vector<PlayerEntry> players;
    int dollsSet = -1, dollsRunning = -1, dollsInRoom = -1;   // -1 not known
    std::string dollsWaitCode, dollsWaitWhy;   // why fewer dolls run than are set ("" none)
    double hostPct = -1, dollsPct = -1;        // the host's and its dolls' share of the machine's CPU
    std::vector<std::string> black, white;
    bool whiteOnly = false;
    bool kickOk = false;           // KICK may be used on the disc of the host shown (status, HOSTOPS.md 1.7: opened disc by
                                   // disc once an ejection was proven right there); an agent that does not say it: false
    std::string kickWhy;           // why not: "@kick_off_disc|<disc>", "@kick_off_mpo" ("": an agent before 1.10)
    bool listsOk = false;          // the automatic lists may be turned on (lists_ok, 1.10; the black list, 1.12)
    bool whiteOk = false;          // WHITELIST ONLY may be turned on (white_ok, 1.12)
    int listsAuto = -1;            // the lists eject by themselves (lists_auto): 1 on, 0 off (the owner turns it on), -1
                                   // an agent without the switch
    // the server
    std::string os, arch, firewall, schedule = "off";
    double cpu = -1, diskFreeGb = 0;
    int cores = 0, memTotalMb = 0, memAvailMb = 0, uptimeS = 0;
    std::vector<double> load;
};

enum class Link { Idle, Connecting, Connected, NeedTrust, KeyChanged, AuthFailed, Unreachable, Error };

// what an installation sends: the server package's folder (install.sh and the rest) and the owner's disc images
// (disc id such as ULUS10290, the image's path on this PC)
struct InstallSources {
    std::string serverDir;             // the server package: its folder, or server.tar.gz (packstream.h)
    std::vector<std::pair<std::string, std::string>> discs;
    std::vector<std::pair<std::string, std::string>> saves;   // (disc ID, the owner's save folder): install.sh --save
    bool stopMgo1 = false;             // the owner's yes: MGO1 Host, which runs there, is stopped first (install.sh --stop-mgo1)
};

struct InstallProgress {
    bool running = false, done = false, ok = false;
    int step = 0, steps = 0;
    float fraction = 0;
    std::string phase;             // "@key|arg"
    std::vector<std::string> lines;
    std::string error;
    std::string ask;               // ended before anything was sent, with a question for the owner ("@q_mgo1|...": yes, and it is begun again)
    // the game program built on the server from the owner's disc (the first time: 40 minutes to an hour; the project's notes)
    std::string buildStage;        // its step now (deps, source, overlay, engine, discs, analyze, codegen, compile, check), "" none
    int buildPct = 0;
    uint64_t buildSince = 0;       // when it began (plat::TickMs)
};

class ServerApi {
public:
    using Done = std::function<void(bool ok, const Json& answer, const std::string& error)>;   // error: "@key|arg"
    virtual ~ServerApi() = default;
    virtual bool IsStub() const = 0;            // its MPO host commands are the stub's
    virtual bool HasSsh() const = 0;            // a real SSH connection behind it
    virtual void Start(const SshConfig& cfg) = 0;
    virtual void Stop() = 0;
    virtual bool Running() const = 0;
    virtual Link link(std::string* msg = nullptr) const = 0;
    virtual std::string pendingFingerprint() const = 0;
    virtual HostStatus status() const = 0;
    virtual bool NewPasswordTaken() const { return false; }   // the server took SshConfig::newPassword at this sign-in
    virtual void SetHost(int id) = 0;
    virtual int Host() const = 0;
    // a command of the pages (host-add, settings-get, settings-set, dolls-get, dolls-set, ...); done runs on the UI
    // thread (Pump)
    virtual void Call(const std::string& cmd, const Json& args, Done done) = 0;
    virtual void SetPackage(const InstallSources&) {}   // what Install sends
    virtual void Install(bool update) = 0;      // the server program installed or updated
    virtual void CancelInstall() = 0;
    virtual InstallProgress install() const = 0;
    virtual std::vector<Json> TakeEvents() = 0; // the Game Report's new events of the host shown
    virtual void Pump() = 0;
};

// STUB: the made-up server. connected: as if signed in already (the layout check, the screenshots)
std::unique_ptr<ServerApi> MakeStubServer(bool connected);
// the real server: SSH, the server's agent
std::unique_ptr<ServerApi> MakeSshServer();
// the stub's made-up host for the screenshots: a plausible server with two MPO+ hosts and one MPO host
void StubShowcase(ServerApi& api);
