# SPDX-License-Identifier: GPL-2.0-or-later
"""Is a host's UDP port reachable from outside? (the project's notes)

The game answers that question itself when it connects: it sends RFC 3489 requests from its UDP port to the STUN
server, one of them asking for the answer from the server's other address and port. It goes on only when that answer
arrives (NAT status 0x10 or 0x90) and stops with "Cannot create game in the current network environment (P519)" on
any other status. This program sends the same
requests from the same port before the game starts, and says why they fail.

What is sent: the game's own requests, byte for byte but for the transaction id, 3 datagrams when the port is open
and 6 when it is closed (at most 12 when datagrams get lost; the game repeats each request up to 5 times). Run it once
before a host's start, never in a loop: with --state the last answer is given again within --min-interval seconds.

  python3 -m hostnet.portcheck --port 5730 [--stun stun.mgo2pc.com:3478] [--state FILE] [--min-interval 60]

One JSON object on stdout, exit 0 when players can reach the port, 1 when not, 2 when it cannot be told.

  verdict    open       the unasked-for answer arrived: players can join
             closed     it did not: `where` = "server" (it reached this machine, whose own firewall dropped it),
                        "provider" (it never reached this machine: the provider's firewall, or a router without a port
                        forward when `nat` is true) or null (not run as root: not known which)
             no_answer  not even the plain request was answered; `where` as above ("provider" can also be a STUN
                        server that is down)
             in_use     a program (the running host bot) has the port; a game that is online passed this test itself
             unknown    the STUN server cannot be used (name not found), or its answers prove nothing (`server`, `why`)
  server     what the STUN server is worth, null when nothing was asked:
             ok           it answers from its other address and port: the only kind that proves anything
             silent       no answer at all (it is down, or a firewall on the way)
             half         its second address is silent or change requests are not carried out: the game ends with P519 or
                          P518 although the port may be open
             one_address  it answers a change request from the address it was asked at. The game does not compare the
                          addresses and takes the port for open: with such a server neither the
                          game nor this check knows whether players can join
             unreadable   an attribute's length is not a multiple of 4: the game steps over it without the padding, reads on
                          beside the attributes and never comes back
  status     the NAT status the game would compute from these answers, null when the test did not get that far
  nat        true when the machine's own address is not its public one (normal at AWS, Google, Azure, Oracle)
  public     the public address and port the STUN server saw
  sent       datagrams sent;  t: when (Unix time);  cached: true when an earlier answer was given again
"""
import argparse
import ctypes
import json
import os
import select
import socket
import struct
import sys
import time

CHANGE_BOTH, CHANGE_PORT = 6, 2
OPEN, FULL_CONE, BLOCKED, PORT_RESTRICTED, SILENT = 0x10, 0x90, 0x30, 0xB3, 0x02
PLAYABLE = (OPEN, FULL_CONE)           # ntmenu2 0x3ef58 (ULUS10290): the two statuses the game goes on with
WAITS = (0.5, 1.0, 1.6)                # the game waits 0.1, 0.2, 0.4, 0.8 and 1.6 s: the same 3.1 s with fewer repeats


def request(change=0):
    """(transaction id, datagram) as the game builds it: its library adds a private attribute 0xF000 to the first
    request and to the change-both request, none to the change-port one."""
    tid = os.urandom(16)
    if change == CHANGE_BOTH:
        body = struct.pack('>HHIHHHHII', 3, 4, change, 0xF000, 12, 0x573, 0, 4, 4)
    elif change:
        body = struct.pack('>HHI', 3, 4, change)
    else:
        body = struct.pack('>HHHHI', 0xF000, 8, 0x573, 0, 2)
    return tid, struct.pack('>HH', 1, len(body)) + tid + body


def parse(data, tid):
    """{'mapped': (ip, port), 'changed': (ip, port), 'plain': no padded attribute} of a binding response to `tid`, or
    None."""
    if len(data) < 20 or data[4:20] != tid or struct.unpack_from('>H', data)[0] != 0x0101:
        return None
    out, o, end = {'plain': True}, 20, min(len(data), 20 + struct.unpack_from('>H', data, 2)[0])
    while o + 4 <= end:
        t, n = struct.unpack_from('>HH', data, o)
        if t in (1, 5, 0x802C) and n >= 8 and o + 12 <= end:            # 0x802C: RFC 5780's name for the second address
            port, = struct.unpack_from('>H', data, o + 6)
            out['mapped' if t == 1 else 'changed'] = (socket.inet_ntoa(data[o + 8:o + 12]), port)
        out['plain'] = out['plain'] and n % 4 == 0
        o += 4 + ((n + 3) & ~3)
    return out if 'mapped' in out else None


class Wire:
    """Sees the UDP datagrams for one port as they reach this machine, before its own firewall does (needs root:
    else `ok` is False)."""

    def __init__(self, port):
        self.s, self.seen = None, set()
        # IPv4 header first (SOCK_DGRAM): protocol UDP and destination port = port, else dropped in the kernel
        code = [(0x30, 0, 0, 9), (0x15, 0, 4, 17), (0xB1, 0, 0, 0), (0x48, 0, 0, 2), (0x15, 0, 1, port),
                (0x06, 0, 0, 2048), (0x06, 0, 0, 0)]
        prog = ctypes.create_string_buffer(b''.join(struct.pack('HBBI', *c) for c in code))
        try:
            s = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(0x0800))      # IPv4, all interfaces
        except (AttributeError, OSError):
            self.ok = False
            return
        s.setsockopt(socket.SOL_SOCKET, 26, struct.pack('HL', len(code), ctypes.addressof(prog)))    # SO_ATTACH_FILTER
        s.setblocking(False)
        self.s, self.ok = s, True

    def look(self):
        while self.s is not None:
            try:
                p, addr = self.s.recvfrom(2048)
            except OSError:
                return
            h = (p[0] & 15) * 4
            if addr[2] != socket.PACKET_OUTGOING and len(p) >= h + 28:
                self.seen.add(p[h + 12:h + 28])                       # the transaction id

    def close(self):
        if self.s is not None:
            self.s.close()


class Asker:
    def __init__(self, wire, waits):
        self.wire, self.waits, self.sent = wire, waits, 0

    def ask(self, sock, server, change=0):
        """One request, repeated until it is answered: (answer or None, whether an answer reached the machine)."""
        tid, data = request(change)
        for wait in self.waits:
            end = time.monotonic() + wait
            try:
                sock.sendto(data, server)
                self.sent += 1
            except OSError:                                    # an ICMP error of an earlier datagram, or no route
                pass
            while (left := end - time.monotonic()) > 0:
                if not select.select([sock], [], [], left)[0]:
                    break
                try:
                    answer, source = sock.recvfrom(2048)
                    ans = parse(answer, tid)
                except OSError:
                    continue
                if ans:
                    ans['from'] = source[:2]
                    return ans, True
        self.wire.look()
        return None, tid in self.wire.seen


def udp(port=0):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.bind(('0.0.0.0', port))
    except OSError:
        s.close()
        raise
    return s


def own_address(server):
    """This machine's address on the way to the server (nothing is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(server)
        return s.getsockname()[0]


def check(port, stun='stun.mgo2pc.com', stun_port=3478, waits=WAITS):
    r = {'port': port, 'verdict': 'unknown', 'where': None, 'status': None, 'nat': None, 'public': None, 'why': None,
         'server': None, 'sent': 0, 't': int(time.time()), 'cached': False}
    try:
        sock = udp(port)
    except OSError as e:
        r.update(verdict='in_use', why='UDP %d: %s' % (port, e.strerror))
        return r
    wire = Wire(port)
    a = Asker(wire, waits)

    def where(arrived):
        return None if not wire.ok else 'server' if arrived else 'provider'
    try:
        try:
            server = (socket.gethostbyname(stun), stun_port)
            own = own_address(server)
        except OSError as e:
            r['why'] = 'no way to the STUN server %s: %s' % (stun, e.strerror)
            return r
        first, arrived = a.ask(sock, server)
        if first is None:
            r.update(verdict='no_answer', status=SILENT, where=where(arrived), why='no answer to a plain request',
                     server=None if arrived else 'silent')
            return r
        r['public'], r['nat'] = list(first['mapped']), first['mapped'][0] != own
        if not first['plain']:
            r.update(server='unreadable', why='the game cannot read the answers of the STUN server %s' % stun)
            return r
        both, arrived = a.ask(sock, server, CHANGE_BOTH)
        half = 'the STUN server %s does not answer from its second address or port: no test possible' % stun
        if both and both['from'][0] == server[0]:
            r.update(server='one_address', why='the STUN server %s answers from the address it was asked at: no test possible' % stun)
            return r
        if both:
            # The game writes to the STUN server's second address later in its own test. A firewall remembers that for
            # 30 to 180 s: after a game has just run on this port, the answer above alone would pass a closed port.
            # An answer from the first address's other port, which no game ever writes to, would not.
            one, arrived = a.ask(sock, server, CHANGE_PORT)
            if one and one['from'][1] == server[1]:
                r.update(server='one_address', why='the STUN server %s answers from the port it was asked at: no test possible' % stun)
                return r
            if one:
                r.update(verdict='open', server='ok', status=FULL_CONE if r['nat'] else OPEN)
                return r
            # closed, or a server that does not know this request? From a port that wrote to the server's other port first
            with udp() as other:
                a.ask(other, (server[0], both['from'][1]))
                if both['from'][1] == server[1] or a.ask(other, server, CHANGE_PORT)[0] is None:
                    r.update(server='ok', why='the STUN server %s does not answer from its other port alone: open now, but a game '
                             'that ran just before may have opened it' % stun)
                    return r
        else:
            # The port, or a STUN server whose second address is down or that does not know the request? Asked from
            # another port, so that the firewall does not open this one for the game's own test. That port has written
            # to the second address, so an answer from there arrives.
            with udp() as other:
                second = first.get('changed', ('0.0.0.0', 0))
                if second[0] in ('0.0.0.0', server[0]) or not second[1] or a.ask(other, second)[0] is None \
                        or a.ask(other, server, CHANGE_BOTH)[0] is None:
                    r.update(server='half', why=half)
                    return r
        r.update(verdict='closed', server='ok', where=where(arrived), status=PORT_RESTRICTED if r['nat'] else BLOCKED,
                 why='only addresses this port wrote to first can reach it')
        return r
    finally:
        r['sent'] = a.sent
        wire.close()
        sock.close()


def once(path, interval, port, stun, stun_port):
    """check(), or its last answer for the same port and server when that is younger than `interval` seconds. A port
    in use is not kept: nothing was sent for it."""
    key = '%d %s:%d' % (port, stun, stun_port)
    try:
        with open(path) as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    last = old.get(key) if isinstance(old, dict) else None
    if isinstance(last, dict) and 0 <= time.time() - last.get('t', 0) < interval:
        return dict(last, cached=True)
    r = check(port, stun, stun_port)
    if r['sent']:
        old = old if isinstance(old, dict) else {}
        old[key] = r
        tmp = '%s.%d.tmp' % (path, os.getpid())
        with open(tmp, 'w') as f:
            json.dump(old, f)
        os.replace(tmp, path)
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--port', type=int, required=True, help="the host's UDP port")
    ap.add_argument('--stun', default='stun.mgo2pc.com:3478', help='the STUN server its game uses')
    ap.add_argument('--state', help='file with the last answers: not asked again within --min-interval')
    ap.add_argument('--min-interval', type=float, default=60.0)
    a = ap.parse_args(argv)
    name, _, p = a.stun.partition(':')
    stun_port = int(p or 3478)
    r = once(a.state, a.min_interval, a.port, name, stun_port) if a.state else check(a.port, name, stun_port)
    print(json.dumps(r))
    return {'open': 0, 'in_use': 2, 'unknown': 2}.get(r['verdict'], 1)


if __name__ == '__main__':
    sys.exit(main())
