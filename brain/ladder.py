# SPDX-License-Identifier: GPL-2.0-or-later
"""Ladders: up, and down again.

How the game does it:
- status bit 82 is on from the first tick of getting on to the last of getting off, off on the ground and in a fall. The action numbers
  alone do not tell: a ladder uses 0x2 to 0xA for its own steps, a hanging soldier's low hips read as "crawl".
- on at the foot: TRIANGLE with the stick at rest, facing the ladder, up to 480 beside its middle (478 took, 538 did not). He takes two
  steps by himself and hangs.
- up and down: the left stick, 1,000 a second; half a tilt does too. The camera stood behind him; whether the stick goes by the camera is
  not known, so the height decides (a second way of pushing after 2 s without a step).
- off at the top (0x2) and at the foot (0x4) by itself; with the stick still held at the top he walks over the edge.
- on from the top: at the place he got off, facing the drop, TRIANGLE.
- CROSS lets go: he falls. That was all the dolls did until 22/12: hanging, taken for a crawl, stood up with CROSS.
Down he walks over the edge where the fall costs no LIFE (the project's notes), else he takes the ladder. The same bit and course on MPO EU.
Hit while on it (52 of his LIFE, action 0xF): he slips 1,560 down, stays on and climbs on. Not known: two on one ladder."""
import math

HANGS = (0x5, 0x6)
GETTING = (0x2, 0x3, 0x4)               # off at the top, on from the top, off at the foot: by themselves
SIDE = 250.0                            # as far beside the middle he presses (the game takes 480)
FREE_FALL = 6000.0
PRESS_WAIT, TRIES, GIVE_UP = 14, 5, 1200
STEP, LATE = 190.0, 6                   # what a tick at a run covers; the ticks until he stands after the stick was let go


class Ladders:
    def __init__(self, brain):
        self.b = brain
        self.ride = None                # hanging: {t0, y0, up, key, high, hung, y, yt, turned}
        self.tries = None               # before it: {key, n, press, push, t, up, high}
        self.bad = {}                   # foot -> tick until which it is left alone
        self.rest = -1

    # ---------------------------------------------------------------- on it, every tick
    def hang(self, me):
        """(buttons, stick) while he is on a ladder or has just left one, else None."""
        b, t = self.b, self.b.ticks
        if self.ride is not None and t - self.ride['seen'] > 40:
            self.ride = self.tries = None                   # the round ended while he hung: not where he stands now
        if b.own is None and self.ride is not None:
            return set(), (0.0, 0.0)                        # not readable for a moment
        if not (b.own is not None and b.own.ladder):
            if self.ride is not None:
                self._left(me)
            return (set(), (0.0, 0.0)) if t < self.rest else None
        r = self.ride
        if r is None:
            tr = self.tries or dict(up=True, high=6000.0, key=tuple(int(v) for v in me.pos))
            r = self.ride = dict(t0=t, y0=tr.get('y0', me.pos[1]), up=tr['up'], key=tr['key'], high=tr['high'], hung=False,
                                 y=me.pos[1], yt=t, turned=False, seen=t)
            b.taps.clear()
            b.offmesh, b.link_try = None, None
            b.event('ladder_on', up=r['up'], at=[int(v) for v in me.pos])
        b.low_ticks, r['seen'] = 0, t
        r['hung'] = r['hung'] or me.act in HANGS or t - r['t0'] > 60
        if abs(me.pos[1] - r['y']) > 200:
            r['y'], r['yt'] = me.pos[1], t
        if t - r['t0'] > 100 + r['high'] / 25.0:            # twice the time it takes: nothing moves here
            if not b.taps.busy('cross') and t % 20 == 0:
                b.event('ladder_let_go', at=[int(v) for v in me.pos], act=me.act)
                b.taps.tap('cross', 2, 3)
            return set(), (0.0, 0.0)
        if me.act in GETTING or not r['hung']:
            return set(), (0.0, 0.0)
        if t - r['yt'] > 40:
            r['turned'], r['yt'] = not r['turned'], t
        up = 1.0 if r['up'] else -1.0
        if r['turned'] and b.snap is not None and me.facing:
            fwd = b.snap.cam_forward()
            if fwd:
                return set(), b.stick.stick_for((me.facing[0] * up, me.facing[2] * up), fwd)
        return set(), (0.0, up)

    def _left(self, me):
        b, t, r = self.b, self.b.ticks, self.ride
        self.ride, self.tries, self.rest = None, None, t + 4
        dy = me.pos[1] - r['y0']
        done = dy > 0.6 * r['high'] if r['up'] else dy < -0.6 * r['high']
        b.event('link_taken' if done else 'link_failed', link='ladder', dy=int(dy), secs=round((t - r['t0']) / 20.0, 1), at=list(r['key']))
        if not done:
            self.bad[r['key']] = t + GIVE_UP // 4           # he fell or let go: another way for 15 s
        b.path, b.moves, b.stuck, b.link_try = [], [], 0, None

    # ---------------------------------------------------------------- the way to it
    def mount(self, snap, me, foot, end):
        """Near a path's ladder link (foot: where it begins, end: where it leads): (buttons, stick), or None: not this ladder now."""
        b, t = self.b, self.b.ticks
        key = tuple(int(v) for v in foot)
        if self.bad.get(key, -1) > t:
            return None
        n = math.hypot(end[0] - foot[0], end[2] - foot[2]) or 1.0
        d = ((end[0] - foot[0]) / n, (end[2] - foot[2]) / n)            # to the ladder's wall, or out over the edge
        up, high = end[1] > foot[1], abs(end[1] - foot[1])
        rx, rz = me.pos[0] - foot[0], me.pos[2] - foot[2]
        ahead, side = rx * d[0] + rz * d[1], abs(rx * d[1] - rz * d[0])
        far = side if up or high <= FREE_FALL else math.hypot(rx, rz)
        tr = self.tries
        if tr is None or tr['key'] != key or t - tr['t'] > 100:
            tr = self.tries = dict(key=key, n=0, press=-99, push=0, y0=me.pos[1], up=up, high=high, steps=0, wait=0, last=None)
        tr['t'] = t
        last, tr['last'] = tr['last'], (rx, rz)
        moves = math.hypot(rx - last[0], rz - last[1]) if last else 0.0
        if t - tr['press'] < PRESS_WAIT:
            return set(), (0.0, 0.0)                                     # the press is out: the stick at rest
        if tr['n'] >= TRIES:
            self.tries, self.bad[key], b.path = None, t + GIVE_UP, []
            b.event('link_failed', link='ladder', at=list(key), tries=TRIES)
            if b.goal_why != 'capture':
                b._set_goal(b.nav.random_goal(snap.rule, b.rng, far_from=me.pos), 'roam (no ladder)')
            return None
        if me.stance != 'stand':
            tr['push'] = 0
            return b._move_dir(snap, me, (-rx, -rz), set())
        # beside the foot: he answers the stick 4 ticks late, so a run back to it goes past it, and the next one, too, for as long as the
        # brain wants up there (mpoeu_n13n14_1222: 109 s, 850 to each side). So he stands first, then as many steps as it takes
        if tr['steps']:
            tr['steps'] -= 1
            tr['wait'] = LATE
            return b._move_dir(snap, me, (-rx, -rz), set())
        if tr['wait']:
            tr['wait'] -= 1
            return set(), (0.0, 0.0)
        if far > SIDE:
            tr['push'] = 0
            if moves > 60.0:
                tr['wait'] = LATE
                return set(), (0.0, 0.0)
            tr['steps'] = max(1, min(8, round(far / STEP))) - 1
            tr['wait'] = LATE
            return b._move_dir(snap, me, (-rx, -rz), set())
        if up and moves > 60.0 and abs((rx - last[0]) * d[1] - (rz - last[1]) * d[0]) > 60.0:
            tr['wait'] = LATE                                               # he runs along the wall: stand first
            return set(), (0.0, 0.0)
        if not up and high <= FREE_FALL:
            return b._move_dir(snap, me, d, set())
        turned = me.facing is not None and me.facing[0] * d[0] + me.facing[2] * d[1] > 0.9
        if up:
            tr['push'] = tr['push'] + 1 if turned and ahead > -200.0 else 0
            if tr['push'] < 4 + 4 * tr['n']:
                return b._move_dir(snap, me, d, set())
        else:
            if not turned:                                               # a tap of the stick turns him on the spot
                return b._move_dir(snap, me, d, set()) if t % 8 < 2 else (set(), (0.0, 0.0))
        tr['n'], tr['press'], tr['push'] = tr['n'] + 1, t, 0
        b.taps.tap('triangle', 3, 2)
        return set(), (0.0, 0.0)
