# MPO Host: the server side

MPO Host keeps rooms of Metal Gear Solid Portable Ops (MPO) and Portable Ops Plus (MPO+) open in SaveMGO's lobbies
around the clock, on your own Linux server, and fills their empty seats with bots called dolls. Each room is made by a
host bot: the game itself (built on your server from your own disc), with no picture and no sound, logged in with a SaveMGO
account of its own. The dolls are whole games too, played by a program (the brain) through the pad, as a player plays:
no wall hack, no speed or damage cheat; they only know what their own screen and radar show. They have no SaveMGO
account: they log in to a small lobby on your server (the doll gate) and join their host's room directly.

The desktop program MPO Host installs and drives all of this over SSH. This file says what it does, for owners who
want to know or do it by hand.

It describes the complete package. The public one lacks MPO Host's private part (the lobby proxy, the doll gate, the host
program's source, the stages' meshes): install.sh says what is missing, and no host can start on a new server. Over a complete
installation the public package keeps the private part that is already there.

## What SaveMGO sees

Nothing on SaveMGO's servers changes. SaveMGO sees your host's account, its room and the real players who join it. It
never sees a doll: the host's lobby connection goes through a small proxy on your server that answers for the dolls
itself. Players know the bots by their names: the dolls are named SAVEMGO_BOT_1, SAVEMGO_BOT_2 ... unless you rename them.

- Unranked (VR MODE, the default): no statistics report of the room reaches SaveMGO, real players' included, so
  nobody's ranking moves in a room with bots.
- Ranked (REAL COMBAT MODE, chosen before the room is made): each real player's report goes to SaveMGO as the game made
  it; the dolls' never. The dolls then play at their automatic level, never below the floor you set (5 by default,
  never below 3), so a doll is never a free kill.

## What you need

- An x86-64 Linux server with a public IPv4 address. **Take Ubuntu 24.04**: it is the recommended system, and the only one on
  which the game program was built from a disc and rooms were played. On Ubuntu 22.04 and Debian 12 the installation, the
  services, a reboot, an update of MPO Host and the system's own updates were tested, with a stand-in for the game program; the
  program itself was never built or started there. install.sh refuses any other system and changes nothing (MPOHOST_ANY_OS=1 before
  the command tries it all the same).
- A server that runs MGO1 Host: a small one cannot run both. The cleanest is a new Ubuntu 24.04 from your provider's page (copy
  /etc/mgo1host to your PC before: its accounts, settings and lists). Without a new system: `bash install.sh --stop-mgo1 ...` stops its
  services first and deletes nothing; `bash /opt/mpohost/mgo1.sh start` brings them back once your MPO hosts are stopped.
- Processor: a host bot or a doll that plays takes 12 to 17 % of a core (measured with the host program mpo-host, no
  picture). The server runs 4 members a core at most, so that map loads and a slower rented core leave the rooms at real
  time: 2 cores 8 members, 4 cores 16. A room of 6 takes 4 of them: the host and 3 dolls, since one place stays free for
  the next player (2 dolls when two play, 1 when three do). So 2 cores run two such rooms, 4 cores four. More on your own risk:
  `echo '{"value": 10}' | mpohost-agent members-max` (`"auto"` back); the log says when a room falls behind real time and
  how many dolls to take out.
- Memory: about 215 MB a member (game and brain), so 0.9 GB for a room of 6 (the host and 3 dolls), plus the system.
- One UDP port a host (5730 for host 1, 5731 for host 2 ...), open in the server's firewall and in your provider's
  firewall if it has one. Nothing to open for the dolls: they talk with their host on the server only.
- A SaveMGO account for each host, used by that host only.
- Your own disc images (one .iso a game and region you host). They stay on your server; do not share them.
- A save your game made on each disc you host (your PSP's or PPSSPP's `<DISC>NNN` save folder, any point after the
  first mission; with 4 recruits or more each doll gets 4 different soldiers). MPO Host makes from it the host's save
  and each doll's own save (the doll's unit written in): `install.sh --save <folder or .zip>`, or copy the folder to
  the server and run `mpohostctl save <DISC> <folder>`.

## Install

The package folder (MPO Host's SERVER page sends it; by hand: copy it to the server):

```
scp -r mpohost root@<server>:/root/
ssh root@<server>
cd /root/mpohost && bash install.sh --disc /root/ULUS10290.iso
```

install.sh ends with `== installed build 1.00 <12 hex digits>`: the start of the host program's SHA-256. Afterwards
`cat /opt/mpohost/VERSION` says the same and `mpohost-agent version` answers `{"ok": true, "agent": "build 1.00", ...}`.
A package without the host program builds it on the server from your disc (the project's notes); its log is
/var/log/mpohost/build.log.

Then a host (MPO Host's QUICK SETUP does the same in three fields):

```
echo '{"game": "plus", "disc": "ULUS10290", "account": "YOURBOTID", "password": "yourpassword"}' | mpohost-agent host-add
mpohostctl hosts
mpohostctl -h 1 log
```

Update: a new package folder and `bash install.sh` again. Settings, accounts and lists stay; each running host
restarts with the new version.

## Files

| Path | What it holds |
|---|---|
| /etc/mpohost/server.env | every host's: the lobby servers (SaveMGO's by default), the folders, the seats and the CPU budget (server.env.example says each one) |
| /etc/mpohost/bot<N>.env | host N's SaveMGO account (root only), its game, disc and UDP port |
| /etc/mpohost/bot<N>.game | host N's room: every CREATE GAME setting of its game, one `key = value` a line (game.ini.example) |
| /etc/mpohost/bot<N>.dolls.json | host N's dolls: how many, their names, levels, teams and units |
| /etc/mpohost/bot<N>.whitelist, blacklist | the players' lists |
| /var/lib/mpohost/discs, saves | your disc images (<DISC_ID>.iso) and the game's saves |
| /var/lib/mpohost/bot<N> | host N's run folder (its game, its lobby proxy, its doll gate's mirror), the dolls' names file, the Game Report (events/<day>.jsonl) |
| /var/lib/mpohost/doll<n> | doll n's run folder, its unit (unit.json) and its template save |
| /var/log/mpohost/<bot1, doll3, manager>/<day>.log | the daily logs (31 days); crash/ the problem reports |

Doll n of the server is slot s of host h, n = 6 x (h - 1) + s.

## Commands

| Command | What it does |
|---|---|
| `mpohostctl hosts` | the hosts: game, disc, UDP port, state, room, players, dolls |
| `mpohostctl -h N status` | host N's room, its players and dolls, their levels, the CPU they take |
| `mpohostctl -h N start` / `stop` / `restart` | the host bot (restart: a new room with the saved settings) |
| `mpohostctl -h N settings` / `edit` | the room's settings file (edit, then restart to make the room with it) |
| `mpohostctl -h N dolls` / `dolls 4` | the dolls / 4 dolls in the room's seats |
| `mpohostctl -h N rename 2 FOX_BOT` | doll 2 renamed: it leaves and comes back under its new name |
| `mpohostctl -h N level 2 7` / `level 2 auto` | doll 2's level (1 TRAINING ... 10 TERMINATOR, or the automatic level) |
| `mpohostctl -h N log`, `mpohostctl manager` | follow the host's or the doll manager's daily log |
| `mpohostctl -h N report` | today's Game Report |
| `mpohostctl -h N join 2` | doll 2, ejected from the room, comes back (its seat stays empty until then) |
| `mpohostctl -h N kick NAME` / `kick NAME now` | the host bot ejects that player, from cover (12 s at most) or at once: on every disc; how it ended is in the Game Report |
| `mpohostctl bundle` / `bundle 5` | a problem report to send, `./mpohost_report_<time>.tar.gz`: the settings and the last 2 (5) days' logs; accounts, passwords, real players' names and public addresses masked; no save, no disc |
| `mpohostctl saves` / `save ULUS10290 /root/ULUS10290001` | the saves MPO Host made from yours / your save of that disc given (the dolls' saves are made again from it) |
| `mpohost-agent <command>` | every command MPO Host uses (the project's notes section 1): one JSON answer a call |

## The seats

One seat of each room is always kept free for a real player. When a real player takes the last seat, the newest doll
leaves at once, and it comes back when a seat is free again (20 s at the soonest). The dolls never fight a round alone:
with no real player in the room they wait for him without fighting (in DEATHMATCH the rounds end 0 to 0 and the maps change
meanwhile, in a team rule the first map stays), or, with
DOLL_WAIT_IN_ROOM=0 in server.env, they leave after a minute and come back with the next real player. A doll that lost all
its soldiers in a REAL COMBAT room leaves at the round's end and comes back after the battle with its team restored.

## How a host ends

The service starts a new room 5 s after a host's end (unless you stopped it). Starts that end early wait longer each
time (30, 60 ... 600 s), until a room lasts 10 minutes.

| Code | What happened |
|---|---|
| 0 | a restart was asked |
| 1 | a setting is missing (the account, the disc image, the program, the save): said once in the log |
| 2 | its room was lost (none for 30 s) |
| 3 | no room of its own 10 minutes after the start (the log-in or the lobby failed) |
| 4 | its game ended a battle stalled with an empty side: a new room |
| 6 | the lobby proxy ended (the lobby connection with it) |
| 7 | its room had other settings than the game file (the password, the mode, the maximum of players ...): closed, a new one |
| 8 | it waits for you: a room password that cannot be set, three wrong rooms in a row, a UDP port nobody can reach, a refused SaveMGO account. `mpohostctl hosts` says which; correct it, then start the host |
| 9 | players cannot reach its UDP port, though they could before, or the STUN server does not answer |
| 10 | SaveMGO refused the log-in |
| 70 | the game failed (its runtime gave up restarting it) |

## No log-in data in the logs

The host's account id and password and the room's password never reach a log, a status file, the Game Report or a
problem report: every line of every program of a host goes through the mask (`***`) before it is written, and
`mpohost-agent` masks its answers again (only `account-get` gives the account, to you).

## Security

The test build of the game (`mpo-test`) has a debugger that listens on every address (TCP 47100 to 47199): install.sh
closes those ports in ufw when ufw is on; with another firewall, close them yourself. The host-only build (`mpo-host`)
has no debugger.

## Today's limits (build 1.00 in progress)

- With the test build `mpo-test` (tests only) a host's SaveMGO password must equal its id (it types one text into every
  keyboard), and its debugger ports must stay closed (Security above). The host program mpo-host types each one.
- The host's lobby proxy, on your server, hands the room's settings file to the host's game as its stored settings
  (nothing changes on SaveMGO); a value the game's menus do not offer (a round of 7 minutes) is shown as the menu's
  default.
- The room's name has 3 to 15 characters, its password 1 to 15, kept in capitals: the game takes no others.
- Kicking a player works on MPO+ hosts (US, EU, JP) and is refused on MPO; the automatic lists (the black list; only
  the white list's names may play) work on MPO+ US alone. On the other discs names can be stored, they eject no one yet.
- MEMBER RESTRICTION (MPO+) cannot ask more soldiers than the save you gave holds in one team: the game refuses to
  make such a room, so MPO Host does not start it (it says so in the host's log and when you save the settings).
- The dolls need their stage queries (navserve, built by install.sh) and the stages
  (/var/lib/mpohost/nav/stages): the package brings the meshes MPO Host made and the custom SaveMGO stages; each
  stock stage's own files (stage.geom, scenerio.gcx) are read from your disc image by install.sh
  (`== the stock stages of <DISC> read from your disc: <n>`, log /var/log/mpohost/nav_extract.log). Without a disc
  of that game the dolls walk without their maps.
