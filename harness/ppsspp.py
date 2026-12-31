# SPDX-License-Identifier: GPL-2.0-or-later
"""Client of the PPSSPP WebSocket debugger (subprotocol debugger.ppsspp.org), as the doll runtime
uses it. Event semantics and costs: the project's notes section 3 (read in
ext/ppsspp/Core/Debugger/WebSocket of the project's PPSSPP tree, pinned 038e4b67).

Requests carry a numeric ticket; replies with the same ticket answer them, everything else
(cpu.stepping, game.*, cpu.breakpoint.hit, gpu.stats.get feed ...) goes to `self.events`.
`pipeline()` sends several requests before reading any reply: the server handles one connection's
messages in order on that connection's thread, so pipelining saves the client round trips but
not the per-request wait for the emulator thread (memory.* are served once per Core_RunLoopUntil
lap, i.e. once per guest frame flip or 100 ms of emulated time in headless).
"""
import base64
import collections
import json
import socket
import struct
import time

from .ws import WSClient, WSClosed

BUTTONS = ('cross', 'circle', 'triangle', 'square', 'up', 'down', 'left', 'right', 'start', 'select',
           'ltrigger', 'rtrigger')


class DebuggerError(RuntimeError):
    pass


class Debugger:
    def __init__(self, port, host='127.0.0.1', name='mpo-host', timeout=10.0, quiet=True):
        self.port = port
        # Every blocking read gives up after `timeout` s (socket.timeout): a stopped or hung instance
        # must never hang its doll runtime.
        self.timeout = timeout
        self.ws = WSClient(host, port, timeout=timeout)
        self.ticket = 0
        self.events = collections.deque(maxlen=4096)
        self.info = self.request('version', name=name, version='1')
        if quiet:
            # Logger and input broadcasts are pure noise for a doll (input echoes our own sends).
            self.request('broadcast.config.set', disallowed={'logger': True, 'input': True})

    # ---- transport
    def _next(self):
        return json.loads(self.ws.recv_text())

    def send(self, event, **params):
        """Fire and forget (no ticket): replies, if any, land in self.events."""
        self.ws.send_text(json.dumps(dict(event=event, **params), separators=(',', ':')))

    def _send_ticket(self, event, params):
        self.ticket += 1
        t = self.ticket
        self.ws.send_text(json.dumps(dict(event=event, ticket=t, **params), separators=(',', ':')))
        return t

    def _wait(self, tickets):
        """Replies for these tickets, in order. Error replies raise after all are read."""
        want = set(tickets)
        got = {}
        while want:
            m = self._next()
            t = m.get('ticket')
            if t in want:
                got[t] = m
                want.discard(t)
            else:
                self.events.append(m)
        out = []
        for t in tickets:
            m = got[t]
            if m.get('event') == 'error':
                raise DebuggerError(m.get('message', 'error'))
            out.append(m)
        return out

    def request(self, event, **params):
        return self._wait([self._send_ticket(event, params)])[0]

    def pipeline(self, reqs):
        """reqs: [(event, params_dict)] -> replies in the same order."""
        tickets = [self._send_ticket(e, p) for e, p in reqs]
        return self._wait(tickets)

    def poll_events(self, timeout=0.0):
        """Read whatever arrived within `timeout` seconds into self.events."""
        self.ws.settimeout(timeout if timeout > 0 else 0.0001)
        try:
            while True:
                self.events.append(self._next())
                self.ws.settimeout(0.0001)
        except (socket.timeout, BlockingIOError):
            pass
        finally:
            self.ws.settimeout(self.timeout)

    def wait_event(self, name, timeout=10.0):
        for i, m in enumerate(self.events):
            if m.get('event') == name and 'ticket' not in m:
                del self.events[i]
                return m
        end = time.monotonic() + timeout
        self.ws.settimeout(timeout)
        try:
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    raise TimeoutError(name)
                self.ws.settimeout(left)
                m = self._next()
                if m.get('event') == name and 'ticket' not in m:
                    return m
                self.events.append(m)
        except socket.timeout:
            raise TimeoutError(name)
        finally:
            self.ws.settimeout(self.timeout)

    def close(self):
        self.ws.close()

    # ---- status
    def cpu_status(self):
        """Direct read on the WebSocket thread (no emulator-thread round trip)."""
        return self.request('cpu.status')

    def game_status(self):
        return self.request('game.status')

    def pause(self, timeout=10.0):
        """cpu.stepping: no reply (deferred); a cpu.stepping event follows once stopped."""
        if self.cpu_status().get('stepping'):
            return
        self.send('cpu.stepping')
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                self.wait_event('cpu.stepping', timeout=0.005)
            except TimeoutError:
                pass
            if self.cpu_status().get('stepping'):
                return
        raise TimeoutError('cpu.stepping')

    def resume(self):
        """cpu.resume (no reply; a cpu.resume event follows once running)."""
        self.send('cpu.resume')

    def speed(self, fast_forward=None, percent='keep'):
        p = {}
        if fast_forward is not None:
            p['fastForward'] = bool(fast_forward)
        if percent != 'keep':
            p['percent'] = percent
        return self.request('game.speed.set', **p)

    def wait_flip(self):
        """gpu.stats.get: answered after the next display flip (one 'frame' of the game)."""
        return self.request('gpu.stats.get')

    # ---- memory
    def read(self, addr, size):
        return base64.b64decode(self.request('memory.read', address=addr, size=size)['base64'])

    def read_many(self, ranges):
        """[(addr, size)] -> [bytes], pipelined."""
        reps = self.pipeline([('memory.read', {'address': a, 'size': n}) for a, n in ranges])
        return [base64.b64decode(r['base64']) for r in reps]

    def write(self, addr, data):
        self.request('memory.write', address=addr, base64=base64.b64encode(data).decode())

    def u32(self, addr):
        return struct.unpack('<I', self.read(addr, 4))[0]

    def w32(self, addr, v):
        self.write(addr, struct.pack('<I', v & 0xFFFFFFFF))

    def search_bytes(self, needle, start=0x08800000, size=0x01800000, max_results=4):
        r = self.request('memory.search', address=start, size=size, type='bytes',
                         base64=base64.b64encode(needle).decode(), maxResults=max_results)
        return r.get('matches', [])

    # ---- input (held state persists until changed)
    def buttons(self, **state):
        self.request('input.buttons.send', buttons=state)

    def buttons_nowait(self, **state):
        self.send('input.buttons.send', buttons=state)

    def press(self, button, frames=1):
        """input.buttons.press: held for `frames` emulated vblanks; reply when released."""
        return self.request('input.buttons.press', button=button, duration=frames)

    def analog(self, x, y, stick='left'):
        self.request('input.analog.send', x=float(x), y=float(y), stick=stick)

    def analog_nowait(self, x, y, stick='left'):
        self.send('input.analog.send', x=float(x), y=float(y), stick=stick)


class ParallelReader:
    """Extra debugger connections that read at the same time. Each memory.read waits for the
    emulator thread (about 2.1 ms while the game is stopped: headless does not wake its idle wait);
    the thread serves every queued request in one lap, so k connections read k spans in about
    the time of one (measured: 1 connection 416 reads/s, 4 connections 1335 reads/s)."""

    def __init__(self, port, n, host='127.0.0.1', name='mpo-host-reader'):
        import concurrent.futures
        self.conns = [Debugger(port, host=host, name='%s%d' % (name, i)) for i in range(n)]
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=n)

    def read_many(self, ranges):
        k = len(self.conns)
        groups = [ranges[i::k] for i in range(k)]
        futs = [self.pool.submit(c.read_many, g) for c, g in zip(self.conns, groups) if g]
        parts = [f.result() for f in futs]
        out = [None] * len(ranges)
        for i, part in enumerate(parts):
            for j, v in enumerate(part):
                out[i + j * k] = v
        return out

    def close(self):
        for c in self.conns:
            try:
                c.close()
            except Exception:
                pass
        self.pool.shutdown(wait=False)


def connect_retry(port, host='127.0.0.1', name='mpo-host', deadline_s=30.0, proc=None, timeout=10.0):
    """Connect as soon as the instance's debugger listens; gives up at the deadline or when `proc`
    (a subprocess.Popen) has exited."""
    end = time.monotonic() + deadline_s
    last = None
    while time.monotonic() < end:
        if proc is not None and proc.poll() is not None:
            raise ConnectionError('instance exited (code %s) before its debugger answered' % proc.returncode)
        try:
            return Debugger(port, host=host, name=name, timeout=timeout)
        except (OSError, WSClosed, ValueError) as e:
            last = e
            time.sleep(0.1)
    raise ConnectionError('debugger on port %d not reachable: %s' % (port, last))
