# SPDX-License-Identifier: GPL-2.0-or-later
"""Shot at by somebody he does not see: he answers (the project's notes, "Hit from behind").

Until 23/12 he ran for the nearest cover, his back to the shooter. In the first evening on SaveMGO with several real players 17 of the 35 deaths by them went like
that: 0.3 to 2 s after the first hit, without one round of his own. A player whips round: the body turns to the stick at once whatever the camera shows,
 L takes whoever stands in its cone within 16 m, and first person
begins on that man (moves.py), or, farther off, where the body looks.

What he knows of the shooter is what the radar shows of the shot (perception.py): a sector of 9 degrees and a ring of 5 m. With the radar off, or a
silenced shot too far away, there is nothing to turn to, and he runs for cover as before.

    turn   the stick that way until the body is within L's cone (the run itself is his dodge)
    lock   L, for up to four ticks, when the shooter may be within its reach
    look   R: first person; the view goes on to the side the shots come from, until he sees him: the fight begins there, at the aim
Hit again and still nobody to see, or little LIFE left: cover."""
import math

from .geometry import dist2d, wrap, yaw_of

KNOWN = 12                   # ticks around a hit in which the radar's word on the shot belongs to it
CONE = 38.0                  # degrees: the body this near to the direction is inside L's cone (45) wherever the man stands in his sector
TURN_MOST, LOCK_MOST, LOOK_MOST = 7, 4, 22
LOCK_REACH = 13000.0         # the middle of the ring 10 to 15 m: beyond it L has nobody
LOW = 0.2                    # with less LIFE he does not stay to look


class Answer:
    def __init__(self, brain):
        self.b = brain
        self.on = None           # {'t', 'phase', 'pt', 'c'} while he answers
        self.done = -1           # the last hit that was dealt with

    def _from(self):
        """The contact the last hit came from, by the radar; None: not known."""
        b, best = self.b, None
        for c in b.perc.contacts.values():
            if c.source == 'hit' and not c.seen and not c.dead and c.pos is not None and b.hit_tick - KNOWN <= c.tick and b.ticks - c.tick <= 40 \
                    and (best is None or c.tick > best.tick):
                best = c
        return best

    def due(self, me, sk):
        """A hit from somebody unseen, a reaction's time ago (a tick less than to something seen: he feels it)."""
        b = self.b
        h = b.hit_tick
        if h < 0 or h == self.done or not sk.still or not b.moves_on or self.on is not None or b.weapon[0] in b.no_gun_ids or b._loading() \
                or not b.weapon[1] or b.cap_state == 'carry' or me.stance != 'stand' or me.down or not max(2, sk.react - 1) <= b.ticks - h <= 30:
            return None
        if me.life < LOW * (me.life_max or 1) or b.rng.random() > max(0.35, sk.decide):
            self.done = h
            return None
        return self._from()

    def _go(self, phase):
        self.on['phase'], self.on['pt'] = phase, self.b.ticks

    def end(self, why):
        b = self.b
        if self.on is not None:
            b.event('answer_end', why=why, secs=round((b.ticks - self.on['t']) / 20.0, 2), phase=self.on['phase'])
        self.on = None

    def step(self, snap, me, sk):
        """(buttons, stick) while he answers, else None."""
        b = self.b
        if self.on is None:
            c = self.due(me, sk)
            if c is None:
                return None
            self.done = b.hit_tick
            self.on = dict(t=b.ticks, phase='turn', pt=b.ticks, c=c)
            b.look.reset()
            b.event('answers', dist=int(dist2d(c.pos, me.pos)), off=int(self._off(me, c)), life=me.life, late=b.ticks - b.hit_tick)
        o = self.on
        if b.fight is not None or me.dead or me.down or me.stance != 'stand' and o['phase'] == 'turn':
            return self.end('fight' if b.fight is not None else 'down')
        c = self._from() or o['c']                 # (every new shot tells the side again)
        o['c'] = c
        if c.pos is None:
            return self.end('nothing')
        age, off = b.ticks - o['pt'], self._off(me, c)
        if o['phase'] == 'turn':
            if off > CONE and age < TURN_MOST:
                return b._move_dir(snap, me, (c.pos[0] - me.pos[0], c.pos[2] - me.pos[2]), set())
            self._go('lock' if dist2d(c.pos, me.pos) <= LOCK_REACH and b._lock_range() else 'look')
            age = 0
        if o['phase'] == 'lock':
            if not me.locked and age < LOCK_MOST:
                return {'ltrigger'}, (0.0, 0.0)
            self._go('look')
            age = 0
        if age >= LOOK_MOST or age > 8 and not me.fpv:
            self.end('nobody')
            return None
        if b.hit_tick > o['t'] + 4 and age > 12:   # still hit, and still nobody to see
            self.end('hit again')
            return None
        held = {'rtrigger'}
        if not me.fpv:
            if me.locked or age == 0:
                held.add('ltrigger')
            return held, (0.0, 0.0)
        if me.locked and age < 3:
            return held, (0.0, 0.0)                # the view is on the man L has
        y = yaw_of(c.pos[0] - me.pos[0], c.pos[2] - me.pos[2])
        sx, sy, _, _ = b.look.step(me.facing, y, 0.0, min(1274.0, sk.turn / 360.0 * 65536.0), fine=700.0)
        return held, (sx, sy)

    @staticmethod
    def _off(me, c):
        return abs(math.degrees(wrap(me.yaw() - yaw_of(c.pos[0] - me.pos[0], c.pos[2] - me.pos[2]))))
