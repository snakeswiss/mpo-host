# SPDX-License-Identifier: GPL-2.0-or-later
"""Never a standing target: what a doll does between two aims on a man's head (the project's notes, "He keeps moving").

Snake's first room on SaveMGO (23/12, three dolls of level 9 to 10 against him alone): 17 deaths before him and no kill. A doll died 1.6 s
after its fight had begun (median) and had moved 0.2 to 0.4 m until then: it stood, locked, raised the gun, aimed for up to a second, fired and
stood on for the next aim, while he stepped left and right the whole time. How he wants them to fight, in his words: strafing left and right while
they aim and fire, or a quick headshot at a run: the lock, the head, three rounds, and off again; never more than one or two seconds on the spot;
the gun loaded in a safe place.

So an aim is a stop between two moves. `slip` is the move: with the lock a step to the side (2.5 m/s, his body stays turned to the man, so the
next aim begins on him), or a run across and a turn back. Levels 1 to 3 (Skill.still 0) stand as before: they are beginners."""
import math
import os

STAND_MOST = 32            # ticks in one place, the aim and the rounds (1.6 s)
MORE_ROUNDS, MORE_NEAR = 20, 7000.0       # nearer than this two more, when the first three have not put him down: the view is on him and he is hard to miss
THREE_ROUNDS = 12          # ticks SQUARE stays down for three rounds: they leave 3, 7 and 11 ticks after the press
LOCK_WAIT = 7              # ticks the lock may take to come after L
RUN_FROM = 7000.0          # nearer than this no run
FIRE_NEAR, FIRE_FAR = 6000.0, 10000.0      # the lock's rounds do 5 to 8 LIFE up to 5 m and 2 beyond, and arms that swing spoil the next aim
COVER_FAR = 6000.0         # the farthest cover for a loading


def moving(b, sk, f):
    """Whether this fight is fought on the move (not through a scope, not with a weapon that holds him to the spot)."""
    return sk.still > 0 and b.moves_on and not getattr(f, 'scope', False) and b.weapon[0] not in b.shoulder_ids


def line(me, c, deg):
    """The direction `deg` degrees off the one to him, as (x, z), a unit vector; None when he stands on him."""
    dx, dz = c.pos[0] - me.pos[0], c.pos[2] - me.pos[2]
    n = math.hypot(dx, dz)
    if n < 1.0:
        return None
    a = math.radians(deg)
    return (dx * math.cos(a) - dz * math.sin(a)) / n, (dx * math.sin(a) + dz * math.cos(a)) / n


def way(b, me, f, c, d, side):
    """The way of a move in degrees off the direction to him, the first one with room, from the side wanted; None when there is no room at all. A step with the
    lock goes across his line or a little back: with a quarter of the stick toward the man the soldier takes the forward step instead (action 0x1F),
    turns his side to him and loses him.
     A run goes
    at a slant toward him: it turns the soldier, and the camera with him."""
    first = 35 if getattr(f, 'slip_run', False) else 110 if d < 4000 else 97
    for deg in (first * side, -first * side, 20 * side, -20 * side) if first == 35 else (first * side, -first * side, 125 * side, -125 * side, 150 * side, -150 * side):
        w = line(me, c, deg)
        if w is not None and b._room(me, w[0], w[1], 900.0):
            f.side = 1.0 if deg > 0 else -1.0
            return deg
    return None


def slip(b, me, sk, f, c, d, why, most=None):
    """Begin a move. The next aim follows it."""
    f.phase, f.pt = 'slip', b.ticks
    f.slip_run = d > b._lock_range() or most is None and d > RUN_FROM and sk.decide >= 0.75 and b.rng.random() < 0.35
    # (the step begins 3 ticks after the stick: 0.8 to 2.6 m, longer before one who looks his way)
    f.slip_for = most or (b.rng.randint(7, 10) if b._looks_away(me, c) else b.rng.randint(10, 14 + int(11 * b.rng.random() ** 2)))
    f.slip_turn = b.rng.randint(5, max(6, f.slip_for)) if b.rng.random() < 0.35 and not f.slip_run else None
    f.slip_way = way(b, me, f, c, d, -f.side if b.rng.random() < 0.6 else f.side)
    f.slip_fire = b.rng.random() < (1.0 if d < FIRE_NEAR else 0.4 if d < FIRE_FAR else 0.15)
    f.slip_on = b.ticks if f.slip_run else None
    f.slips = getattr(f, 'slips', 0) + 1
    b.look.reset()
    b.event('moves', target=c.id, why=why, run=bool(f.slip_run), ticks=f.slip_for, dist=int(d), stood=b.ticks - getattr(f, 'stop_t', b.ticks))


def step(b, snap, me, sk, f, c, d, ally_block, lost):
    """One tick of the move: (buttons, stick), or None when it is over and he may aim."""
    if f.slip_way is None:
        return None                              # walled in: aim
    held = {'ltrigger'}
    if not f.slip_run and me.fpv and b.ticks - f.pt < LOCK_WAIT:
        return set(), (0.0, 0.0)                 # first person ends a tick or two after R: a lock taken in it is none for the steps
    if not f.slip_run:
        if f.can_lock:
            b._take_lock(me, f)
        if not f.locked:
            held.discard('ltrigger')
        if f.slip_on is None:
            # the lock first, the stick after it: with the stick before the lock is on he runs, turns his side to the man and loses him from
            # the screen (117 degrees off after five ticks); the lock comes 1 to 3 ticks after L
            if not me.locked and b.ticks - f.pt < LOCK_WAIT and not lost:
                return held, (0.0, 0.0)
            f.slip_on = b.ticks
            if not me.locked:                    # no lock to be had: at a slant toward him, on the run
                f.slip_run, f.slip_way = True, None
                f.slip_way = way(b, me, f, c, d, f.side)
                if f.slip_way is None:
                    return None
    age = b.ticks - f.slip_on
    if lost and not f.slip_run:                  # out of sight: the lock is gone and the step would become a run away from him; so a run at a slant toward him
        f.slip_run = True
        f.slip_way = way(b, me, f, c, d, f.side)
        if f.slip_way is None:
            return None
    if age >= f.slip_for:
        e = math.radians(sk.err)
        f.err = (b.rng.gauss(0, e), b.rng.gauss(0, e * 0.6))
        return None
    w = line(me, c, f.slip_way)
    if w is None or age % 5 == 4 and not b._room(me, w[0], w[1], 700.0) or f.slip_turn == age:
        f.slip_way = way(b, me, f, c, d, -f.side)
        if f.slip_way is None:
            return None
        w = line(me, c, f.slip_way)
    if f.slip_run:
        return b._move_dir(snap, me, w, set())
    if b._stand_first(me, held):
        return held, (0.0, 0.0)
    fwd = snap.cam_forward()
    stick = (0.0, 0.0)
    if fwd:
        stick = b.stick.stick_for(w, fwd)
        b._remember_stick(stick)
    if f.slip_fire and f.locked and not ally_block and not lost and b._lock_on(me, c.pos):
        b._fire(held)
    return held, stick


def stood_too_long(b, sk, f, near_done):
    """He has stood for this aim as long as his level allows; a few ticks more when the view is nearly on the head."""
    return b.ticks - getattr(f, 'stop_t', b.ticks) > sk.still + (6 if near_done else 0)


def load(b, snap, me, sk, f, c, d):
    """The gun loads (or its magazine is empty): nothing he does here hits anybody for 1.5 to 2.5 s, so not before the man's eyes. To a cover his
    line does not reach, else on the move. The loading itself is _reload's; it goes on when L is let go. None: nothing to load."""
    if c.down or f.kind not in ('QHS', 'FPVAIM', 'STRAFF', 'LOCKFIRE') or not moving(b, sk, f) or not b.weapon[0] in b.auto_ids and not b._loading():
        return None
    mag = b._gun(b.ctx_now, me)
    if not b._loading() and ((b.weapon[1] if mag is None else mag) != 0 or not b.weapon[2]):
        if getattr(f, 'loading_t', None) is not None:            # loaded: back to him
            f.loading_t, b.cover_goal, f.phase, f.pt = None, None, 'start', b.ticks
        return None
    if getattr(f, 'loading_t', None) is None:
        f.loading_t = b.ticks
        cov = b._cover_from(me, c, COVER_FAR) if b.rng.random() < sk.decide else None
        b.event('loads', target=c.id, dist=int(d), where='cover' if cov else 'on the move', life=me.life)
        f.cover = cov
        if cov:                                  # (the goal stays when he loses the man from sight on the way)
            b.cover_goal = (tuple(cov[:3]), b.ticks + 70, cov)
            b.look.reset()
    if f.cover and b.ticks - f.loading_t < 70:
        f.last_shot = b.ticks                    # (no shot is no stall here)
        if math.dist(me.feet, f.cover[:3]) < 800:
            return b._cover_hold(snap, me, f.cover)
        if b.goal_why != 'cover':
            b._set_goal(tuple(f.cover[:3]), 'cover')
        return b._move_to_goal(snap, me, sk, 'cover')
    if f.phase != 'slip' or f.slip_on is not None and b.ticks - f.slip_on >= f.slip_for - 1:
        slip(b, me, sk, f, c, d, 'loads', b.rng.randint(8, 18))
        f.slip_fire = False
        f.slip_run = d > RUN_FROM and b.weapon[0] in b.auto_ids and b.rng.random() < 0.6      # (the SAA loads only while he does not run)
        f.slip_on = b.ticks if f.slip_run else None
        f.slip_way = way(b, me, f, c, d, f.side)
    r = step(b, snap, me, sk, f, c, d, True, False)
    return r if r is not None else (set(), (0.0, 0.0))


def volley(b, sk, f, d):
    """Ticks SQUARE stays down: three rounds; near, up to five, as long as he has not stood here for STAND_MOST in all."""
    if d >= MORE_NEAR or sk.decide < 0.9 or os.environ.get('MPO_BRAIN_KEEN', '1') != '1':
        return THREE_ROUNDS
    return max(THREE_ROUNDS, min(MORE_ROUNDS, STAND_MOST - (f.pt - getattr(f, 'stop_t', f.pt))))


def next_side(b, sk):
    """Ticks a strafer keeps to one side: short and long ones mixed, nothing to count on."""
    return b.rng.randint(5, 14) if b.rng.random() < 0.55 else b.rng.randint(14, 34)
