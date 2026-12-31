#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""hostnet/webfiles.py: the weapon values and the word list for the dolls, against a web server that answers well, slowly, with a web page,
with half a file, or not at all (on 127.0.0.1). The values here are made up: only the file's frame counts."""
import http.server
import os
import shutil
import struct
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
from hostnet import webfiles as F  # noqa: E402

FAILS = []


def check(what, ok, detail=''):
    print(('ok    ' if ok else 'FAIL  ') + what + ('' if ok else '  (%s)' % (str(detail)[:300])))
    if not ok:
        FAILS.append(what)


def values(fill):
    """A file with the frame of a weapon_params.bin, its sections all `fill`."""
    head = struct.pack('<5I', F.MAGIC, 0, 1, 2, 3)
    return head + b''.join(struct.pack('<3I', 100, 0, 92 + 100 * k) for k in range(6)) + bytes([fill]) * 600


class Side:
    """A web server whose answers a test changes: how = good, page, half, slow, drip, 404."""

    def __init__(self):
        self.how, self.body, self.asked = 'good', values(1), []
        side = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                side.asked.append(self.path)
                body = side.body if self.path.endswith(F.WEAPONS) else bytes(24)
                if side.how == 'slow':
                    time.sleep(8)
                if side.how == '404':
                    return self.send_error(404)
                if side.how == 'page':
                    body = b'<!doctype html><title>Just a moment</title>' + b' ' * 2000
                if side.how == 'half':
                    body = body[:300]
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                try:
                    for i in range(0, len(body), 1 if side.how == 'drip' else len(body)):
                        self.wfile.write(body[i:i + (1 if side.how == 'drip' else len(body))])
                        self.wfile.flush()
                        if side.how == 'drip':
                            time.sleep(0.2)
                except OSError:
                    pass
        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = 'http://127.0.0.1:%d/{region}/mpo/text/weapon_params.bin' % self.srv.server_port


def until(cond, s=30.0):
    end = time.monotonic() + s
    while time.monotonic() < end and not cond():
        time.sleep(0.02)
    return cond()


def main():
    F.WAIT_S, F.AGAIN_S = 4.0, (0.3, 0.3, 0.3)
    F.fetch.__defaults__ = (3.0,)
    tmp, empty = tempfile.mkdtemp(prefix='webfiles_'), tempfile.mkdtemp(prefix='webfiles_')
    keep = os.path.join(tmp, 'weapon_params_us.bin')
    side = Side()
    made = []

    def new(folder=tmp, region='us', **k):
        """Another gate, with a log of its own; the ones before ask no more."""
        for w in made:
            w.next = {x: float('inf') for x in w.next}
        log = []
        w = F.WebFiles(url=k.pop('url', side.url), keep=folder, region=region, log=log.append, **k)
        made.append(w)
        return w, log

    def timed(w, region='us'):
        t0 = time.monotonic()
        return w.get(region, F.WEAPONS), time.monotonic() - t0
    try:
        check('what is such a file', F.good_weapons(values(1)) and not F.good_weapons(values(1)[:300]) and not F.good_weapons(b'<html>' + b' ' * 900) and not F.good_weapons(b''))
        w, log = new()
        check('a good answer: there before the first doll asks', until(lambda: w.state == 'web') and w.get('us', F.WEAPONS) == side.body, (w.state, log))
        check('... for the disc\'s region, and the word list', until(lambda: len(side.asked) == 2) and sorted(side.asked) == [
            '/us/mpo/text/list_ngword_utf8_lf.bin', '/us/mpo/text/weapon_params.bin'] and w.get('us', F.WORDS) == bytes(24), side.asked)
        time.sleep(0.8)
        check('... not asked again for hours, and kept on the disk', len(side.asked) == 2 and open(keep, 'rb').read() == side.body, side.asked)
        good, k = side.body, 1
        for how, words in (('page', 'a web page'), ('half', 'half a file'), ('404', 'a 404'), ('slow', 'no answer in time'), ('drip', 'a byte now and then')):
            k += 1
            side.how, side.body = how, values(k)
            w, log = new()
            got, dt = timed(w)
            said = lambda: [x for x in log if 'the last good copy is used' in x and F.WEAPONS in x]       # noqa: E731
            check('%s: the last good copy at once, said once, kept' % words, got == good and dt < 2.5 and w.state == 'kept' and until(said) and
                  len(said()) == 1 and open(keep, 'rb').read() == good, (w.state, dt, log))
            side.how = 'good'
            check('... the web well again: the new values by themselves', until(lambda: w.get('us', F.WEAPONS) == side.body and w.state == 'web'), (w.state, log))
            good = side.body
        # nothing kept here
        spare = os.path.join(tmp, 'spare.bin')
        with open(spare, 'wb') as f:
            f.write(values(77))
        side.how = '404'
        w, log = new(empty, spare=spare)
        check('no copy, no answer: the package\'s own', w.get('us', F.WEAPONS) == values(77) and w.state == 'spare', w.state)
        w, log = new(empty)
        got, dt = timed(w)
        check('none at all: said, not waited for long', got is None and dt < 9 and until(lambda: w.state == 'none') and any('no doll can log in' in x for x in log), (w.state, dt, log))
        check('... no word list then (the gate gives an empty one)', w.get('us', F.WORDS) is None)
        side.how, side.body = 'good', values(99)
        check('... and by itself once the web answers', until(lambda: w.state == 'web') and w.get('us', F.WEAPONS) == values(99), (w.state, log))
        os.unlink(os.path.join(empty, 'weapon_params_us.bin'))
        side.how = 'slow'
        w, log = new(empty)
        got, dt = timed(w)
        check('none, and a web that hangs: the short while at most', got is None and dt < 7.5, dt)
        side.how = 'good'
        w, log = new(empty, region=None)
        check('a region nobody named before: asked for at the first doll', w.get('eu', F.WEAPONS) == values(99) and '/eu/mpo/text/weapon_params.bin' in side.asked, side.asked[-3:])
        n = len(side.asked)
        w, log = new(empty, file=spare)
        check('values set by hand: those, the web is not asked for any', w.get('us', F.WEAPONS) == values(77) and w.state == 'file' and
              until(lambda: len(side.asked) > n) and not any(x.endswith(F.WEAPONS) for x in side.asked[n:]), side.asked[n:])
        w, log = new(file='/nowhere/x.bin')
        check('a file set by hand that cannot be read: said, the others used', any('/nowhere/x.bin) cannot be used' in x for x in log) and w.get('us', F.WEAPONS) is not None, log)
        w, log = new(empty, url=None, region=None)
        check('no source at all: none', w.state == 'none' and w.get('us', F.WEAPONS) is None, w.state)
    finally:
        side.srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(empty, ignore_errors=True)
    print('test_webfiles: %s' % ('PASS' if not FAILS else '%d FAIL' % len(FAILS)))
    return 1 if FAILS else 0


if __name__ == '__main__':
    sys.exit(main())
