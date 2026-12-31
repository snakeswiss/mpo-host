// The program's settings (config.ini in plat::ConfigDir: %APPDATA%\MPO Host on Windows, ~/.config/MPO Host on
// Linux): the servers and the SaveMGO accounts it remembers, their passwords kept encrypted (plat::Protect: DPAPI
// for the Windows user; AES-256-GCM with a key only the user can read on Linux), the CREATE GAME settings it keeps
// (the last ones saved for each game, the presets; their password locks encrypted the same way), the disc images
// the menu art and sounds come from, and where the Game Report of each host has been written on this PC.
#pragma once
#include <map>
#include <string>
#include <vector>

enum GameKind { GAME_MPO = 0, GAME_PLUS = 1, GAME_COUNT };   // Portable Ops, Portable Ops Plus

struct ServerEntry {                 // a server the program connects to (SSH)
    std::string label;               // a name of the owner's, else the address
    std::string host;
    int port = 22;
    std::string user = "root";
    bool useKey = false;
    std::string keyPath;
    bool remember = true;
    std::string password;            // clear in memory only
    int hostId = 1;                  // the host managed last
    std::string Key() const { return host + ":" + std::to_string(port); }
    std::string Name() const { return label.empty() ? host : label; }
};

struct AccountEntry {                // a SaveMGO account kept for the hosts
    std::string id;
    std::string password;            // clear in memory only
};

struct GamePreset {                  // CREATE GAME settings kept on this PC
    std::string name;                // a preset's name (the last settings saved: none)
    int game = GAME_PLUS;            // the game they are for
    std::string settings;            // the settings as JSON (GameSettings::ToJson), the password lock left out
    std::string password;            // the password lock: clear in memory only
};

struct Config {
    std::string language = "en";
    float scale = 1.0f;
    std::vector<ServerEntry> servers;
    int current = -1;                // the server connected last (index in servers)
    std::vector<AccountEntry> accounts;
    std::string fingerprints;        // "host:port=SHA256:...;..."
    std::string disc[GAME_COUNT];    // the owner's disc image (ISO or CSO) of each game: the menu art and sounds
    std::string save[GAME_COUNT];    // the owner's save folder of each game (<DISC>NNN): the host's save on the server
    bool discArt = true;             // the menu art taken from the disc (else the program's own drawing)
    bool sound = true;               // the menu sounds on the clicks
    int soundVolume = 60;            // 0..100
    std::string lastPage;
    std::string reportDir;           // the Game Report's folder on this PC (empty: <Documents>/MPO Host/Game Report)
    int reportFilter = 0;
    std::map<std::string, long long> reportAt;   // "host:port#host" -> the last event written to this PC's files (ms)
    GamePreset lastGame[GAME_COUNT]; // the last CREATE GAME settings saved, per game (settings empty: none yet)
    std::vector<GamePreset> presets; // named settings, kMaxPresets at most
    static constexpr int kMaxPresets = 20;

    bool proof = false;              // --selftest, --shots, --live, --quick: the owner's own settings file is never written
    void Load();
    void Save() const;
    std::string TrustedFp(const std::string& host, int port) const;
    void Trust(const std::string& host, int port, const std::string& fp);
    ServerEntry* Current() { return current >= 0 && current < (int)servers.size() ? &servers[current] : nullptr; }
    int FindServer(const std::string& host, int port) const;
    void KeepAccount(const std::string& id, const std::string& password);
    void ForgetAccount(const std::string& id);
    void ForgetServer(int i);
    int FindPreset(const std::string& name) const;   // its index (the name in any case), -1: none
    std::string ReportDir() const;
    std::string CacheDir() const;                    // the art and sounds taken from the discs (<config>/cache)
    static std::string Dir();
    static std::string DocumentsDir();
};
