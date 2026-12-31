#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""STUN servers of several kinds side by side, each request and answer logged (test only; the project's notes).

    stun_kinds.py SECONDS KIND=IP[,IP2] ...

full      RFC 3489: two addresses with two ports, change requests obeyed, CHANGED-ADDRESS given
same      one address, change requests ignored (answered from where they were asked), CHANGED-ADDRESS = itself, other port
nochanged one address, change requests ignored, no CHANGED-ADDRESS (a server of RFC 5389 that skips what it does not know)
err420    one address, no CHANGED-ADDRESS, a change request gets error 420 with ERROR-CODE and UNKNOWN-ATTRIBUTES
padded    as full, with a SOFTWARE attribute of 22 letters, padded to 24 (RFC 5389)
port      as full, but it names another port (one more) than the one it was asked from: what a game with its public address on its own
          card then meets is 0x50, P519, with the port open (the first rented server, 23/12)
silent    logs, answers nothing
"""
import asyncio
import socket
import struct
import sys
import time

P = (3478, 3479)


def addr(t, ip, port):
    return struct.pack('>HHBBH', t, 8, 0, 1, port) + socket.inet_aton(ip)


class Srv:
    def __init__(self, kind, ips):
        self.k, self.ips, self.t = kind, ips, {}

    async def start(self):
        loop = asyncio.get_running_loop()
        for i, ip in enumerate(self.ips):
            for j, port in enumerate(P):
                s = self

                class Pr(asyncio.DatagramProtocol):
                    def datagram_received(self, d, a, i=i, j=j):
                        s.got(i, j, d, a)
                self.t[i, j] = (await loop.create_datagram_endpoint(Pr, local_addr=(ip, port)))[0]

    def got(self, i, j, d, a):
        typ, ln = struct.unpack_from('>HH', d) if len(d) >= 20 else (None, 0)
        fl, o = 0, 20
        while typ == 1 and o + 4 <= len(d):
            at, al = struct.unpack_from('>HH', d, o)
            if at == 3:
                fl = struct.unpack_from('>I', d, o + 4)[0]
            o += 4 + ((al + 3) & ~3)
        k, ans, ri, rj = self.k, None, i, j
        if typ == 1 and k != 'silent':
            body, rt = addr(1, a[0], a[1] + (k == 'port')), 0x0101
            if k in ('full', 'padded', 'port'):
                ri, rj = (1 - i if fl & 4 else i), (1 - j if fl & 2 else j)
                body += addr(4, self.ips[ri], P[rj]) + addr(5, self.ips[1 - i], P[1 - j])
            elif k == 'same':
                body += addr(4, self.ips[i], P[j]) + addr(5, self.ips[i], P[1 - j])
            elif k == 'err420' and fl:
                rt, body = 0x0111, struct.pack('>HHI', 9, 4, 0x0414) + struct.pack('>HHHH', 10, 2, 3, 0)
            if k == 'padded':
                body += struct.pack('>HH', 0x8022, 22) + b'Test server 1.0 abcdef' + b'\0\0'
            ans = struct.pack('>HH', rt, len(body)) + d[4:20] + body
            self.t[ri, rj].sendto(ans, a)
        print('%.3f %s %s:%d from %s:%d change=%d tid %s -> %s' % (time.time(), k, self.ips[i], P[j], a[0], a[1], fl, d[4:8].hex(),
              'nothing' if ans is None else 'type %04x from %s:%d, %d bytes' % (struct.unpack_from('>H', ans)[0], self.ips[ri], P[rj], len(ans))), flush=True)


async def main():
    for w in sys.argv[2:]:
        k, ips = w.split('=')
        await Srv(k, ips.split(',')).start()
    print('up', flush=True)
    await asyncio.sleep(float(sys.argv[1]))


if __name__ == '__main__':
    asyncio.run(main())
