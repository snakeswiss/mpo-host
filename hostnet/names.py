# SPDX-License-Identifier: GPL-2.0-or-later
"""The dolls' display names.

One JSON file per bot, {"names": {"1": "SAVEMGO_BOT_1", "2": "FOX_BOT", ...}}: written by the host program's
agent (through `mpo-dollgate rename`, which checks the name), read by the doll gate at every log-in (the name
the doll's game takes as its own player name) and by the lobby proxy (the host's own room details; a live
rename makes the doll leave and come back under its new name). A doll with no entry is SAVEMGO_BOT_<n>.
"""
import json
import os
import re

DOLL_ID_BASE = 0x6F000000          # doll n = user id 0x6F000000 + n (bit 28 clear)
MAX_DOLLS = 255
ROOM_DOLLS = 6                     # a room holds 6 players at most: a higher default name is a player's
NAME_BYTES = 16                    # the display name's field (0x3041 / 0x3841, profiles, room lists)
PRINTABLE = re.compile(r'^[\x20-\x7E]+$')


# The one place that holds the dolls' default name: hostnet, host and brain import it from here; the program
# (panel/src/rules.cpp) cannot, so tools/hostnet/test_default_name.py compares every spelling in the repo with this one.
DEFAULT_PREFIX = 'SAVEMGO_BOT_'
# The score table under the pause menu draws names with the menu font (fontprint.txp picture 1, byte-identical on the
# six discs): codes 0x20-0x5F are ASCII but for 0x5C (a yen sign), and 0x60-0x7F are
# accented capitals and signs. The kill feed and the "joined the game" lines use a font with lowercase.
MENU_FONT_5C = '\u00a5'
MENU_FONT_61 = ('\u00c0\u00c1\u00c2\u00c4\u00c5\u00c7\u00c8\u00c9\u00ca\u00cb\u00cc\u00cd\u00ce\u00cf\u00d2\u00d3\u00d4'
                '\u00d6\u00d9\u00da\u00db\u00dcY\u00ff\u0152\u00df\u00d1\u00bf\u00a1\u00b7')      # 0x61 to 0x7E


def menu_text(name):
    """A name as the score table draws it (0x60 has no picture: a space)."""
    return ''.join(MENU_FONT_5C if c == '\\' else ' ' if c == '`' else MENU_FONT_61[ord(c) - 0x61] if 'a' <= c <= '~' else c
                   for c in name)


def default_name(n):
    return DEFAULT_PREFIX + str(n)


def default_number(name):
    """n when `name` is the default name of doll n in any case (an older file may hold the older spelling), or None."""
    m = re.match(r'^%s([1-9][0-9]*)$' % re.escape(DEFAULT_PREFIX), str(name or ''), re.I)
    return int(m.group(1)) if m else None


def check(name, n=None, others=(), real_names=()):
    """(ok, clean name or error text, warning or None). The game's field: 1 to 16 bytes of printable ASCII (the
    menus' font); no leading or trailing space; not another doll's name, not a real player's in the room (case
    ignored). A name without "BOT" is allowed with a warning (the room's comment says it has bots)."""
    if name is None:
        return False, 'no name', None
    name = str(name)
    if name.strip() == '':
        return True, default_name(n) if n else '', None
    if name != name.strip():
        return False, 'no space at the start or the end', None
    if not PRINTABLE.match(name):
        return False, 'printable ASCII only (letters, digits, spaces, punctuation)', None
    if len(name.encode('ascii')) > NAME_BYTES:
        return False, 'at most %d characters' % NAME_BYTES, None
    low = name.lower()
    if any(low == o.lower() for o in others):
        return False, 'another doll has this name', None
    if any(low == r.lower() for r in real_names if r):
        return False, 'a real player in the room has this name', None
    d = default_number(name)
    if d is not None and n is not None:
        if d != n:
            return False, '%s<number> is the default name of doll <number> only' % DEFAULT_PREFIX, None
        name = default_name(n)                    # the default is written one way only
    warns = []
    if 'bot' not in low:
        warns.append('the name does not say BOT: players may not see that it is a bot')
    if menu_text(name) != name:
        warns.append('the game\'s score table has no lowercase letters and draws this name as %s' % menu_text(name))
    return True, name, '; '.join(warns) or None


class Names:
    """The names file, re-read when it changes."""

    def __init__(self, path, base=DOLL_ID_BASE, max_dolls=MAX_DOLLS):
        self.path, self.base, self.max = path, base, max_dolls
        self._mtime = None
        self._names = {}
        self._was = set()                         # names dolls had earlier in this process (lower case)
        self._read = False                        # a first look at the file was taken (it may not exist yet)

    def _load(self):
        try:
            st = os.stat(self.path)
        except (OSError, TypeError):
            self._names, self._mtime, self._read = {}, None, True
            return
        if st.st_mtime_ns == self._mtime:
            return
        try:
            with open(self.path) as f:
                d = json.load(f)
            raw = d.get('names', d) if isinstance(d, dict) else {}
            names = {}
            for k, v in raw.items():
                n = int(k, 0) if isinstance(k, str) else int(k)
                if n > self.max:                 # a user id key ("0x6F000001") as the proxy's old --doll-names
                    n -= self.base
                ok, clean, _ = check(v, n)
                if 1 <= n <= self.max and ok and clean:
                    names[n] = clean
            if self._read:
                self._was |= {self._now(n).lower() for n in set(self._names) | set(names)}
            self._names, self._mtime, self._read = names, st.st_mtime_ns, True
        except (OSError, ValueError, AttributeError, TypeError):
            pass                                  # a half-written or bad file: keep the last good names

    def _now(self, n):
        return self._names.get(n) or default_name(n)

    def get(self, n):
        self._load()
        return self._now(n)

    def is_doll(self, name):
        """Whether a player's name on the host's screen is one of this bot's dolls, for code that has no player id (the
        brain: level AUTO, the lists, notices). The names in the file, the default of a doll that has none there (in
        any case: an earlier version wrote it another way), and the names dolls had before a rename in this process (a
        renamed doll is in the room under its old name until it has left). The proxy goes by id, never by name."""
        self._load()
        low = str(name or '').strip().lower()
        n = default_number(low)
        if n is not None and n <= ROOM_DOLLS and n not in self._names:
            return True
        return low != '' and (low in self._was or any(low == v.lower() for v in self._names.values()))

    def by_id(self, uid):
        n = uid - self.base
        return self.get(n) if 1 <= n <= self.max else None

    def all(self):
        self._load()
        return dict(self._names)

    def set(self, n, name, real_names=()):
        """Check and write doll n's name ("" = its default again). Returns (ok, name or error, warning)."""
        if not 1 <= n <= self.max:
            return False, 'doll number 1 to %d' % self.max, None
        self._load()
        current = {k: v for k, v in self._names.items() if k != n}
        others = [v for v in current.values()] + [default_name(k) for k in range(1, self.max + 1)
                                                  if k != n and k not in current and k <= 16]
        ok, clean, warn = check(name, n, others, real_names)
        if not ok:
            return ok, clean, warn
        if clean == default_name(n):
            current.pop(n, None)
        else:
            current[n] = clean
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump({'names': {str(k): v for k, v in sorted(current.items())}}, f, indent=1)
        os.replace(tmp, self.path)
        self._names, self._mtime = current, None
        return True, clean, warn
