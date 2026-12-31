# SPDX-License-Identifier: GPL-2.0-or-later
"""The team rules' TEAM SELECT on the map (AUTO, RED TEAM, BLUE TEAM, SPECTATOR), which waits for every player who has no
team yet (player set team 0xFF, own work not spawned), answered by what it shows; the audit of 21/12 (L3): the
bar was moved once in a life by a count, and the team got was not read.

Its actor G = the handle pair at P + 0x50, P the pause screen's actor (brain/pausemenu.py); G + 0x40: 0 closed, 1 opening,
2 open; G + 0x44 the id chosen; G + 0x48 its list actor (a pair), the rows' ids AUTO -1, RED 0, BLUE 1, SPECTATOR 0xFE;
buttons count once the list has the focus, a moment after state 2.
Not readable for 8 s: DOWNs counted from AUTO, where the bar stood in 25 of 25 menus."""
from .pausemenu import SKIP, handle, in_ram, u32

AUTO, RED, BLUE, SPECTATOR = 0xFFFFFFFF, 0, 1, 0xFE
WANT = {'auto': AUTO, 'red': RED, 'blue': BLUE}
MENU_OPEN = 2


class TeamMenu:
    PRESS_EVERY = 60               # CIRCLE again while the team stays unset
    BLIND_AFTER = 160

    def __init__(self, brain):
        self.b = brain
        self.active = None          # the menu being answered: {t, pref, downs, presses, read}
        self.press_t = -999
        self.open = None            # the menu open while a soldier is in play: {t, want, presses, moves, next}
        self.last = None            # the last of these (sides.py)

    def read(self, ctx):
        """{state, row, ids: [(id, flags)], chosen} or None when no such menu can be read here."""
        pm = self.b.pausemenu
        try:
            at = pm._screen(ctx)
            p = handle(ctx, at) if at else None
            g = handle(ctx, p + 0x50) if p else None
            w = handle(ctx, g + 0x48) if g else None
            if w is None:
                return None
            base, n = u32(ctx, w + 0x6C), u32(ctx, w + 0x68)
            lst = pm._element(ctx, w, 0) if in_ram(base) and 0 < n <= 64 else None
            if not lst or len(lst['rows']) < 3 or {i for i, _ in lst['rows']} - {AUTO, RED, BLUE, SPECTATOR}:
                return None
            return dict(state=u32(ctx, g + 0x40), row=lst['row'], ids=lst['rows'], chosen=u32(ctx, g + 0x44),
                        ready=lst['focus'])
        except Exception:  # noqa: BLE001 (a read across a stage change)
            return None

    def in_play(self, ctx, snap):
        """The same menu while the player has a team and a soldier: it opens after the pause menu's SUICIDE in a team rule and
        then takes the whole pad (TEST's room tcm_final3, TCM n16: both players who did it stood there for the
        rest of the round; AUTO is greyed in it, RED, BLUE and SPECTATOR are not). Answered with the ordered team, else the
        own one. Looked for once a second. True while it is open."""
        b, o = self.b, self.open
        if o is None and (b.ticks % 20 or snap.rule not in snap.team_rules or snap.team_of(snap.my_id) not in (0, 1)):
            return False
        m = self.read(ctx)
        if m is None or m['state'] != MENU_OPEN:
            if o is not None:
                b.event('team_menu_left', team=snap.team_of(snap.my_id), wanted=o['want'], presses=o['presses'],
                        secs=round((b.ticks - o['t']) / 20.0, 1))
            self.open = None
            return False
        ids = [i for i, _ in m['ids']]
        free = [i for i, f in m['ids'] if not f & (SKIP | 0x8)]
        if o is None:
            pref, own = WANT.get(b.team_pref, AUTO), snap.team_of(snap.my_id)
            if b.sides.want is not None:                     # (also when he changes by himself, to even the sides)
                pref = b.sides.want
            want = next((i for i in (pref, own, RED, BLUE) if i in free and i != SPECTATOR), None)
            o = self.open = self.last = dict(t=b.ticks, want=want, presses=0, moves=0, next=0)
            b.event('team_menu_in_play', rows=[(hex(i), hex(f)) for i, f in m['ids']], row=m['row'], own=own, choose=want,
                    mode=b.mode)
            b._shot_now = True
        if o['want'] is None or b.taps.q or not m['ready'] or b.ticks < o['next']:
            return True
        if m['row'] >= len(ids) or ids[m['row']] != o['want']:
            if o['moves'] < 12:
                o['moves'] += 1
                b.taps.tap('down', 2, 4)
            return True
        o['presses'] += 1
        o['next'] = b.ticks + 60
        b.taps.tap('circle', 2, 2)
        return True

    def step(self, ctx, snap):
        """True while the menu waits for this player (the pad is this procedure's)."""
        b = self.b
        if not (snap.ok and snap.room and snap.rule in snap.team_rules and snap.stage not in ('ntmenu2', '')):
            self.active = None
            return False
        team = snap.team_of(snap.my_id)
        if team in (0, 1):
            a, self.active = self.active, None
            if a and a['presses']:
                want = WANT.get(a['pref'], AUTO)
                b.event('team_got', team=team, wanted=a['pref'], as_wanted=want in (AUTO, team), read=a['read'],
                        presses=a['presses'])
            return False
        if snap.room.phase not in (1, 2):
            return False
        if b.taps.q:
            return True
        if self.active is None or self.active['pref'] != b.team_pref:
            # a new menu, or another team ordered while it is open
            moved = self.active['downs'] if self.active else 0
            self.active = dict(t=self.active['t'] if self.active else b.ticks, pref=b.team_pref, downs=moved, presses=0, moves=0, read=False)
        a = self.active
        want = WANT.get(a['pref'], AUTO)
        m = self.read(ctx)
        if m is not None:
            a['read'] = True
            if m['state'] != MENU_OPEN or not m['ready']:
                return True
            ids = [i for i, _ in m['ids']]
            if want not in ids or m['ids'][ids.index(want)][1] & (SKIP | 0x8):
                want = AUTO                              # this team cannot be chosen now: the game's choice
            if m['row'] >= len(ids) or ids[m['row']] != want and a['moves'] < 12:
                a['moves'] += 1
                b.taps.tap('down', 2, 4)
                return True
        elif a['read'] or b.ticks - a['t'] < self.BLIND_AFTER:
            return True                                  # not open yet, or answered and closing: nothing pressed blindly
        else:
            n = {AUTO: 0, RED: 1, BLUE: 2}[want]
            if a['downs'] % 4 != n:
                a['downs'] += 1
                b.taps.tap('down', 2, 4)
                return True
        if b.ticks - self.press_t < self.PRESS_EVERY:
            return True
        self.press_t = b.ticks
        a['presses'] += 1
        b.taps.tap('circle', 2, 2)
        b.event('team_menu', press='circle', choose=a['pref'], read=m is not None,
                row_id=ids[m['row']] if m and m['row'] < len(ids) else None)
        b._shot_now = True
        return True
