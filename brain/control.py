# SPDX-License-Identifier: GPL-2.0-or-later
"""The hands: from what the brain wants (a world direction to move in, a place to look at in first person, buttons to
tap or hold) to the pad of the next tick. Pad only (CONTRACT): buttons and the left stick.

Facts used:
- a press counts when the button is down at a pad read and was up at the read before; hold 2 ticks, release 2 ticks;

- the stick moves the player relative to the camera; dead zone |v| <= 64 of 128, 0.7 .. 1.0 runs; a one-tick push only
  turns the player;
- first person: the stick turns the look by VIEW below; R held and L up: with L still held it turns four times slower (0.5 to 0.8 degrees a tick),
   so L goes up as soon as first person is on.
Signs the brain does not take on trust (each axis is learned from what the game does with its own presses):
the stick's world mapping (camera forward / right, mirrored or not) and the first person look's yaw and pitch signs.
"""
import math

from .geometry import wrap, yaw_of, TURN


class StickMap:
    """World direction -> left stick, camera relative, with the handedness and an angle offset learned online from the
    player's own motion while the stick was held still (an earlier bot of the project does the same by two pushes)."""

    def __init__(self):
        self.hand = 1.0
        self.offset = 0.0
        self.samples = {1.0: [0.0, 0.0, 0], -1.0: [0.0, 0.0, 0]}   # sum cos, sum sin, n of (observed - predicted)
        self.last_cmd = None        # (stick x, y, forward, tick)
        self.held_ticks = 0

    @staticmethod
    def _basis(fwd):
        fx, fz = fwd
        return (fx, fz), (-fz, fx)

    def stick_for(self, world_dir, fwd, mag=1.0):
        """world_dir: (dx, dz) unit; fwd: camera forward (x, z) unit."""
        f, r = self._basis(fwd)
        a = math.atan2(world_dir[0], world_dir[1]) - self.offset
        d = (math.sin(a), math.cos(a))
        sy = d[0] * f[0] + d[1] * f[1]
        sx = (d[0] * r[0] + d[1] * r[1]) * self.hand
        n = math.hypot(sx, sy) or 1.0
        return sx / n * mag, sy / n * mag

    def predicted_world(self, sx, sy, fwd, hand):
        f, r = self._basis(fwd)
        rx = sx * hand
        return (f[0] * sy + r[0] * rx, f[1] * sy + r[1] * rx)

    def reset(self):
        self.samples = {1.0: [0.0, 0.0, 0], -1.0: [0.0, 0.0, 0]}
        self.offset = 0.0

    def observe(self, stick, fwd, moved, step_len):
        """stick (x, y) held since >= 3 ticks, fwd the camera, moved = (dx, dz) of the last tick. A run is about 195
        units a tick: shorter steps (walls, turning) and longer ones (spawn, teleport) teach nothing."""
        if fwd is None or step_len < 80.0 or step_len > 320.0 or math.hypot(*stick) < 0.7:
            return
        obs = math.atan2(moved[0], moved[1])
        for hand in (1.0, -1.0):
            pw = self.predicted_world(stick[0], stick[1], fwd, hand)
            e = wrap(obs - math.atan2(pw[0], pw[1]))
            s = self.samples[hand]
            s[0] = s[0] * 0.97 + math.cos(e)
            s[1] = s[1] * 0.97 + math.sin(e)
            s[2] += 1
        r1 = math.hypot(*self.samples[1.0][:2])
        r2 = math.hypot(*self.samples[-1.0][:2])
        if self.samples[1.0][2] >= 6:
            self.hand = 1.0 if r1 >= r2 else -1.0
        s = self.samples[self.hand]
        self.offset = math.atan2(s[1], s[0])


# The view in first person, exactly. On each axis alone:
#   v(n) = A(n) + base(tilt), A(n) = A(n-1) + step(tilt), the most 6.99 degrees a tick; A is 0 again after a tick without a push and when the
# push changes its side. It stops at once. A push issued at one read shows at the second read after it. Both axes at once do not hinder each
# other: the stick is cut to a circle of 1 (full on both is 0.71 on each), then each has its own speed. Under 0.48 in all
# nothing turns, and a part under 0.35 counts as none.
#        tilt   the first tick, degrees    step, degrees a tick more
VIEW = ((0.35, 0.000, 0.040), (0.43, 0.10, 0.066), (0.447, 0.14, 0.082), (0.50, 0.19, 0.098), (0.55, 0.28, 0.131), (0.60, 0.345, 0.148), (0.65, 0.45, 0.181),
        (0.70, 0.54, 0.198), (0.75, 0.67, 0.231), (0.80, 0.77, 0.247), (0.85, 0.90, 0.280), (0.90, 1.04, 0.297), (0.95, 1.19, 0.330), (1.00, 1.337, 0.3455))
VIEW_MOST = 6.99
# In a match the steps are smaller, the base is the same (tutorial: the game's first save; match: the dolls'), and the first push after first person has
# begun turns less than half.
VIEW_BASE, VIEW_STEP, VIEW_FIRST = 1.0, 0.77, 0.45
_U = TURN / 360.0


def view_speed(tilt):
    """(base, step) in degrees for a push of `tilt` (0..1)."""
    t = max(VIEW[0][0], min(1.0, abs(tilt)))
    for (a, x, u), (b, y, v) in zip(VIEW, VIEW[1:]):
        if t <= b:
            k = (t - a) / (b - a)
            st = u + (v - u) * k
            return x + (y - x) * k - st, st
    return VIEW[-1][1] - VIEW[-1][2], VIEW[-1][2]


_TILTS = [(0.40 + 0.01 * i,) + view_speed(0.40 + 0.01 * i) for i in range(61)]


class View:
    """First person look onto a target that may move. It knows what a push will do (VIEW), so every tick it sends the push that brings the view where
    the target will be when that push shows, two reads later: no push, rest and look any more. The caller gives the target's direction for that
    moment. `gain` (base, step) learns the aim sensitivity of the game options from what the pushes did."""

    def __init__(self):
        self.sign_yaw = -1.0     # stick right -> yaw down
        self.sign_pitch = 1.0    # stick up -> pitch up
        self.vec_pitch = 1.0     # the look vector's y grows looking up
        self.gain, self.sure = [VIEW_BASE, VIEW_STEP], [[0.02, 0.0], [0.0, 0.05]]
        self.learned = 0
        self.reset()

    def reset(self):
        self.a = [0.0, 0.0]                      # the speed built up on each axis, degrees a tick
        self.way = [0.0, 0.0]                    # the side of the push under way
        self.sent = [[0.0, 0.0], [0.0, 0.0]]     # the turns of the last two pushes (yaw, pitch), degrees; the newest last
        self.parts = [[None, None], [None, None]]        # and what they are made of: (base, sum of the steps), None for no push or the first one
        self.fresh = True                        # first person has just begun
        self.prev = self.guess = None            # the last read; where this read should be
        self.rest = [0.0, 0.0]                   # the error left once this tick's push has shown, units
        self.last = None

    def current(self, facing):
        fx, fy, fz = facing
        return math.atan2(fx, fz), math.asin(max(-1.0, min(1.0, fy))) * self.vec_pitch

    def _push(self, i, need, low, most):
        """(tilt, turn) for a turn of `need` degrees on this axis, the tilt between low and most."""
        n, a = abs(need), self.a[i] if self.way[i] * need > 0 else 0.0
        best = (n, 0.0, 0.0)
        for t, base, st in _TILTS:
            if low <= t <= most + 1e-9:
                v = min(VIEW_MOST, (a + st) * self.gain[1] + base * self.gain[0]) * (VIEW_FIRST if self.fresh else 1.0)
                if abs(v - n) < best[0] - 1e-9:
                    best = (abs(v - n), t, v)
                elif v > n:
                    break
        return math.copysign(best[1], need), math.copysign(best[2], need)

    def _learn(self, i, d):
        """The turn d that the push of two reads ago made on this axis: recursive least squares on (base, step), old turns fading."""
        want, part = self.sent[0][i], self.parts[0][i]
        if part is None or abs(want) < 0.4 or not 0.4 < d / want < 2.5:      # (a kick of the gun is one tick and out of this)
            return
        x, p = part, self.sure
        px = [p[0][0] * x[0] + p[0][1] * x[1], p[1][0] * x[0] + p[1][1] * x[1]]
        k = 0.02 + x[0] * px[0] + x[1] * px[1]
        e = abs(d) - (self.gain[0] * x[0] + self.gain[1] * x[1])
        self.gain = [max(0.3, min(3.0, g + q / k * e)) for g, q in zip(self.gain, px)]
        self.sure = [[(p[r][c] - px[r] * px[c] / k) / 0.99 for c in (0, 1)] for r in (0, 1)]
        for r in (0, 1):
            self.sure[r][r] = min(0.2, self.sure[r][r])
        self.learned += 1

    def ticks_for(self, errs, fine=50.0):
        """About how many ticks the rest of a turn takes."""
        n = 0
        for e in errs:
            e, v, k = abs(e) / _U, VIEW[-1][1], 0
            while e > fine / _U:
                e, v, k = e - v, min(v + VIEW[-1][2], VIEW_MOST), k + 1
            n = max(n, k)
        return n + 2 if n else 0

    def step(self, facing, target_yaw, target_pitch, cap_units=None, fine=50.0, steady=True):
        """Angles in radians; fine: an error under this many units (182 a degree) is left alone. steady False: a round of his own just threw the view off for
        this one read, so its place is taken from what was sent. Returns (stick x, stick y, error yaw, error pitch), the errors in units as they will be
        once this push has shown."""
        y, p = (math.degrees(v) for v in self.current(facing))
        if not steady and self.guess is not None:
            y, p = self.guess
        elif self.prev is not None:
            for i, d in ((0, (y - self.prev[0] + 180.0) % 360.0 - 180.0), (1, p - self.prev[1])):
                self._learn(i, d)
        self.prev = (y, p)
        at = (y + self.sent[1][0], p + self.sent[1][1])          # what is under way shows at the next read
        need = [(math.degrees(target_yaw) - at[0] + 180.0) % 360.0 - 180.0, math.degrees(target_pitch) - at[1]]
        cap = 1.0 if cap_units is None or cap_units >= VIEW_MOST * _U else 0.9
        out = [(0.0, 0.0), (0.0, 0.0)]
        for i in (0, 1):
            if abs(need[i]) * _U > fine:
                out[i] = self._push(i, need[i], 0.5, cap)
        if math.hypot(out[0][0], out[1][0]) > 1.0:
            # not both at once within the circle: the one with more to turn, the other with what is left of the stick
            i = 0 if abs(need[0]) >= abs(need[1]) else 1
            t = abs(out[i][0])
            left = math.sqrt(max(0.0, 1.0 - t * t))
            if left < 0.4 and abs(need[1 - i]) > 0.35 * abs(need[i]):
                out[i] = self._push(i, need[i], 0.5, 0.8)         # near the end of both: some of the one for the other
                left = 0.6
            out[1 - i] = self._push(1 - i, need[1 - i], 0.4, left) if left >= 0.4 else (0.0, 0.0)
        parts = [None, None]
        for i in (0, 1):
            t, v = out[i]
            if t:
                a, (base, st) = self.a[i] if self.way[i] * t > 0 else 0.0, view_speed(t)
                self.a[i], self.way[i] = a + st, math.copysign(1.0, t)
                parts[i] = None if self.fresh else (base, a + st)
            else:
                self.a[i], self.way[i] = 0.0, 0.0
            self.rest[i] = (need[i] - v) * _U
        self.guess = at
        self.sent, self.parts = [self.sent[1], [out[0][1], out[1][1]]], [self.parts[1], parts]
        if out[0][0] or out[1][0]:
            self.fresh = False
        self.last = (y, p, out[0][0], out[1][0])
        self.then_at = [at[0] + out[0][1], at[1] + out[1][1]]    # where the view is once this push has shown
        return out[0][0] * self.sign_yaw, out[1][0] * self.sign_pitch, abs(self.rest[0]), abs(self.rest[1])


    def then(self, target_yaw, target_pitch, more, cap_units=None, fine=50.0):
        """The error (yaw, pitch), in units, that will be left `more` ticks after this tick's push has shown, when it goes on like this toward the
        direction the target has then."""
        a, way, at = list(self.a), list(self.way), list(self.then_at)
        keep = self.a, self.way, self.fresh
        self.fresh = False
        for n in range(more):
            need = [(math.degrees(target_yaw) - at[0] + 180.0) % 360.0 - 180.0, math.degrees(target_pitch) - at[1]]
            self.a, self.way = a, way
            for i in (0, 1):
                if abs(need[i]) * _U > fine:
                    t, v = self._push(i, need[i], 0.5, 1.0 if not i or abs(need[0]) * _U <= fine else 0.7)
                    at[i] += v
                    a[i], way[i] = ((a[i] if way[i] * t > 0 else 0.0) + view_speed(t)[1], math.copysign(1.0, t)) if t else (0.0, 0.0)
        self.a, self.way, self.fresh = keep
        return (abs((math.degrees(target_yaw) - at[0] + 180.0) % 360.0 - 180.0) * _U, abs(math.degrees(target_pitch) - at[1]) * _U)


class Taps:
    """Button presses the game counts: down for `hold` ticks, then up for `gap` ticks."""

    def __init__(self):
        self.q = {}      # name -> [ticks down left, ticks up left]

    def tap(self, name, hold=2, gap=2):
        if name not in self.q:
            self.q[name] = [hold, gap]

    def busy(self, name):
        return name in self.q

    def apply(self, held):
        for name in list(self.q):
            d, u = self.q[name]
            if d > 0:
                held.add(name)
                self.q[name][0] -= 1
            elif u > 0:
                held.discard(name)
                self.q[name][1] -= 1
            if self.q[name][0] <= 0 and self.q[name][1] <= 0:
                del self.q[name]
        return held

    def clear(self):
        self.q = {}


def facing_toward(me_pos, p):
    return yaw_of(p[0] - me_pos[0], p[2] - me_pos[2])
