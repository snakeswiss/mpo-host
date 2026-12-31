# MPO Host build 1.00

MPO Host installs, sets and watches your SaveMGO dedicated hosts for METAL GEAR SOLID PORTABLE OPS (MPO) and
PORTABLE OPS PLUS (MPO+), with their bots (dolls), on a Linux server you rent. The program talks to that server
over SSH only, through the server's agent (`mpohost-agent`). It looks like the games' own online menus
(INFRASTRUCTURE / INFRASTRUCTURE+) in a theme after Portable Ops.

## Pages

- QUICK SETUP: the server's address, user (root, or one who may use sudo) and password (or key), the host's game (MPO or
  MPO+), its SaveMGO account, your disc image and save, GO: connect, trust the server's key, install the server program,
  add the host, its settings, its dolls, start, online. A host already there keeps its settings and dolls; it is not
  restarted without asking when players are in its room.
- DASHBOARD: the host shown (state, game type, rule and map, round, players and dolls), every host, the server.
- HOSTS: the server's hosts (up to 4), one game each in SaveMGO's lobby, MPO or MPO+ side by side; add, start,
  stop, restart, remove.
- PLAYERS: live players (team, soldiers left of 4, kills, points, ping), kick, blacklist, whitelist.
- DOLLS: how many (one seat kept for a real player), the team, the automatic level's bounds, the lowest level in a
  ranked game (5 by default, never below 3); each doll's name (SAVEMGO_BOT_1, SAVEMGO_BOT_2 ... by default,
  renamable before the game or live; a name without BOT is allowed with a warning), its level (1 to 10 or AUTO) and its unit (MPO: 4 soldiers, any recruit, up to 210 HP and
  rank S as far as the game allows each character, ATHLETE, ARTIST, QUARTERBACK, SCOUT; MPO+: up to 4
  characters of any kind, up to 449 HP, S2 / S3), shown as the
  games' TEAM SELECT; the dolls in the game now. Dolls have no SaveMGO account.
- CREATE GAME: the game type first (UNRANKED, VIRTUAL COMBAT, the default: no statistics reach SaveMGO; or RANKED,
  REAL COMBAT: only the real players' results count), then every row of the games' own CREATE GAME (BASIC INFO,
  RULES AND MAP LIST with 16 rounds and SaveMGO's custom maps on MPO+, DETAILED SETTINGS, HOST INFO, WEAPON / ITEM
  LIMITS, TEAM SELECT), applied to the dolls as to the players.
- GAME REPORT, LOG (the host's journal, the server's daily logs, problem reports), HOST ACCOUNT, NETWORK, SERVER
  (install or update the server program), OPTIONS, ABOUT.
- SAVE A PROBLEM REPORT (on LOG and ABOUT): one .zip in Documents/MPO Host/Reports to send to whoever helps you: this
  program's log, the server's logs of the last 3 days, the settings, the dolls' levels, the versions. Accounts,
  passwords, IP and MAC addresses and players' names are hidden in it; saves and disc images are never in it. The
  program sends it to nobody.
- Eleven languages: English, French, German, Italian, Spanish, Portuguese (Brazil), Russian, Japanese, Korean,
  Chinese (simplified and traditional) (OPTIONS). Korean and Chinese use the computer's own font (Windows: Malgun
  Gothic, Microsoft YaHei, Microsoft JhengHei; Linux: Noto Sans CJK); without one, put Noto Sans CJK (SIL OFL) in a
  "fonts" folder next to the program.

## The server

An x86-64 Linux server, tried on Ubuntu 24.04 (another system gets a warning), signed in as root or as a user
who may use sudo (with or without a password). SERVER, INSTALL (or QUICK SETUP) sends `server.tar.gz`, next to this
program (install.sh and the host's scripts), and your disc images, then runs install.sh. A disc image is sent only when the server does not hold it already.

`MPO-Host --agent-check root@<address> --key <file>` runs, step by step, the calls the pages make against a server
and prints what passes and what fails (it adds two test hosts and removes them).

## Your discs: the games' menu art and sounds

Nothing of the games ships with MPO Host. OPTIONS, YOUR DISC IMAGES: give your own disc image (ISO or CSO, US, EU
or JP) of each game and TAKE THE ART AND SOUNDS. The program reads the online menus' art (the weapons pattern,
the hatch bar, the FOX HOUND emblem), the menu font sheets, the menu text (the map names) and renders the five
menu sounds (cursor, confirm, back, tab, error) into its cache on this PC. Without a disc it draws its own
imitation of the style and plays its own synthesised clicks.

Command line (no window): `MPO-Host --extract <disc image> <cache folder>`, `MPO-Host --probe <file> <folder>`.

## Building

On Linux: `bash build_linux.sh` (gcc, cmake, perl, git, python3, X11 headers) makes `MPO-Host` and its tarball;
`bash build.sh` (mingw-w64) makes `MPO Host.exe` and its zip. `DEPS=<folder>` keeps the fetched libraries out of
the source tree; `JOBS=2` on a small machine; `SERVER_PKG=<folder>` (the server package, host/make_package.sh) is
put in the package as `server.tar.gz`. `MPO-Host --shots <folder>` draws every page with a made-up example server at
1920 x 1080 (`--disc-cache <cache folder>` with a disc's art; `--live <user>@<address> --key <file>` from a real
server); `--selftest <folder>` checks the layout.

## Licenses

Dear ImGui (MIT), GLFW (zlib), libssh2 (BSD), OpenSSL (Apache 2.0), miniaudio (MIT-0), stb (MIT), Barlow
Condensed, M PLUS 1p, Fira Sans Condensed and Fira Mono (SIL OFL 1.1). SaveMPO: a non-commercial fan preservation project, not
affiliated with Konami.
