#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline tests of hostnet/peerwatch.py on a made-up memory (the project's notes).   exit 0 = all PASS"""
import os
import struct
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from hostnet.peerwatch import ENTRIES, PEER, STRIDE, PeerWatch  # noqa: E402

FAILS = []
BASE = ENTRIES['ULUS10290']


def check(what, ok, detail=''):
    print('%s %s%s' % ('PASS' if ok else 'FAIL', what, '  [%s]' % (detail,) if detail != '' and not ok else ''))
    if not ok:
        FAILS.append(what)


class Memory:
    def __init__(self):
        self.b = bytearray(0x01800000)
        for i in range(10):
            self.put(BASE + i * STRIDE, b'\xff')
        self.peers = {}

    def put(self, a, data):
        self.b[a - 0x08800000:a - 0x08800000 + len(data)] = data

    def read(self, a, n):
        return bytes(self.b[a - 0x08800000:a - 0x08800000 + n])

    def player(self, i, pid, stamp, expiries=(), send_used=0, state=0x216, link=8):
        p = 0x08C8D000 + i * PEER
        q = [0x09000000 + (3 * i + k) * 0x1000 for k in range(3)]
        self.put(BASE + i * STRIDE, struct.pack('<BBHII', pid, 0, state, p, 0x20))
        b = bytearray(PEER)
        b[0] = link
        struct.pack_into('<III', b, 0x18, *q)
        struct.pack_into('<Q', b, 0x48, stamp)
        struct.pack_into('<I', b, 0x6C, 1800)
        struct.pack_into('<I', b, 0x7C, 64000)
        self.put(p, bytes(b))
        self.put(q[0], struct.pack('<HH', 0x800, 8 + send_used))
        body = b''.join(struct.pack('<IHHBBB', 0x30000001, 900, 13, n, f, k).ljust(16, b'\0') for k, (n, f) in enumerate(expiries))
        self.put(q[1], struct.pack('<HHI', 0x800, 8 + len(body), 0) + body)
        self.put(q[2], struct.pack('<HH', 0x800, 8))

    def gone(self, i):
        self.put(BASE + i * STRIDE, b'\xff' + bytes(11))


def main():
    m = Memory()
    w = PeerWatch(m.read, 'ULUS10290')
    check('an empty room says nothing', w.sample(0) == [])
    m.player(0, 1, 100, [(0, 1), (1, 1)])
    m.player(1, 2, 100)
    check('two healthy players say nothing', w.sample(1) == [])
    told = []
    for t in range(2, 14):                         # player 1: datagrams go on, one message is never confirmed
        m.player(0, 1, 100 + t, [(min(10, t - 1), 1), (12, 0x81)])
        m.player(1, 2, 100 + t)
        told += w.sample(t)
    check('a message that is never confirmed: told from the 4th run-out on, once each, a finished one not counted',
          [e['worst'] for e in told] == [4, 5, 6, 7, 8, 9, 10] and all(e['id'] == 1 and e['silent'] == 0 for e in told), told[:2])
    m.gone(0)
    e = w.sample(14)
    check('he is dropped: p2p_lost with the last samples, the last one at 10 of 11',
          len(e) == 1 and e[0]['kind'] == 'p2p_lost' and e[0]['id'] == 1 and e[0]['how'] == 'unconfirmed' and e[0]['samples'][-1][2]['worst'] == 10, e)
    m.player(0, 1, 500)
    check('another player on his number starts clean', w.sample(15) == [] and w.said[1] == (0, (), 0))
    for t in range(16, 30):
        m.player(1, 2, 113)                        # player 2: no datagram any more
        e = w.sample(t)
        if e:
            break
    check('silence is told after 10 s', e and e[0]['id'] == 2 and 'no datagram' in e[0]['why'] and 10 <= e[0]['silent'] < 12, e)
    m.player(0, 1, 600, send_used=0x700)
    e = [x for x in w.sample(30) if x['id'] == 1]
    check('a nearly full queue is told', e and 'send queue nearly full' in e[0]['why'], e)
    m.player(2, 3, 1, state=0x202)
    w.sample(31)
    m.gone(2)
    check('one who never got into play is no loss', not [x for x in w.sample(32) if x['kind'] == 'p2p_lost'])
    m.player(3, 4, 1)
    w.sample(33)
    m.gone(3)
    e = [x for x in w.sample(34) if x['kind'] == 'p2p_lost']
    check('he leaves: how = left', [x['how'] for x in e] == ['left'], e)
    m.player(3, 5, 1)
    w.sample(35)
    m.player(3, 5, 2, state=0x217)
    w.sample(36)
    m.gone(3)
    e = [x for x in w.sample(37) if x['kind'] == 'p2p_lost']
    check('the host ejects him: how = ejected', [x['how'] for x in e] == ['ejected'], e)
    m.player(3, 6, 7)
    w.sample(40)
    w.sample(69)
    m.gone(3)
    e = [x for x in w.sample(70.5) if x['kind'] == 'p2p_lost' and x['id'] == 6]
    check('30 s without a datagram: how = silent', [x['how'] for x in e] == ['silent'], e)
    check('MPO classic: nothing read, nothing said', PeerWatch(None, 'ULES00645').sample(1) == [])
    print('== %d FAIL' % len(FAILS) if FAILS else '== all PASS')
    return 1 if FAILS else 0


if __name__ == '__main__':
    sys.exit(main())
