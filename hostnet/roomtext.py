# SPDX-License-Identifier: GPL-2.0-or-later
"""A room's name and password as the game's CREATE GAME takes them, on the six discs.

A name of 3 to 15 characters, else the host's account name stands; a password of 1 to 15, else the room has none. A player can
type only the characters below into the join dialog's password field; lowercase becomes capitals before the game sees it."""

ROOM_NAME_LEN, ROOM_PASSWORD_LEN = (3, 15), (1, 15)
FIELD_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!"#$&\'()=@[;:],./?_^+-'


def room_text_faults(name, password):
    """What is wrong with a room's name and password before the room is made: [] or some of 'name_short', 'name_long',
    'password_long', 'password_chars'. Lowercase is no fault: both are put in as capitals."""
    n, w = (name or '').strip(), password or ''
    return ([] if len(n) >= ROOM_NAME_LEN[0] else ['name_short']) + ([] if len(n) <= ROOM_NAME_LEN[1] else ['name_long']) + \
        ([] if len(w) <= ROOM_PASSWORD_LEN[1] else ['password_long']) + \
        ([] if all(c in FIELD_CHARS for c in w.upper()) else ['password_chars'])
