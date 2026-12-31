# SPDX-License-Identifier: GPL-2.0-or-later
"""MPO Host: what a host and its dolls need around the game's network.

  names.py      the dolls' display names
  seats.py      the seats of a room: one always free for a real player
  roomtext.py   a room's name and password as the game takes them
  portcheck.py  can players reach the host's UDP port?
  natstatus.py  did the game itself refuse its network (P519)?
  peerwatch.py  why a player's connection is dropped
  webfiles.py   the two public files a doll's game asks for at its log-in

The lobby proxy and the dolls' own lobby (proxy, dollgate) are compiled modules in the package (prebuilt/).
"""
