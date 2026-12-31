# SPDX-License-Identifier: GPL-2.0-or-later
"""The program's order to change sides (`order team red | blue | auto`), done as a player does it.

After joining no team menu comes any more: an ordinary death and a new map keep the side.
 The pause menu's SUICIDE in a team rule brings TEAM SELECT back 3 s later, RED, BLUE and SPECTATOR open, AUTO greyed;
 teammenu.in_play answers it with the ordered side, once an order, in the game's own time (menu 3 s after, the next life 14 to 15 s
after). The owner's yes: REQUIREMENTS A48.

One change a round is all the game gives: the second SUICIDE of a round brought no menu, only the death (3 of 3), the first of each round did (5 of 5).
 So a second order waits for the next round.

REAL COMBAT: refused so far. A SUICIDE costs the squad a soldier there, and neither the WHITE FLAG (189 raised in our rooms) nor a fulton ever brought the
team menu: after the flag he plays on, on his side, with the lost soldier back.
MPO_BRAIN_SIDE_RC=1, for test rooms on our own servers only: SUICIDE, the other side, then the WHITE FLAG at once, which is to bring the soldier given up
back; he came back 11 of 12 times in the squad the game keeps;
 not when the change ended the round before the flag was up. So it stays off. Only with two soldiers left, the flag allowed, over a minute to play, and never with a unique character in play.

By himself (`even`, 23/12, the owner: "it was played with an odd number in TDM"): when his side has two players or more over the other for EVEN_FOR
ticks, the doll of the bigger side with the lowest number changes, in Virtual Combat only and when his owner left his team on AUTO. One doll at a
time: the others see the sides change and stay.

Events: `order` (note), `order_refused`, `side_changed` (from, to, secs, tries; Real Combat: soldiers before and after), `side_not_changed` (why)."""
import math
import os

SIDES = {'red': 0, 'blue': 1}
QUIET = 60                              # ticks without an enemy in sight or a noise near
NEAR = 25000.0
HURRY = 400                             # after so many he does it in a fight too (PANEL match14 run2: 200 s without a quiet moment on n02kai)
RESULT = 700                            # so long after the SUICIDE the side is looked at (menu 3 s, in play again 15 s)
TRIES = 1                               # once an order
FRESH = 60                              # ticks in play before the SUICIDE: pressed at the respawn it did nothing (bc_siderc)
LAST = 25                               # seconds: with less of the round left he waits for the next one
REFUSED = 'REAL COMBAT: the game changes sides only by a death, which costs a soldier'
RC_SECS = 60                            # Real Combat: so much of the round left at least
NO_MENU = 240                           # ticks after the SUICIDE: no team menu came, the flag all the same
BACK = 100                              # ticks after the flag's end the squad is counted
# the games' unique characters by their names in play (tools/units/characters.py; ours carry a tag in front)
CHARACTERS = ('SNAKE', 'EVA', 'PARA-MEDIC', 'PARAMEDIC', 'OCELOT', 'ZERO', 'RAIKOV', 'GENE', 'NULL', 'PYTHON', 'URSULA', 'ELISA', 'TELIKO', 'VENUS',
              'CUNNINGHAM', 'SIGINT', 'SOKOLOV', 'CAMPBELL', 'JONATHAN', 'GA-KO', 'GAKO', 'RAIDEN', 'JOHNNY')


EVEN_FOR = 160                          # ticks (8 s) the sides must stand two apart: a player who comes in or leaves is not answered at once
EVEN_AGAIN = 1200                       # and a minute between two changes of his own


class Sides:
    def __init__(self, brain):
        self.b = brain
        self.want = None                # the side ordered and not reached yet
        self.t0, self.own, self.tries, self.sent, self.sent_round = 0, None, 0, None, 0
        self.rc_on = os.environ.get('MPO_BRAIN_SIDE_RC') == '1'
        self.rc = None                  # Real Combat: {left, soldier, c37, flag} from the SUICIDE on
        self.round, self.changed = 0, None      # rounds seen; the one in which the team menu was used
        self.seen = (-999, 0, 0)        # the last tick here: (tick, phase, seconds left)
        self.up = 0                     # in play since this tick
        self.odd_t = None               # since when his side has two more than the other
        self.even_next = 0
        self.due = 0                    # the round began at this tick

    def order(self, arg):
        """Taken from the command file."""
        b, snap = self.b, self.b.snap
        b.team_pref, self.want = arg, None
        room = snap.room if snap is not None and snap.ok else None
        own = snap.team_of(snap.my_id) if room is not None and snap.rule in snap.team_rules else None
        want = SIDES.get(arg)
        if want is None or own not in (0, 1):
            return b.event('order', order='team', arg=arg, note='at the next team menu')
        if own == want:
            return b.event('order', order='team', arg=arg, note='on that side already')
        if room.real_combat and not self.rc_on:
            return b.event('order_refused', order='team', arg=arg, why=REFUSED)
        self.want, self.t0, self.own, self.tries, self.sent = want, b.ticks, own, 0, None
        b.event('order', order='team', arg=arg, note='changes sides in the next round' if self.changed == self.round else
                'changes sides at the next quiet moment')

    def even(self, snap):
        """The sides stand two apart or more: the doll to change is he -> the change begins as an order does."""
        b, room = self.b, snap.room
        own = snap.team_of(snap.my_id)
        if self.want is not None or b.host or b.team_pref != 'auto' or room is None or room.phase != 2 or room.real_combat or own not in (0, 1) \
                or snap.rule not in snap.team_rules or b.ticks < self.even_next or self.changed == self.round:
            self.odd_t = None
            return
        here = b._playing(snap)
        mine = [p for p in here if p.team == own]
        dolls = [p.id for p in mine if p.id == snap.my_id or not b._is_real(p.name)]
        if 2 * len(mine) - len(here) < 2 or min(dolls, default=None) != snap.my_id:
            self.odd_t = None
            return
        if self.odd_t is None:
            self.odd_t = b.ticks
        if b.ticks - self.odd_t < EVEN_FOR:
            return
        self.want, self.t0, self.own, self.tries, self.sent = 1 - own, b.ticks, own, 0, None
        self.odd_t, self.even_next = None, b.ticks + EVEN_AGAIN
        b.event('evens_the_sides', mine=len(mine), theirs=len(here) - len(mine), to=self.want)

    def _end(self, kind, **kw):
        self.want = None
        self.b.event(kind, **kw)
        self.b._shot_now = True

    def _quiet(self, snap, me):
        b = self.b
        if b.cap_state == 'carry':
            return False
        if b.ticks - max(self.t0, self.due) > HURRY:
            return True
        if b.fight is not None or b.ticks - b.hit_tick < QUIET:
            return False
        return not any(c.pos is not None and not c.dead and b.ticks - c.tick < QUIET and math.dist(c.pos, me.pos) < NEAR
                       for c in (b.perc.contacts.values() if b.perc else ()))

    def _rc_why(self, ctx, snap):
        """Real Combat: what forbids the change now, or None."""
        b, ps = self.b, snap.psets.get(snap.my_id)
        name = (getattr(ps, 'soldier', '') or '').upper()
        left = b._soldiers_left(ctx) if ctx is not None else None
        if not snap.white_flag_allowed:
            return 'REAL COMBAT without the white flag'
        if left is None or left < 2:
            return 'REAL COMBAT: fewer than two soldiers left'
        if not name or set(name.split()) & set(CHARACTERS):
            return 'REAL COMBAT: a unique character is in play'
        if snap.room.secs_left <= RC_SECS:
            return 'late'                                   # not refused: the next round
        self.rc = dict(left=left, soldier=name, flag=None, c37=b._c37(snap), t=b.ticks)
        return None

    def waits(self):
        """Real Combat: the SUICIDE is done and the team menu not over: no white flag for another reason before it."""
        return self.rc is not None and self.rc['flag'] is None

    def flag_due(self, snap):
        """Real Combat, after the SUICIDE: why the white flag goes up now, or None (mpo_brain._real_combat)."""
        r, b = self.rc, self.b
        if r is None or r['flag'] is not None or b.teammenu.open is not None or snap.room is None or snap.room.phase != 2:
            return None
        if snap.team_of(snap.my_id) == self.want or self.changed == self.round:
            why = 'after the change of side'
        elif b.ticks - r['t'] >= NO_MENU:
            why = 'the change of side did not come'
        else:
            return None
        r['flag'] = b.ticks
        return why

    def _rc_end(self, ctx, snap, own, names):
        """Real Combat: the flag is up; the squad counted again, then the result."""
        r, b = self.rc, self.b
        if r['flag'] is None and b.ticks - r['t'] < 900 or b.flag is not None or r['flag'] is not None and b.ticks - r['flag'] < BACK:
            return
        left, c37 = b._soldiers_left(ctx) if ctx is not None else None, b._c37(snap)
        kw = dict(soldiers_before=r['left'], soldiers_after=left, soldier=r['soldier'], flags=(c37 & 0xFF) - (r['c37'] & 0xFF), secs=round((b.ticks - self.t0) / 20.0, 1))
        self.rc = None
        if own == self.want:
            return self._end('side_changed', to=names[own], tries=self.tries, **dict(kw, **{'from': names[self.own]}))
        return self._end('side_not_changed', want=names[self.want], team=own, why='the team menu did not open' if b.teammenu.last is None or
                         b.teammenu.last['t'] < self.sent else 'the game kept the old side', tries=self.tries, **kw)

    def tick(self, snap, me, ctx=None):
        """Every tick in play, before the fight and the ways."""
        b, ph = self.b, snap.room.phase if snap.room is not None else 0
        secs = snap.room.secs_left if ph == 2 else 0
        t, ph0, secs0 = self.seen
        if ph == 2 and (ph0 != 2 or secs > secs0 + 20):
            self.round += 1
            self.due = b.ticks                              # an order that waited for this round: from here on
        if b.ticks - t > 5 or me.dead:
            self.up = b.ticks                               # (not asked while he is dead)
        self.seen = (b.ticks, ph, secs)
        o = b.teammenu.last
        if self.sent is not None and o is not None and o['t'] >= self.sent and self.changed != self.sent_round:
            self.changed = self.sent_round
        self.even(snap)
        if self.want is None:
            return
        if snap.room is None or snap.rule not in snap.team_rules or snap.room.phase != 2 and self.rc is not None:
            return                                          # a map without teams: later
        own = snap.team_of(snap.my_id)
        names = {v: k for k, v in SIDES.items()}
        if self.rc is not None:
            return self._rc_end(ctx, snap, own, names)
        if own == self.want:
            return self._end('side_changed', to=names[own], secs=round((b.ticks - self.t0) / 20.0, 1), tries=self.tries, **{'from': names[self.own]})
        if snap.room.phase != 2:
            return                                          # between rounds: later
        if snap.room.real_combat and not self.rc_on:
            return self._end('order_refused', order='team', arg=names[self.want], why=REFUSED)
        if self.sent is not None and b.ticks - self.sent < RESULT or me.dead or me.down or b.room_proc is not None or own not in (0, 1):
            return
        if self.tries >= TRIES:
            o = b.teammenu.last
            why = 'the team menu did not open' if o is None or o['t'] < self.sent else \
                'the game did not offer that side' if o['want'] != self.want else 'the game kept the old side'
            return self._end('side_not_changed', want=names[self.want], team=own, why=why, tries=self.tries)
        if self.changed == self.round or b.ticks - self.up < FRESH or 0 < snap.room.secs_left < LAST or not self._quiet(snap, me):
            return
        if snap.room.real_combat:
            why = self._rc_why(ctx, snap)
            if why == 'late':
                return
            if why:
                return self._end('order_refused', order='team', arg=names[self.want], why=why)
        self.tries, self.sent, self.sent_round = self.tries + 1, b.ticks, self.round
        b.fight, b.path = None, []
        b.look.reset()
        b.taps.clear()
        pm, how = b.pausemenu, 'pause menu SUICIDE by its id, YES read'
        b.room_proc = {'kind': 'suicide', 'try': 1, 'how': how, 't': b.ticks, 'steps': pm.open() + pm.goto('SUICIDE') + pm.choose() + pm.yes()}
        b.event('suicide_start', why='changes sides: %s ordered' % names[self.want], pos=[int(v) for v in me.pos], how=how)
        b._shot_now = True
