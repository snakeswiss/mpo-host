English | [日本語](README.ja.md)

# MPO Host

MPO Host keeps a game of METAL GEAR SOLID: PORTABLE OPS (MPO) or PORTABLE OPS PLUS (MPO+) open on SaveMGO day and night,
from a Linux server you rent. Bots, the **dolls**, fill the empty seats and play by the same rules as real players. A
desktop program sets it all up: fill in one page, press GO.

**Download:** [Windows](https://github.com/snakeswiss/mpo-host/releases/latest/download/MPO_Host_windows.zip) | [Linux](https://github.com/snakeswiss/mpo-host/releases/latest/download/MPO_Host_linux-x86_64.tar.gz) (build 1.00 beta 3q, 31 December 2026; [all versions](https://github.com/snakeswiss/mpo-host/releases)). This is the public version: see [What is public](#what-is-public).

![A doll hunts, aims and takes a headshot on WESTERN WILDERNESS](docs/img/play/headshot.gif)

> A free, non-commercial fan project of the SaveMGO community, not affiliated with, endorsed, sponsored or approved by
> Konami Digital Entertainment Co., Ltd. or Sony Interactive Entertainment. METAL GEAR, METAL GEAR SOLID and KONAMI are
> trademarks or registered trademarks of Konami Digital Entertainment Co., Ltd. PSP and PlayStation are registered
> trademarks of Sony Interactive Entertainment Inc.
>
> **This repository and its downloads hold no code and no data of the games.** The host is built **on your own server
> from your own disc**: what is built from it is yours to use, not to share.

## What it is

**The host** runs the game's own code, built from your disc, without a screen. It opens a room in SaveMGO's lobby, and
players on PSP and PPSSPP join it like any other room. By default it does not play and takes no seat.

**The dolls** are bots that take the empty seats. Each one is a whole game of its own with a virtual player at the pad:

- They know only what a player knows: their own screen and their team's radar. No aim through walls, no reading of
  positions, and never faster than a person's reaction (0.25 second at the highest level, 0.15 when they expect somebody there).
- They keep moving: a step to the side or a run, the lock, three rounds at the head in first person, and off again. They
  strafe while they shoot, follow an RPG-7 with a revolver on the man on the ground, throw grenades, and reload in cover.
- They play the objective in every rule: DEATHMATCH, TEAM DEATHMATCH, CAPTURE MISSION, TEAM CAPTURE MISSION and
  SHOOTING RANGE. In Real Combat they save their soldiers with the fulton or the white flag, as a player does.
- They answer a greeting, a salute and the team's radio calls.
- They start strong and adapt: up against somebody stronger, down against somebody weaker, or stay at a fixed level from
  1 to 10.
- They leave when a real player needs the seat, and without a real player in the room they wait instead of playing among
  themselves.
- They are easy to recognise: SAVEMGO_BOT_1, SAVEMGO_BOT_2 and so on, unless the host renames them.

**MPO Host**, the program, installs, configures and watches everything over SSH. It runs on Windows and Linux, in 11
languages.

| | |
|---|---|
| ![A doll plays NAKED SNAKE](docs/img/play/snake.gif) | ![A doll plays GENE](docs/img/play/gene.gif) |
| NAKED SNAKE on the hunt | GENE rolls out of cover |

## What is public

This repository holds the desktop program, the dolls' brain, their navigation and the server's scripts. MPO Host also has a
**private part** that is not published: the lobby side and the host program's source. The code of SaveMGO's servers and of its
plugin is not here either.

| | Public version | Complete version |
|---|---|---|
| Look after a server on which MPO Host is already installed | yes | yes |
| Install a new host | no, the program says so before anything is sent | yes |
| Read and change the program, the brain and the navigation | yes | yes |

The rest of this page describes the complete version.

## Requirements

- **Your own disc image** of the game to host, MPO or MPO+, US, EU or JP version (`.iso` or `.cso`). One disc is enough.
- **A save** of that game made with that disc, after its first mission (the `PSP/SAVEDATA/ULUS10290001` kind of folder).
- **A SaveMGO account for the host**, apart from the one you play with. It is made in the game itself: INFRASTRUCTURE,
  then CREATE ACCOUNT. The dolls need none.
- **A Linux server**: see [Which server to rent](#which-server-to-rent).
- For the program: Windows 10 or 11 (64-bit), or Linux.

## Quick start

1. Rent a server: x86-64, **Ubuntu 24.04**, root access, 2 cores and 4 GB of memory or more, 10 GB of free disk, a public
   IPv4, UDP 5730 to 5733 open. You get an address and a password.
2. Unzip the whole folder of MPO Host's complete version, for Windows or Linux, and
   start `MPO Host.exe` (Windows) or `MPO-Host` (Linux). It opens on QUICK SETUP.
3. Fill in the page and press **GO**: the server's address and password, the host's SaveMGO account, your disc image and
   your save.

GO installs everything, opens the room and brings in the dolls. The first time, the server builds the host from your
disc: about 12 minutes on 4 cores, about half an hour on 2, plus the time your connection needs to send the disc. An
update takes one to two minutes. If a step fails, the page says why and what to do; GO again goes on from there.

| | |
|---|---|
| ![QUICK SETUP: one page and GO](docs/img/mpohost/quick_setup.png) | ![QUICK SETUP at work](docs/img/mpohost/quick_setup_running.png) |
| One page and GO | The steps, one after the other |

To try it among friends first, give the room a password on that page. Once the room is online you can turn your PC off.

## How it works

```
   your PC                       your rented server                              SaveMGO
┌────────────┐   SSH    ┌──────────────────────────────────────┐    lobby    ┌───────────┐
│  MPO Host  │ ───────► │  host: the game, no screen, no seat  │ ──────────► │ the lobby │
│ (program)  │          │  doll 1 ┐                            │             └─────┬─────┘
└────────────┘          │  doll 2 ├ each its own game + brain  │                   │ room list
                        │  doll 3 ┘                            │ ◄──────────  players on PSP
                        └──────────────────────────────────────┘   UDP 5730     and PPSSPP
```

- A room has 6 seats. One always stays free for a real player, so one player meets up to 4 dolls, two players 3, and so on.
- The dolls join through a small lobby of their own on your server. SaveMGO never sees them: no accounts, no statistics.
- Rooms are **unranked** by default: no statistics leave the server. A ranked Real Combat room is your choice; then only the
  real players' results count.
- If the room is lost or the server restarts, the host comes back by itself.
- SaveMGO's custom maps (MPO+) are fetched by the server itself when one is in your map list.

## Which server to rent

Players connect to your server, so its place decides their ping. All rooms show up in the same SaveMGO lobby: name yours
by region (`EU PLUS 1`, `US PLUS 1`, `JP PLUS 1`).

Every host and every doll is a whole game, and one core carries four of them. A full room is the host and 4 dolls: 5 games.
MPO Host never starts more than the server can carry.

| Region | Server | Where | Cores, memory | Full rooms | Price a month |
|---|---|---|---|---|---|
| Europe | Hetzner CX23 | Germany, Finland | 2, 4 GB | 1 | 5.49 EUR |
| Europe | Hetzner CX33 | Germany, Finland | 4, 8 GB | 3 | 8.49 EUR |
| USA | OneProvider EPYC 2 vCores | Ashburn | 2, 8 GB | 1 | 22 USD (regular price 37) |
| USA | OneProvider EPYC 4 vCores | Ashburn | 4, 16 GB | 3 | 40 USD (regular price 50) |
| USA | Hetzner CPX21 | Ashburn, Hillsboro | 3, 4 GB | 2 | 37.49 USD |
| Japan | Vultr Regular 2 vCPU | Tokyo, Osaka | 2, 4 GB | 1 | 20 USD |
| Japan | Vultr Regular 4 vCPU | Tokyo, Osaka | 4, 8 GB | 3 | 40 USD |
| Japan | ConoHa VPS 4 GB | Tokyo | 4, 4 GB | 3 | 3,608 JPY |

Prices are **per month**, checked in December 2026: Hetzner and Vultr before tax (Hetzner's IPv4 address about 0.50 EUR
more), ConoHa tax included. Prices and stock change, and Hetzner's cheapest plans are sometimes sold out: look at the
provider's site before you order.

Any other provider will do if the server is x86-64 (**not Arm**, such as Hetzner's CAX) with Ubuntu 24.04, 2 cores, 4 GB of
memory, 10 GB of free disk, a public IPv4 and incoming UDP 5730 to 5733. If you want one server only, the west of the
United States reaches both America and Japan; Ashburn is nearer to Europe.

To stop paying, delete the server at your provider: a rented server is paid for even when no host runs on it.

## Screenshots

| | |
|---|---|
| ![The dashboard](docs/img/mpohost/dashboard.png) | ![The players](docs/img/mpohost/players.png) |
| The dashboard: the room, its map, who is in it | Players and dolls live; kick, blacklist, whitelist |
| ![The dolls](docs/img/mpohost/dolls.png) | ![The doll editor](docs/img/mpohost/doll_editor_unit.png) |
| Dolls: how many, how strong, their names and orders | The doll editor: up to 4 soldiers, their skills and weapons |
| ![Create Game](docs/img/mpohost/create_game.png) | ![The Game Report](docs/img/mpohost/game_report.png) |
| CREATE GAME: every setting of the game, up to 16 rounds | The Game Report: what happened, with the time |

## When something goes wrong

- **UDP port closed (P519):** allow UDP 5730 incoming in your provider's firewall, then START HOST.
- **The account is refused:** try the same ID and password in the game. They hold capitals and digits only.
- **You do not see the room:** you must play the same game. An MPO+ room does not show in MPO.
- **The room list shows C.BASE:** that is how it shows each of the game's own maps, on every host. The round is played on the
  map you chose.
- Anything else: page LOG, **SAVE A PROBLEM REPORT**. Accounts, passwords, addresses and players' names are hidden in it.

The whole guide, from renting a server to playing, comes with the program: [`README.txt`](panel/guide/README.txt).

## Building

With the complete version there is nothing to build: QUICK SETUP builds the host on your server. To build the program yourself on Ubuntu 24.04:

```bash
git clone https://github.com/snakeswiss/mpo-host.git && cd mpo-host
bash host/make_package.sh --public --out out/server --label source    # the server package, without the private part
SERVER_PKG=$PWD/out/server bash panel/build_linux.sh                  # the Linux program
SERVER_PKG=$PWD/out/server bash panel/build.sh                        # the Windows program (needs g++-mingw-w64-x86-64)
```

A host built from a disc contains the game's code: keep it for your own servers.

## Documentation

| Document | What it covers |
|---|---|
| [`panel/guide/README.txt`](panel/guide/README.txt) | The guide: from A to Z, day to day, when something goes wrong |
| [`panel/README.md`](panel/README.md) | The program: every page |
| [`host/README.md`](host/README.md) | The server side: what runs there, the settings, the commands |

## Credits and licences

Thanks to the SaveMGO and SaveMPO community, who keep METAL GEAR ONLINE and PORTABLE OPS alive.

MPO Host's own code is under the GPL, version 2 or later ([`LICENSE`](LICENSE)).

The program uses Dear ImGui (MIT), GLFW (zlib), libssh2 (BSD-3-Clause), OpenSSL (Apache-2.0), stb (MIT), and the fonts Barlow
Condensed, Fira and M PLUS 1p (SIL Open Font License 1.1). The host is built with PPSSPP (GPL-2.0-or-later), and the dolls find
their way with Recast & Detour (zlib). Their licences are in the package's `licenses` folder and beside their sources.
