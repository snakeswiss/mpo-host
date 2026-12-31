# SPDX-License-Identifier: GPL-2.0-or-later
"""The first person look as the game turns it, from the numbers measured in 229 logged runs (brain/control.py TAP)."""
import math

from brain import control as C

RAMP_L = [0.47, 0.6, 0.63, 0.65, 0.67, 0.68, 0.7, 0.74, 0.8, 0.84]                                    # L held too: degrees a tick, full tilt


class GameLook:
    """The look as the game turns it (control.VIEW, measured tick by tick on 23/12). lag: the reads that show a push come this many ticks after it."""

    def __init__(self, yaw=0.0, pitch=0.0, lag=2):
        self.a, self.n, self.q, self.both = [yaw, pitch], [0, 0], [(0.0, 0.0, False)] * (lag - 1), 0
        self.up, self.way = [0.0, 0.0], [0.0, 0.0]
        self.base, self.step, self.first, self.begun = C.VIEW_BASE, C.VIEW_STEP, True, True       # a match

    def play(self, sx, sy, l_held=False):
        """One tick; returns the turn (yaw, pitch) in degrees."""
        self.q.append((sx, sy, l_held))
        x, y, l_held = self.q.pop(0)
        m = math.hypot(x, y)
        if m > 1.0:
            x, y = x / m, y / m
        self.both += abs(x) > 0.35 and abs(y) > 0.35
        out = [0.0, 0.0]
        for i, t in ((0, -x), (1, y)):
            if min(m, 1.0) < 0.48 or abs(t) < 0.35:
                self.n[i], self.up[i], self.way[i] = 0, 0.0, 0.0
                continue
            if self.way[i] * t <= 0:
                self.n[i], self.up[i] = 0, 0.0
            base, step = C.view_speed(t)
            self.way[i], self.up[i] = t, self.up[i] + step
            v = min(C.VIEW_MOST, self.up[i] * self.step + base * self.base) * (C.VIEW_FIRST if self.first and self.begun else 1.0)
            if l_held:
                v = RAMP_L[min(self.n[i], len(RAMP_L) - 1)] * abs(t)
            self.n[i] += 1
            out[i] = math.copysign(v, t)
            self.a[i] += out[i]
        if any(out):
            self.begun = False
        return out

    def facing(self):
        y, p = map(math.radians, self.a)
        return math.sin(y) * math.cos(p), math.sin(p), math.cos(y) * math.cos(p)
