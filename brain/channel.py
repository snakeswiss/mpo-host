# SPDX-License-Identifier: GPL-2.0-or-later
"""The brain channel: the brain drives an `mpo-host` instance through shared memory instead of the WebSocket debugger.

The host-only build (src/host, the project's notes) creates one segment per instance, /dev/shm/<name> (`--channel=<name>`).
At the end of each game logic tick (the game's FrameSync) it copies the ranges the brain declared into the segment,
publishes the tick and waits for the brain's answer (at most its role's timeout: host 100 ms, doll 2 s), serving the
brain's read and screenshot requests meanwhile; then it puts the brain's pad into sceCtrl and its mouse counts into the
game layer's mouse input, so the next tick reads them. The channel only reads guest memory; it never writes game state.

Two layers here, standard library only (Linux):
- `Channel`: the protocol (attach, wait_tick, read, screenshot, pad, mouse, pace, events, stats).
- `ChannelDoll`: the harness doll runtime (harness/doll.py: status.json, command file, restarts) on `mpo-host` and the
  channel; same constructor and brain API as harness.doll.Doll, so brain/run.py picks it with one option:

      Doll = D.Doll
      if a.channel:
          from .channel import ChannelDoll as Doll
      d = Doll(spec, brain, pace=1.0, read_conns=a.read_conns, stop_after_s=a.stop_after, hang_s=30.0)

  `python3 -m brain.channel run <brain.run arguments>` runs brain/run.py with that choice made (proof runs).
"""
import ctypes
import mmap
import os
import platform
import struct
import sys
import time

from harness import brain as brains
from harness import doll as D
from harness import instance as inst
from harness import procstat

# ---------------------------------------------------------------------------------------------- layout (channel_layout.h)
MAGIC = b'MPOHOST-CHAN-01\0'
VERSION = 1
ROLE_HOST, ROLE_DOLL = 1, 2
FLAG_PICTURES, FLAG_BOOTED, FLAG_EXITING = 1, 2, 4
REQ_PING, REQ_READ, REQ_SCREENSHOT = 1, 2, 3
REP_OK, REP_BAD_RANGE, REP_NO_PICTURE, REP_TOO_BIG, REP_UNKNOWN = 0, -1, -2, -3, -4
EVENT_NAMES = {1: 'started', 2: 'booted', 3: 'brain_attached', 4: 'brain_gone', 5: 'brain_late', 6: 'pace',
               7: 'rebase', 8: 'exit', 9: 'brain_detached', 10: 'keyboard', 11: 'identity'}

OFF_MAGIC, OFF_VERSION, OFF_HEADER_SIZE, OFF_TOTAL_SIZE = 0x000, 0x010, 0x014, 0x018
OFF_ROLE, OFF_GAME_PID = 0x01C, 0x020
OFF_DATA_OFF, OFF_DATA_SIZE, OFF_RBUF_OFF, OFF_RBUF_SIZE = 0x024, 0x028, 0x02C, 0x030
OFF_FLAGS, OFF_TIMEOUT_MS, OFF_DISC_ID = 0x034, 0x038, 0x040
OFF_TICK_SEQ, OFF_TICK, OFF_TICK_US, OFF_VBLANKS = 0x080, 0x088, 0x090, 0x098
OFF_RANGES_USED, OFF_RANGES_BAD = 0x0A0, 0x0A4
OFF_BRAIN_EV, OFF_BRAIN_PID, OFF_BRAIN_DONE = 0x0C0, 0x0C4, 0x0C8
OFF_REQ_SEQ, OFF_REQ_KIND, OFF_REQ_ADDR, OFF_REQ_SIZE = 0x100, 0x104, 0x108, 0x10C
OFF_REP_SEQ, OFF_REP_STATUS, OFF_REP_LEN = 0x140, 0x144, 0x148
OFF_IN_BUTTONS, OFF_IN_LX, OFF_IN_LY, OFF_IN_RX, OFF_IN_RY = 0x180, 0x184, 0x188, 0x18C, 0x190
OFF_IN_MOUSE_DX, OFF_IN_MOUSE_DY = 0x198, 0x1A0
OFF_PACE_REQ, OFF_PACE_SEQ = 0x1C0, 0x1C4
OFF_ST_PACE, OFF_ST_SPEED, OFF_ST_BEHIND_MS, OFF_ST_REBASES = 0x200, 0x204, 0x208, 0x20C
OFF_ST_BRAIN_LATE, OFF_ST_PAD_LATE, OFF_ST_WAIT_US_LAST, OFF_ST_WAIT_US_MAX = 0x210, 0x214, 0x218, 0x21C
OFF_ST_WAIT_US_SUM, OFF_ST_REQS, OFF_ST_TICKS_WAITED = 0x220, 0x228, 0x230
OFF_RANGES_SEQ, OFF_RANGES_COUNT, OFF_RANGES = 0x800, 0x804, 0x810
MAX_RANGES, RANGE_ENTRY = 256, 24
OFF_EV_HEAD, OFF_EVENTS, EVENT_SLOTS, EVENT_ENTRY = 0x2400, 0x2440, 64, 64

# sceCtrl bits (PPSSPP Core/HLE/sceCtrl.h) for harness.brain.PAD_BUTTONS
BUTTON_BITS = {'select': 0x0001, 'start': 0x0008, 'up': 0x0010, 'right': 0x0020, 'down': 0x0040, 'left': 0x0080,
               'ltrigger': 0x0100, 'rtrigger': 0x0200, 'triangle': 0x1000, 'circle': 0x2000, 'cross': 0x4000,
               'square': 0x8000}

USER_RAM = (0x08800000, 0x01800000)     # PSP user memory (ctx.find searches it)
HOST_BINARY = os.environ.get('MPO_HOST_BINARY', '/opt/mpohost/dev/build/out/mpo-host')

# ---------------------------------------------------------------------------------------------- futex (shared, not private)
_SYS_FUTEX = {'x86_64': 202, 'aarch64': 98, 'riscv64': 98}.get(platform.machine(), 202)
_FUTEX_WAIT, _FUTEX_WAKE = 0, 1
_libc = ctypes.CDLL(None, use_errno=True)


class _Timespec(ctypes.Structure):
    _fields_ = [('tv_sec', ctypes.c_long), ('tv_nsec', ctypes.c_long)]


def _futex_wait(addr, expected, timeout_s):
    if timeout_s <= 0:
        return
    ts = _Timespec(int(timeout_s), int((timeout_s - int(timeout_s)) * 1e9))
    _libc.syscall(ctypes.c_long(_SYS_FUTEX), ctypes.c_void_p(addr), ctypes.c_int(_FUTEX_WAIT),
                  ctypes.c_uint(expected & 0xFFFFFFFF), ctypes.byref(ts), None, ctypes.c_int(0))


def _futex_wake(addr):
    _libc.syscall(ctypes.c_long(_SYS_FUTEX), ctypes.c_void_p(addr), ctypes.c_int(_FUTEX_WAKE),
                  ctypes.c_int(0x7FFFFFFF), None, None, ctypes.c_int(0))


class ChannelError(RuntimeError):
    """A request the game refused (bad address, no picture)."""


class ChannelClosed(ConnectionError):
    """The instance is gone or shutting down (the runtime restarts it)."""


def parse_range(r):
    """harness Range(name, addr, size), addr an int or '[0xPTR]+0xOFF' -> (name, kind, addr, off, size)."""
    if isinstance(r.addr, str):
        a = r.addr.strip()
        ptr = int(a[1:a.index(']')], 0)
        off = int(a.split('+', 1)[1], 0) if '+' in a else 0
        return (r.name, 1, ptr, off, int(r.size))
    return (r.name, 0, int(r.addr), 0, int(r.size))


class Tick:
    """skipped: ticks the game published that this brain never saw (it was late); torn: the game moved on while
    the data was copied out (the copies may mix two ticks: read them again)."""
    __slots__ = ('seq', 'tick', 'us', 'mem', 'skipped', 'torn', 'bad')

    def __init__(self, seq, tick, us, mem, skipped, torn, bad):
        self.seq, self.tick, self.us, self.mem = seq, tick, us, mem
        self.skipped, self.torn, self.bad = skipped, torn, bad


# How long a request waits. A game that loads a map on a busy machine can leave one unanswered for more than 5 s (22/12 01:20, load
# 36: a game that was alive was started again); under the runtime's hang_s (30 s without a vblank), which is what tells a hung game.
REQUEST_WAIT_S = 20.0


class Channel:
    """One instance's segment. Open it, attach, then per tick: wait_tick() -> (brain) -> set_ranges() + finish_tick()."""

    def __init__(self, name, game_pid=None):
        self.name = name
        self.path = '/dev/shm/' + name
        self.attached = False                      # set first: close() on the error paths below reads it
        fd = os.open(self.path, os.O_RDWR)
        try:
            size = os.fstat(fd).st_size
            if size < 0x4000:
                raise ChannelClosed('%s: not ready (%d bytes)' % (self.path, size))
            self.mm = mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
        finally:
            os.close(fd)
        self.mv = memoryview(self.mm)
        self.w = self.mv.cast('I')                 # aligned u32 words: single loads and stores
        self._anchor = ctypes.c_char.from_buffer(self.mm)
        self.base = ctypes.addressof(self._anchor)
        if bytes(self.mv[OFF_MAGIC:OFF_MAGIC + 16]) != MAGIC:
            self.close()
            raise ChannelClosed('%s: no channel header yet' % self.path)
        if self.u32(OFF_VERSION) != VERSION:
            v = self.u32(OFF_VERSION)
            self.close()
            raise ChannelClosed('%s: channel version %d, this brain speaks %d' % (self.path, v, VERSION))
        self.game_pid = self.u32(OFF_GAME_PID)
        if game_pid is not None and self.game_pid != game_pid:
            self.close()
            raise ChannelClosed('%s belongs to pid %d, not our instance %d' % (self.path, self.game_pid, game_pid))
        self.role = 'host' if self.u32(OFF_ROLE) == ROLE_HOST else 'doll'
        self.data_off, self.data_size = self.u32(OFF_DATA_OFF), self.u32(OFF_DATA_SIZE)
        self.rbuf_off, self.rbuf_size = self.u32(OFF_RBUF_OFF), self.u32(OFF_RBUF_SIZE)
        self.timeout_ms = self.u32(OFF_TIMEOUT_MS)
        self.seen = self.u32(OFF_TICK_SEQ)
        self.ev_seen = 0
        self.attached = False
        self.layouts = {}                          # ranges seq -> {name: (data_off, size)}
        self.ranges_key = None
        self.mouse_total = [0.0, 0.0]
        self.last_tick = None
        self.alive = None                          # the runtime's look at the process: a request to a dead one ends at once

    # ---- raw access
    def u32(self, off):
        return self.w[off >> 2]

    def set32(self, off, v):
        self.w[off >> 2] = v & 0xFFFFFFFF

    def u64(self, off):
        return struct.unpack_from('<Q', self.mm, off)[0]

    def f32(self, off):
        return struct.unpack_from('<f', self.mm, off)[0]

    def _post(self):
        """The game waits on BRAIN_EV: add one and wake it."""
        self.set32(OFF_BRAIN_EV, self.u32(OFF_BRAIN_EV) + 1)
        _futex_wake(self.base + OFF_BRAIN_EV)

    def flags(self):
        return self.u32(OFF_FLAGS)

    def exiting(self):
        return bool(self.flags() & FLAG_EXITING)

    def disc_id(self):
        return bytes(self.mv[OFF_DISC_ID:OFF_DISC_ID + 16]).split(b'\0')[0].decode('latin-1')

    def pictures(self):
        return bool(self.flags() & FLAG_PICTURES)

    # ---- attach / detach
    def attach(self):
        """Become the instance's brain: the game waits for this process at every tick from now on."""
        struct.pack_into('<I4f', self.mm, OFF_IN_BUTTONS, 0, 0.0, 0.0, 0.0, 0.0)
        struct.pack_into('<2d', self.mm, OFF_IN_MOUSE_DX, 0.0, 0.0)
        self.mouse_total = [0.0, 0.0]
        self.set32(OFF_REQ_SEQ, self.u32(OFF_REP_SEQ))      # no request pending
        self.seen = self.u32(OFF_TICK_SEQ)
        self.ev_seen = max(0, self.u32(OFF_EV_HEAD) - EVENT_SLOTS)
        self.set32(OFF_BRAIN_PID, os.getpid())
        self.attached = True
        self._post()

    def detach(self):
        if not self.attached:
            return
        self.attached = False
        try:
            struct.pack_into('<I4f', self.mm, OFF_IN_BUTTONS, 0, 0.0, 0.0, 0.0, 0.0)
            if self.u32(OFF_BRAIN_PID) == os.getpid():
                self.set32(OFF_BRAIN_PID, 0)
            self._post()
        except (ValueError, BufferError):
            pass

    def close(self):
        self.detach()
        for name in ('_anchor', 'w', 'mv'):
            obj = getattr(self, name, None)
            if obj is not None:
                if isinstance(obj, memoryview):
                    obj.release()
                setattr(self, name, None)
        try:
            self.mm.close()
        except (BufferError, AttributeError):
            pass

    # ---- the tick
    def wait_tick(self, timeout=1.0, alive=None):
        """The next tick the game publishes after the last one seen (None after `timeout` seconds). The game is
        stopped at its FrameSync until finish_tick() (or its timeout). `alive()`: False ends the wait with
        ChannelClosed (the instance process ended)."""
        end = time.monotonic() + timeout
        while True:
            seq = self.u32(OFF_TICK_SEQ)
            if self.exiting():
                raise ChannelClosed('the instance is shutting down')
            if seq != self.seen:
                break
            left = end - time.monotonic()
            if left <= 0:
                return None
            if alive is not None and not alive():
                raise ChannelClosed('the instance process ended')
            _futex_wait(self.base + OFF_TICK_SEQ, seq, min(left, 0.2))
        skipped = (((seq - self.seen) & 0xFFFFFFFF) - 1) if self.last_tick is not None else 0
        self.seen = seq
        tick, us = struct.unpack_from('<QQ', self.mm, OFF_TICK)
        used = self.u32(OFF_RANGES_USED)
        layout = self.layouts.get(used)
        mem = {}
        bad = 0
        if layout is not None:
            d = self.data_off
            for name, (off, size, idx) in layout.items():
                mem[name] = bytes(self.mv[d + off:d + off + size])
                if self.u32(OFF_RANGES + idx * RANGE_ENTRY + 20):
                    bad += 1
        torn = self.u32(OFF_TICK_SEQ) != seq
        self.last_tick = Tick(seq, tick, us, mem, skipped, torn, bad)
        return self.last_tick

    def set_ranges(self, ranges):
        """Declare the ranges the game copies at every tick from the next one on: harness Range objects."""
        parsed = tuple(parse_range(r) for r in ranges)
        if parsed == self.ranges_key:
            return
        if len(parsed) > MAX_RANGES:
            raise ValueError('%d ranges, at most %d' % (len(parsed), MAX_RANGES))
        cur = self.u32(OFF_RANGES_SEQ) & ~1
        self.set32(OFF_RANGES_SEQ, cur + 1)        # seqlock: odd while the table is rewritten (the game skips it)
        layout, off = {}, 0
        for i, (name, kind, addr, roff, size) in enumerate(parsed):
            struct.pack_into('<6I', self.mm, OFF_RANGES + i * RANGE_ENTRY, kind, addr & 0xFFFFFFFF,
                             roff & 0xFFFFFFFF, size, off, 0)
            layout[name] = (off, size, i)
            off += (size + 3) & ~3
        if off > self.data_size:
            self.set32(OFF_RANGES_COUNT, 0)
            self.set32(OFF_RANGES_SEQ, cur + 2)
            self.ranges_key, self.layouts = (), {}
            raise ValueError('ranges need %d bytes, the data area has %d (--channel-data-kb)' % (off, self.data_size))
        self.set32(OFF_RANGES_COUNT, len(parsed))
        seq = (cur + 2) & 0xFFFFFFFF
        self.layouts = {k: v for k, v in self.layouts.items() if k == cur}
        self.layouts[seq] = layout
        self.set32(OFF_RANGES_SEQ, seq)
        self.ranges_key = parsed

    def set_pad(self, buttons_held, sticks):
        """buttons_held: names (harness PAD_BUTTONS); sticks: {'left': (x, y), 'right': (x, y)}, -1..1, y up."""
        bits = 0
        for b in buttons_held:
            bits |= BUTTON_BITS[b]
        lx, ly = sticks.get('left', (0.0, 0.0))
        rx, ry = sticks.get('right', (0.0, 0.0))
        struct.pack_into('<I4f', self.mm, OFF_IN_BUTTONS, bits, lx, ly, rx, ry)

    def add_mouse(self, dx, dy):
        """Mouse counts for the next tick (as a PC mouse: + right, + down); the game adds them once."""
        self.mouse_total[0] += dx
        self.mouse_total[1] += dy
        struct.pack_into('<2d', self.mm, OFF_IN_MOUSE_DX, self.mouse_total[0], self.mouse_total[1])

    def finish_tick(self):
        """The brain is done with the tick: the game goes on with the pad and mouse as set."""
        self.set32(OFF_BRAIN_DONE, self.seen)
        self._post()

    # ---- requests (served while the game waits at a tick, else at its next vblank)
    def request(self, kind, addr=0, size=0, timeout=REQUEST_WAIT_S, alive=None):
        alive = alive or self.alive
        seq = (self.u32(OFF_REQ_SEQ) + 1) & 0xFFFFFFFF
        self.set32(OFF_REQ_KIND, kind)
        self.set32(OFF_REQ_ADDR, addr)
        self.set32(OFF_REQ_SIZE, size)
        self.set32(OFF_REQ_SEQ, seq)
        self._post()
        end = time.monotonic() + timeout
        while True:
            cur = self.u32(OFF_REP_SEQ)
            if cur == seq:
                break
            if self.exiting():
                raise ChannelClosed('the instance is shutting down')
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError('channel request %d not answered in %.0f s' % (kind, timeout))
            if alive is not None and not alive():
                raise ChannelClosed('the instance process ended')
            _futex_wait(self.base + OFF_REP_SEQ, cur, min(left, 0.2))
        status = struct.unpack_from('<i', self.mm, OFF_REP_STATUS)[0]
        n = self.u32(OFF_REP_LEN)
        return status, n

    def read(self, addr, size):
        out = []
        while size > 0:
            n = min(size, self.rbuf_size)
            st, got = self.request(REQ_READ, addr, n)
            if st != REP_OK:
                raise ChannelError('read 0x%08x+0x%x: not in guest memory' % (addr, n))
            out.append(bytes(self.mv[self.rbuf_off:self.rbuf_off + got]))
            addr += n
            size -= n
        return b''.join(out)

    def read_many(self, ranges):
        return [self.read(a, z) for a, z in ranges]

    def screenshot(self):
        st, n = self.request(REQ_SCREENSHOT)
        if st == REP_NO_PICTURE:
            raise ChannelError('no picture: the instance runs without software graphics (--graphics=null)')
        if st != REP_OK:
            raise ChannelError('screenshot failed (%d)' % st)
        return bytes(self.mv[self.rbuf_off:self.rbuf_off + n])

    def ping(self):
        t0 = time.perf_counter()
        self.request(REQ_PING)
        return time.perf_counter() - t0

    def set_pace(self, pace):
        struct.pack_into('<f', self.mm, OFF_PACE_REQ, float(pace))
        self.set32(OFF_PACE_SEQ, self.u32(OFF_PACE_SEQ) + 1)

    # ---- what the game reports
    def events(self):
        """New events since the last call: [(n, name, emulated us, text)]."""
        head = self.u32(OFF_EV_HEAD)
        out = []
        for n in range(max(self.ev_seen, head - EVENT_SLOTS), head):
            off = OFF_EVENTS + (n % EVENT_SLOTS) * EVENT_ENTRY
            en, kind, us = struct.unpack_from('<IIQ', self.mm, off)
            if en != n:
                continue
            text = bytes(self.mv[off + 16:off + 64]).split(b'\0')[0].decode('latin-1')
            out.append((n, EVENT_NAMES.get(kind, str(kind)), us, text))
        self.ev_seen = head
        return out

    def stats(self):
        pace, speed, behind = struct.unpack_from('<3f', self.mm, OFF_ST_PACE)
        rebases, late, pad_late, wlast, wmax = struct.unpack_from('<5I', self.mm, OFF_ST_REBASES)
        wsum, reqs, waited = struct.unpack_from('<3Q', self.mm, OFF_ST_WAIT_US_SUM)
        return dict(pace=round(pace, 3), speed=round(speed, 4), behind_ms=round(behind, 1), rebases=rebases,
                    brain_late=late, pad_late=pad_late, wait_us_last=wlast, wait_us_max=wmax,
                    wait_us_mean=round(wsum / waited, 1) if waited else None, requests=reqs, ticks_waited=waited,
                    tick=self.u64(OFF_TICK), vblanks=self.u64(OFF_VBLANKS), disc=self.disc_id(),
                    pictures=self.pictures(), role=self.role)


def open_retry(name, game_pid=None, deadline_s=60.0, alive=None):
    """Open the segment once the instance has made it (it does so before booting the disc)."""
    end = time.monotonic() + deadline_s
    last = None
    while time.monotonic() < end:
        if alive is not None and not alive():
            raise ChannelClosed('the instance process ended before its channel was ready (%s)' % last)
        try:
            return Channel(name, game_pid)
        except (FileNotFoundError, ChannelClosed, ValueError) as e:
            last = e
            time.sleep(0.05)
    raise TimeoutError('channel %s not ready in %.0f s (%s)' % (name, deadline_s, last))


# ---------------------------------------------------------------------------------------------- the doll runtime
class ChannelSpec(inst.InstanceSpec):
    """InstanceSpec for mpo-host: the channel and the role instead of the WebSocket debugger (kept for probes with
    `debugger=True`: then --debugger=PORT as before, the debugger on 127.0.0.1 only)."""

    def __init__(self, base, channel, role='doll', pace=1.0, wait_s=30.0, timeout_ms=None, debugger=False):
        super().__init__(**{k: getattr(base, k) for k in base.__dataclass_fields__})
        self.channel = channel
        self.role = role
        self.pace = pace
        self.wait_s = wait_s
        self.timeout_ms = timeout_ms
        self.debugger = debugger
        if self.binary == inst.DEFAULT_BINARY:
            self.binary = HOST_BINARY

    def argv(self):
        a = [self.binary, self.boot, '--cpu=' + self.cpu, '--graphics=' + self.graphics,
             '--role=' + self.role, '--channel=' + self.channel, '--channel-wait=%g' % self.wait_s,
             '--pace=%g' % self.pace,
             '--memstick=' + os.path.join(self.run_dir, 'memstick'),
             '--appendconfig=' + os.path.join(self.run_dir, 'headless.ini')]
        if self.timeout_ms is not None:
            a.append('--channel-timeout-ms=%d' % self.timeout_ms)
        if self.debugger:
            a.append('--debugger-run=%d' % self.debugger_port)    # the debugger, running at once
        return a + list(self.extra_args)

    def environ(self):
        env = super().environ()
        lib = os.path.join(os.path.dirname(os.path.abspath(self.binary)), 'lib')
        if not os.path.isdir(lib):
            # mpo-host built on this machine links its libraries from the system (the project's notes)
            env['LD_LIBRARY_PATH'] = ':'.join(p for p in env.get('LD_LIBRARY_PATH', '').split(':') if p and p != lib)
        return env


class ChannelPad(brains.Pad):
    """harness Pad plus mouse counts (the PC mouse path of src/game/camera.cpp: the first person look)."""

    def __init__(self):
        super().__init__()
        self.mouse_dx = 0.0
        self.mouse_dy = 0.0

    def mouse(self, dx, dy):
        self.mouse_dx += dx
        self.mouse_dy += dy


class ChannelCtx(D.Ctx):
    """What the brain sees (harness.doll.Ctx), served by the channel."""

    def __init__(self, doll):
        super().__init__(doll)
        self.pad = ChannelPad()

    def read(self, addr, size):
        return self.doll.chan.read(addr, size)

    def read_big(self, addr, size, chunk=0x40000):
        return self.doll.chan.read(addr, size)

    def find(self, needle):
        ch = self.doll.chan
        start, size = USER_RAM
        step = max(len(needle), ch.rbuf_size - len(needle))
        a = start
        while a < start + size:
            n = min(ch.rbuf_size, start + size - a)
            buf = ch.read(a, n)
            i = buf.find(needle)
            if i >= 0:
                return a + i
            a += step
        return None

    def set_pace(self, speed):
        self.doll.pacer.speed = float(speed)

    def align_on_change(self, addr, offset_us=1000, step_us=1000, max_us=300000):
        # The channel's ticks are the game's own FrameSync: the brain always sees a finished tick and its pad
        # makes the next one (the project's notes); nothing to align.
        self.log('ticks are the game\'s FrameSync (channel): no alignment needed')
        return True

    def screenshot(self, path=None):
        png = self.doll.chan.screenshot()
        if path:
            with open(path, 'wb') as f:
                f.write(png)
        return png


class ChannelPacer:
    """The pacer lives in the instance (src/host/mpo_host.cpp); this mirrors the fields harness.doll reads."""

    def __init__(self, doll, speed):
        self.doll = doll
        self._speed = speed
        self.max_lag_s = 1.0
        self.emu = 0
        self.slices = 0
        self.slice_wall = []

    @property
    def speed(self):
        return self._speed

    @speed.setter
    def speed(self, v):
        self._speed = float(v)
        if self.doll.chan:
            self.doll.chan.set_pace(self._speed)

    @property
    def behind_s(self):
        return self.doll.chan.f32(OFF_ST_BEHIND_MS) / 1000.0 if self.doll.chan else 0.0

    @property
    def rebases(self):
        return self.doll.chan.u32(OFF_ST_REBASES) if self.doll.chan else 0


class ChannelDoll(D.Doll):
    """harness.doll.Doll on mpo-host and the channel: same constructor, brain API, states, status.json, command file,
    restarts. `read_conns`, `feed` and `free` belong to the WebSocket path and are ignored."""

    def __init__(self, spec, brain, pace=1.0, slice_us=D.SLICE_US, feed='ws', free=False, hang_s=20.0,
                 stop_after_s=0.0, read_conns=1, channel=None, role=None, wait_s=30.0, timeout_ms=None,
                 debugger=False):
        role = role or ('host' if getattr(brain, 'host', False) else 'doll')
        spec = ChannelSpec(spec, channel or 'mpo-host-' + spec.name, role=role, pace=pace, wait_s=wait_s,
                           timeout_ms=timeout_ms, debugger=debugger)
        super().__init__(spec, brain, pace=pace, slice_us=slice_us, feed='ws', free=False, hang_s=hang_s,
                         stop_after_s=stop_after_s, read_conns=1)
        self.ctx = ChannelCtx(self)
        self.chan = None
        self.brain_ms = []
        self.last_vblanks = 0
        self.last_vblank_t = time.monotonic()
        self.skipped = 0

    def _alive(self):
        return self.proc is not None and self.proc.poll() is None

    def connect(self, first=False):
        self.set_state('connecting')
        if self.chan:
            self.chan.close()
            self.chan = None
        self.chan = open_retry(self.spec.channel, self.proc.pid, deadline_s=60.0, alive=self._alive)
        self.chan.alive = self._alive
        self.chan.set_ranges(self.brain.ranges)
        self.chan.attach()
        self.pacer = ChannelPacer(self, self.pace)
        self.chan.set_pace(self.pace)
        self.log('channel %s attached (role %s, brain timeout %d ms, data %d KB, replies %d KB)'
                 % (self.chan.path, self.chan.role, self.chan.timeout_ms, self.chan.data_size // 1024,
                    self.chan.rbuf_size // 1024))
        if first:
            # on_start while the game waits at its first tick (it waits for an attached brain)
            t = None
            end = time.monotonic() + 120.0
            while t is None and time.monotonic() < end:
                t = self.chan.wait_tick(1.0, alive=self._alive)
            if t is None:
                raise TimeoutError('no tick from the instance in 120 s')
            self.ctx.tick, self.ctx.us = 0, t.us
            self.pacer.emu = t.us
            self.brain.on_start(self.ctx)
            self.chan.set_ranges(self.brain.ranges)
            self.chan.finish_tick()
        self.last_vblank_t = time.monotonic()
        self.set_state('running')

    def kill_instance(self):
        if self.chan:
            try:
                self.chan.close()
            except Exception:  # noqa: BLE001 (closing must never stop the stop)
                pass
            self.chan = None
        super().kill_instance()
        try:
            os.unlink('/dev/shm/' + self.spec.channel)
        except OSError:
            pass

    def tick(self):
        t = self.chan.wait_tick(1.0, alive=self._alive)
        now = time.monotonic()
        if t is None:
            # No logic tick (a load, or the debugger holds the game): alive while vblanks still run.
            vb = self.chan.u64(OFF_VBLANKS)
            if vb != self.last_vblanks:
                self.last_vblanks, self.last_vblank_t = vb, now
            elif now - self.last_vblank_t > self.hang_s:
                raise TimeoutError('instance stalled: no vblank for %.0f s' % (now - self.last_vblank_t))
            self.last_progress = now
            return
        self.last_vblanks, self.last_vblank_t = self.chan.u64(OFF_VBLANKS), now
        mem = t.mem
        self.skipped += t.skipped
        if t.torn or len(mem) != len(self.chan.ranges_key or ()):
            mem = self._read_missing(mem, t.torn)
        self.ctx.tick += 1
        self.ctx.us = t.us
        self.pacer.emu = t.us
        self.pacer.slices += 1
        t0 = time.perf_counter()
        self.brain.on_tick(self.ctx, mem)
        self.chan.set_ranges(self.brain.ranges)
        self.send_pad()
        self.chan.finish_tick()
        self.brain_ms = (self.brain_ms + [(time.perf_counter() - t0) * 1000.0])[-200:]
        if getattr(self.brain, 'done', None) and self.brain.done(self.ctx):
            raise D.GameEnded()
        self.last_progress = time.monotonic()
        self.speed_window = (self.speed_window + [(time.monotonic(), t.us)])[-100:]
        for n, kind, us, text in self.chan.events():
            if kind in ('brain_late', 'rebase', 'booted', 'pace', 'brain_gone', 'exit', 'keyboard', 'identity'):
                self.log('instance: %s %s (emulated %.2f s)' % (kind, text, us / 1e6))

    def _read_missing(self, mem, torn):
        """Ranges the game did not copy for this tick (our table was newer) or copied while moving on: read now."""
        out = dict(mem)
        for name, kind, addr, off, size in (self.chan.ranges_key or ()):
            if name in out and not torn:
                continue
            try:
                a = addr
                if kind == 1:
                    a = struct.unpack('<I', self.chan.read(addr, 4))[0] + off
                out[name] = self.chan.read(a, size)
            except ChannelError:
                out[name] = b'\0' * size
        return out

    def send_pad(self):
        pad = self.ctx.pad
        self.chan.set_pad(pad.held, pad.sticks)
        dx, dy = getattr(pad, 'mouse_dx', 0.0), getattr(pad, 'mouse_dy', 0.0)
        if dx or dy:
            self.chan.add_mouse(dx, dy)
            pad.mouse_dx = pad.mouse_dy = 0.0

    def _write_status(self, force=False):
        now = time.monotonic()
        if not force and now - self.last_status_t < 1.0:
            return
        self.last_status_t = now
        pid = self.proc.pid if self.proc and self.proc.poll() is None else None
        cpu = self.cpu.sample() if self.cpu else None
        ratio = None
        if len(self.speed_window) >= 2:
            (w0, e0), (w1, e1) = self.speed_window[0], self.speed_window[-1]
            if w1 > w0:
                ratio = (e1 - e0) / 1e6 / (w1 - w0)
        p = self.pacer
        bm = sorted(self.brain_ms)
        chan = None
        if self.chan:
            try:
                chan = self.chan.stats()
            except (ValueError, TypeError):
                chan = None
        st = dict(name=self.spec.name, state=self.state, time=D.utc(), pid=pid, runtime_pid=os.getpid(),
                  transport='channel', channel=self.spec.channel, instance=self.spec.number,
                  uptime_s=round(now - self.started, 1), emu_us=p.emu if p else None,
                  speed=round(ratio, 3) if ratio else None, pace=p.speed if p else self.pace,
                  slices=p.slices if p else 0, behind_s=round(p.behind_s, 3) if p and self.chan else None,
                  rebases=p.rebases if p and self.chan else 0,
                  brain_ms_median=round(bm[len(bm) // 2], 3) if bm else None,
                  brain_ms_p90=round(bm[int(len(bm) * 0.9)], 3) if bm else None, ticks_skipped=self.skipped,
                  cpu_pct=round(cpu, 1) if cpu is not None else None,
                  rss_mb=round(procstat.rss_mb(pid) or 0, 1) if pid else None,
                  restarts=len(self.restarts), reconnects=self.reconnects, last_error=self.last_error,
                  log_lines_lost=self.logf.lost_all, order_error=self.cmd_error,
                  instance_stats=chan, brain=self.brain.status())
        tmp = self.status_path + '.tmp'
        import json
        with open(tmp, 'w') as f:
            json.dump(st, f, indent=1, default=str)
        os.replace(tmp, self.status_path)


def main(argv=None):
    """python3 -m brain.channel run <brain.run arguments>: brain/run.py on mpo-host and the channel."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != 'run':
        print(main.__doc__)
        return 2
    from . import run as brain_run
    D.Doll = ChannelDoll                        # brain/run.py builds D.Doll(spec, brain, ...)
    return brain_run.main(argv[1:])


if __name__ == '__main__':
    sys.exit(main())
