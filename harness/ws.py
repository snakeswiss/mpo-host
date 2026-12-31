# SPDX-License-Identifier: GPL-2.0-or-later
"""Minimal WebSocket client (RFC 6455), standard library only.

Enough for the PPSSPP debugger (text frames, subprotocol "debugger.ppsspp.org"): handshake,
masked text frames out, text / continuation / ping / pong / close in. No TLS, no extensions.
Kept small on purpose: the production doll runtime ports it to C++ one to one.
"""
import base64
import hashlib
import os
import socket
import struct

_GUID = b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
_QUICKACK = getattr(socket, 'TCP_QUICKACK', None)


class WSClosed(ConnectionError):
    pass


class WSClient:
    def __init__(self, host, port, path='/debugger', subprotocol='debugger.ppsspp.org', timeout=10.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        key = base64.b64encode(os.urandom(16))
        req = (b'GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
               b'Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: %s\r\n\r\n'
               % (path.encode(), host.encode(), port, key, subprotocol.encode()))
        self.sock.sendall(req)
        self._buf = b''
        head = self._read_until(b'\r\n\r\n')
        status = head.split(b'\r\n', 1)[0]
        if b' 101 ' not in status + b' ':
            raise ConnectionError('websocket upgrade refused: %r' % status)
        want = base64.b64encode(hashlib.sha1(key + _GUID).digest())
        if want not in head:
            raise ConnectionError('websocket upgrade: bad Sec-WebSocket-Accept')
        self.bytes_in = 0
        self.bytes_out = 0

    def _read_until(self, marker):
        while marker not in self._buf:
            d = self.sock.recv(65536)
            if not d:
                raise WSClosed('closed during handshake')
            self._buf += d
        i = self._buf.index(marker) + len(marker)
        head, self._buf = self._buf[:i], self._buf[i:]
        return head

    def _quickack(self):
        # The debugger writes a frame's header and payload in separate sends without TCP_NODELAY:
        # with our delayed ACK, Nagle holds the payload ~40 ms (measured on 16 KB reads). Quick ACKs
        # (Linux, not sticky: set before every recv) remove that stall.
        if _QUICKACK is not None:
            try:
                self.sock.setsockopt(socket.IPPROTO_TCP, _QUICKACK, 1)
            except OSError:
                pass

    def _read(self, n):
        while len(self._buf) < n:
            self._quickack()
            d = self.sock.recv(max(65536, n - len(self._buf)))
            if not d:
                raise WSClosed('connection closed')
            self._buf += d
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def settimeout(self, t):
        self.sock.settimeout(t)

    def has_buffered(self):
        return bool(self._buf)

    def _send_frame(self, opcode, payload):
        n = len(payload)
        hdr = bytes([0x80 | opcode])
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack('>H', n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack('>Q', n)
        mask = os.urandom(4)
        if n:
            # XOR with the repeated mask; int arithmetic is far faster than a byte loop.
            m = (mask * (n // 4 + 1))[:n]
            payload = (int.from_bytes(payload, 'little') ^ int.from_bytes(m, 'little')).to_bytes(n, 'little')
        self.sock.sendall(hdr + mask + payload)
        self.bytes_out += len(hdr) + 4 + n

    def send_text(self, text):
        self._send_frame(0x1, text.encode('utf-8'))

    def recv_text(self):
        """Next complete text message (pings answered, pongs dropped). Raises WSClosed on close."""
        parts = []
        while True:
            b0, b1 = self._read(2)
            op = b0 & 0x0F
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(n) if n else b''
            if mask:
                m = (mask * (n // 4 + 1))[:n]
                data = (int.from_bytes(data, 'little') ^ int.from_bytes(m, 'little')).to_bytes(n, 'little')
            self.bytes_in += 2 + n
            if op == 0x8:
                raise WSClosed('closed by peer')
            if op == 0x9:
                self._send_frame(0xA, data)
                continue
            if op == 0xA:
                continue
            parts.append(data)
            if b0 & 0x80:
                return b''.join(parts).decode('utf-8', 'replace')

    def close(self):
        try:
            self._send_frame(0x8, struct.pack('>H', 1000))
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
