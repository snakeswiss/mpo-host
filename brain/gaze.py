# SPDX-License-Identifier: GPL-2.0-or-later
"""Where the doll looks while it is not fighting: the third-person camera on the d-pad (the project's notes, "He looks round").

Until 23/12 no doll touched the camera: it followed the soldier by itself, and he saw what happened to be before it. On SaveMGO that evening 17 of 35 deaths by
a real player came from somebody the doll had never seen, 0.3 to 2 s after the first hit, though his running steps stand on the radar for everybody. A player
turns the camera to them while he runs somewhere else.

So: the camera goes to who has just shot at him, to an enemy lately seen, to steps on the radar within RING; else along the way ahead, and
over the shoulder now and then. It is a decision with what the doll knows (perception.py), nothing more: a noise is a sector and a ring.

The d-pad's turn: 0.5, 1.9, 3.5, 4.9, 6.1, 7.0, 7.8, 8.4 ... 10 degrees a tick at most, shown a tick after the press; let
go, it runs on for a second. So what counts is how far it goes in all when he lets go after n ticks (TOTAL). LEFT turns to the side the yaw grows to; the owner's save may have it the other way round, which is seen
at the first turn."""
import math

from .geometry import dist2d, wrap, yaw_of

RING = 21000.0               # steps farther off (the radar says only "beyond 20 m") do not draw the look
NEW = 60                     # ticks a noise or a man out of sight is worth a look
TOTAL = (0.0, 5.0, 14.0, 24.0, 33.0, 43.0, 52.0, 62.0, 71.0, 80.0, 88.0, 97.0, 105.0)       # degrees in all after 1, 2 ... ticks of a press; 9.6 a tick more beyond
OFF, ON = 5.0, 14.0          # degrees: he begins to turn beyond ON and is content within OFF
AHEAD = 7000.0               # the way he looks along
FREE = {'triangle', 'cross', 'square'}         # what else may be held: L, R, CIRCLE and SELECT use the d-pad or the camera for themselves
NOT_NOW = {'calib', 'equip', 'realcombat', 'test item', 'range', 'trap', 'grenade', 'down', 'roll', 'social', 'fight', 'ladder', 'team', 'menu', 'waiting', 'dead', 'wait', 'room',
           'spectate', 'blind'}


class Gaze:
    def __init__(self, brain):
        self.b = brain
        self.yaw = None                  # the camera at the last tick, degrees
        self.v = 0.0                     # how fast it turns, degrees a tick (+: the side the yaw grows to)
        self.sign, self.wrong = 1.0, 0   # LEFT = +; learned
        self.want = self.turning = None
        self.n = self.done = 0           # ticks of this press; degrees turned since it began
        self.learned = -999
        self.back_at, self.back_to, self.back_yaw = 0, 0, 0.0
        self.pressed = [0.0, 0.0, 0.0]

    def see(self, snap):
        """Every tick in play: how the camera moves, and whether LEFT turns it the way it should."""
        f = snap.cam_forward()
        y = None if f is None else math.degrees(yaw_of(*f))
        self.v = 0.0 if y is None or self.yaw is None else (y - self.yaw + 180.0) % 360.0 - 180.0
        self.yaw = y
        p = self.pressed
        self.done += self.v
        if p[0] and p[0] == p[1] == p[2] and abs(self.v) > 1.0 and self.b.ticks - self.learned > 20:
            self.wrong = self.wrong + 1 if self.v * p[0] < 0 else 0
            if self.wrong >= 6:
                self.sign, self.wrong, self.learned = -self.sign, 0, self.b.ticks
                self.turning, self.n = None, 0
                self.b.event('camera_reversed', sign=self.sign)

    def threat(self, me):
        """The one of the enemies out of sight he should look for: a contact, or None."""
        b, best = self.b, None
        if b.perc is None:
            return None
        for c in b.perc.contacts.values():
            age = b.ticks - c.tick
            if c.dead or c.seen or c.pos is None or age > NEW:
                continue
            d = dist2d(c.pos, me.pos)
            seen = c.seen_tick >= 0 and b.ticks - c.seen_tick <= NEW
            if d > RING and c.source != 'hit' and not seen:
                continue
            s = d + 200.0 * age - (30000.0 if c.source == 'hit' else 8000.0 if seen else 0.0)
            if best is None or s < best[0]:
                best = (s, c)
        return best and best[1]

    def expects(self, me, c):
        """He looks for somebody over there already: a noise, a shot or his own eyes told him within the last two seconds."""
        b, y = self.b, yaw_of(c.pos[0] - me.pos[0], c.pos[2] - me.pos[2])
        if 0 < c.first_seen - getattr(c, 'last_seen', -999) <= 40:
            return True
        return any(k is not c and not k.dead and k.pos is not None and b.ticks - k.tick <= 40 and dist2d(k.pos, me.pos) <= 27000.0
                   and abs(math.degrees(wrap(yaw_of(k.pos[0] - me.pos[0], k.pos[2] - me.pos[2]) - y))) <= 20.0 for k in b.perc.contacts.values())

    def ahead(self, me):
        """The direction of his way some metres on, degrees; None when he has none."""
        b, left, at = self.b, AHEAD, me.pos
        for q in (b.path or [])[b.wp:]:
            d = dist2d(q.p, at)
            if d >= left:
                k = left / d
                at = (at[0] + (q.p[0] - at[0]) * k, 0.0, at[2] + (q.p[2] - at[2]) * k)
                left = 0.0
                break
            left, at = left - d, q.p
        if dist2d(at, me.pos) < 1000.0:
            return None
        return math.degrees(yaw_of(at[0] - me.pos[0], at[2] - me.pos[2]))

    def where(self, me, sk):
        b = self.b
        c = self.threat(me)
        if c is not None:
            self.back_at = b.ticks + b.rng.randint(80, 200)
            p = c.seen_head if c.seen_tick >= 0 and b.ticks - c.seen_tick <= NEW and c.source == 'view' else c.pos
            return math.degrees(yaw_of(p[0] - me.pos[0], p[2] - me.pos[2]))
        y = self.ahead(me)
        if y is None:
            return None
        if b.ticks >= self.back_at:                  # over the shoulder, a second or so, every 4 to 12 s
            self.back_to = b.ticks + b.rng.randint(22, 32)
            self.back_at = self.back_to + b.rng.randint(80, 240)
            self.back_yaw = b.rng.choice((-1.0, 1.0)) * b.rng.uniform(110.0, 170.0)
        return y + self.back_yaw if b.ticks < self.back_to else y

    def dpad(self, snap, me, sk, held):
        """'left', 'right' or None for this tick."""
        b = self.b
        self.want = None
        if not sk.still or not b.moves_on or self.yaw is None or b.mode in NOT_NOW or b.fight is not None or me.fpv or me.locked or me.dead \
                or set(held) - FREE or b.taps.q or b.equip is not None:
            self.turning = None
            return self._press(0.0)
        self.want = self.where(me, sk)
        if self.want is None:
            self.turning = None
            return self._press(0.0)
        e = (self.want - self.yaw + 180.0) % 360.0 - 180.0
        side = 1.0 if e > 0 else -1.0
        if self.turning is None and abs(e) > ON and (abs(self.v) < 2.0 or self.v * side < 0):
            self.turning, self.n, self.done = side, 0, 0.0
        if self.turning is None:
            return self._press(0.0)
        if abs(e) < OFF or side != self.turning:
            self.turning = None
            return self._press(0.0)
        way = abs(e) + self.done * side                        # from where this press began to where he wants to look
        nxt = self.n + 1
        if way < (TOTAL[nxt] if nxt < len(TOTAL) else TOTAL[-1] + 9.6 * (nxt - len(TOTAL) + 1)) - 3.0:
            self.turning = None                                # let go: it runs on to about there
            return self._press(0.0)
        self.n = nxt
        return self._press(side)

    def _press(self, side):
        self.pressed = [side] + self.pressed[:2]
        return None if not side else 'left' if side * self.sign > 0 else 'right'
