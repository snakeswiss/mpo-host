# SPDX-License-Identifier: GPL-2.0-or-later
"""The two files that a doll's game asks the web for at its log-in, for the doll gate (the project's notes): text/weapon_params.bin,
SaveMGO's online weapon values, and text/list_ngword_utf8_lf.bin, its word list. Without the first the game stops with "Could not connect to
the server" (P607). They come from the web server that the host itself uses, by a plain GET of the public file:

- fetched by a thread of its own, from the gate's start on, then every 6 hours; a doll never waits for SaveMGO longer than WAIT_S;
- the last good copy is kept on the disk (KEEP/weapon_params_<region>.bin) and used at once, also after a restart; without one the
  spare that came with the package, if there is one;
- an answer that is not such a file (a web page, half a file) is not taken;
- `state` says where the values come from: "web", "kept", "spare", "file" (set by hand), "asking", or "none": then no doll can log in, and
  the server starts none until there are values (host/mpodoll-manager)."""
import hashlib
import os
import struct
import threading
import time
import urllib.request

WEAPONS, WORDS = 'weapon_params.bin', 'list_ngword_utf8_lf.bin'
MAGIC = 0x00ED617A                       # the project's notes
FRESH_S = 6 * 3600                       # asked again so long after a good answer
AGAIN_S = (30, 60, 120, 300, 600)        # after a bad one, one after the other; the last from then on
LIMIT_S = 10.0                           # one answer, from the first byte to the last
WAIT_S = 12.0                            # a doll that asks while nothing is there yet
AGENT = 'MPO-Host'


def good_weapons(b):
    """Whether b is a weapon_params.bin: its mark, and every section inside the file."""
    if not b or not 64 <= len(b) <= 65536 or struct.unpack_from('<I', b)[0] != MAGIC:
        return False
    for k in range(6):
        n, _, off = struct.unpack_from('<III', b, 0x14 + k * 12)
        if not 0 < n <= len(b) or not 0x14 + 72 <= off <= len(b) - n:
            return False
    return True


def good_words(b):
    return bool(b) and 24 <= len(b) <= 1 << 20 and not b.lstrip()[:1] == b'<'


def fetch(url, limit=LIMIT_S):
    """The answer's body, in `limit` seconds altogether (a server that drips a byte a second is no answer)."""
    end = time.monotonic() + limit
    req = urllib.request.Request(url, headers={'User-Agent': AGENT, 'Accept': '*/*', 'Accept-Encoding': 'identity'})
    with urllib.request.urlopen(req, timeout=limit) as r:
        out = b''
        while True:
            part = r.read1(65536)
            if not part:
                return out
            out += part
            if time.monotonic() > end or len(out) > 1 << 20:
                raise TimeoutError('too slow or too long')


class WebFiles:
    def __init__(self, url=None, file=None, keep=None, spare=None, region=None, log=print, changed=None):
        """url: of text/weapon_params.bin, {region} in it; file: weapon values set by hand (tests); keep: the folder of the copies;
        spare: the package's own copy; region: the disc's, asked for before the first doll; changed(): the state is another one."""
        self.url, self.file, self.keep, self.spare = url, file, keep, spare
        self.log, self.changed = log, changed or (lambda: None)
        self.lock = threading.Lock()
        self.have = {}                   # (region, name) -> (data, where it is from)
        self.next = {}                   # (region, name) -> when it is asked for again (monotonic)
        self.bad = {}                    # (region, name) -> bad answers in a row
        self.first = {}                  # (region, name) -> Event: the first answer has come, good or bad
        self.state = 'asking'
        self.wake = threading.Event()
        for r in [region] if region else []:
            self._want(r, WEAPONS)
            self._want(r, WORDS)
        self._say()
        if url:
            threading.Thread(target=self._run, name='dollgate-webfiles', daemon=True).start()

    # ---- what a doll gets
    def get(self, region, name):
        """bytes or None."""
        if name not in (WEAPONS, WORDS):
            return None
        key = (region, name)
        self._want(region, name)
        with self.lock:
            have = self.have.get(key)
        if have is None and self.url:
            self.first[key].wait(WAIT_S)
            with self.lock:
                have = self.have.get(key)
        return have[0] if have else None

    def _want(self, region, name):
        key = (region, name)
        with self.lock:
            if key in self.first:
                return
            self.first[key] = threading.Event()
            self.next[key] = 0.0
            if name == WEAPONS:
                for path, where in ((self.file, 'file'), (self._kept(region), 'kept'), (self.spare, 'spare')):
                    data = self._read(path)
                    if good_weapons(data):
                        self.have[key] = (data, where)
                        break
                    if path and where == 'file':
                        self.log('web: the weapon values set by hand (%s) cannot be used: %s' % (
                            path, 'no weapon values in it' if data else 'not there, or not readable for this service'))
                if self.have.get(key, ('', ''))[1] == 'file':
                    self.next[key] = float('inf')
        self._say()
        self.wake.set()

    def _kept(self, region):
        return os.path.join(self.keep, 'weapon_params_%s.bin' % region) if self.keep else None

    @staticmethod
    def _read(path):
        try:
            with open(path, 'rb') as f:
                return f.read(1 << 17)
        except (OSError, TypeError):
            return None

    # ---- the thread that asks SaveMGO's web
    def _run(self):
        while True:
            now = time.monotonic()
            with self.lock:
                due = [k for k, t in self.next.items() if t <= now]
            for key in due:
                self._ask(key)
            with self.lock:
                soon = min(self.next.values(), default=now + 60)
            self.wake.wait(max(0.05, min(60.0, soon - time.monotonic())))
            self.wake.clear()

    def _ask(self, key):
        region, name = key
        url = self.url.replace('{region}', region).rsplit('/', 1)[0] + '/' + name
        try:
            data, why = fetch(url), ''
            if not (good_weapons if name == WEAPONS else good_words)(data):
                data, why = None, 'the answer is not such a file'
        except Exception as e:  # noqa: BLE001 (network errors of any kind)
            data, why = None, str(getattr(e, 'reason', '') or e or type(e).__name__)[:120]
        with self.lock:
            had = self.have.get(key)
            n = self.bad[key] = 0 if data else self.bad.get(key, 0) + 1
            self.next[key] = time.monotonic() + (FRESH_S if data else AGAIN_S[min(n, len(AGAIN_S)) - 1])
            if data:
                self.have[key] = (data, 'web')
        if data and (not had or had[0] != data):
            self.log('web: %s from SaveMGO\'s web (%d bytes, sha256 %s)' % (name, len(data), hashlib.sha256(data).hexdigest()[:16]))
        if data and name == WEAPONS and self.keep:
            self._save(self._kept(region), data)
        if not data and n in (1, len(AGAIN_S)):
            self.log('web: %s not fetched (%s): %s' % (name, why, {
                'web': 'the values of before go on', 'kept': 'the last good copy is used', 'spare': 'the package\'s own copy is used'}.get(
                    had[1] if had else '', 'none here: no doll can log in, asked again' if name == WEAPONS else 'an empty one is used')))
        self.first[key].set()
        self._say()

    def _save(self, path, data):
        if self._read(path) == data:
            return
        try:
            with open(path + '.new', 'wb') as f:
                f.write(data)
            os.replace(path + '.new', path)
        except OSError as e:
            self.log('web: the weapon values could not be kept (%s)' % (e.strerror or e))

    def _say(self):
        with self.lock:
            keys = [k for k in self.first if k[1] == WEAPONS]
            st = 'asking'
            for k in keys:
                if k in self.have:
                    st = self.have[k][1]
                elif self.first[k].is_set() or not self.url:
                    st = 'none'
            if not keys and not self.url and not self.file and not self.spare:
                st = 'none'
        if st != self.state:
            self.state = st
            self.changed()
