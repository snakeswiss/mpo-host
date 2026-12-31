# SPDX-License-Identifier: GPL-2.0-or-later
"""Doll runtime: one headless game instance and the brain that plays it.

  python3 -m harness.doll --spec SPEC.json         (what the manager runs, one process per doll)
  python3 -m harness.doll --name doll1 --number 2 --boot GAME [--brain fakegame] [--cpu jit] ...

What it does (the project's notes):
- launches the instance (own MPO_INSTANCE, net ini, memory stick, user folder, debugger port),
  stopped at the entry point, and connects to its debugger;
- paces it at real time: headless PPSSPP runs as fast as it can (fast-forward, measured 4000x on
  an idle game) and game.speed.set does not throttle it, so the runtime advances the game in
  slices of one logic tick (cpu.runUntilTime to an absolute emulated time, 50.05 ms = 3 vblanks
  = MPO's 20 Hz tick) and sleeps until the wall clock catches up;
- each slice, while the game is stopped: reads the brain's ranges (WebSocket memory.read,
  pipelined; or the game's own MPO_TRACE_DUMP feed), calls brain.on_tick, sends the pad changes;
- reconnects when the debugger connection drops, restarts the instance when it exits, hangs or
  cannot be reached (backoff 2, 5, 10, 30, 60 s; more than 5 restarts in 10 minutes = failed);
- writes status.json every second, reads its command file every half second, logs one line per
  state change.
Exit codes: 0 stopped (command, SIGTERM), 2 failed (restart budget spent), 3 the brain ended the game.
"""
import argparse
import json
import os
import signal
import socket
import sys
import time

from . import brain as brains
from . import instance as inst
from . import procstat
from .linelog import LineLog
from .ppsspp import DebuggerError, ParallelReader, connect_retry
from .ws import WSClosed

SLICE_US = 50050          # 3 vblanks at 59.94 Hz: one MPO logic tick in game (the project's notes)
BACKOFF = (2, 5, 10, 30, 60)
MERGE_GAP = 16384         # ranges closer than this are read as one span
MERGE_LIMIT = 262144      # largest span read at once


def utc():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def merge_spans(ranges, gap=MERGE_GAP, limit=MERGE_LIMIT):
    """[(name, addr, size)] -> [(addr, size, [(name, addr, size)])]: ranges closer than `gap` bytes share
    one memory.read. Each request costs a full emulator-thread round trip (about 2.1 ms while the game
    is stopped, measured whatever the size up to 64 KB), so few large reads beat many small ones."""
    out = []
    for name, a, z in sorted(ranges, key=lambda r: r[1]):
        if out and a <= out[-1][0] + out[-1][1] + gap and max(out[-1][0] + out[-1][1], a + z) - out[-1][0] <= limit:
            sa, sz, mem = out[-1]
            out[-1] = (sa, max(sa + sz, a + z) - sa, mem + [(name, a, z)])
        else:
            out.append((a, z, [(name, a, z)]))
    return out


class Ctx:
    """What the brain sees: tick data, the pad, on-demand reads, logging."""

    def __init__(self, doll):
        self.doll = doll
        self.pad = brains.Pad()
        self.tick = 0
        self.us = 0

    def read(self, addr, size):
        return self.doll.dbg.read(addr, size)

    def read_big(self, addr, size, chunk=0x40000):
        """One contiguous range read as pipelined chunks (one request per chunk)."""
        parts = [(a, min(chunk, addr + size - a)) for a in range(addr, addr + size, chunk)]
        return b''.join(self.doll.dbg.read_many(parts))

    def find(self, needle):
        m = self.doll.dbg.search_bytes(needle)
        return m[0] if m else None

    def set_pace(self, speed):
        p = self.doll.pacer
        p.speed = float(speed)
        p.t0w, p.t0e = time.monotonic(), p.emu   # the new schedule starts now

    def align_on_change(self, addr, offset_us=1000, step_us=1000, max_us=300000):
        """Find the game's tick by watching a counter (e.g. MPO's u32 logic tick, the project's notes)
        in 1 ms slices, then end every later slice `offset_us` after a tick: the brain then sees the
        tick's fresh state and its input makes the next tick (the project's notes)."""
        p, d = self.doll.pacer, self.doll.dbg
        v0 = d.read(addr, 4)
        saved = p.slice_us
        p.slice_us = step_us
        try:
            t = 0
            while t < max_us:
                p.run_slice()
                t += step_us
                if d.read(addr, 4) != v0:
                    break
            else:
                return False
        finally:
            p.slice_us = saved
        p.align(p.emu, offset_us)
        self.log('slices aligned: end %d us after the tick (found at %d us)' % (offset_us, p.emu))
        return True

    def log(self, msg):
        self.doll.log('brain: ' + msg)

    def screenshot(self, path=None):
        """The game's screen as PNG bytes, also written to `path` when given (needs
        --graphics=software; null graphics has no picture)."""
        import base64
        r = self.doll.dbg.request('gpu.buffer.screenshot', type='uri')
        uri = r['uri']
        png = base64.b64decode(uri[uri.index(',') + 1:])
        if path:
            with open(path, 'wb') as f:
                f.write(png)
        return png


class Pacer:
    """Advances a stopped instance one slice at a time, at `speed` x real time (0 = unlimited)."""

    def __init__(self, dbg, slice_us=SLICE_US, speed=1.0, max_lag_s=1.0, nudge_s=0.002, phase_us=0):
        self.dbg = dbg
        self.slice_us = slice_us
        self.phase_us = phase_us   # added to the first slice only: moves every slice end in the tick
        self.speed = speed
        self.max_lag_s = max_lag_s
        self.nudge_s = nudge_s
        self.slices = 0
        self.rebases = 0
        self.behind_s = 0.0
        self.slice_wall = []       # wall seconds the emulator took per slice (last 100)
        self.overhead = []         # runUntilTime request round trip (last 100)

    def begin(self):
        self.dbg.pause()
        st = self.dbg.cpu_status()
        self.emu = int(st['us'])
        self.t0w, self.t0e = time.monotonic(), self.emu

    def run_slice(self, timeout=30.0):
        target = self.emu + self.slice_us + self.phase_us
        self.phase_us = 0
        self._drop_stepping()
        t0 = time.monotonic()
        self.dbg.request('cpu.runUntilTime', us=target)
        t1 = time.monotonic()
        # The cpu.stepping event is queued by the emulator thread and sent on the connection's next
        # lap, which a request wakes at once (else up to 1/60 s): wait briefly, then nudge with
        # cpu.status (direct, cheap). An event is only trusted once cpu.status confirms the target
        # (a stale one, e.g. the one sent at connect time, must not end the slice).
        end = t0 + timeout
        while True:
            try:
                self.dbg.wait_event('cpu.stepping', timeout=self.nudge_s)
            except TimeoutError:
                pass
            st = self.dbg.cpu_status()
            if st.get('stepping') and st.get('us', 0) >= target - 2:
                break
            if time.monotonic() > end:
                raise TimeoutError('slice did not finish in %.0f s' % timeout)
        t2 = time.monotonic()
        self.emu = target
        self.slices += 1
        self.overhead = (self.overhead + [t1 - t0])[-100:]
        self.slice_wall = (self.slice_wall + [t2 - t0])[-100:]

    def _drop_stepping(self):
        self.dbg.poll_events(0.0)
        for m in [m for m in self.dbg.events if m.get('event') == 'cpu.stepping']:
            self.dbg.events.remove(m)

    def align(self, anchor_us, offset_us=0):
        """Put every later slice end at anchor + k * slice + offset (anchor: the emulated time of a
        game tick, e.g. the tick counter's change). Where the slice ends in the tick decides whether
        the game samples the brain's input at the next tick or the one after (measured: 1 or 2 ticks)."""
        k = (self.emu - anchor_us - offset_us) // self.slice_us + 1
        self.phase_us = anchor_us + offset_us + k * self.slice_us - (self.emu + self.slice_us)
        if self.phase_us < 0:
            self.phase_us += self.slice_us

    def sleep_due(self):
        if self.speed <= 0:
            return
        due = self.t0w + (self.emu - self.t0e) / 1e6 / self.speed
        now = time.monotonic()
        if due > now:
            time.sleep(due - now)
            self.behind_s = 0.0
        else:
            self.behind_s = now - due
            if self.behind_s > self.max_lag_s:
                # Too far behind to catch up without a burst: start the schedule again from now.
                self.t0w, self.t0e = now, self.emu
                self.rebases += 1


class Doll:
    def __init__(self, spec, brain, pace=1.0, slice_us=SLICE_US, feed='ws', free=False, hang_s=20.0,
                 stop_after_s=0.0, read_conns=1):
        self.spec = spec
        self.brain = brain
        self.pace = pace
        self.slice_us = slice_us
        self.feed_kind = feed
        self.free = free
        self.hang_s = hang_s
        self.stop_after_s = stop_after_s
        self.read_conns = read_conns
        self.reader = None
        self.state = 'init'
        self.proc = None
        self.dbg = None
        self.pacer = None
        self.feed = None
        self.ctx = Ctx(self)
        self.sent_buttons = {}
        self.sent_sticks = {}
        self.restarts = []
        self.reconnects = 0
        self.last_error = ''
        self.stop_req = False
        self.exit_code = 0
        self.started = time.monotonic()
        self.cpu = None
        self.last_status_t = 0
        self.last_cmd_t = 0
        self.last_progress = time.monotonic()
        self.speed_window = []      # (wall, emu_us)
        self.feed_tick = None
        spec.prepare()
        # no write of a log or of the status may reach the main loop: there an OSError restarts the game (the audit of
        # 21/12: a full disk would have ended the host's room)
        self.logf = LineLog(os.path.join(spec.run_dir, 'logs', 'doll.log'), max_bytes=8 << 20, keep=2, tell=self._print)
        self.status_error = None
        self.cmd_error = None
        self.cmd_path = os.path.join(spec.run_dir, 'command')
        self.status_path = os.path.join(spec.run_dir, 'status.json')

    # ---- logging and state
    def log(self, msg):
        line = '%s %s %s' % (utc(), self.spec.name, msg)
        self.logf.write(line)
        self._print(line)

    @staticmethod
    def _print(line):
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass                              # standard output on a full disk, or its reader gone

    def set_state(self, s, why=''):
        if s != self.state:
            self.log('state %s -> %s%s' % (self.state, s, (' (' + why + ')') if why else ''))
            self.state = s
            self.write_status(force=True)

    def write_status(self, force=False):
        try:
            self._write_status(force)
            if self.status_error is not None:
                self.status_error = None
                self.log('status written again')
        except Exception as e:  # noqa: BLE001 (the status file must never stop the doll)
            if str(e) != self.status_error:      # told once, not every second
                self.status_error = str(e)
                self.log('status not written: %s' % e)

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
        st = dict(name=self.spec.name, state=self.state, time=utc(), pid=pid, runtime_pid=os.getpid(),
                  port=self.spec.debugger_port, instance=self.spec.number, uptime_s=round(now - self.started, 1),
                  emu_us=p.emu if p else None, speed=round(ratio, 3) if ratio else None,
                  pace=p.speed if p else self.pace, slices=p.slices if p else 0,
                  behind_s=round(p.behind_s, 3) if p else None, rebases=p.rebases if p else 0,
                  slice_wall_ms_median=round(sorted(p.slice_wall)[len(p.slice_wall) // 2] * 1000, 2)
                  if p and p.slice_wall else None,
                  cpu_pct=round(cpu, 1) if cpu is not None else None,
                  rss_mb=round(procstat.rss_mb(pid) or 0, 1) if pid else None,
                  restarts=len(self.restarts), reconnects=self.reconnects, last_error=self.last_error,
                  log_lines_lost=self.logf.lost_all, order_error=self.cmd_error,
                  brain=self.brain.status())
        tmp = self.status_path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(st, f, indent=1, default=str)
        os.replace(tmp, self.status_path)

    # ---- commands
    def poll_commands(self):
        now = time.monotonic()
        if now - self.last_cmd_t < 0.5:
            return
        self.last_cmd_t = now
        try:
            with open(self.cmd_path, 'r+', errors='replace') as f:
                lines = [l.strip() for l in f if l.strip()]
                f.seek(0)
                f.truncate()
            self.cmd_error = None
        except FileNotFoundError:
            self.cmd_error = None
            return
        except OSError as e:
            # e.g. a file that belongs to another user: an order that cannot be read must not restart the game
            if str(e) != self.cmd_error:
                self.cmd_error = str(e)
                self.log('order not readable: %s' % e)
            return
        for line in lines:
            self.log('command: ' + line)
            try:
                self._command(line)
            except (ValueError, IndexError, KeyError, TypeError, AttributeError) as e:
                self.log('order not understood: %s (%s: %s)' % (line, type(e).__name__, e))

    def _command(self, line):
        word = line.split()[0]
        if word == 'stop':
            self.stop_req = True
        elif word == 'restart':
            raise RestartRequest('command')
        elif word == 'pace' and self.pacer:
            self.pacer.speed = float(line.split()[1])
        elif word == 'test-drop-connection' and self.dbg:
            # fault injection (tests): the debugger connection breaks under the runtime
            self.dbg.ws.sock.shutdown(socket.SHUT_RDWR)
        elif word == 'test-freeze' and self.proc:
            # fault injection (tests): the instance stops answering (SIGSTOP); the hang rule must restart it
            os.kill(self.proc.pid, signal.SIGSTOP)
        elif word == 'test-kill' and self.proc:
            os.kill(self.proc.pid, signal.SIGKILL)
        else:
            self.brain.on_command(self.ctx, line)

    # ---- instance lifecycle
    def launch(self):
        self.set_state('launching')
        if self.feed_kind == 'trace':
            from .tracefeed import TraceFeed
            self.feed = TraceFeed(self.spec.run_dir, self.brain.ranges)
            self.spec.env.update(self.feed.env())
        self.proc = inst.launch(self.spec, os.path.join(self.spec.run_dir, 'logs', 'instance.out'))
        self.cpu = procstat.CpuMeter(self.proc.pid)
        self.log('instance pid %d port %d MPO_INSTANCE=%d boot %s' % (self.proc.pid, self.spec.debugger_port,
                                                                   self.spec.number, os.path.basename(self.spec.boot)))
        self.connect(first=True)

    def connect(self, first=False):
        self.set_state('connecting')
        self.dbg = connect_retry(self.spec.debugger_port, name='mpo-host-' + self.spec.name, deadline_s=60.0,
                                 proc=self.proc, timeout=self.hang_s)
        if self.dbg.info.get('pid') not in (None, self.proc.pid):
            raise RuntimeError('debugger port %d belongs to pid %s, not our instance %d'
                               % (self.spec.debugger_port, self.dbg.info.get('pid'), self.proc.pid))
        self.sent_buttons, self.sent_sticks = {}, {}
        if self.reader:
            self.reader.close()
        self.reader = ParallelReader(self.spec.debugger_port, self.read_conns) if self.read_conns > 1 else None
        self.pacer = Pacer(self.dbg, self.slice_us, self.pace if not self.free else 0)
        self.pacer.begin()
        if first:
            self.brain.on_start(self.ctx)
        if self.free:
            self.dbg.resume()
        self.set_state('running')

    def kill_instance(self):
        if self.reader:
            self.reader.close()
            self.reader = None
        if self.dbg:
            try:
                self.dbg.close()
            except Exception:
                pass
            self.dbg = None
        if self.proc:
            code = inst.stop(self.proc)
            self.log('instance pid %d stopped (exit %s)' % (self.proc.pid, code))
            self.proc = None
        if self.feed:
            self.feed.close()
            self.feed = None

    # ---- the tick
    def read_ranges(self):
        rs = self.brain.ranges
        if not rs:
            return {}
        if self.feed:
            rec = self.feed.wait_newer(None if self.ctx.tick == 0 else self.feed_tick, 1.0)
            if rec is None:
                raise TimeoutError('trace feed: no tick for 1 s (%s)' % (self.feed.error or 'no data'))
            self.feed_tick = rec[1]
            return rec[2]
        ptrs = [r for r in rs if isinstance(r.addr, str)]
        base = {}
        if ptrs:
            vals = self.dbg.read_many([(int(r.addr.split(']')[0].strip('['), 0), 4) for r in ptrs])
            for r, v in zip(ptrs, vals):
                off = int(r.addr.split('+')[1], 0) if '+' in r.addr else 0
                base[r.name] = int.from_bytes(v, 'little') + off
        reqs = [(r.name, base.get(r.name, r.addr), r.size) for r in rs]
        out = {}
        spans = merge_spans([(n, a, z) for n, a, z in reqs if a])
        vals = (self.reader or self.dbg).read_many([(a, z) for a, z, _ in spans])
        for (a, z, members), v in zip(spans, vals):
            for name, ma, mz in members:
                out[name] = v[ma - a:ma - a + mz]
        for r in rs:
            out.setdefault(r.name, b'\0' * r.size)
        return out

    def send_pad(self):
        pad = self.ctx.pad
        changes = {}
        for b in brains.PAD_BUTTONS:
            want = b in pad.held
            if self.sent_buttons.get(b, False) != want:
                changes[b] = want
        if changes:
            self.dbg.buttons_nowait(**changes)
            self.sent_buttons.update(changes)
        for which, xy in pad.sticks.items():
            if self.sent_sticks.get(which, (0.0, 0.0)) != xy:
                self.dbg.analog_nowait(xy[0], xy[1], which)
                self.sent_sticks[which] = xy

    def tick(self):
        if self.free:
            time.sleep(max(0.0, self.slice_us / 1e6 - 0.0))
            st = self.dbg.cpu_status()
            self.pacer.emu = int(st['us'])
        else:
            self.pacer.run_slice(timeout=self.hang_s)
        mem = self.read_ranges()
        self.ctx.tick += 1
        self.ctx.us = self.pacer.emu
        self.brain.on_tick(self.ctx, mem)
        self.send_pad()
        if getattr(self.brain, 'done', None) and self.brain.done(self.ctx):
            raise GameEnded()
        if not self.free:
            self.pacer.sleep_due()
        self.last_progress = time.monotonic()
        self.speed_window = (self.speed_window + [(time.monotonic(), self.pacer.emu)])[-100:]

    # ---- main loop with recovery
    def run(self):
        signal.signal(signal.SIGTERM, lambda *a: setattr(self, 'stop_req', True))
        signal.signal(signal.SIGINT, lambda *a: setattr(self, 'stop_req', True))
        while not self.stop_req:
            try:
                if self.proc is None:
                    self.launch()
                self.loop()
            except RestartRequest as e:
                self.restart(str(e))
            except GameEnded:
                self.exit_code = 3
                break
            except (WSClosed, ConnectionError, OSError, socket.timeout, TimeoutError, DebuggerError,
                    RuntimeError, ValueError, KeyError) as e:
                self.last_error = '%s: %s' % (type(e).__name__, e)
                if self.stop_req:
                    break
                if self.proc is not None and self.proc.poll() is None and isinstance(e, (WSClosed, ConnectionError)) \
                        and self.state == 'running':
                    if self.try_reconnect():
                        continue
                self.restart(self.last_error)
            if self.state == 'failed':
                self.exit_code = 2
                break
        self.set_state('stopping')
        self.kill_instance()
        self.set_state('stopped', 'exit %d' % self.exit_code)
        return self.exit_code

    def loop(self):
        end = self.started + self.stop_after_s if self.stop_after_s else None
        while not self.stop_req:
            if self.proc.poll() is not None:
                raise ConnectionError('instance exited with code %s' % self.proc.returncode)
            self.poll_commands()
            self.tick()
            if self.pacer.behind_s > self.pacer.max_lag_s / 2 and self.state == 'running':
                self.set_state('lagging', 'behind real time by %.2f s' % self.pacer.behind_s)
            elif self.pacer.behind_s == 0.0 and self.state == 'lagging':
                self.set_state('running', 'caught up')
            self.write_status()
            if end and time.monotonic() > end:
                self.log('stop after %.0f s' % self.stop_after_s)
                self.stop_req = True

    def try_reconnect(self):
        self.set_state('reconnecting', self.last_error)
        self.reconnects += 1
        time.sleep(0.2)
        if self.proc is None or self.proc.poll() is not None:
            self.last_error = 'instance gone (exit %s)' % (self.proc.returncode if self.proc else None)
            return False
        try:
            if self.dbg:
                self.dbg.close()
        except Exception:
            pass
        try:
            self.connect()
            return True
        except Exception as e:  # noqa: BLE001 (any failure here means: restart the instance)
            self.last_error = 'reconnect: %s' % e
            return False

    def restart(self, why):
        now = time.monotonic()
        self.restarts = [t for t in self.restarts if now - t < 600] + [now]
        self.set_state('restarting', why)
        self.kill_instance()
        if len(self.restarts) > 5:
            self.set_state('failed', '%d restarts in 10 minutes' % len(self.restarts))
            return
        wait = BACKOFF[min(len(self.restarts) - 1, len(BACKOFF) - 1)]
        self.log('restart in %d s' % wait)
        t_end = time.monotonic() + wait
        while time.monotonic() < t_end and not self.stop_req:
            time.sleep(0.2)


class RestartRequest(Exception):
    pass


class GameEnded(Exception):
    pass


def spec_from_args(a):
    if a.spec:
        d = json.load(open(a.spec))
        return d
    return dict(name=a.name, number=a.number, boot=a.boot, run_root=a.run_root, binary=a.binary,
                net_ini=a.net_ini or '', cpu=a.cpu, graphics=a.graphics, nice=a.nice, runtime_nice=a.runtime_nice,
                cpus=[int(x) for x in a.cpus.split(',')] if a.cpus else [], fixture=a.fixture or '',
                brain=a.brain, pace=a.pace, slice_us=a.slice_us, feed=a.feed, free=a.free,
                stop_after_s=a.stop_after, read_conns=a.read_conns,
                env=dict(kv.split('=', 1) for kv in a.env),
                brain_args=dict(scenario=a.scenario, shot_dir=a.shot_dir or os.path.join(a.run_root, a.name, 'shots'))
                if a.brain == 'script' else {})


def main(argv=None):
    ap = argparse.ArgumentParser(prog='harness.doll')
    ap.add_argument('--spec', help='JSON written by the manager (all the fields below)')
    ap.add_argument('--name', default='doll1')
    ap.add_argument('--number', type=int, default=2)
    ap.add_argument('--boot')
    ap.add_argument('--run-root', default='/opt/mpohost/dev/harness/run')
    ap.add_argument('--binary', default=inst.DEFAULT_BINARY)
    ap.add_argument('--net-ini')
    ap.add_argument('--cpu', default='recomp')
    ap.add_argument('--graphics', default='null', choices=['null', 'software'],
                    help='null (default): no picture, least CPU; software only for proof pictures / screen gating')
    ap.add_argument('--nice', type=int, default=15, help='the instance (absolute; shared-machine rule: 15)')
    ap.add_argument('--runtime-nice', type=int, default=15, help='this runtime process (absolute)')
    ap.add_argument('--cpus', help='affinity, e.g. 1 or 0,1')
    ap.add_argument('--fixture')
    ap.add_argument('--brain', default='idle', choices=sorted(brains.BRAINS))
    ap.add_argument('--pace', type=float, default=1.0, help='x real time; 0 = unlimited')
    ap.add_argument('--slice-us', type=int, default=SLICE_US)
    ap.add_argument('--feed', default='ws', choices=['ws', 'trace'])
    ap.add_argument('--free', action='store_true', help='no pacing: the game runs free, reads while running')
    ap.add_argument('--stop-after', type=float, default=0.0, help='stop after this many seconds (tests)')
    ap.add_argument('--read-conns', type=int, default=1, help='debugger connections reading in parallel')
    ap.add_argument('--env', action='append', default=[], help='KEY=VALUE for the instance (repeatable)')
    ap.add_argument('--scenario', help='script brain: scenario JSON (inputs, checkpoints/shots, duration)')
    ap.add_argument('--shot-dir', help='script brain: screenshot folder (default RUN/NAME/shots)')
    a = ap.parse_args(argv)
    d = spec_from_args(a)
    if not d.get('boot'):
        ap.error('--boot (or --spec)')
    spec = inst.InstanceSpec(**{k: d[k] for k in ('name', 'number', 'boot', 'run_root', 'binary', 'net_ini', 'cpu',
                                                  'graphics', 'nice', 'cpus', 'fixture') if k in d},
                             env=d.get('env', {}), extra_args=d.get('extra_args', []))
    brain = brains.BRAINS[d.get('brain', 'idle')](**d.get('brain_args', {}))
    doll = Doll(spec, brain, pace=d.get('pace', 1.0), slice_us=d.get('slice_us', SLICE_US), feed=d.get('feed', 'ws'),
                free=d.get('free', False), stop_after_s=d.get('stop_after_s', 0.0), read_conns=d.get('read_conns', 1),
                hang_s=d.get('hang_s', 20.0))
    # The runtime itself: its own nice (absolute, default 15 as the instance), no affinity of its own.
    try:
        os.setpriority(os.PRIO_PROCESS, 0, int(d.get('runtime_nice', 15)))
    except OSError:
        pass
    return doll.run()


if __name__ == '__main__':
    sys.exit(main())
