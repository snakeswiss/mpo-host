# SPDX-License-Identifier: GPL-2.0-or-later
"""The aim on a head that moves (the project's notes, "The view follows him").

Until 23/12 the view went to a place just ahead of a man who ran across and waited there: against Snake, who changes sides every 0.4 to 1.2 s, 19 aimed
presses on him brought two or three hits, for he had turned about before the round left, and the second and third round of a press found nobody
at all. What the view does with a push is known exactly now (control.VIEW), so it can stay on him, and SQUARE goes down while it still
turns: the round leaves three ticks later.

What the doll knows of his motion is a person's: his head as it was `late` ticks ago (2 for level 10, 0.1 s, more below), carried on by the speed
it had then. When he turns about, the view runs on until the doll has seen it."""
import math
import os

from .geometry import pitch_of, sub, wrap, yaw_of, TURN

HEAD_R = 110.0             # what the round has to come within, mm (a head is 95 to each side)
FLICK_MOST, FLICK_LEFT = 9000.0, 130.0        # nearer than this he presses while the view still turns; farther with 0.7 degrees left at most
FAST = 1.45                # degrees a tick: a man who crosses the view faster than this cannot be followed (control.VIEW), only met


KEEN = os.environ.get('MPO_BRAIN_KEEN', '1') == '1'


def late(sk):
    return max(2, sk.react - (3 if KEEN else 2))


def saw(b, c):
    """Keeps where his head was seen, tick by tick."""
    q = b.heads.setdefault(c.id, [])
    if c.seen_tick == b.ticks and c.seen_head is not None and (not q or q[-1][0] != b.ticks):
        q.append((b.ticks, tuple(c.seen_head)))
        del q[:-16]
    return q


def head_at(b, sk, c, ahead):
    """Where the doll takes his head to be in `ahead` ticks, and his speed (mm a tick) as it knows it."""
    q = [x for x in b.heads.get(c.id, ()) if b.ticks - x[0] <= 20]
    if not q:
        return c.seen_head, (0.0, 0.0)
    known = [x for x in q if x[0] <= b.ticks - late(sk)] or q[:1]
    t, h = known[-1]
    was = next((x for x in reversed(known[:-1]) if t - x[0] >= 3), known[0])
    n = t - was[0]
    v = ((h[0] - was[1][0]) / n, (h[2] - was[1][2]) / n) if n else (c.vel[0] * 0.05, c.vel[2] * 0.05)
    if math.hypot(*v) * 20.0 < 300.0:            # he stands: the breathing of his body is no motion
        t, h, v = q[-1][0], q[-1][1], (0.0, 0.0)
    k = sk.lead * (b.ticks - t + ahead)
    # (his height as last seen: he crouches and stands up in the same place)
    return (h[0] + v[0] * k, q[-1][1][1], h[2] + v[1] * k), v


def angles(b, f, eye, head, settle):
    v = sub(tuple(h + o for h, o in zip(head, f.off)), eye)
    return yaw_of(v[0], v[2]) + f.err[0] * (0.3 + 0.7 * settle), pitch_of(v) + f.err[1] * (0.3 + 0.7 * settle)


def follow(b, me, sk, f, c, d, age, eye, steady=True):
    """One tick of the view on his head: (stick, whether a round pressed now goes through it, the error then in units (yaw, pitch), tolerance).
    A press leaves the gun three ticks later: this tick's push and the next one still count."""
    if age <= 1 or getattr(f, 'off', None) is None or f.off_barrel != b._barrel() or age % 10 == 0:
        h = head_at(b, sk, c, 3)[0]
        f.off, f.off_barrel = b._muzzle_off(eye, h), b._barrel()
    settle = max(0.0, 1.0 - age / 10.0)
    leaves = max(2, int(round(b._leaves())))
    cap = min(1274.0, sk.turn / 360.0 * TURN)
    head_r = math.degrees(math.atan2(HEAD_R, max(500.0, d)))
    tol = max(25.0, head_r / 360.0 * TURN * 0.6)
    aims = [angles(b, f, eye, head_at(b, sk, c, n)[0], settle) for n in (2, leaves)]
    w = wrap(aims[1][0] - aims[0][0]) / (2 * math.pi) * 360.0 / max(1, leaves - 2) if leaves > 2 else 0.0
    f.spot = abs(w) > FAST
    if f.spot:                                   # too fast to follow: a little ahead of him, and he comes into it
        aims[0] = (aims[0][0] + math.radians(w) * 2.0, aims[0][1])
    sx, sy, _, _ = b.look.step(me.facing, aims[0][0], aims[0][1], cap, fine=max(12.0, 0.4 * tol), steady=steady)
    ey, ep = b.look.then(aims[1][0], aims[1][1], leaves - 2, cap, fine=max(12.0, 0.4 * tol))
    on = ey <= tol and ep <= tol
    if on and d > FLICK_MOST and not f.spot:     # farther off no press out of a fast turn: what the turn is off by is more than a head there
        near = max(abs(b.look.rest[0]), abs(b.look.rest[1]))
        on = near <= FLICK_LEFT
    return (sx, sy), on, (ey, ep), tol
