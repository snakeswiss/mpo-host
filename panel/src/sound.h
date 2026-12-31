// The menu sounds on the program's clicks: the cursor, confirm, back, tab and error sounds of the games' own
// menus, rendered from the owner's disc into the cache (assets.h), one set per game: the set of the game of the
// host shown plays. No disc for that game: the program's own synthesised clicks (the project's launcher's,
// LauncherAudio.cpp: a 30 ms tick at 1.8 kHz, two notes rising, two notes falling, a glide, a low double buzz).
#pragma once
#include <string>

namespace sound {

enum Id { CURSOR, CONFIRM, BACK, TAB, FAIL, COUNT };
enum Source { OWN, DISC };

void Init();                                      // the synthesised set (always there)
void SetDiscSounds(int game, const std::string& folder);   // a cache folder (its sounds/*.wav), "" none
void SetGame(int game);                           // the game whose set plays
void Set(bool on, int volume);                    // volume 0..100
void Play(Id id);                                 // nothing when off
Source SourceOf(int game);
void Shutdown();
// MPO-Host --own-sounds <folder>: the synthesised set as cursor.wav ... (checks); how many were written
int WriteOwn(const std::string& outDir);

}  // namespace sound
