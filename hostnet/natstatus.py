# SPDX-License-Identifier: GPL-2.0-or-later
"""Did the game itself refuse its network (P519)? Read from its RAM while it connects (the project's notes).

At CONNECT TO SERVER the game tests its UDP port and keeps the result in the network record of its online menu module
(ntmenu2). With a result other than 0x10 or 0x90 it shows "Cannot create game in the current network environment.
(Error : P519)", or P518 when no answer came at all, and never contacts the lobby: without this the host only looks like one that does not come online.
hostnet/portcheck.py asks before the start; this sees what happens when the port closes or the STUN server goes away
after that.

  status = nat_status(read_u32, read_u16, stage_base, disc)     None: no result yet (or another module is loaded)
  refused(status)                                               True: P519 or P518 is on the screen
  code(status)                                                  which of the two
Call it about once a second while the loaded stage is `ntmenu2` (stage_base: the address table's globals.stage_base).
"""
PLAYABLE = (0x10, 0x90)
# ntmenu2's pointer to the record, from the module's base
RECORD = {'ULUS10290': 0x87FB8, 'ULES01003': 0x88418, 'ULJM05261': 0x875F8,
          'ULUS10202': 0x6C8D8, 'ULES00645': 0x72078, 'ULJM05193': 0x6C958}
STATUS_AT = 0x1D4                # u16; bits 0x100 (a router opened the port) and 0x200 (the test itself failed) beside it
RAM = (0x08800000, 0x0A000000)
WORDS = {0x01: 'no answer from the STUN server', 0x02: 'no answer from the STUN server', 0x10: 'open', 0x30: 'a firewall lets nothing unasked in',
         0x90: 'open, behind an address translation', 0xB1: 'closed, behind an address translation',
         0x50: 'its own public address, but another port than the one the game believes to have',
         0x400: 'the name of the STUN server was not found',
         0xB3: 'closed, behind an address translation', 0xD0: 'an address translation that no player can get through'}


def nat_status(read_u32, read_u16, stage_base, disc):
    """The game's own status with its two side bits, or None before there is one."""
    at = RECORD.get(disc)
    if at is None or not RAM[0] <= (stage_base or 0) < RAM[1]:
        return None
    p = read_u32(stage_base + at)
    if not RAM[0] <= p < RAM[1] - STATUS_AT or p & 3:
        return None
    return read_u16(p + STATUS_AT) or None


def refused(status):
    """The game's own rule (ntmenu2 0x3ef58 on MPO+ US, the same on the six discs)."""
    return status is not None and status & ~0x300 not in PLAYABLE


def code(status):
    """The number on the game's message: P518 "UDP port check failed" with a status of 2 or lower, no answer at all (another
    result in the same function; seen with 0x1 on MPO EU, 22/12 04:06), else P519. None: not refused."""
    if not refused(status):
        return None
    return 'P518' if status & ~0x300 <= 2 else 'P519'


def words(status):
    return WORDS.get((status or 0) & ~0x300, 'status 0x%X' % (status or 0))
