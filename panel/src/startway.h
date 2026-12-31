// Where a starting game (a host's or a doll's) stands on its way into the room: `start` of the agent's status and dolls-get
// (the project's notes, the project's notes), in the program's language.
#pragma once
#include "json.h"
#include <string>

// "Log-in (6 of 17).", with the game's own error message or the lobby's slowness behind it; a step this program does not
// know: the server's own English words; "" when the game is not on its way
std::string StartLine(const Json& start);
// `pace` of the status (contract 1.18): "" while the game keeps its speed, else how slow the room runs and what helps
std::string PaceLine(const Json& pace);
std::string PaceWords(int percent, int takeOut);       // the same from the Game Report's event `slow`
// how far, 0 to 1; -1 when the game is not on its way
float StartFraction(const Json& start);
