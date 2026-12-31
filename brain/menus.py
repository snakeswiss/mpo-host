# SPDX-License-Identifier: GPL-2.0-or-later
"""List-menu actors without a heap scan (RE session 10, MEMORY_MAP 9 "Fixed anchor for MPO list menus"; HOSTOPS H14:
an MPO EU host cost 53 % of a core while the menu gates read 3 MB of heap twice a second).

MPO classic: the list methods live in the loaded stage module, so the actor's +0x04 is u32[globals.stage_base] + an
offset per stage name (tools/re/addr menus.list_actor.stage_m04: ntmenu2 and n02 measured; any other stage: the heap
is scanned ONCE after it loads and the offset kept), +0x14 = that + 0x48, +0x0C = 0x78000006; the actors are found
by walking the 8 actor rings (globals.rings, 0x90 apart; node +0 = next, +4 = method), cursor u32 at +0xA0.
MPO+ keeps the harness's own gate (fixed methods in main, proven in every run so far)."""
import json
import os
import struct

from harness.brain import ScriptBrain

from . import game as G
from .lobbyway import LobbyWay

U32 = struct.Struct('<I')
NODE = 0xA4


class MenuAnchor:
    def __init__(self, t):
        self.t = t
        a = t.a
        self.ok = bool(t.classic and a.get('rings') and a.get('stage_base') and a.get('stage_name'))
        self.rings, self.base_ptr, self.stage_name = a.get('rings'), a.get('stage_base'), a.get('stage_name')
        self.offs = dict(t.stage_m04)
        self.scanned = set()
        self.walks = 0

    def _u32(self, ctx, addr):
        return U32.unpack(ctx.read(addr, 4))[0]

    def stage(self, ctx):
        return ctx.read(self.stage_name, 16).split(b'\0')[0].decode('latin-1')

    def m04(self, ctx, stage):
        base = self._u32(ctx, self.base_ptr)
        if not G.is_ram(base):
            return None
        off = self.offs.get(stage)
        if off is None and stage and stage not in self.scanned:
            # a stage not in the table: one heap scan for the signature, the offset kept for the stage
            self.scanned.add(stage)
            la = self.t.list_actor
            # `scan` first, then `scan_ext` when nothing is found there (tools/re/addr list_actor.scan_note: a larger
            # RAM puts the heap above 0x0A000000), 4 MB at a time, stopping where the instance's RAM ends
            for rng in (la['scan'], la.get('scan_ext')):
                if not rng:
                    continue
                off = self._scan(ctx, rng[0], rng[1], base)
                if off is not None:
                    self.offs[stage] = off
                    break
        return None if off is None else (base + off) & 0xFFFFFFFF

    def _scan(self, ctx, lo, hi, base, chunk=0x00400000):
        la = self.t.list_actor
        mc = U32.pack(la['m0c'])
        a = lo
        while a < hi:
            n = min(chunk + NODE, hi - a)
            try:
                buf = ctx.read_big(a, n)
            except Exception:  # noqa: BLE001 (unmapped: the RAM ends here)
                return None
            if not buf:
                return None
            i = buf.find(mc)
            while i >= 0:
                o = i - 0x0C
                if o >= 0 and o + NODE <= len(buf) and self.t.is_list_actor(buf, o):
                    return U32.unpack_from(buf, o + 4)[0] - base
                i = buf.find(mc, i + 1)
            if len(buf) < n:
                return None
            a += chunk
        return None

    def actors(self, ctx, stage=None):
        """[(actor, cursor)] of the list actors of the loaded stage, by the rings."""
        stage = stage if stage is not None else self.stage(ctx)
        m04 = self.m04(ctx, stage)
        if m04 is None:
            return []
        la = self.t.list_actor
        d14 = la['d14'] if la.get('d14') is not None else 0x48
        out = []
        self.walks += 1
        for r in range(8):
            head = self.rings + 0x90 * r
            n = self._u32(ctx, head)
            steps = 0
            while n and n != head and G.is_ram(n) and steps < 256:
                b = ctx.read(n, NODE)
                if len(b) < NODE:
                    break
                w04, w0c, w14 = (U32.unpack_from(b, k)[0] for k in (0x04, 0x0C, 0x14))
                if w04 == m04 and w14 == (m04 + d14) & 0xFFFFFFFF and (la['m0c'] is None or w0c == la['m0c']):
                    out.append((n, U32.unpack_from(b, la['cursor'])[0]))
                n = U32.unpack_from(b, 0)[0]
                steps += 1
        return out


class MenuScript(ScriptBrain):
    """The harness's menu script; on MPO classic its RAM gate reads the menu state through the anchor above."""

    def __init__(self, anchor=None, brain=None, **kw):
        super().__init__(**kw)
        self.anchor = anchor if anchor is not None and anchor.ok else None
        self.way = self._way(brain, kw.get('scenario'))
        # the last fixed press on the title screen ("load completed"); normally the base menu loads 2 to 3 s after it
        self.loaded_t = max([p[0] for p in self.presses if p[0] < 60] or [0])

    def _way(self, brain, scenario):
        """The scenario's "way": {"goal": "host" | "join", "team": the team's row, "require_file": the host's room exists}: the
        lobby is walked by the screens the game shows (lobbyway.py) instead of the counted steps, which stay for the
        discs whose lists it cannot read."""
        if brain is None or not scenario:
            return None
        with open(scenario) as f:
            sc = json.load(f)
        w = sc.get('way')
        if not w or not LobbyWay.can(brain.layout.t):
            return None
        wait = w.get('require_file') or next((g['require_file'] for g in self.gated if g.get('require_file')), None)
        presses = [(p['row'], p['press'].lower(), p['count']) for p in (sc.get('mpohost_plan') or {}).get('presses', [])]
        return LobbyWay(brain, w['goal'], log=lambda s: brain.event('way', says=s), presses=presses, team=int(w.get('team', 0)),
                        ready=(lambda: os.path.exists(wait)) if wait else None)

    def _gated_tick(self, ctx, t, held):
        if self.way is not None and self.gated_from is not None and t < self.gated_from:
            if self.way.begins(ctx, t > self.loaded_t):
                self.presses, self.pace, self.gated_from, held = [], [], t, set()
            else:
                self.way.observe(ctx)
        if self.way is None or self.gated_from is None or t < self.gated_from:
            return super()._gated_tick(ctx, t, held)
        if self.gate_state is None:
            self.gate_state = {'i': 0, 'phase': 'pre', 'next_shot': t}
        held = set(held) | self.way.tick(ctx)
        self.failed = self.way.failed
        if self.way.done:
            self.gate_state['i'] = len(self.gated)           # (the brain's word for "the menu script is over")
        return held

    def _menu_state(self, ctx):
        if self.anchor is None:
            return super()._menu_state(ctx)
        stage = self.anchor.stage(ctx)
        actors = tuple(self.anchor.actors(ctx, stage))
        sig = (stage.encode('latin-1'), actors)
        if sig != self.last_sig:
            ctx.log('menu %s: %s' % (stage, ' '.join('%08x:%d' % x for x in actors) or '-'))
            self.last_sig = sig
        return sig
