# SPDX-License-Identifier: GPL-2.0-or-later
"""The brain API of a doll: what the runtime gives a brain each game tick and what it takes back.

A brain declares the memory ranges it wants every tick (`ranges`), gets them with the tick
(`on_tick(ctx, mem)`), and plays through `ctx.pad` only (buttons and sticks, as a player does:
MPO Host rule, the project's notes). It never writes game memory. The runtime sends only what
changed, after on_tick returns, so the game samples it at its next pad read.

Ranges: Range(name, addr, size) or Range(name, '[ptr]+off', size) (pointer chain, resolved by the
runtime each tick: the WebSocket feed reads the pointer first, the MPO_TRACE_DUMP feed resolves it
in the game, the project's notes).
"""
import os
import struct
from dataclasses import dataclass

PAD_BUTTONS = ('cross', 'circle', 'triangle', 'square', 'up', 'down', 'left', 'right', 'start', 'select',
               'ltrigger', 'rtrigger')


@dataclass
class Range:
    name: str
    addr: object      # int, or '[0x08abc000]+0x10' (u32 pointer at the address, plus offset)
    size: int


class Pad:
    """Wanted pad state; the runtime diffs it against what was last sent."""

    def __init__(self):
        self.held = set()
        self.sticks = {'left': (0.0, 0.0), 'right': (0.0, 0.0)}

    def hold(self, *names):
        for n in names:
            assert n in PAD_BUTTONS, n
            self.held.add(n)

    def release(self, *names):
        for n in (names or tuple(self.held)):
            self.held.discard(n)

    def stick(self, x, y, which='left'):
        self.sticks[which] = (max(-1.0, min(1.0, float(x))), max(-1.0, min(1.0, float(y))))


class Brain:
    ranges = ()

    def on_start(self, ctx):
        """Once connected, before the first tick (the game is stopped)."""

    def on_tick(self, ctx, mem):
        """mem: {range name: bytes}. Called at the tick rate (20 Hz by default)."""

    def on_command(self, ctx, line):
        """A line of the doll's command file that the runtime does not handle itself."""

    def status(self):
        return {}


class IdleBrain(Brain):
    """Reads nothing, presses nothing: keeps an instance alive and paced (the room's host)."""


class FakeGameProbe(Brain):
    """Brain for the harness's stand-in game (tools/harness/fakegame): finds its shared struct,
    reads it every tick, plays a fixed button / stick pattern and checks that the game saw each
    change, with the delay in game ticks and emulated ms. The end-to-end proof of the brain API
    without a disc."""

    MAGIC = b'MPOHARNESS-SHM01'
    HDR = struct.Struct('<16sIIIIQIIQIIQIII4xQI')  # main.c struct Shm, 100 bytes

    def __init__(self, blob_bytes=1024, ranges_count=4, align=True):
        self.align = align
        self.blob_bytes = blob_bytes
        self.ranges_count = ranges_count
        self.base = None
        self.ranges = ()
        self.pending = None          # (kind, value, emulated us at send, tick at send)
        self.lat_ticks = []
        self.lat_ms = []
        self.misses = 0
        self.n = 0
        self.seq = 0
        self.last = {}
        self.torn = 0

    def on_start(self, ctx):
        self.base = ctx.find(self.MAGIC)
        if self.base is None:
            raise RuntimeError('stand-in game struct not found')
        rs = [Range('hdr', self.base, self.HDR.size)]
        blob = self.base + 128
        per = max(4, (self.blob_bytes // max(1, self.ranges_count - 1)) // 4 * 4)
        for i in range(self.ranges_count - 1):
            rs.append(Range('blob%d' % i, blob + i * per, per))
        self.ranges = tuple(rs)
        if self.align:
            ctx.align_on_change(self.base + 28, offset_us=1000)   # struct Shm.tick
        ctx.log('fakegame struct at 0x%08x, %d ranges, %d bytes per tick' % (self.base, len(rs),
                sum(r.size for r in rs)))

    def on_tick(self, ctx, mem):
        (_, interval, quit_, vblank, tick, tick_us, buttons, btn_tick, btn_us, analog, an_tick, an_us,
         echo_in, echo_out, echo_tick, echo_us, flips) = self.HDR.unpack_from(mem['hdr'])
        self.n += 1
        # Blob consistency: each u32 holds tick + its offset, all written in the same tick.
        for r in self.ranges[1:]:
            b = mem[r.name]
            first = struct.unpack_from('<I', b, 0)[0]
            last = struct.unpack_from('<I', b, len(b) - 4)[0]
            if (last - first) & 0xFFFFFFFF != len(b) - 4:
                self.torn += 1
        # Did the game see the last change we sent? (the tick it sampled it, and its emulated time)
        if self.pending:
            check, t_us, t_tick = self.pending
            seen = check(buttons, btn_tick, btn_us, analog, an_tick, an_us)
            if seen and seen[0] > t_tick:
                self.lat_ticks.append(seen[0] - t_tick)
                self.lat_ms.append((seen[1] - t_us) / 1000.0)
                self.pending = None
            elif tick - t_tick > 10:
                self.misses += 1
                self.pending = None
        # A new change every 10 ticks: cross down, cross up, stick right, stick centre.
        if self.pending is None and self.n % 10 == 0:
            self.seq += 1
            step = self.seq % 4
            ctx.pad.release()
            ctx.pad.stick(0, 0)
            if step == 1:
                ctx.pad.hold('cross')
                check = lambda b, bt, bu, a, at, au: (bt, bu) if b & 0x4000 else None
            elif step == 2:
                check = lambda b, bt, bu, a, at, au: (bt, bu) if not b & 0x4000 else None
            elif step == 3:
                ctx.pad.stick(1.0, 0.0)
                check = lambda b, bt, bu, a, at, au: (at, au) if (a & 0xFF) >= 250 else None
            else:
                check = lambda b, bt, bu, a, at, au: (at, au) if 120 <= (a & 0xFF) <= 136 else None
            self.pending = (check, tick_us, tick)
        self.last = dict(tick=tick, vblank=vblank, flips=flips, buttons=buttons, analog=analog,
                         interval=interval)

    def status(self):
        lt = sorted(self.lat_ticks)
        lm = sorted(self.lat_ms)
        med = lambda v: v[len(v) // 2] if v else None
        return dict(ticks_seen=self.n, input_changes=len(lt), input_misses=self.misses,
                    input_latency_ticks_median=med(lt), input_latency_ticks_max=lt[-1] if lt else None,
                    input_latency_ms_median=med(lm), input_latency_ms_max=lm[-1] if lm else None,
                    torn_reads=self.torn, game=self.last)


# MPO+ US (ULUS10290) list-menu actors, the project's notes; other discs: the
# scenario's "ram_gate" overrides these.
RAM_GATE_US = dict(stage=0x0897464C, heap=0x09900000, heap_size=0x300000,
                   m04=0x088F8D4C, m14=0x088F8D94, m0c=0x78000006)


class ScriptBrain(Brain):
    """Replays the input script of a scenario (tests/scenarios/*.json "inputs": press / seq /
    stick at emulated seconds, the format of tests/run_scenario.py expand_inputs) through the pad,
    tick by tick. This is how a doll walks the menus the scenario already proved (title,
    load the save, MATCH > INFRASTRUCTURE, log in, create or join) before a playing brain takes over.
    `offset_s` shifts the script (emulated seconds); `watch` = [name, addr] logs each change of that
    u32 with its emulated time (checks that the game saw the presses)."""

    BUTTON_NAMES = {'SELECT': 'select', 'START': 'start', 'UP': 'up', 'RIGHT': 'right', 'DOWN': 'down',
                    'LEFT': 'left', 'L': 'ltrigger', 'R': 'rtrigger', 'TRIANGLE': 'triangle', 'CIRCLE': 'circle',
                    'CROSS': 'cross', 'SQUARE': 'square'}

    def __init__(self, scenario=None, inputs=None, offset_s=0.0, watch=None, end_s=None, shots=None, shot_dir=None,
                 until_s=None, gate_mode=None):
        import json
        import re
        if scenario:
            with open(scenario) as f:
                sc = json.load(f)
            inputs = sc.get('inputs', [])
            pace = sc.get('pace', [])
            shots = shots if shots is not None else [c['t'] for c in sc.get('checkpoints', [])] + sc.get('shots', [])
            until_s = until_s if until_s is not None else sc.get('duration')
        # "pace": [[t, speed], ...]: e.g. as fast as possible through the menus, 1.0 once P2P starts
        self.pace = sorted((float(t) + offset_s, float(v)) for t, v in (pace if scenario else []))
        self.shots = sorted(float(t) + offset_s for t in (shots or []))
        self.shot_dir = shot_dir
        if shot_dir:
            import os
            os.makedirs(shot_dir, exist_ok=True)
        self.until_s = until_s
        self.presses, self.sticks = [], []
        for item in inputs or []:
            t = float(item['t']) + offset_s
            dur = float(item.get('dur', 0.15))
            if 'press' in item:
                self.presses.append((t, self._names(item['press']), dur))
            elif 'seq' in item:
                gap = float(item.get('gap', 0.3))
                for step in item['seq']:
                    count = 1
                    m = re.match(r'^(.*)x(\d+)$', step)
                    if m and not step.upper().startswith('WAIT'):
                        step, count = m.group(1), int(m.group(2))
                    for _ in range(count):
                        if step.upper() != 'WAIT':
                            self.presses.append((t, self._names(step), dur))
                        t += gap
            elif 'stick' in item:
                x, y = item['stick']
                self.sticks.append((t, float(x), float(y), dur))
        self.end_s = end_s if end_s is not None else max([p[0] + p[2] for p in self.presses] +
                                                          [s_[0] + s_[3] for s_ in self.sticks] + [0])
        # "gated": presses sent one after the other from `gated_from` s, each when the screen has
        # changed after the previous one and then stayed still (screenshots every 0.5 s emulated),
        # so a menu path does not depend on how long the server takes (the project's notes).
        self.gated = []
        self.gated_from = None
        # gate_mode "screen" (screenshot diffs, needs --graphics software) or "ram" (menu state read from
        # guest memory, works with --graphics null): stage name + every list-menu actor and its cursor
        # (the project's notes: list actors share +0x04 / +0x0C / +0x14, cursor u32 at +0xA0). A screen
        # without a list actor (text pages, message boxes) only shows up as an actor appearing or going.
        self.gate_mode = 'screen'
        self.ram_gate = dict(RAM_GATE_US)
        if scenario:
            self.gated = [dict(g) for g in sc.get('gated', [])]
            self.gated_from = sc.get('gated_from')
            self.gate_mode = sc.get('gate_mode', 'screen')
            self.ram_gate.update({k: (int(v, 0) if isinstance(v, str) else v) for k, v in sc.get('ram_gate', {}).items()})
        if gate_mode:
            self.gate_mode = gate_mode
        # Two conditions of a gated step, "ram" mode only (22/12: a lobby that answered after 10 s; the step was `ok` when the old
        # list went, and the 17 after it were pressed on whatever was there):
        #   "need": "list"   the press waits until a list menu is up and still, for `need_s` (60) at most;
        #   "must": true     the press has to change the menu (a cursor step): if not, again, `tries` (3) in all.
        # Neither met: the script ends there with `failed` set to the reason, and presses nothing more.
        self.failed = None
        self.last_sig = None
        self.gate_state = None
        self.gate_log = []
        self.watch = watch
        self.ranges = (Range('watch', int(watch[1], 0) if isinstance(watch[1], str) else watch[1], 4),) if watch else ()
        self.seen = []
        self.sent = []
        self.last_held = frozenset()
        self.prev = None

    def _names(self, spec):
        return frozenset(self.BUTTON_NAMES[p.strip().upper()] for p in spec.split('+'))

    def _grab(self, ctx):
        if self.gate_mode == 'ram':
            return self._menu_state(ctx)
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(ctx.screenshot())).convert('L').resize((120, 68))
        return im.tobytes()

    def _menu_state(self, ctx):
        """(stage name, ((actor, cursor), ...)) from guest memory: one read of the heap window."""
        g = self.ram_gate
        stage = ctx.read(g['stage'], 16).split(b'\0')[0]
        buf = ctx.read_big(g['heap'], g['heap_size'])
        m4, m14, mc = (struct.pack('<I', g[k]) for k in ('m04', 'm14', 'm0c'))
        actors = []
        i = buf.find(m4)
        while i >= 0:
            a = i - 4
            if a >= 0 and a % 4 == 0 and a + 0xA4 <= len(buf) and buf[a + 0x14:a + 0x18] == m14 \
                    and buf[a + 0x0C:a + 0x10] == mc:
                actors.append((g['heap'] + a, struct.unpack_from('<I', buf, a + 0xA0)[0]))
            i = buf.find(m4, i + 1)
        sig = (stage, tuple(actors))
        if sig != self.last_sig:
            ctx.log('menu %s: %s' % (stage.decode('latin-1'), ' '.join('%08x:%d' % x for x in actors) or '-'))
            self.last_sig = sig
        return sig

    def _diff(self, a, b):
        if self.gate_mode == 'ram':
            return 0.0 if a == b else 100.0
        return sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a))

    def _gate_failed(self, ctx, st, step, why):
        self.failed = 'step %d of %d, %s (%s): %s' % (st['i'] + 1, len(self.gated), step['press'] or 'wait', step.get('note', ''), why)
        self.gate_log.append((round(ctx.us / 1e6, 2), step['press'], step.get('note', ''), 'failed', why))
        ctx.log('menu script failed: ' + self.failed)

    def _gated_tick(self, ctx, t, held):
        """Returns the buttons the gated sequence holds now."""
        st = self.gate_state
        if st is None:
            if not self.gated or self.gated_from is None or t < self.gated_from:
                return held
            st = self.gate_state = {'i': 0, 'phase': 'pre', 'next_shot': t}
        if st['i'] >= len(self.gated) or self.failed:
            return held
        step = self.gated[st['i']]
        if st['phase'] == 'pre':
            if t < st['next_shot']:
                return held
            if step.get('require_file') and not os.path.exists(step['require_file']):
                st['next_shot'] = t + 1.0    # e.g. the host's game must exist before QUICK JOIN
                return held
            if step.get('need') == 'list' and self.gate_mode == 'ram':
                cur = self._grab(ctx)
                up = tuple(x[0] for x in cur[1])         # (the lists themselves: a cursor field may hold anything)
                up, st['need_last'] = bool(up) and up == st.get('need_last'), up
                if not up:
                    if t - st.setdefault('need_t', t) > float(step.get('need_s', 60)):
                        self._gate_failed(ctx, st, step, 'no menu for %d s' % (t - st['need_t']))
                    st['next_shot'] = t + 0.5
                    return held
                waited = t - st.pop('need_t', t)
                st.pop('need_last', None)
                if waited >= 2.0:
                    ctx.log('gated %d/%d waited %.1f s for its menu' % (st['i'] + 1, len(self.gated), waited))
            st['base'] = self._grab(ctx)
            st['press_until'] = t + float(step.get('dur', 0.15))
            st['t_press'] = t
            st['phase'] = 'press'
            st['changed'] = False
            st['last'] = st['base']
            st['next_shot'] = t + 0.5
        if st['phase'] == 'press':
            if t < st['press_until']:
                return held | (self._names(step['press']) if step['press'] else frozenset())
            st['phase'] = 'post'
        if st['phase'] == 'post' and t >= st['next_shot']:
            st['next_shot'] = t + 0.5
            cur = self._grab(ctx)
            if not st['changed'] and self._diff(cur, st['base']) > float(step.get('change', 1.5)):
                st['changed'] = True
            stable = self._diff(cur, st['last']) < float(step.get('still', 0.6))
            st['last'] = cur
            timeout = t - st['t_press'] > float(step.get('timeout', 20))
            if timeout and not st['changed'] and step.get('must') and self.gate_mode == 'ram':
                st['tried'] = st.get('tried', 0) + 1
                if st['tried'] >= int(step.get('tries', 3)):
                    self._gate_failed(ctx, st, step, 'pressed %d times, the menu did not change' % st['tried'])
                else:
                    ctx.log('gated %d/%d %s (%s): nothing changed, again' % (st['i'] + 1, len(self.gated), step['press'],
                                                                            step.get('note', '')))
                    st['phase'], st['next_shot'] = 'pre', t + 0.5
                return held
            if (st['changed'] and stable and t - st['t_press'] >= float(step.get('min', 0.5))) or timeout:
                self.gate_log.append((round(st['t_press'], 2), step['press'], step.get('note', ''),
                                      'timeout' if timeout and not st['changed'] else 'ok', round(t, 2)))
                ctx.log('gated %d/%d %s (%s) at %.2f: %s' % (st['i'] + 1, len(self.gated), step['press'],
                        step.get('note', ''), st['t_press'], self.gate_log[-1][3]))
                if self.shot_dir and self.gate_mode != 'ram':
                    try:
                        ctx.screenshot('%s/g%02d_%s.png' % (self.shot_dir, st['i'] + 1, step['press'].replace('+', '_') or 'wait'))
                    except Exception:  # noqa: BLE001
                        pass
                st['i'] += 1
                st['tried'] = 0
                st['phase'] = 'pre'
                st['next_shot'] = t + float(step.get('wait', 0.3))
        return held

    def on_tick(self, ctx, mem):
        t = ctx.us / 1e6
        while self.pace and self.pace[0][0] <= t:
            ctx.set_pace(self.pace.pop(0)[1])
            ctx.log('pace %.2f at %.1f s' % (ctx.doll.pacer.speed, t))
        held = set()
        for t0, names, dur in self.presses:
            if t0 <= t < t0 + dur:
                held |= names
        held = self._gated_tick(ctx, t, held)
        ctx.pad.release()
        if held:
            ctx.pad.hold(*held)
        x = y = 0.0
        for t0, sx, sy, dur in self.sticks:
            if t0 <= t < t0 + dur:
                x, y = sx, sy
        ctx.pad.stick(x, y)
        if frozenset(held) != self.last_held:
            self.sent.append((round(t, 3), sorted(held)))
            self.last_held = frozenset(held)
        while self.shots and self.shots[0] <= t and self.shot_dir:
            ts = self.shots.pop(0)
            try:
                ctx.screenshot('%s/x%07.2f.png' % (self.shot_dir, ts))
            except Exception as e:  # noqa: BLE001
                ctx.log('screenshot at %.2f failed: %s' % (ts, e))
        if self.watch:
            v = struct.unpack('<I', mem['watch'])[0]
            if v != self.prev:
                self.seen.append((round(t, 3), '0x%x' % v))
                self.prev = v

    def done(self, ctx):
        return self.failed is not None or self.until_s is not None and ctx.us / 1e6 > self.until_s

    def status(self):
        return dict(failed=self.failed, presses=len(self.presses), sticks=len(self.sticks), script_end_s=round(self.end_s, 2),
                    sent=self.sent[-12:], seen=self.seen[-12:],
                    gated_done=(self.gate_state or {}).get('i', 0), gated_total=len(self.gated), gated=self.gate_log[-8:])


BRAINS = {'idle': IdleBrain, 'fakegame': FakeGameProbe, 'script': ScriptBrain}
