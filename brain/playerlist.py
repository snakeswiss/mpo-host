# SPDX-License-Identifier: GPL-2.0-or-later
"""Choosing one player in a HOST-ONLY MENU player list (SEND EJECTION WARNING, EJECT PLAYER): never anybody else.

m26: `kick BOT BRDOLLB` (id 1, on row 2 of the game's array) by DOWN x 2 counted presses nominated
and ejected BOT BRDOLLA (id 2). RE's reading of the game's code explains it (21/12 21:15,):

- the bar opens on the first row that can be chosen, DOWN skips the greyed rows (flag bit 0x10: the host's own) and a
  fresh press on the last one wraps: the second DOWN had wrapped onto the other player;
- the row array is written once, when the list opens, and not sorted again while it is open;
- the CIRCLE on a row keeps that row's player id in the score table actor (+0x290 = 1, +0x294 = the id) and removes the
  list; YES acts on the id kept there, whatever moved since.
So no press is counted: the bar is moved one DOWN at a time until the row under it holds the player's id, and that id
still carries his name; then, with the YES / NO dialog open, the id the game has kept must be his, before the LEFT and
again in the tick of the YES press. On any doubt the procedure stops there: its steps are emptied and rp['aborted']
says why; nobody is chosen (the caller backs out of the menu). When the game's values cannot be read, the list is used
only if the wanted player is the one row that can be chosen.

Use, in a room procedure of MpoBrain._room_rules with rp['pid'] and rp['name'] set, from the HOST-ONLY MENU row that
opens the list: steps += b.playerlist.steps(). Left in rp: row, cursor, moves, confirmed_row and kept_id (YES pressed)
or aborted (why nobody was chosen)."""
import struct

from .pausemenu import handle, in_ram, u32

OPENING = 3                          # score table +0x27C: 2 the table alone, 3 the list opens, 4 the list is open
# the score table actor's fields: MPO+, and MPO classic.
#  Classic: the rows come from the list itself (no array), and YES ejects at once (no KICK TYPE vote).
PLUS = dict(state=0x27C, picked=0x290, list=0x338)
CLASSIC = dict(state=0x354, picked=0x368, list=0x3F0)


class PlayerList:
    def __init__(self, brain):
        self.b = brain

    def steps(self):
        return [('call', self._before), ('circle', 2, 20), ('call', self._opened)]

    # ---- reading ---------------------------------------------------------------------------------------------------
    def _table(self, ctx):
        """(the score table actor, its fields on this disc), or (None, fields)."""
        f = PLUS if self.b.layout.t.eject_list else CLASSIC
        at = self.b.pausemenu._screen(ctx) if self.b.pausemenu.known() else None
        p = handle(ctx, at) if at else None
        return (handle(ctx, p + 0x60) if p else None), f

    def _list(self, ctx, t, f):
        """The open list's element: its bar at + 0x10, its descriptor at + 0x38; None while no list is open."""
        w = handle(ctx, t + f['list']) if t else None
        d = u32(ctx, w + 0x6C) if w is not None else 0
        return d if in_ram(d) else None

    def rows(self, ctx):
        """[(player id, can be chosen)] of the list, or None."""
        ej = self.b.layout.t.eject_list
        try:
            if ej:
                n, at, stride = u32(ctx, ej['header'] + 0x10), ej['rows'], ej['stride']
            else:
                t, f = self._table(ctx)
                d = self._list(ctx, t, f)
                d = u32(ctx, d + 0x38) if d else 0
                if not in_ram(d):
                    return None
                n, at, stride = u32(ctx, d + 0x10), u32(ctx, d + 0x14), 0x18
            if not 0 < n <= 16 or not in_ram(at):
                return None
            raw = ctx.read(at, stride * n)
            pairs = [struct.unpack_from('<II', raw, i * stride + 0x10) for i in range(n)]
            if ej:
                return [(pid, flag & 1 == 1 and not flag & 0x10) for pid, flag in pairs]
            return [(pid, not flag & 0x18) for pid, flag in pairs]
        except Exception:  # noqa: BLE001 (a read across a stage change)
            return None

    def table(self, ctx):
        """The game's score table actor as the list uses it: {state, picked, kept, row, first, wrow}; row, first and
        wrow (the bar's row, the first visible one, the row in the window) only while the list is open. {} when not
        readable."""
        out = {}
        try:
            t, f = self._table(ctx)
            if t is None:
                return out
            out['state'] = u32(ctx, t + f['state'])
            out['picked'], out['kept'] = struct.unpack('<II', ctx.read(t + f['picked'], 8))
            d = self._list(ctx, t, f)
            if d is not None:
                out['row'], out['first'], out['wrow'] = struct.unpack('<III', ctx.read(d + 0x10, 12))
        except Exception:  # noqa: BLE001
            pass
        return out

    def _actors(self, ctx):
        try:
            return self.b._menu_actors(ctx)
        except Exception:  # noqa: BLE001
            return {}

    def cursor(self, ctx, rp):
        """The row the bar is on: by the game's pointers, else the cursor of the list actor that appeared, or None."""
        row = self.table(ctx).get('row')
        if row is not None or rp.get('list_actor') is None:
            return row
        try:
            return struct.unpack('<I', ctx.read(rp['list_actor'] + self.b.layout.t.list_actor['cursor'], 4))[0] & 0xFFFF
        except Exception:  # noqa: BLE001
            return None

    def kept_id(self, ctx):
        """The player id the game keeps for the YES (the first CIRCLE's), or None: nothing kept, or not readable."""
        t = self.table(ctx)
        return t['kept'] if t.get('picked') == 1 else None

    # ---- steps -----------------------------------------------------------------------------------------------------
    def _before(self, ctx, snap, rp):
        rp['actors0'], rp['moves'], rp['waits'] = self._actors(ctx), 0, 0

    def _opened(self, ctx, snap, rp):
        t = self.table(ctx)
        if t.get('state') == OPENING and rp['waits'] < 20:
            rp['waits'] += 1
            rp['steps'][:0] = [('call', self._opened)]
            return
        now, before = self._actors(ctx), rp.pop('actors0', {})
        new = [a for a in now if a not in before]
        rp['list_actor'] = new[0] if len(new) == 1 else None
        self.b.event('player_list', name=rp.get('name'), pid=rp['pid'], rows=self.rows(ctx), table=t,
                     new_actors=[(hex(a), now[a]) for a in new][:4], lists=len(now), cursor=self.cursor(ctx, rp))
        self.b._shot_now = True
        self._move(ctx, snap, rp)

    @staticmethod
    def _same(snap, rp):
        """The ordered id still is the ordered player (an id is given again to the next one who joins)."""
        p = snap.psets.get(rp['pid']) if snap is not None else None
        return p is not None and (p.name or '').strip().lower() == (rp.get('name') or '').strip().lower()

    def _alone(self, ctx, rp):
        """The ordered player is the one row that can be chosen: then the presses can reach nobody else."""
        return [pid for pid, on in self.rows(ctx) or [] if on] == [rp['pid']]

    def _move(self, ctx, snap, rp):
        if not self._same(snap, rp):
            return self._abort(ctx, rp, 'the player of id %d is not %s any more' % (rp['pid'], rp.get('name')))
        rows = self.rows(ctx) or []
        row = next((i for i, (pid, on) in enumerate(rows) if pid == rp['pid'] and on), None)
        if row is None:
            return self._abort(ctx, rp, 'the player is not a row that can be chosen')
        rp['row'], rp['cursor'] = row, self.cursor(ctx, rp)
        if rp['cursor'] == row or (rp['cursor'] is None and self._alone(ctx, rp)):
            rp['steps'][:0] = [('circle', 2, 14), ('call', self._confirm)]
        elif rp['cursor'] is None:
            self._abort(ctx, rp, 'the bar cannot be read and several players are listed')
        elif rp['moves'] < 2 * len(rows):
            rp['moves'] += 1
            rp['steps'][:0] = [('down', 2, 6), ('call', self._move)]
        else:
            self._abort(ctx, rp, 'the bar did not reach row %d (it is on %s)' % (row, rp['cursor']))
        return None

    def _confirm(self, ctx, snap, rp):
        """The dialog is open ("Eject ... ?", on NO; LEFT = YES)."""
        if self._sure(ctx, snap, rp):
            rp['steps'][:0] = [('left', 2, 4), ('call', self._yes)]

    def _yes(self, ctx, snap, rp):
        """The last check and the YES in the same tick."""
        if self._sure(ctx, snap, rp):
            rp['confirmed_row'] = rp['row']
            self.b.event('player_list_yes', name=rp.get('name'), pid=rp['pid'], row=rp['row'], cursor=rp['cursor'],
                         kept_id=rp['kept_id'], moves=rp['moves'], table=self.table(ctx),
                         menu=self.b.pausemenu.brief(self.b.pausemenu.read(ctx)))
            self.b.taps.tap('circle', 2, 10)

    def _sure(self, ctx, snap, rp):
        """The game keeps the ordered player's id for the YES, and the id still is that player; else aborted."""
        why = None
        t = self.table(ctx)
        rp['kept_id'] = t.get('kept') if t.get('picked') == 1 else None
        if not self._same(snap, rp):
            why = 'at the confirmation id %d is not %s any more' % (rp['pid'], rp.get('name'))
        elif 'picked' in t:
            if t['picked'] != 1:
                why = 'at the confirmation the game keeps no player'
            elif t['kept'] != rp['pid']:
                why = 'at the confirmation the game keeps id %d, not %d' % (t['kept'], rp['pid'])
        elif not self._alone(ctx, rp):
            why = 'at the confirmation the kept player cannot be read and several players are listed'
        if why:
            self._abort(ctx, rp, why)
        return why is None

    def _abort(self, ctx, rp, why):
        del rp['steps'][:]
        rp['aborted'] = why
        self.b.event('player_list_abort', name=rp.get('name'), pid=rp['pid'], why=why, row=rp.get('row'),
                     cursor=rp.get('cursor'), moves=rp.get('moves'), table=self.table(ctx))
