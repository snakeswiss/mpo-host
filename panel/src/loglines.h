// The server's log in the owner's words (loglines.cpp): what its own programs write of a host's day (mpohost-run, mpohost.sh,
// mpodoll-manager), in the program's language; every other line is a technical one, which TECHNICAL LINES shows.
#pragma once
#include <string>

// a log line (its time and level taken off) as a message of the program ("@key|arg|..", i18n.h TrMsg); "": not known; "-": known, and
// of no use to an owner (another line says it)
std::string LogKey(const std::string& line);
