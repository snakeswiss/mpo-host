# SPDX-License-Identifier: GPL-2.0-or-later
"""Test only: how the game steers a lying man. The player whose name holds MPO_BRAIN_TEST_LIE lies down when the round runs and holds the stick in
eight directions of the screen, then in eight of the world as _move_dir does it; every tick is logged (event `lie`: tick, stick x and y, place,
facing, the camera's direction, action, hips over the body point)."""
import math
import os


class LieTest:
    HOLD, REST = 30, 12

    def __init__(self, brain):
        self.b, self.name = brain, os.environ.get('MPO_BRAIN_TEST_LIE', '')
        self.k, self.rows, self.t0, self.on, self.done = 0, [], None, False, not self.name

    def step(self, snap, me):
        """(held, stick) while the test goes on, else None."""
        b = self.b
        if self.done or b.play_ticks < 60:
            return None
        if not self.on:
            if self.name not in b.social._name(snap, snap.my_id):
                self.done = True
                return None
            self.on = True
        if self.t0 is None:
            self.t0 = b.ticks
        t = b.ticks - self.t0
        fwd = snap.cam_forward() or (0.0, 0.0)
        held, st = set(), (0.0, 0.0)
        if t < 40:
            held = {'cross'} if t in (2, 3) else set()          # crouched; with the stick he lies down and crawls
        else:
            k, u = divmod(t - 40, self.HOLD + self.REST)
            if k >= 16 or me.dead:
                self.done = True
                b.event('lie', rows=self.rows)
                b.event('lie_end', phase=k, dead=me.dead)
                return {'cross'}, (0.0, 0.0)
            if u < self.HOLD:
                a = math.radians(45.0 * (k % 8))
                st = (math.sin(a), math.cos(a)) if k < 8 else b.stick.stick_for((math.sin(a), math.cos(a)), fwd)
            if u == 0 and self.rows:
                b.event('lie', rows=self.rows)
                self.rows = []
            self.rows.append([b.ticks, k, round(st[0], 2), round(st[1], 2), int(me.pos[0]), int(me.pos[2]), round(me.facing[0], 2), round(me.facing[2], 2),
                              round(fwd[0], 2), round(fwd[1], 2), me.act, int(me.pos[1] - me.body[1])])
        return held, st
