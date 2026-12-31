# SPDX-License-Identifier: GPL-2.0-or-later
"""Close combat without a gun: knives, the stun knife, bare hands; and the fight of a soldier who carries nothing that takes LIFE.

Measured on MPO+ US with two players:
- thrust: survival knife with L held, SP knife without, SQUARE let go within 6 updates. Hits to 1.22 m, not at 1.43. 56 LIFE x 0.3, 0.6, 1, 1.5, 1.6,
  1.7 by the knife grade C to SS. Three quick ones: 89, 89, 134 in 1.1 s at S+, the third knocks him down.
- strong stab: SQUARE held for 7 updates. 128 LIFE at every grade, hits to 1.39 m, 0.75 s after the press; the next press counts once he is free,
  25 updates after the last at S+, by the grade's speed x 0.5, 0.6, 0.8, 1, 1.2, 1.2.
- blows: survival knife or stun knife without L, bare hands. Stamina only: 9,000 (hands 6,000), then 16,000 with a knock-down. Hits to 1.19 m. Better than
  the grab that throws (15,000, knife grade A or more, one try in two).
- L does not turn him to his man with a knife in hand: with his back turned nothing hit at 0.55 m.
- a man who lies takes nothing from any of them: he is waited for. A stun knife with L did nothing (one try).
- the SP knife thrown (L held, SQUARE): 56 LIFE at every grade, 4 of 4 at 3.5 to 4.2 m, a miss at 8.3 m; it leaves after 3 updates.
MPO classic: a series of thrusts takes 18, 18 and 72 in a second, a strong stab kills (200 in the code),
30 updates to the next.
A generated soldier carries only these three knives; the other four blades belong to characters, and nothing of them is measured."""
import math

from .geometry import dist2d

SURVIVAL, SP, STUN = 0x01, 0x02, 0x26
OTHERS = {0x13, 0x20, 0x27, 0x28}        # machete, Gene's knife, high-frequency blade, N-blade
MELEE = {SURVIVAL, SP, STUN} | OTHERS
TRANQ = {0x03, 0x0F}                     # MK22, Mosin-Nagant
THRUST, STAB, BLOW = 'thrust', 'stab', 'blow'
REACH = {THRUST: 1100.0, STAB: 1250.0, BLOW: 1050.0}
KEEP = 100.0                             # so much farther while he is at it
WAIT_AT = 1000.0                         # here he stands before a man who lies
THRUSTS_FROM = 3                         # the knife grade (S) from which three thrusts kill a man of 250 LIFE on MPO+
STILL = 300.0                            # slower than this he stands
SPEED = (0.5, 0.6, 0.8, 1.0, 1.2, 1.2)   # of the strong stab, by the grade
L_FIRST = 3                              # ticks L is down before SQUARE
FAR = 2500.0                             # from here on along the mesh, nearer straight at him
THROW_FROM, THROW_TO, THROW_NEXT = 2500.0, 4500.0, 60


def takes_life(b, not_guns):
    """Something in the four slots takes LIFE: a gun with rounds that is no tranquilizer, or a knife that is no stun knife. True while
    the slots are not read."""
    if not b.loadout:
        return True
    return any(x[1] and x[1] != STUN and x[1] not in TRANQ and x[1] not in not_guns and (x[1] in MELEE or x[3] or x[4]) for x in b.loadout)


def rows(b):
    """The loadout's knives, to fight with when no gun is left; the stun knife last."""
    return sorted((x for x in b.loadout if x[1] in MELEE), key=lambda x: (x[1] == STUN, x[0]))


def near(b, snap, me, sk, c, d):
    """The way to him for a man who must come to arm's length: along the mesh (doors, stairs) until he is near and on the same floor.
    None = straight at him."""
    if not b.nav or not getattr(b.nav, 'dir', None) or d < FAR and abs(c.pos[1] - me.pos[1]) < 800.0:
        return None
    why = 'close %d' % c.id
    if not b.goal or b.goal_why != why or dist2d(b.goal, c.pos) > 1000.0:
        b._set_goal(c.pos, why)
    return b._move_to_goal(snap, me, sk, 'close')


def _classic(b):
    return bool(b.layout.t is not None and b.layout.t.classic)


def way(b, me, c):
    """What he does at arm's length with what is in his hand. The strong stab takes the most but lets go only 0.6 s after the press: at one who stands
    and looks elsewhere, unless three thrusts kill him sooner. In a knife fight on MPO EU it hit in 3 of 18 presses, the thrust in 29 of 61.
    """
    w = b.weapon[0]
    if w in (0, STUN):
        return BLOW
    if w in OTHERS or (b.knife_grade or 0) >= THRUSTS_FROM and not _classic(b):
        return THRUST
    return STAB if math.hypot(c.vel[0], c.vel[2]) < STILL and b._looks_away(me, c) else THRUST


def press(b, kind):
    """Ticks SQUARE is down, and up before the next press."""
    if kind != STAB:
        return 2, 2
    return 8, round(7 + 21.6 / (1.0 if _classic(b) else SPEED[min(5, b.knife_grade or 0)])) - 7


def _throw(b, me, f, c, d, face_err):
    """The SP knife at a man who comes or stands 2.5 to 4.5 m off, three always kept; None when it is not the time."""
    if b.ticks - getattr(f, 'knife_t', -99) < 6:
        return {'ltrigger'}, (0.0, 0.0)          # (it leaves the hand 3 updates after the press)
    to = max(1.0, dist2d(c.pos, me.pos))
    across = abs(c.vel[0] * (c.pos[2] - me.pos[2]) - c.vel[2] * (c.pos[0] - me.pos[0])) / to
    if b.weapon[0] != SP or not THROW_FROM < d < THROW_TO or b.weapon[2] <= 3 or face_err > 8 or c.down or across > 800.0 \
            or abs(c.pos[1] - me.pos[1]) > 500.0 or b.ticks - getattr(f, 'knife_t', -99) < THROW_NEXT:
        f.aim_t = None
        return None
    if getattr(f, 'aim_t', None) is None:
        f.aim_t = b.ticks
    if b.ticks - f.aim_t >= L_FIRST and not b.taps.busy('square'):
        b.taps.tap('square', 2, 2)
        b.event('knife_throw', target=c.id, dist=int(d), left=b.weapon[2])
        f.knife_t, f.shots = b.ticks, f.shots + 1
    return {'ltrigger'}, (0.0, 0.0)


def fight(b, snap, me, sk, f, c, d, face_err):
    """The stick and buttons of one tick: a knife thrown on the way, up to him, turned to him, and at him."""
    r = _throw(b, me, f, c, d, face_err) or near(b, snap, me, sk, c, d)
    if r is not None:
        return r
    w, kind, n = b.weapon[0], way(b, me, c), getattr(f, 'stabs', 0)
    if d > (WAIT_AT if c.down else REACH[kind] + (KEEP if n else 0.0)):
        f.stabs, f.l_down = 0, None
        return b._move_dir(snap, me, (c.pos[0] - me.pos[0], c.pos[2] - me.pos[2]), set())
    if face_err > 20 and not b.taps.busy('square'):
        f.l_down = None                          # (nothing hits a man he does not face, and L does not turn him)
        return b._turn_to(snap, me, c.pos, d)
    if c.down:
        f.stabs, f.l_down, f.last_shot = 0, None, b.ticks       # nothing hits him there: until he is up
        return set(), (0.0, 0.0)
    # (which button makes the thrust of the four others is not known: three without L, three with it, in turn)
    with_l = w == SURVIVAL or w in OTHERS and n // 3 % 2 == 1
    if not with_l:
        f.l_down = None
    elif getattr(f, 'l_down', None) is None:
        f.l_down = b.ticks
    held = {'ltrigger'} if with_l else set()
    if not b.taps.busy('square') and (not with_l or b.ticks - f.l_down >= L_FIRST):
        b.taps.tap('square', *press(b, kind))
        if not n:
            b.event('stab', target=c.id, weapon=w, how=kind, dist=int(d), grade=b.knife_grade)
        f.stabs = n + 1
        f.shots += 1
    fwd = snap.cam_forward()
    if d < REACH[kind] - 150.0 or not fwd:       # (the presses were measured standing)
        return held, (0.0, 0.0)
    to = math.hypot(c.pos[0] - me.pos[0], c.pos[2] - me.pos[2]) or 1.0
    return held, b.stick.stick_for(((c.pos[0] - me.pos[0]) / to, (c.pos[2] - me.pos[2]) / to), fwd)        # after him, step by step
