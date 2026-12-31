MPO HOST build 1.00: THE GUIDE
==============================

MPO Host keeps a game of METAL GEAR SOLID PORTABLE OPS (MPO) or PORTABLE OPS PLUS (MPO+) open on SaveMGO, day and
night, with bots (the DOLLS) that fill the empty seats.

The game does not run on your PC. It runs on a server: a computer that you rent by the month from a provider and that is
always on. MPO Host, on your PC (Windows or Linux), installs everything there and controls it from a distance. Once the
game is online, you can turn your PC off: it goes on.

This guide is for the complete version. The public version, from GitHub, has no private part: it looks after a server on
which MPO Host is already installed, and cannot install a new host.

You have never rented a server? Follow "FROM A TO Z", in order. There is no command to type.

    1. Quick start
    2. What you need
    3. Which server
    4. From A to Z
    5. A private game first, then open to everyone
    6. Day to day
    7. The dolls
    8. Updating
    9. When something goes wrong
   10. Asking for help
   11. Good to know


1. QUICK START
--------------
1. Rent an x86-64 Linux server with Ubuntu 24.04. The provider gives you an address and a password.
2. Start MPO Host. It opens on QUICK SETUP. Fill in the fields, then GO.
3. Wait for ALL DONE: THE HOST IS ONLINE. The game is in SaveMGO's lobby.


2. WHAT YOU NEED
----------------
- A PC with Windows 10 or 11 (64-bit), or with Linux.
- A rented server (part 3).
- The image of your own disc of the game to host, MPO or MPO+: an .iso or .cso file, US, EU or JP version. The server
  builds and runs the game from it. MPO Host contains nothing of the game. One disc of one version is enough for a host.
  Needed once: your server keeps the disc and the save. Afterwards you can put the files away.
- A save of that game, made with that same disc, after the first mission. It is a folder whose name starts with the
  disc's ID, for example ULUS10290001, with a file PARAM.SFO in it. You find it in:
      PSP       : PSP\SAVEDATA on the memory stick
      PPSSPP    : PSP\SAVEDATA in PPSSPP's folder (often Documents\PPSSPP)
  Better with at least 4 recruits in one team: each doll then has 4 soldiers.
- A SaveMGO account for the host, and for the host only. Do not use the account you play with: SaveMGO accepts one
  connection an account, you and the host would throw each other out.

The host's account, in three steps. A SaveMGO account is made in the game, nowhere else.

1. On your PSP, PPSSPP or MPO on PC, set up for SaveMGO, begin a NEW game of the game to host, apart from yours. Play the
   first mission and save: the online mode opens after it.
2. Go online (INFRASTRUCTURE), accept the terms, then CREATE ACCOUNT instead of logging in. Choose:
      an ID and a password    16 signs at most, CAPITALS and digits only
      a player name           the one the others will see for the host; it must not exist already
   Write down the ID and the password, then leave the online mode: this account's connection is for the host.
3. In MPO Host, QUICK SETUP asks for this ID and this password. Nothing else of the account.

Which save to give? Yours, the one you play with: it has recruits, and the dolls' soldiers are made from them (at best 4
or more in one team). The new game is only for making the account, keep it. The server makes a copy of the save you give
and takes every account out of it, yours too; at each start the host types the ID and the password of the account you made
for it. Your save does not change.


3. WHICH SERVER
---------------
You need a server (also called a VPS) with:

- Ubuntu 24.04. It is the only system the game program was tested on. On Ubuntu 22.04 and Debian 12, MPO Host tells you
  so and installs all the same. It refuses any other system, before changing anything.
- An x86-64 processor (AMD or Intel). Not ARM.
- 2 cores, 4 GB of memory and 10 GB of free disk. With 4 cores and 8 GB it holds twice as much.
- A public IPv4 address.

How many rooms? Each host and each doll is a whole game, and a core holds 4 of them:
      2 cores, 4 GB    8 games    1 full room (the host and 4 dolls), or 2 with 3 dolls each
      4 cores, 8 GB    16 games   3 full rooms
Beyond that the game slows down for everyone: MPO Host stops before. Real players play on their own machine, they do not
count.

Its place matters: the nearer to the players, the smoother the game. For players in Europe, take Germany or Finland; for
America and Japan, the west of the United States.

Examples at Hetzner. The names and prices are those of September 2026, before tax; they may have changed, check on their
site. Count about 0.50 EUR a month more for the IPv4.

    CX23    Germany, Finland              2 cores, 4 GB     8 games    5.49 EUR a month
    CX33    Germany, Finland              4 cores, 8 GB    16 games    8.49 EUR a month
    CPX21   United States (east, west)    3 cores, 4 GB    12 games    37.49 USD a month

Any other provider will do if it offers what is written above.

You already have a server with MGO1 Host? The simplest is to rent a second one, of the same model and in the same place,
and to leave MGO1 running on the first. Choose Ubuntu 24.04 and go on as with a first server: MPO Host does everything
from the address and the password.
If you would rather take the old one: the provider installs Ubuntu 24.04 on it again (at Hetzner: the server's page,
"Rebuild"). Everything on it is gone, the address stays, and MPO Host asks you to trust its new key. Without a new
installation, MPO Host first asks whether to stop MGO1 Host: a small server does not carry both.


4. FROM A TO Z
--------------

STEP 1: rent the server (Hetzner as the example)

The buttons and menus are Hetzner's as of September 2026; they may differ a little today.

1. On hetzner.com, choose Cloud and create an account. A means of payment is needed.
2. In the Cloud Console, create a project, open it, then "Add Server".
3. Choose:
      Location   : Falkenstein, Nuremberg or Helsinki for Europe
      Image      : Ubuntu 24.04
      Type       : Shared vCPU, x86 (Intel/AMD), for example CX23. Not "Arm64".
      Networking : leave "Public IPv4" ticked
      SSH keys   : none. Hetzner then sends you the password by e-mail.
   Leave the rest as it is, then create the server.
4. Write down two things:
      the server's ADDRESS, four numbers with dots between them, on its page in the Cloud Console;
      the PASSWORD of the user "root", in the e-mail.
5. The provider's firewall: if you add none, there is nothing to do. If your provider has one, allow incoming, from
   everywhere:
      TCP 22                 for MPO Host
      UDP 5730 to 5733       for the players (5730 for host 1, 5731 for host 2, and so on)
   The firewall of the server itself is set by the installation. At home, on your router, there is nothing to open.

STEP 2: start MPO Host

1. Unpack the whole folder where you like, for example on the Desktop. Do not start the program from inside the .zip.
   Keep the files together: server.tar.gz, beside the program, is what goes to the server.
2. Start "MPO Host.exe" (Windows) or "MPO-Host" (Linux).
   Windows may show "Windows protected your PC", because the program is not signed: click "More info", then "Run
   anyway".
3. The program starts in English. It speaks 11 languages; to change it: OPTIONS, LANGUAGE.

STEP 3: QUICK SETUP

1. THE SERVER YOU RENTED
      ADDRESS        the server's address
      USER           root (some providers give another name, often ubuntu)
      SIGN-IN        PASSWORD, unless you use an SSH key
      PASSWORD       the provider's
   On a new server this password must often be changed at the first sign-in. Step 2 then stops and a field appears, NEW
   PASSWORD OF THE SERVER, with a password already proposed. Write it down (or type yours), then GO AGAIN: the program
   gives it to the server and goes on.

2. THE HOST
      GAME                    MPO or MPO+. Only players of that game can join.
      ACCOUNT ID              the one you made in the game for the host
      ACCOUNT PASSWORD        its password
      PASSWORD LOCK (OPTIONAL)
                              a password for the room, which your friends will have to type. Empty: open to everyone.
                              15 characters at most: capitals, digits and signs, no space.
      DISC IMAGE              CHOOSE FILE, then your .iso or .cso file
      YOUR SAVE (FOLDER)      CHOOSE FOLDER, then the save's folder (for example ULUS10290001)
   Under the last two, the program says at once whether the disc and the save are the right ones.

3. GO.

4. A window shows the server's key, a long row of letters and digits. That is normal the first time: TRUST. The program
   remembers it and warns you if it changes one day.

The steps then go one after the other from WAITING to RUNNING, then DONE:

      1. CONNECT TO THE SERVER
      2. ITS KEY, THE SIGN-IN
      3. INSTALL THE HOST PROGRAM         the longest (see below)
      4. THE HOST AND ITS ACCOUNT
      5. YOUR SAVE (THE HOST'S)
      6. CREATE GAME SETTINGS
      7. THE DOLLS                        4 dolls, strong from the start (level 9), the automatic level on
      8. START THE HOST
      9. THE HOST ONLINE                  1 to 3 minutes: the game starts and makes its room

Step 3 sends your disc image: how long it takes depends on your connection. The first time, the server may also have to
build the game program from your disc: about half an hour. The program shows the percentage and the time so far. Leave
it open and the PC on meanwhile.

If a step has FAILED, the program says why in red and what to do. Put it right, then GO AGAIN: it goes on where it must.
If SaveMGO refuses the host's account, it stops at once and goes on from the account when you have corrected it.

At the end: ALL DONE: THE HOST IS ONLINE. The DASHBOARD opens.

STEP 4: join the game

With your PSP, PPSSPP or MPO on PC, set up for SaveMGO, and with YOUR player account (not the host's): the game's online
menu (INFRASTRUCTURE), the lobby, join a game, then yours in the list. It has the HOST NAME. If the room has a password
(a padlock in the list), the game opens a screen to type it, then you choose your team.

The host does not play, and the dolls wait for you in the room: the first enters 1 to 2 minutes after it opens, the others one
by one just after. They start to play as soon as you are there.


5. A PRIVATE GAME FIRST, THEN OPEN TO EVERYONE
----------------------------------------------
To try it among friends, fill in PASSWORD LOCK (OPTIONAL) in QUICK SETUP before GO. The room is then private from its
first start. If a room ever opened without your password, the host would close it at once.

To open it to everyone later:
1. CREATE GAME page: REMOVE THE PASSWORD LOCK, under the PASSWORD LOCK field.
2. DASHBOARD page: NEW ROOM. The players in it are disconnected; the new room is in the lobby 1 to 3 minutes later.

To set or change a password: CREATE GAME page, PASSWORD LOCK, then SAVE AND RESTART.


6. DAY TO DAY
-------------
DASHBOARD         The host's state: ONLINE, STARTING or OFFLINE, and why. NEW ROOM, STOP HOST, START HOST.
HOSTS             Up to 4 hosts on a server, each with its own SaveMGO account, MPO and MPO+ side by side. ADD THE HOST
                  adds one.
PLAYERS           Who is playing, live. KICK, BLACKLIST, WHITELIST (part 11).
DOLLS             Part 7.
DOLL EDITOR       Make a doll's team yourself.
CREATE GAME       All the settings of the game's own CREATE GAME: name, password, maps and rules, times, weapons.
                  SAVE: for the next room. SAVE AND RESTART: now.
GAME REPORT       What happens in the game, with the time. It is also kept on your PC by itself, one file a day, in
                  Documents\MPO Host\Game Report.
LOG               What the host does, the logs of each day (with a SEARCH) and the problem reports. SAVE writes the whole
                  day in Documents\MPO Host\Logs. TECHNICAL LINES: only useful to whoever helps you.
HOST ACCOUNT      Change the host's SaveMGO account.
NETWORK           The game's servers. Leave it alone to play on SaveMGO.
SERVER            The connection, the installation, the update, HOSTS AND DOLLS AT MOST, CUSTOM MAPS, the daily restart.
                  CHECK THIS SERVER says at one press what is right and what is not.
OPTIONS           The language, the size, the sounds, your disc images (they also give the program the art and the
                  sounds of the game's menus).

The room is UNRANKED at first (VR MODE): no statistics go to SaveMGO. In REAL COMBAT MODE it is ranked: the real players'
results count, and their soldiers that are killed and not saved are lost. The dolls' results never leave.

Custom maps (MPO+ only): the host takes SaveMGO's by itself when one is among its maps. To play your own maps with
friends before SaveMGO has them: SERVER page, MAPS FROM A FOLDER (a folder or a .zip), SEND THEM TO THE SERVER, then
MAPS OF: MY OWN. Your friends must have the same maps.

If the room is lost (a cut, SaveMGO restarting), the host makes a new one by itself. It also starts with the server.

The whole server, at the end of the SERVER page: RESTART THE SERVER (the hosts come back by themselves, the program shows
it) and REMOVE MPO HOST, with or without your settings, accounts and saves.

To stop paying: delete the server at your provider. STOP HOST is not enough, a rented server is paid for even with no
host running.


7. THE DOLLS
------------
- They are the host's bots. They need no SaveMGO account.
- A room has 6 seats. The host does not play and takes none; one always stays free for a real player. With one real player
  in the room there are thus 4 dolls at most, with two 3, with three 2. A player enters at once; when the room fills up,
  the last doll that came leaves its seat.
- Small rooms: with 5 players at most, one real player alone has 3 dolls; with 4, two; with 3, one; with 2, none.
- The host can play as well, in a doll's place: SERVER or CREATE GAME page, HOST-ONLY, then restart the host.
- As long as no real player is there, the dolls wait in the room without fighting: no death, no point. In DEATHMATCH the
  rounds pass and the maps change; in the team rules the room stays on its first map until a player arrives.
- DOLLS page: how many, how strong (level 1 to 10, or automatic: they start strong, go up against a stronger player and
  down against a weaker one, between LOWEST LEVEL and HIGHEST LEVEL), their team, their name and
  orders (follow a player, defend, hide...).
- They are called SAVEMGO_BOT_1, SAVEMGO_BOT_2 and so on. You can rename them: the doll leaves and comes back with
  its new name. The room's comment is exactly what you type in CREATE GAME.
- EJECTED: the doll was put out of the room; its seat stays empty until you bring it back.
  UNIT REFUSED: a weapon or a soldier of its team is prohibited by your settings.


8. UPDATING
-----------
1. Unpack the new version of MPO Host into a new folder and start it. The servers and accounts kept on this PC are
   already there.
2. Connect (SERVER page). If the server does not have the same version, the program shows SERVER PROGRAM OUT OF DATE:
   UPDATE THE HOST.
The settings, the accounts, the save, the dolls and the lists stay. Each host's game starts again.


9. WHEN SOMETHING GOES WRONG
----------------------------
The DASHBOARD says why the host is not online.

NO ANSWER from the server
      Check the address, that the server is on at your provider, and that TCP 22 is not blocked. A brand-new server takes
      a minute or two to answer.

SIGN-IN REFUSED
      Check the user and the password. Copy the password from the e-mail instead of typing it, with no space before or
      after.

"SaveMGO refused the host's account"
      The ID or the password is wrong (capitals and digits), or SaveMGO is in trouble. Try that account in the game. With
      a host already installed: HOST ACCOUNT page.

"SaveMGO does not answer"
      Nothing to do: the host tries again by itself.

"UDP port 5730 is closed" (in the game: Error P519)
      The provider's firewall blocks the players. Allow this port incoming, UDP, from everywhere, then START HOST.

"UDP port 5730 is used by another program"
      Often a second game server on the same machine; the LOG names it. Stop it, the host tries again by itself.

In the game: Error P1059 when joining
      The last free place has just been taken. Wait half a minute and join again: a bot leaves to make room.

"Not enough room on the server"
      Take a server with a larger disk.

"The server is too slow"
      It runs too many games at once. The program says how many dolls to take away.

The host is ONLINE, but I do not see the game
      You must play the same game: an MPO+ game does not show in MPO. Look in the list of games: the quick search does not
      always show a room whose settings are far from the usual ones.

No doll comes
      The first enters 1 to 2 minutes after the room opens. DOLLS page: how many there are, and what they wait for.


10. ASKING FOR HELP
-------------------
1. Note the time and what you saw: the map, the rule, the doll's name.
2. LOG page (or ABOUT): SAVE A PROBLEM REPORT. The file goes to Documents\MPO Host\Reports.
3. Send this file with your note to the person who helps you. The program itself sends it to nobody.

The accounts, the passwords, the addresses and the players' names are hidden in it. Your save and your disc image are
never in it. Do not send them separately either.


11. GOOD TO KNOW
----------------
What was tried, and what was not:
- Most trials were made with a test lobby. The first rooms on SaveMGO itself date from December 23, 2026.
- The room with its settings, a doll that joins it, the host and the doll playing: tried on the six discs (MPO and MPO+,
  US, EU and JP).
- KICK a player (PLAYERS page): tried on the six discs.
- AUTOMATIC LISTS: off at first; turn them on, on the PLAYERS page. A player of the BLACKLIST is ejected (tried on MPO+ US
  and MPO EU); with WHITELIST ONLY, so is any player who is not on it (tried on MPO+ US). Count about a minute and a half
  after he arrives. On the other discs you can already fill in the lists, they eject nobody yet.

Security:
- The program talks to your server only, over an encrypted connection (SSH).
- The passwords you tell it to keep are encrypted on your PC.
- The host's SaveMGO password is also on your server, in a file that only the server's administrator can read. One more
  reason to give it an account of its own.
- Give the server's password to nobody.

SaveMPO is a non-commercial fan project, not affiliated with Konami.
