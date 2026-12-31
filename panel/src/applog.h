// The program's own log (applog.cpp): what the owner's program did (start, connection, installation, QUICK SETUP's steps,
// the calls the server refused, the messages shown), for the problem report (report.h). A file in the settings folder,
// logs/program.log, the last sessions together, 512 KB at most.
// Never handed to it: a password, an account id, a player's name, an address (the callers log the command and the code of
// an error, not its data); the report masks it all the same.
#pragma once
#include <string>

namespace applog {
void Open(const std::string& dir);                      // the file in that folder (never called: kept in memory only)
void Line(char level, const std::string& text);         // 'I', 'W' or 'E'; any thread
void Failed(const std::string& cmd, const std::string& error);   // a refused call: the command, the error's code; its
                                                        // arguments only for the commands whose arguments are not private
std::string Text();                                     // the whole log, oldest line first
}  // namespace applog
