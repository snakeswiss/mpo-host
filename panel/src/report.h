// The problem report: one .zip the owner sends to whoever helps him: this program's part (versions,
// system, its log) and the server's (the agent's support-bundle, the project's notes: the logs of the host and the dolls,
// the room's settings, the dolls' levels). Everything goes through Redact, then the finished .zip is opened again and
// searched: one private thing left in it and nothing is written.
// Never in it: account ids and passwords, any other password, MAC addresses, IP addresses other than 127.x, the players'
// names and SaveMGO ids, the user's and the computer's names, saves, disc images, keys.
#pragma once
#include "zipstore.h"
#include <string>
#include <vector>

namespace report {

struct Private {
    std::vector<std::string> passwords;   // hidden wherever they stand, in any case (3 characters and more)
    std::vector<std::string> words;       // account ids, the server's address and user (any case)
    std::vector<std::string> soft;        // this PC's user and name: as whole words only (a user may be called "map")
    std::vector<std::string> names;       // players' names, as the game writes them
};

// what stays readable of a text (the masks: ***, PLAYER, ID-<n>, x.x.x.x, xx:xx:xx:xx:xx:xx)
class Redactor {
public:
    explicit Redactor(const Private& p);
    void Learn(const std::string& path, const std::string& text);   // the players' names and ids a server file tells
    std::string Clean(const std::string& text) const;
    // "" when nothing private is left in it, else what kind ("password", "account, address or name", "player", "id", "address")
    std::string Left(const std::string& text) const;
private:
    void AddName(const std::string& n);
    void AddId(long long id);
    std::vector<std::string> passwords_, short_, words_, soft_, names_;      // short_: passwords of one or two signs, hidden where they stand alone
    std::vector<long long> ids_;
};

// own: this program's files (path, text); server: the agent's .tar.gz ("" when there is none).
// false: why holds the program's message ("@key|arg") and zip stays empty
bool Build(const FileList& own, const std::string& server, const Private& priv, std::string& zip, std::string& why, int* files = nullptr);

std::string System();         // "Windows 11 Pro 23H2 (build 22631), x86_64", "Ubuntu 24.04.1 LTS, x86_64"
std::string UserName();       // this PC's user and name: to be hidden
std::string ComputerName();

// --report-test <folder>: a report made of invented files full of private data, and the same without the masking
// (raw.zip), for tests/panel/check_report.py, which opens both; 0 when the program's own search finds nothing left
int Test(const std::string& folder);

}  // namespace report
