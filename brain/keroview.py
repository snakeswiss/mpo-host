# SPDX-License-Identifier: GPL-2.0-or-later
"""What the doll knows of the Kerotan's place: the capture rules' plans (brain/capture.py) use this, never
the place read from the game.

What a player's screen gives:
- who has it, when it is dropped or placed: the name at the top (CAPTURE MISSION) and the lines of the feed (taken 0x05,
  dropped 0x07, placed 0x0C);
- a frog mark on the radar ring: the DIRECTION to it, at any range, through walls, never the distance nor the height;
- the countdowns: while a team's seconds run it lies on that team's X; the big one while the carrier stands in an area
  (CAPTURE MISSION+), whose 12 places the map shows;
- the place itself only when the doll sees it (its field, a clear line, its level's sight), carries it, or a teammate on
  the team radar carries it; or by the rules: at its own place when a round starts, and again 90 s after it was last
  carried.
In between it works the place out as a player does: the last place it knew, how long ago, the way to the enemy's X, and
the directions seen from where it stood (two of them from two places cross). Not read yet, so taken as not shown: the mark
when the host switches the SURROUND INDICATOR off, and on MPO classic."""
import math

from . import nav as N
from .geometry import wrap

BEARING_STEP = math.radians(5.0)    # how well a mark on the ring is read
RUN = 3900.0                        # units a second
HOME_AFTER = 1800                   # ticks after it was last carried: back at its own place
SURE = 2500.0                       # an error under this: the doll goes straight to it
STOREY = 1500.0                     # places farther apart in height are on different floors
CARRIED_FOR = 500                   # ticks a floor stays ruled out while somebody carries it (he may come back)


def d2(a, b):
    return math.hypot(a[0] - b[0], a[2] - b[2])


def yaw(a, b):
    return math.atan2(b[0] - a[0], b[2] - a[2])


class KeroView:
    def __init__(self, brain):
        self.b = brain
        self.reset(None)

    def reset(self, home):
        if home != getattr(self, 'home', None):
            self.ways = {}                                  # 1 m squares: does a way lead there from its own place
            self.floors = None
        self.home = home
        self.at, self.err, self.how = home, 0.0, 'start'    # the place, how far off it may be, where that comes from
        self.t = 0                                          # when the place was last known for sure
        self.sure_at, self.sure_err = home, 0.0
        self.obs = []                                       # [(own place, direction, tick)]
        self.state, self.car = 'free', None
        self.since = 0                                      # tick of the last change on the screen
        self.way = None                                     # the enemy carrier's way: [(place, units from the start)]
        self.last_carried = None
        self.saved_old = None
        self.empty, self.none_n = [], 0                     # places worked out where the doll saw nothing

    # ---------------------------------------------------------------- the screen's news
    def news(self, kt, tick):
        """Every tick, dead or alive: taken, dropped, placed, by whom."""
        st = {'carried': 'carried', 'placed': 'placed'}.get(kt.state, 'free')
        car = kt.carrier_id if st == 'carried' else None
        if (st, car) == (self.state, self.car):
            return
        if self.state == 'carried':
            self.last_carried = tick
        self.state, self.car, self.since = st, car, tick
        if self.how == 'worked out' and self.at is not None and self.obs and self._off(self.at) < 1.5:
            self.sure_at, self.t, self.sure_err = self.at, tick, min(self.err, 20000.0)     # it changed hands about where he took it to be
        self.obs, self.way, self.saved_old, self.none_n = self.obs[-2:], None, None, 0
        # what he found out about the floors stays true for a while
        self.empty = [(e, r, min(until, tick + CARRIED_FOR)) for e, r, until in self.empty if until > tick]
        if st == 'placed' and kt.placed_on is not None:
            self._know((kt.goal_a, kt.goal_b)[kt.placed_on], tick, 'countdown')

    def _know(self, p, tick, how):
        self.at, self.err, self.how, self.t, self.sure_at = tuple(p), 0.0, how, tick, tuple(p)
        self.empty, self.sure_err = [], 0.0

    @property
    def sure(self):
        return self.at is not None and self.err < SURE

    # ---------------------------------------------------------------- where it is, once a tick while alive
    def update(self, snap, me, kt, sk):
        b, tick = self.b, self.b.ticks
        if self.home is None:
            return None
        if self.state == 'placed':
            return self.at
        if self.state == 'carried' and self.car == snap.my_id:
            self._know(me.feet, tick, 'own')
            return self.at
        if self.state == 'carried' and b.perc and self.car in b.perc.allies:
            p = b.perc.allies[self.car]
            self._know((p[0], p[1] - 1030.0, p[2]), tick, 'team radar')
            return self.at
        if self.last_carried is None and self.state == 'free':
            self._know(self.home, tick, 'start')
            return self.at
        if self._sees(snap, me, kt, sk):
            return self.at
        if self.state == 'free' and tick - self.last_carried >= HOME_AFTER:
            self._know(self.home, tick, '90 s')
            return self.at
        self._nothing_there(snap, me, sk)
        if tick % 5 == 0:
            self._bearing(snap, me, kt, tick)
        if tick % 10 == 0:
            self._work_out(snap, me, kt, tick)
        return self.at

    @property
    def waits(self):
        """Nobody knows where it lies; it comes back to its own place 90 s after it was dropped: he waits there."""
        return self.state == 'free' and self.how == 'worked out' and self.last_carried is not None and d2(self.at, self.home) < 1500

    def _is_empty(self, p):
        now = self.b.ticks
        return any(d2(p, e) < r and abs(p[1] - e[1]) < 2000 and now < until for e, r, until in self.empty)

    def _storeys(self):
        """The map's floor heights, from the places of its rules and the cover on its mesh."""
        if self.floors is None:
            nav = self.b.nav
            ys = sorted([p[5] for p in getattr(nav, 'points', None) or [] if len(p) > 6] + [c[1] for c in getattr(nav, 'cover', None) or []])
            self.floors = []
            for y in ys:
                if not self.floors or y - self.floors[-1] >= STOREY:
                    self.floors.append(y)
        return self.floors

    def _nothing_there(self, snap, me, sk):
        """He is at the place he had worked out, or looks at it from near by, and it is not there: that guess goes (n13: it lay in the
        void with its last carrier, and he tried to take it from a place nobody had seen it at for 60 s)."""
        b, at = self.b, self.at
        if self.how != 'worked out' or me.dead or self.state == 'free' and d2(at, self.home) < 1500 or abs(me.feet[1] - at[1]) > 1500:
            self.none_n = 0
            return
        d = d2(me.pos, at)
        on = d < 1200
        if not on:
            q = (at[0], at[1] + 200.0, at[2])
            on = d < 4000 and bool(b.perc) and b.perc.in_view(snap, me, q, min(sk.field, 30.75)) and b.nav.clear_many([(b.perc.eye(me), q)], N.SIGHT)[0]
        self.none_n = self.none_n + 1 if on else 0
        if self.none_n >= (30 if d < 1200 else 10):
            self.none_n = 0
            self.empty = (self.empty + [(tuple(at), 2500.0 if d < 1200 else 1500.0, b.ticks + CARRIED_FOR if self.state == 'carried' else 1 << 30)])[-12:]
            b.event('kero_not_there', at=[int(v) for v in at], dist=int(d), places=len(self.empty))

    def _sees(self, snap, me, kt, sk):
        """In its field with a clear line: the thing itself, or the player who carries it."""
        b = self.b
        if not b.perc or me.dead:
            return False
        if self.state == 'carried':
            c = b.perc.contacts.get(self.car)
            if c is not None and c.seen and c.pos is not None:
                self._know((c.pos[0], c.pos[1] - 1030.0, c.pos[2]), b.ticks, 'seen')
                return True
        p = kt.raw or kt.pos
        if p is None:
            return False
        q = (p[0], p[1] + 200.0, p[2])
        if math.dist(me.pos, q) > min(sk.sees, 60000.0) or not b.perc.in_view(snap, me, q, min(sk.field, 30.75)):
            return False
        if not b.nav.clear_many([(b.perc.eye(me), q)], N.SIGHT)[0]:
            return False
        self._know(kt.pos, b.ticks, 'seen')
        return True

    def ring(self, snap):
        """The radar ring shows its mark (MPO+, the host's SURROUND INDICATOR on)."""
        return bool(snap.room is not None and snap.room.surround_indicator and not (snap.t and snap.t.classic))

    def _bearing(self, snap, me, kt, tick):
        p = kt.raw or kt.pos
        if p is None or not self.ring(snap):
            return
        a = round(yaw(me.pos, p) / BEARING_STEP) * BEARING_STEP
        self.obs.append((tuple(me.pos), a, tick))
        # it lies still: every direction since counts; carried: only the last second's
        self.obs = self.obs[-(24 if self.state == 'free' else 4):]

    def _off(self, p):
        """Mean square of how far p is off the directions seen, in steps of 5 degrees."""
        if not self.obs:
            return 0.0
        return sum(min(9.0, (wrap(yaw(o, p) - a) / BEARING_STEP) ** 2) for o, a, _ in self.obs) / len(self.obs)

    def _work_out(self, snap, me, kt, tick):
        """The likeliest place: near where it was last known, as far as a run may have taken it since, on the directions
        seen; for a team's carrier rather on the way to his X; in an area while the countdown runs."""
        base = self.sure_at or self.home
        moved = max(0, (tick if self.state == 'carried' else self.since) - self.t) / 20.0
        gone = RUN * min(moved, 20.0)
        reach = 1500.0 + gone + self.sure_err
        cand = [(self.at, 0.0), (base, 0.0)]
        if self.state == 'carried':
            if kt.rule == 2 and self._counting(kt):
                cand = [(g, 0.0) for g in kt.goals_cm] or cand
            for p, s in self._way(kt, snap, base):
                cand.append((p, -1.0 + 0.5 * (abs(s - RUN * moved) / (3000.0 + 0.3 * RUN * moved)) ** 2))
        elif d2(base, self.home) > 3000 and tick - self.last_carried > HOME_AFTER - 100:
            cand.append((self.home, 0.0))
        if self.obs and not (self.state == 'carried' and kt.rule == 2 and self.in_area):
            o, a, _ = self.obs[-1]
            r = 1500.0
            while r < 80000.0:
                cand.append(((o[0] + r * math.sin(a), self.at[1], o[2] + r * math.cos(a)), 0.3))
                r += 1500.0 if r < 15000 else 3500.0

            # the mark shows no height: the same place on the other floors, once his own has nothing there
            if self.empty:
                near = [c for c in cand if self._is_empty(c[0])]
                cand += [((p[0], y, p[2]), s + 0.2) for p, s in near for y in self._storeys() if abs(y - p[1]) > STOREY]     # (the lowest first)

        def cost(c):
            d = d2(c[0], base)
            return self._off(c[0]) + (d / reach) ** 2 * (4.0 if d > reach else 0.5) + c[1]
        if self.empty:
            cand = [c for c in cand if not self._is_empty(c[0])]
        cand.sort(key=cost)
        # the likeliest place that is one: where nobody can take it, it is not
        p = next((q for q in (self._spot(c[0]) for c in cand) if q is not None and not self._is_empty(q)), None) or \
            (self.home if self.empty else self._floor(base))
        # how far off it may be: the run since it was known, cut by directions from two places well apart
        err = reach
        if self.obs and self.state == 'free':
            spread = max(abs(wrap(a - self.obs[0][1])) for _, a, _ in self.obs)
            err = min(err, 700.0 + 0.09 * d2(p, me.pos) / max(0.05, math.sin(min(spread, 1.5))))
        elif self.state == 'carried' and self.in_area and self.obs:
            err = 1500.0
        self.at, self.err, self.how = p, err, 'worked out'

    in_area = False

    def _counting(self, kt):
        """The big countdown: the carrier stands in an area (his time left goes down)."""
        s, old = kt.saved, self.saved_old
        self.saved_old = s
        self.in_area = bool(s and old and self.car is not None and self.car < len(s) and s[self.car] < old[self.car])
        return self.in_area

    def _way(self, kt, snap, base):
        """The enemy carrier's way to his X from where it was last known, a place every 3 m."""
        if kt.rule != 3 or not kt.goal_a or not kt.goal_b:
            return []
        if self.way is None:
            g = kt.goal_a if snap.team_of(self.car) == 0 else kt.goal_b
            w, _ = self.b.nav.path(base, g)
            pts, s = [], 0.0
            for a, c in zip(w or [], (w or [])[1:]):
                d = d2(a.p, c.p)
                n = max(1, int(d // 3000))
                for i in range(n):
                    f = i / n
                    pts.append((tuple(a.p[k] + (c.p[k] - a.p[k]) * f for k in range(3)), s + d * f))
                s += d
            pts.append((tuple(g), s))
            self.way = pts
        return self.way

    def _floor(self, p):
        """On the mesh, at the height the doll finds there (the ring shows none): near the last height first. Only where a player
        can go from the Kerotan's own place: bc2 had 15 goals on crates' tops and in closed corners, no path to any."""
        s = self.b.snap
        first = None
        main = self._near(self.home)[1]
        ys = (p[1], s.me.feet[1] if s is not None and s.me else p[1], self.home[1])
        for y in ys:
            q, part = self._near((p[0], y, p[2]))
            if q is None or d2(q, p) >= 2000:
                continue
            if part is None or main is None or part == main:
                return q
            first = first or q
        if main is None:
            return first or tuple(p)
        # beside the mesh, or on a part of it nobody walks to (m40: 10 goals off the mesh): the nearest place round about
        for y in ys:
            for r in (1000.0, 2000.0, 3500.0):
                around = [self._near((p[0] + r * math.sin(k * math.pi / 4), y, p[2] + r * math.cos(k * math.pi / 4))) for k in range(8)]
                around = [c for c, n in around if c is not None and n == main and d2(c, p) < 5000]
                if around:
                    return min(around, key=lambda c: d2(c, p))
        return first or tuple(p)

    def _spot(self, p):
        """The place on the mesh within 2 m of p that a way from the Kerotan's own place leads to (at one of the three heights), or None."""
        s, main = self.b.snap, self._near(self.home)[1]
        for y in (p[1], s.me.feet[1] if s is not None and s.me else p[1], self.home[1]):
            q, part = self._near((p[0], y, p[2]))
            if q is None or d2(q, p) >= 2000 or None not in (part, main) and part != main:
                continue
            k = tuple(int(v // 1000) for v in q)
            if k not in self.ways:
                self.ways[k] = bool(self.b.nav.path(self.home, q)[0])
            if self.ways[k]:
                return q
        return None

    def _near(self, p):
        """(the mesh point nearest to p, the connected part of the mesh it belongs to); None: not known."""
        try:
            r = self.b.nav.near(p)
        except Exception:  # noqa: BLE001
            return None, None
        if r[0] is None:
            return None, None
        return tuple(float(v) for v in r[0]), r[2] if len(r) > 2 else None
