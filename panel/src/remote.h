// The real server (remote.cpp, SshServer) and its agent's commands (agent_map.cpp): the pages' commands of
// server_api.h turned into `mpohost-agent` command lines (the project's notes "Agent commands") and its answers into the
// pages' shapes (the project's notes).
#pragma once
#include "server_api.h"
#include <atomic>
#include <condition_variable>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

// one agent call: its command line (without sudo), its input, how long it may take, what the answer needs to be read
struct AgentCall {
    std::string line, input;
    int timeoutMs = 120000;
    Json ctx;                          // the page's arguments, for agent::Answer
};

namespace agent {
// a page's command -> the agent's call; false: refused here (err: "@key|arg")
bool Map(const std::string& cmd, const Json& args, int host, AgentCall& call, std::string& err);
bool Writes(const std::string& cmd);               // it changes something on the server (noted in the program's log)
// the agent's answer ({"ok": true, ...}) -> the page's answer; false: err
bool Answer(const std::string& cmd, const Json& answer, const Json& ctx, Json& out, std::string& err);
// the agent's error answer ({"ok": false, ...}) -> "@key|arg|arg" (the program's strings) or its text
std::string Error(const Json& answer);
std::string Rows(const std::string& keys);         // "password,mode": the settings by the names of their rows on CREATE GAME
std::string VersionLine();                         // answers {"ok": true, "agent": ...} when the agent is installed
void Version(const Json& v, HostStatus& s);        // what that answer says (the agent's version, the hosts)
std::string WatchLine(int host, double since);     // the host shown and the server, a line a second, with the events since
std::string StatusLine(int host);                  // the same once (an agent before the contract's 1.2: polled every second)
std::string HostsLine();                           // the server's hosts (when the host shown does not exist)
void Hosts(const Json& hosts, HostStatus& s);      // its answer -> the status's list of hosts
void Status(const Json& status, HostStatus& s);    // its answer -> the status
std::string EventsLine(int host);                  // the host's Game Report since a time ({"since": ms} on stdin)
// installation
// false: err (not x86_64); a system the server side was not tried on ("ubuntu 24.04" ...): warning, and the installation goes on
bool ServerFits(const std::string& arch, const std::string& system, std::string& err, std::string& warning);
std::string InstallRoot();                         // where the server program lives (its disk's free space is checked)
std::string StageDir(const std::string& home);     // where the package is sent before install.sh runs: the user's own folder
std::string InstallCheckLine();                    // what is installed: the disc images the server holds (id, size)
// MGO1 Host on that server (the package's mgo1.sh, run as text: nothing is written there): "@q_mgo1|<hosts>|<dolls>|<ports>" when it runs, else ""
std::string Mgo1Line(const std::string& script);
std::string Mgo1Question(const std::string& answer);
std::string InstallLine(const std::string& stage, const std::vector<std::pair<std::string, std::string>>& discs,
                        const std::vector<std::string>& saves);   // saves: the names of the .zip files in <stage>/saves
}  // namespace agent
