# SPDX-License-Identifier: GPL-2.0-or-later
"""Per-tick memory feed from the game itself: its test switch MPO_TRACE_DUMP writes, at the end of every logic tick, the emulated time, the tick counter and the bytes of
each listed range (pointer chains resolved in the game) to MPO_TRACE_FILE + ".bin", flushed per tick.

Here both files are FIFOs in the instance's run folder, so nothing grows on disk and the doll gets
each tick pushed with no debugger round trip. Format:
  header: u32 count, then per range u32 len + 64-byte name
  record: u64 us, u32 tick, then per range u32 resolved address + len bytes (zeros if unresolved)
The CSV FIFO (us,tick,interval per tick) is drained and its last line kept.

Spec string for MPO_TRACE_DUMP: "addr:len;[ptr]+off:len;..." (hex), see spec_of().
Needs the disc (on_tick runs in the game's FrameSync hook); the reader is checked against a writer
that produces the same bytes (tools/harness/wsbench.py tracefeed).
"""
import os
import struct
import threading
import time


def spec_of(ranges):
    out = []
    for r in ranges:
        a = r.addr if isinstance(r.addr, str) else '0x%08x' % r.addr
        out.append('%s:0x%x' % (a, r.size))
    return ';'.join(out)


class TraceFeed:
    def __init__(self, run_dir, ranges):
        self.csv = os.path.join(run_dir, 'trace.csv')
        self.bin = self.csv + '.bin'
        self.ranges = list(ranges)
        for p in (self.csv, self.bin):
            if os.path.exists(p):
                os.remove(p)
            os.mkfifo(p, 0o600)
        self.lock = threading.Condition()
        self.latest = None      # (us, tick, {name: bytes}, {name: addr})
        self.records = 0
        self.last_csv = ''
        self.error = None
        self.stop = False
        self.threads = [threading.Thread(target=self._bin_loop, daemon=True),
                        threading.Thread(target=self._csv_loop, daemon=True)]
        for t in self.threads:
            t.start()

    def env(self):
        return {'MPO_TRACE_FILE': self.csv, 'MPO_TRACE_DUMP': spec_of(self.ranges)}

    def _csv_loop(self):
        try:
            with open(self.csv, 'rb', buffering=0) as f:
                tail = b''
                while not self.stop:
                    d = f.read(65536)
                    if not d:
                        break
                    tail = (tail + d)[-4096:]
                    lines = tail.split(b'\n')
                    if len(lines) > 1:
                        self.last_csv = lines[-2].decode('latin-1')
        except OSError as e:
            self.error = 'csv: %s' % e

    def _read(self, f, n):
        buf = b''
        while len(buf) < n:
            d = f.read(n - len(buf))
            if not d:
                raise EOFError
            buf += d
        return buf

    def _bin_loop(self):
        try:
            with open(self.bin, 'rb', buffering=0) as f:
                count = struct.unpack('<I', self._read(f, 4))[0]
                lens, names = [], []
                for _ in range(count):
                    hdr = self._read(f, 68)
                    lens.append(struct.unpack_from('<I', hdr, 0)[0])
                    names.append(hdr[4:68].split(b'\0')[0].decode('latin-1'))
                rec = 12 + sum(4 + n for n in lens)
                # Our names are the brain's range names, in order (fairness.cpp names them by spec).
                keys = [r.name for r in self.ranges] if len(self.ranges) == count else names
                while not self.stop:
                    d = self._read(f, rec)
                    us, tick = struct.unpack_from('<QI', d, 0)
                    o = 12
                    mem, addrs = {}, {}
                    for k, n in zip(keys, lens):
                        addrs[k] = struct.unpack_from('<I', d, o)[0]
                        mem[k] = d[o + 4:o + 4 + n]
                        o += 4 + n
                    with self.lock:
                        self.latest = (us, tick, mem, addrs)
                        self.records += 1
                        self.lock.notify_all()
        except EOFError:
            self.error = self.error or 'trace writer closed'
        except OSError as e:
            self.error = 'bin: %s' % e

    def wait_newer(self, tick, timeout):
        """The latest record whose tick differs from `tick` (None on timeout)."""
        end = time.monotonic() + timeout
        with self.lock:
            while self.latest is None or self.latest[1] == tick:
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.lock.wait(left)
            return self.latest

    def close(self):
        self.stop = True
        for p in (self.csv, self.bin):
            try:
                os.remove(p)
            except OSError:
                pass
