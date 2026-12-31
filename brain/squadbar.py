# SPDX-License-Identifier: GPL-2.0-or-later
"""The member change's input, step by step from what the game says (MPO+); the audit of
21/12 (L2): it was a count of ticks, and "done" was a changed soldier name, which a respawn gives too.

The command bar's actor has no handle of its own: it is the node of actor ring 10 whose function begins with BAR_CODE.
 +0x44 its state (0 closed, 1 open while SELECT is held, 4 the member list), +0xDC4
how many members may come in, +0xDC8 their squad entries in the list's order (the squad without the soldier in play),
+0xDB8 the handle pair of the list's popup, whose list (pair at +0x100) is of the pause menu's class: one row per squad
entry, 0x18 = greyed (the one in play, a lost one); a free row's id is NOT the entry but its place in the +0xDC8 list.
 CIRCLE writes the chosen entry to the "requested member" word; about 2 s
later work +0xF98, the entry in play, becomes that one.

What cannot be read keeps the measured times and the counted DOWNs; the end is always read."""
import struct

from .pausemenu import SKIP, handle, in_ram, u32

# (US 0x089E5C48, once written down as the bar's handle, holds the last actor created, whatever it is: never used)
BAR_RING = 10
BAR_CODE = (0x27BDFFC0, 0xAFB10024, None, None, 0xAFBF0030, 0x00808821)
# MPO classic: the bar's function stands in the stage module and begins otherwise; the bar has the radio, the fulton and the salute, no
# member list
CLASSIC_CODE = (0x27BDFFB0, 0xAFB10034, None, None, 0xAFBF0048, 0x00808821)
CLOSED, OPEN, LIST = 0, 1, 4
SWAP_ACT = 0x3


def _num(v):
    return int(v, 0) if isinstance(v, str) else v


class SquadBar:
    OPEN_TICKS, LIST_TICKS, PICK_TICKS, ASK_TICKS, SWAP_TICKS = 30, 14, 60, 10, 80

    def __init__(self, brain):
        self.b = brain
        mc = getattr(brain.layout.t, 'member_table', None) or {}
        self.rings = (brain.layout.a or {}).get('rings')
        self.bar, self.bar_fn = None, None        # the actor found, and its function (looked up again when it is gone)
        self.requested_at = _num(mc.get('requested'))
        self.code = CLASSIC_CODE if getattr(brain.layout.t, 'classic', False) else BAR_CODE

    def _is_bar(self, ctx, fn):
        if not in_ram(fn):
            return False
        w = struct.unpack('<6I', ctx.read(fn, 24))
        # (an emulator with a JIT may have patched the first word)
        return all(c is None or x == c or (i == 0 and x >> 26 == 0x1A) for i, (x, c) in enumerate(zip(w, self.code)))

    def _find(self, ctx):
        if not self.rings:
            return None
        if self.bar and u32(ctx, self.bar + 4) == self.bar_fn and self._is_bar(ctx, self.bar_fn):
            return self.bar
        self.bar = None
        head = self.rings + 0x90 * BAR_RING
        n, steps = u32(ctx, head), 0
        while n != head and in_ram(n) and steps < 256:
            nxt, fn = struct.unpack('<II', ctx.read(n, 8))
            if self._is_bar(ctx, fn):
                self.bar, self.bar_fn = n, fn
                return n
            n, steps = nxt, steps + 1
        return None

    def _list(self, ctx, bar):
        """The open popup's list: {row, rows: [(id, flags)], focus} or None."""
        p = handle(ctx, bar + 0xDB8)
        w = handle(ctx, p + 0x100) if p else None
        return self.b.pausemenu._element(ctx, w, 0) if w else None

    def read(self, ctx):
        """{state, members: [squad entries in the list's order], list} or None."""
        try:
            a = self._find(ctx)
            if a is None:
                return None
            state = u32(ctx, a + 0x44)
            n, *rows = struct.unpack('<5I', ctx.read(a + 0xDC4, 20))
            if state > 7:
                return None
            return dict(state=state, members=rows[:n] if n <= 4 and all(r < 4 for r in rows[:n]) else [],
                        list=self._list(ctx, a) if state == LIST else None)
        except Exception:  # noqa: BLE001 (a read across a stage change)
            return None

    def _pick_read(self, mc, lst, members, age, go):
        """The bar moved onto the wanted entry's row, read again after every press, then CIRCLE."""
        t, none = self.b.ticks, (set(), (0.0, 0.0))
        mc['list_read'] = True
        free = {members[i]: row for row, (i, f) in enumerate(lst['rows']) if i < len(members) and not f & (SKIP | 0x8)}
        if mc.get('entry') not in free:
            if not free:
                go('asked')                                # nobody may come in: nothing pressed, told as no swap
                return none
            mc['entry'] = min(free, key=free.get)
        want = free[mc['entry']]
        k = t - mc.get('press_t', -99)
        if mc.get('key') and k < 2:
            return {mc['key']}, (0.0, 0.0)
        if mc.get('key') == 'circle':
            go('asked')
            return none
        if k < 5 or not lst['focus'] or age < 2:
            return none
        mc['row'] = lst['row']
        mc['key'], mc['press_t'] = 'circle' if lst['row'] == want else 'down', t
        return {mc['key']}, (0.0, 0.0)

    def requested(self, ctx):
        try:
            return u32(ctx, self.requested_at) if self.requested_at else None
        except Exception:  # noqa: BLE001
            return None

    def step(self, ctx, me, mc):
        """One tick of a change: (pad, None) while it goes on, (pad, verdict) at its end; 'done' = the wanted squad entry
        is the one in play."""
        t = self.b.ticks
        ph = mc.setdefault('phase', 'still')
        age = t - mc.setdefault('pt', t)
        none = (set(), (0.0, 0.0))

        def go(p):
            mc['phase'], mc['pt'] = p, t
        if me.act == SWAP_ACT:
            mc['act3'] = True
        if me.dead and not mc.get('dead_ok'):
            return none, 'died meanwhile'
        bar = self.read(ctx) if ph in ('open', 'ask', 'pick') else None
        mc['bar_read'] = mc.get('bar_read', False) or bar is not None
        if ph == 'still':
            # stand still first: m16's three tries began running (action 6) and the bar never opened
            if me.act == self.b.layout.t.act_stand or age > 30:
                go('open')
            return none, None
        if ph == 'open':
            if (bar['state'] == OPEN if bar else age > 5):
                go('ask')
                return ({'select', 'triangle'}, (0.0, 0.0)), None
            if age > self.OPEN_TICKS:
                return none, 'the command bar does not open'
            return ({'select'}, (0.0, 0.0)), None
        if ph == 'ask':
            # TRIANGLE with SELECT held until the list is there (pressed anew every 6 ticks)
            if (bar['state'] == LIST if bar else age >= 7):
                m, want = (bar['members'] if bar else None), mc.get('entry')
                mc['members'] = m
                if m and want not in m:
                    mc['entry'] = want = m[0]              # the wanted one is not in the list: its first one
                mc['row'] = m.index(want) if m else mc.get('row', 0)
                go('pick')
                return none, None
            if age > self.LIST_TICKS:
                return none, 'the member list does not open'
            return ({'select'} | ({'triangle'} if age % 6 < 2 else set()), (0.0, 0.0)), None
        if ph == 'pick':
            k = age - (20 if mc['bar_read'] else 4)        # everything released first, the list drawn
            asked = mc.get('key') == 'circle' or not mc.get('list_read') and k > 4 * mc['row']   # (CIRCLE closes it)
            if bar and bar['state'] != LIST and not asked:
                return none, 'the member list closed'
            if mc.get('key') == 'circle' and (not bar or not bar.get('list')):
                go('asked')
                return none, None
            if bar and bar.get('list'):
                return self._pick_read(mc, bar['list'], bar['members'], age, go), None
            if mc.get('list_read'):
                return none, None if age < self.PICK_TICKS else 'the member list cannot be read any more'
            if k < 0:
                return none, None
            if k < 4 * mc['row']:
                return ({'down'} if k % 4 < 2 else set(), (0.0, 0.0)), None
            if k < 4 * mc['row'] + 2:
                return ({'circle'}, (0.0, 0.0)), None
            go('asked')
            return none, None
        if ph == 'asked':
            r = self.requested(ctx)
            if r is not None and r < 4 and (mc.get('act3') or age >= 4):
                mc['requested'] = r
            if mc.get('act3') or age > self.ASK_TICKS:
                go('swap')
            return none, None
        # 'swap': the entry in play changes (the new soldier may stay crouched, which is the same action 0x3)
        member = getattr(me, 'member', None)
        if member is None:                                 # not mapped: the action is all there is to see
            return none, None if age < self.SWAP_TICKS else 'done' if mc.get('act3') else 'no swap seen'
        if member != mc['before']['member']:
            mc.setdefault('swapped', t)
            if t - mc['swapped'] >= 4:
                return none, 'done' if mc.get('entry') in (None, member) else 'another member came'
            return none, None
        return none, None if age < self.SWAP_TICKS else 'no swap seen'
