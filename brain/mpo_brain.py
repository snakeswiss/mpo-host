# SPDX-License-Identifier: GPL-2.0-or-later
"""The doll's brain for MPO+ (harness Brain API, harness/brain.py): menus by a screen-gated script until the doll is
in the match, then it plays.

Tick (20 Hz, the game's logic tick): read (brain/game.py) -> perceive (brain/perception.py, what a player knows) ->
decide (fight / hunt / roam / Real Combat) -> act (brain/control.py: the pad of the next tick). the project's notes.
"""
import copy
import errno
import json
import math
import os
import random
import struct
import time
import types
from dataclasses import replace

from harness.brain import Brain, Range
from harness.linelog import LineLog

from . import game as G
from . import nav as N
from .control import StickMap, Taps, View, facing_toward
from .geometry import dist, dist2d, pitch_of, sub, wrap, yaw_of, TURN
from .levels import Level, NAMES
from .nav import Nav, stage_dir, stage_mesh, AREA_CLIMB, AREA_VAULT, AREA_LADDER, AREA_CRAWL, LINE_WALK
from .perception import Perception, read_noises
from .social import Social
from .answer import Answer
from .gaze import Gaze
from .menus import MenuAnchor, MenuScript
from .roomtools import RoomTools, KINDS as ROOMTOOL_KINDS
from .playerlist import PlayerList
from .pausemenu import BIG_SCREENS, PauseMenu
from .kick import Kick
from .items import Items, ACT_BOX
from .capture import CapturePlay
from .burrow import Burrow
from .sides import Sides
from .hang import Hanging
from .ladder import Ladders
from .rocket import Rocket
from .traps import Traps
from .waiting import Waiting
from . import aim, flash, knives, moves, smoke, status
from .squadbar import SquadBar
from .teammenu import MENU_OPEN as TEAM_MENU_OPEN, TeamMenu
from .shootrange import ShootRange
from hostnet import natstatus
from hostnet.names import DEFAULT_PREFIX, Names

# Lock-on (L): one reach for every weapon, 16 m on MPO+ and 30 m on MPO classic;
# pressing L takes the nearest enemy within 45 degrees of the heading with a clear line; a taken lock then stays, whatever
# the distance, as long as L is held and the line is clear
LOCK_RANGE_PLUS, LOCK_RANGE_CLASSIC, LOCK_CONE = 16000.0, 30000.0, 45.0
SOCKET_ERRNOS = {errno.EBADF, errno.ENOTCONN, errno.ENOTSOCK, errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH,
                 errno.ESHUTDOWN}
LOG_MB = dict(full=64, lean=16)          # decisions.jsonl is turned over at this size, two old files kept
LEAN_BEAT_S = 10.0
SKY_ALIVE_PLUS, SKY_ALIVE_CLASSIC = 30000.0, 20000.0        # open sky over a living soldier
SKY_DYING = 20000.0             # over a dying one
CQC_REACH = 580.0
# The throw: empty hands (or MK22, a knife), knife grade A or better, 0.4 to 0.6 m
# between the two, SQUARE pressed once and held 0.6 s, no L or R. After 0.5 s he is held, after 1.1 to 1.8 s he loses 15,000 stamina
# and no LIFE, after 2.4 s the thrower is free and he lies, after 6.5 s he gets up; with grade B it is only a punch. In a match he is up
# 3.3 s after the hold, 1.2 s after the thrower is free;
#  from 0.9 m neither of two tries reached him: he steps back, too.
THROW_FROM, THROW_GRADE, THROW_HOLD = 700.0, 2, 12
# The soldier's action by MPO classic or not: he throws, he is held, his grab missed (about a second). MPO+, the miss there by RE's
# rule (classic is 6 lower from 0xAA to 0xC4); classic.
#  (Until then the brain knew MPO+'s only and broke off its own throws there.)
THROW_ACTS = {False: (0xBA, 0xB8, 0xB9), True: (0xB4, 0xB2, 0xB3)}
THROW_OFF = 600.0                # mm a second: a man who goes off that fast is not reached with empty hands (GUESS)
KICK_TRIES = 4                  # a try that pressed nothing on a doubt costs nobody anything
# Nearer than this: the lock and the trigger, no first person. All fights of 21/12: begun within 1.5 m the enemy
# was dead after 131 ticks (median) and lost from sight 7 times as often as killed; begun at 4 to 10 m, 29 ticks
NEAR_FIGHT = 2500.0
# With the quick headshot (level 6 up) from 1.5 m on the head: at levels 7 to 10 fights begun with it at 2.5 to 3.5 m were won 64 % of the
# time (59, median 2.5 s), those begun with the lock at 2 to 2.5 m 27 % (43, 3.4 s) and at 1.5 to 2 m 38 % (47, 4.3 s); a press at
# 1.5 to 2.5 m killed 37 % of the time (56). A round of the lock takes about 7 LIFE there.
NEAR_QHS = 1500.0
# Locked, SQUARE down, both sides' logs of 40 rooms tied by the members' own time (their match clocks run at different rates; the
# figures before 22/12 04:00 were tied by those and are withdrawn): LIFE per round 1.2 nearer than 0.8 m (880 rounds), 4.7 from 0.8 to
# 1.5 m, 6.9 from 1.5 to 3 m, 8.0 from 3 to 5 m, 2.0 beyond. A round starts at the muzzle, 772 (AK-47), 824 (id 9), 927 (M16) ahead
# of the eye, and nothing moves it back: who stands nearer is not on its line. So near he
# stands, and at arm's length he goes off while he fires. BLANK_SEES: 1.5 s of rounds that do nothing, then anybody notices (GUESS).
NEAR_STAND, TOO_NEAR, BACK_TO = 3000.0, 1200.0, 2000.0
POINT_BLANK, BLANK_SEES, WAY_TICKS = 900.0, 30, 40
# Locked, rounds in the magazine and none leaves for this long (the longest pause of a level is 1.5 s): let go, IDLE_STEPS off, again.
IDLE_MOST, IDLE_STEPS = 60, 10
LOCK_ASTRAY = 6             # ticks L is held with the man outside its cone and not in the game's lock
STICK_BITS = 0xF0000         # the four directions of the left stick in the game's word of held buttons (work +0x724)
SPOT_TICKS = 5.0            # how far ahead of a running man the view waits for him
# The line of a round ends 32,000 from the muzzle, for the SVD and the Mosin-Nagant 80,000, the laser rifle has no end;
#  0 of 12 presses with the line on the head killed beyond 32 m. Until then he fired up to 45 m.
FIRE_RANGE, FAR_RANGE = 32000.0, {0x0E: 80000.0, 0x0F: 80000.0, 0x12: 1e9}
AUTO_WEAPONS = {0x06, 0x07, 0x08, 0x09, 0x0A, 0x0D, 0x11, 0x21, 0x22, 0x23, 0x24, 0x25}   # WEAPONS.md 3
# Weapon roles (COVERAGE 4.2 item 7, E5-E8, E17): the laser rifle 0x12 fires on taps (COVERAGE E17: held was wrong),
# rapid ones; the SVD scopes at any range from a sniper spot; shotguns close in before firing; the tranquilizers (MK22,
# Mosin-Nagant: stamina, not LIFE) put him to sleep, then a lethal weapon finishes him; the M63 fires long bursts
SNIPER_RIFLES = {0x0E, 0x0F}
SHOTGUNS = {0x0B, 0x0C}
SHOTGUN_RANGE = 9000.0
TRANQ = {0x03, 0x0F}
LASER, M63 = 0x12, 0x0D
MELEE = knives.MELEE
SAA, RPG7 = 0x05, 0x10
# In hand these are at the eye: the view is first person and the stick only turns it, whatever else is pressed.
#  The Mosin-Nagant was in no run:
# it counts as one because the game's code names it with the other two (WEAPONS.md), a GUESS until a run. So they come to hand
# for a shot (or on a sniper spot) and go away before a step.
SHOULDER = SNIPER_RIFLES | {RPG7}
# The magazine reads full at once when a gun is loaded, but it fires only after this many ticks (the trigger down all the time).
#  The others: a GUESS.
LOAD_TICKS = {0x05: 84, 0x08: 32, 0x09: 50, 0x0A: 50}
LOAD_GUESS = 50
# The host's machine keeps everybody's LIFE: his hits count at once, a guest's 0.12 s later; he sees a guest 0.13 s late, a guest him 0.19 s; a hit whose
# shooter is already dead there is dropped. 3 to 4 ticks in every duel. A hosting doll that plays
# gives them back: it answers that much later than its level, all else unchanged (--host-late 0: off).
HOST_LATE = 3
RUN_ACTS = (5, 6, 7)
FAMAS, FAMAS_RUNS = 0x21, (0x32, 0x33)       # it has its own motions
# ticks from the press to the round leaving the gun; the others 3, a GUESS;
# corrected in play by every aimed shot (_watch_shot). A head that moves is judged for that moment.
LEAVES, LEAVES_GUESS = {0x05: 5, 0x08: 3, 0x0C: 5}, 3
# An aimed round in first person flies straight, no chance in it. With the line within 50 mm of the head's centre to the
# side (and 50 up or down) as it left, a press killed 45 of 65 times at 5 to 10 m, 14 of 24 at 10 to 16 m, 7 of 12 at 16 to 32 m; 50 to 110
# to the side 9 of 19, 5 of 13, 0 of 6. Two rounds a press at every distance: four
# from 10 m on were no quicker in the toy duel with a strafing man (12 m: 4.3 s against 3.7, 16 m: 3.9 and 3.8), where recoil is left out.
# In first person a round leaves 3 ticks after the press and then every 4 (80 of 80 with the AK-47, 41 of 41 with the M16); each kicks
# the view by chance, up to 0.7 degrees standing and 0.18 crouched, for ONE tick, then it is back where it was: nothing adds up while SQUARE
# is down (the AK-47 climbs besides, 0.5 to 1.2 degrees a round at grade C, less at B and A, not from S up). So the look
# leaves that tick alone, and on a man who stands the trigger stays down: a further round costs 0.2 s, a new aim 1.4 s.
BURST_TICKS, BURST_STILL, STILL = 8, 24, 300.0
# SHOOTING RANGE: an enemy in sight nearer than this comes before the targets; so does whoever shoots at the doll, for 3 s after the last hit, and a
# fight goes on until he has been out of sight for 3 s [choices]
RANGE_FIGHT, RANGE_HIT, RANGE_LOST = 30000.0, 60, 60
ACT_GUN_BLOW = 0x15           # SQUARE with the gun lowered: a blow with it, 27 ticks
QUICK_TAP, QUICK_GAP = 2, 3    # ticks CIRCLE is down for a quick change, and up before the next one
NOISE_WALKS, NOISE_SECS = 2, 25   # noise places reached, or seconds after noises, without seeing anybody: another floor
UNREADY_MOST = 12             # an aim on the head waits this long for the gun to be ready, then presses all the same
SCOPE_ALONE, SCOPE_NEAR, SCOPE_FAR = 4000.0, 6000.0, 12000.0       # from how far the rifle: no other gun / in hand / in its slot
EYE_STAND = 1614.0          # a standing soldier's eye over his feet; his own while he aims: _eye()
# In first person a round leaves the muzzle, 80 under the eye (28 to 108) and 80 to the right of it (61 to 99),
#  toward the point of the wall the look meets: at the enemy it is still off by that x (1 - his
# distance / the wall's). His head is 95 wide to each side: with the height alone 79 % of the first rounds of a good aim went through it.
MUZZLE = (80.0, 85.0)       # to the right of the eye and under it; by weapon, medians of 82, 58, 8, 5, 2 and 1 first rounds
MUZZLE_OF = {0x0A: (80.0, 87.0), 0x08: (80.0, 104.0), 0x0E: (104.0, 78.0), SAA: (85.0, 87.0), RPG7: (93.0, 37.0), 0x24: (86.0, 104.0)}
# While the arms swing from a round before (status bit 0x2D, for up to 46 ticks with the gun up; lowered it does not run down) the next one flies
# along the barrel, 1.4 to 1.9 degrees off in the middle, the four machine pistols and the Mosin-Nagant always: beside the view's line at any distance.
#  With the bit off 16 of 16 aims through the head hit it, with it on 15 of 23 first rounds and 8 of 21 later ones. The rounds of a
# held trigger hit him anywhere in about one of three to 6 m, one of four or five beyond (149 rounds), the last as often as the second. So the
# trigger stays down to HOLD_NEAR, a second to HOLD_FAR, one round beyond [a choice]; and farther than HOLD_NEAR the first round may wait
# for the arms (_arms_swing).
PUSH_FROM, PUSHES = 10.0, 2  # degrees his body is off the man before a push of the stick turns it; ticks of the push
ARMS_MOVING = 4              # ticks a doll who keeps moving waits for his arms (with 46 the time he may stand ran out, the sights on the head: 15 of 42 aims lost)
BARREL_TICKS, BARREL_GUNS = 46, {0x06, 0x07, 0x11, 0x25, 0x0F}      # (0x0F, the Mosin-Nagant: read in the code only)
HOLD_NEAR, HOLD_FAR, HOLD_TICKS, ONE_ROUND = 6000.0, 12000.0, 60, 5
# RPG-7 then SAA, measured by the RE part (WEAPONS.md): the rocket at the body does 110
# and knocks the target down (0x32 lying, 0x3B able to get up; he stays down until he presses a button); its blast
# hurt the shooter 6 m away (55, knocked down): fire from farther than 8 m. A lying target takes body damage only (24
# at the hips, 48 at hips + 600 along his facing), never a headshot; a standing one dies of one aimed SAA headshot in
# Real Combat. So: QHS on a standing target; the SAA on a downed one (aimed at hips + 600 along his facing, again
# while he lies); the rocket only on a target behind cover (no clear line to his head) beyond 8 m.
RPG_SAA_PROVEN = os.environ.get('MPO_BRAIN_RPG_SAA', '1') == '1'
RPG_MIN_RANGE = 8000.0
# From the press to the knock-down 0.7 s + his distance / 42 m a second (fitted to 11 knock-downs of the rooms to 22/12, 8.7 to 22 m: 0.9 to 1.45 s).
# Until then the rocket went to the chest he had at the press, without a lead: 7 of 14 that left the tube knocked nobody down. Its blast
# still knocked a man down 6 m away, a floor stops it beside him, and past his chest it flies on.
ROCKET_WAIT, ROCKET_SPEED = 0.7, 42000.0
# Grenades: 0x15 frag, 0x16 stun (thrown by the doll), 0x17 chaff, 0x18 smoke, 0x19 the
# Python's own (never thrown). First person (R held): launched along the look, about the look pitch + 7..13 deg, 325
# to 376 units per tick, from 0.8 m ahead at the eye; per tick pos += step (the first tick half a step), step = 0.99 x
# step + (0, -25, 0); it rolls about 0.5 m past the first contact; the blast 55 ticks after it leaves the hand, 13
# ticks after SQUARE's release; no cooking. Flat ranges measured from the thrower: third person 3.9 m, first person
# level 4.9 m: the launch height that fits both is the feet + 1,150 (third person: 0.2 m below the hips).
GRENADES = {0x15, 0x16, 0x17, 0x18, 0x19}       # never a gun for the empty-hand choice
# not guns either: TNT, time bomb, claymore, magazine, shield, GA-KO (WEAPONS.md 3): SQUARE places or pushes
NOT_GUNS = GRENADES | {0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F}
GREN_THROWN = (0x15, 0x16)                       # frag first, then stun
GREN_SPEED = ((-29.0, 341.0), (0.0, 376.0), (70.0, 325.0))    # look pitch (deg) -> launch speed (units / tick)
GREN_ADD = ((-29.0, 9.0), (0.0, 7.0), (70.0, 13.0))           # look pitch (deg) -> launch above the look (deg)
GREN_EYE, GREN_AHEAD, GREN_ROLL = 1150.0, 800.0, 450.0
GREN_CLEAR = 7000.0                             # from its own grenade until it has burst
GREN_LEAVE, GREN_FUSE = 13, 55
GREN_MIN, GREN_MAX = 4000.0, 6700.0              # the place from the thrower (its own blast; the longest arc 6.35 m + roll)
GREN_ALLY = 6000.0                               # no teammate this near the landing place


def me_look(me):
    return [round(math.degrees(yaw_of(me.facing[0], me.facing[2])), 2), round(math.degrees(math.asin(max(-1.0, min(1.0, me.facing[1])))), 2)] if me.facing else None


def _interp(tab, x):
    if x <= tab[0][0]:
        return tab[0][1]
    for (a, va), (b, vb) in zip(tab, tab[1:]):
        if x <= b:
            return va + (vb - va) * (x - a) / (b - a)
    return tab[-1][1]


def grenade_arc(feet, yaw, look_deg, floor_y, ticks=90, factor=1.0):
    """The first person throw's flight from a thrower standing at `feet`, looking at `yaw` and
    `look_deg` (pitch, up > 0), until it falls through `floor_y`: (points, ticks of flight) or (points, None)."""
    a = math.radians(look_deg + _interp(GREN_ADD, look_deg))
    v = _interp(GREN_SPEED, look_deg) * factor                 # (status.throw_factor: the thrower's perk and grade)
    fx, fz = math.sin(yaw), math.cos(yaw)
    x, y, z = feet[0] + fx * GREN_AHEAD, feet[1] + GREN_EYE, feet[2] + fz * GREN_AHEAD
    sh, sy = v * math.cos(a), v * math.sin(a)
    pts = [(x, y, z)]
    k = 0.5
    for t in range(1, ticks + 1):
        nx, ny, nz = x + fx * sh * k, y + sy * k, z + fz * sh * k
        k = 1.0
        if sy < 0 and ny <= floor_y:
            f = (y - floor_y) / max(1e-6, y - ny)
            pts.append((x + (nx - x) * f, floor_y, z + (nz - z) * f))
            return pts, t
        x, y, z = nx, ny, nz
        pts.append((x, y, z))
        sh *= 0.99
        sy = sy * 0.99 - 25.0
    return pts, None


def grenade_reach(factor, _seen={}):
    """The farthest place from the thrower a throw reaches on the level, the roll included."""
    if factor <= 1.0:
        return GREN_MAX
    k = round(factor, 2)
    if k not in _seen:
        _seen[k] = max(math.hypot(a[-1][0], a[-1][2]) for a, t in (grenade_arc((0.0, 0.0, 0.0), 0.0, float(th), 0.0, factor=k) for th in range(0, 60, 2)) if t) \
            + GREN_ROLL - 100.0
    return _seen[k]


class Fight:
    """One engagement's technique state (QHS, STRAFF, LOCKFIRE, FPVAIM, CQC)."""

    def __init__(self, kind, target, tick):
        self.kind = kind
        self.target = target
        self.t0 = tick
        self.phase = 'start'
        self.pt = tick           # phase start
        self.side = 1.0
        self.side_until = tick
        self.err = (0.0, 0.0)    # aim error drawn for this aim (radians yaw, pitch), settles
        self.shots = 0
        self.cycles = 0
        self.crouch_until = -1
        self.unlocked = 0        # ticks he waited for the lock before he steps aside
        self.locked = False      # L held with a lock taken (a taken lock outlasts the reach)
        self.lock_tick = -1
        self.can_lock = False


class MpoBrain(Brain):
    def __init__(self, scenario=None, level=7, auto=False, lo=1, hi=10, number=0, disc='ULUS10290', log_dir=None,
                 shot_dir=None, shot_every=0.5, play=True, doll_names='', seed=None, read_conns=0, max_shots=3000,
                 roam_only=False, test_no_fulton=False, unit_size=3, team='auto', host=None, test_no_flag=False,
                 test_rpgsaa=False, probe_items=False, test_member_change=False, social=True, test_grenade=False):
        self.layout = G.Layout(disc)
        self.disc = disc
        self.game_stick = ''    # this game's memory stick: what it is served of the custom maps decides the mesh (nav.stage_mesh)
        # MPO classic: the menu gates and the white flag find the list actors by the rings (RE session 10), not by a
        # heap scan; MPO+: the harness's gate as before
        self.anchor = MenuAnchor(self.layout.t)
        self.script = MenuScript(anchor=self.anchor, brain=self, scenario=scenario,
                                 shot_dir=os.path.join(shot_dir, 'menu') if shot_dir else None) if scenario else None
        self.level = Level(level, auto=auto, lo=lo, hi=hi, number=number)
        self.rng = random.Random(seed if seed is not None else (number * 7919 + int(time.time())))
        self.play = play
        self.roam_only = roam_only
        self.test_no_fulton = test_no_fulton      # test only: behave as if no death could be fultoned (white flag path)
        self.test_no_flag = test_no_flag          # test only: never raise the white flag (the out-of-soldiers path)
        self.test_rpgsaa = test_rpgsaa            # test only: RPG-7 then SAA whenever the range allows
        self.test_grenade = test_grenade          # test only: no gunfight, walks near an enemy, throws at what it saw
        self.gren = None                          # a grenade throw in progress
        self.gren_next = 0                        # no throw before this tick (cooldown)
        self.gren_eval = 0
        self.gren_watch = None                    # the last throw's result (log only)
        self.probe_items = probe_items            # RE only: log the Kerotan's place candidates (brain/itemprobe.py)
        self.iprobe = None
        self.ktrack = None                        # capture rules: the Kerotan tracker (brain/capture.py)
        self.test_member_change = test_member_change   # measure the member change (RE's open points): swap often
        self.mchange = None
        self.mc_cool = 0
        self.mc_tests = dict(dead=False, double=False)
        self.squad_cur = 0                        # the squad entry in play (squad order; the first spawns first)
        self.squad_life = {}                      # entry -> life fraction when it last left play (unknown = full)
        self.seat_file = None                     # the proxy's seat signal, set by run.py
        self.names_file = None                    # the dolls' names: real players are the others
        self.social = Social(self)                # messages, radio, the "0", salutes, emotes, T-bag (A15 / A16)
        self.social.disabled = not social
        self.roomtools = RoomTools(self)          # the host's notices, RESTART GAME, SEND EJECTION WARNING (BRAIN)
        self.pausemenu = PauseMenu(self)          # the pause menu by its rows' ids and its state, never counted (BRAIN)
        self.playerlist = PlayerList(self)        # one player of a HOST-ONLY MENU list, by its cursor (BRAIN)
        self.squadbar = SquadBar(self)            # the command bar's member list, by its state
        self.teammenu = TeamMenu(self)            # the in-stage TEAM SELECT, by its rows' ids where they can be read
        self.range = ShootRange(self)
        self.kick = Kick(self)                    # EJECT PLAYER: off until proven, the right player or nobody (kick.py)
        self.smoke_seen, self.clouds = False, []
        self.nominee_t = None                     # a member: when the game nominated it for ejection
        self.log_others = False                   # test only: the others' copies in the decision log
        # the game's own noise list instead of the enemies' speed: off until RE's run has read it live (perception.py)
        self.noise_list = os.environ.get('MPO_BRAIN_NOISE_LIST', '1') == '1'       # read in a match: m30
        self.noise_log = []
        self.stick_seen = False                                         # any stick bit read from the game so far
        self.low_until, self.low_at, self.low_n, self.rises = -1, None, 0, 0     # low on purpose until; _low_stuck, _stand_first
        self.stalk_off = 0
        self.load_left = 0                                              # LOAD_TICKS, _weapon
        self.reload_t, self.reload_from, self.reload_up = None, None, 0         # _reload: tick of its last press, of its start; ticks with L down
        self.wp_best = (None, 0.0)                                      # _passed: how near he was to the path's present point
        self.here, self.score = {}, {}                                  # _score_table
        self.own, self.ready_seen = None, False                         # status.py; whether its bits have shown life
        self.white, self.blind_to = 0.0, None                           # flash.py; _blind: where it goes meanwhile
        self.hurt, self.hit_log, self.load_seen = None, [], False       # _feel; status.py's loading bit seen on
        self.shot_watch, self.leaves = None, {}                         # _watch_shot, _leaves
        self.quick_loop = False                                         # _read_quick
        self.step_now, self.knife_grade, self.throw_next = None, None, 0        # status.py; _throw
        self.stay_aims = 0                      # --stay-aims (_qhs)
        self.fight_ticks = None                 # --fight-ticks: the open file
        self.shoulder_ids, self.auto_ids = SHOULDER, AUTO_WEAPONS
        self.heads = {}                         # enemy id -> [(tick, his head as seen)]
        self.host_late = HOST_LATE              # --host-late
        self.muzzle_right = None                # --muzzle-right (_muzzle_off)
        self.round_t, self.gun_was = -999, (0, 0)           # the tick of the last round out of the own gun (_gun)
        self.throws_seen, self.throws_judged = {}, {}                          # _maybe_roll
        self.in_play = {}                       # player -> the tick since which he is in play
        self.throw_factor = 1.0                 # status.py: how much faster his grenades fly
        self.sight_t, self.noise_walks, self.floor = 0, 0, None         # _other_floor
        self.nobody_at = ((0.0, 0.0, 0.0), -1)  # where a noise led him to nobody, and until when he follows none from there
        self.floors, self.over_me = [], 0                               # floors he was on lately; ticks with a noise over or under him
        self.sky = None                                                 # _leave_the_roof
        self.extract_want = -1                                          # _extract_start: until this tick, once the hand is free
        self.still_anchor, self.leave_from, self.leave_until = None, None, 0      # _last_unstick
        self.pad_read, self.pad_sent = 0, set()                         # for the log: _pad_seen
        self.leave_reason = None                  # a member: why its game takes it out of the room (0x1389 .. 0x138C)
        self.traps = Traps(self)                  # the claymore (traps.py)
        self.gaze = Gaze(self)                    # the camera on the d-pad (gaze.py)
        self.answer = Answer(self)                # hit by somebody he does not see (answer.py)
        self.no_gun_ids = NOT_GUNS | MELEE | SHOULDER | {0}
        self.sk_now = None
        self.ghosts = {}                          # enemy id -> [volleys through his head that did nothing, his place, left alone until] (_ghost)
        self.items = Items(self)                  # which item it has in hand, and when (items.py)
        self.seat = {}
        self.seat_mtime = None
        self.seat_done = -1                       # the seq of the last leave order handled
        self.names = None                         # hostnet.names.Names over it, made at the first use
        self.cap_state = self.cap_goal = self.cap_role = self.cap_carrier = None
        self.cap = CapturePlay(self)
        self.ladders = Ladders(self)              # up a ladder and down (ladder.py)
        self.hanging = Hanging(self)              # at an edge (hang.py)
        self.rocket = Rocket(self, RPG7, SAA)     # the second rocket (rocket.py)
        self.burrow = Burrow(self)                # out of a low space, lying (burrow.py)
        self.sides = Sides(self)                  # the order to change sides (sides.py)
        self.said = None                          # the newest answer to an order of the program (event)
        # the host bot (its menu script creates the room): it never leaves; it ends a stalled battle (room rule 3)
        self.host = host if host is not None else bool(scenario and os.path.basename(scenario).startswith('host_'))
        self.room_proc = None                     # a menu procedure of the room rules in progress
        self._end_rows = {}
        self.exit_req = None                      # why the brain ends its instance (runtime exit code 3)
        self.exit_code = None                     # another code than 3 for it (EXIT_EJECTED), given by brain/run.py
        self.leave_tick, self.lobby_t, self.been_on_map = 0, None, False
        self.nat_bad, self.nat_last = 0, None
        self.card_t = None
        self.us_prev = None                       # the emulated clock at the last tick (a restart sends it back)
        self.exit_at = 0
        self.stall_cool = 0
        self.round_end_seen = False
        self.stall_t0 = None
        self.out_t0 = None
        self.unit_size_arg = unit_size
        self.team_pref = team
        self.doll_names = [n for n in doll_names.split(',') if n]
        self.log_dir = log_dir
        self.shot_dir = shot_dir
        self.shot_every = shot_every
        self.max_shots = max_shots
        self.nav = None
        self.perc = None
        self.stick = StickMap()
        self.look = View()
        self.track = open(os.environ['MPO_BRAIN_TRACK'], 'w', buffering=1) if os.environ.get('MPO_BRAIN_TRACK') else None
        self.moves_on = os.environ.get('MPO_BRAIN_STAND', '0') != '1'      # (test only: 1 = he stands between his aims, as until 23/12)
        self.taps = Taps()
        self.snap = None
        self.mode = 'menu'
        self.why = ''
        self.stage = ''
        self.aligned = False
        self.match_tick0 = None
        self.fight = None
        self.goal = None
        self.goal_why = ''
        self.hunt_src = None           # the contact's place a hunt goal was made from
        self.hunt_block = {}           # contact id -> tick until which its place is not hunted (no path)
        self.fight_block = {}          # contact id -> tick until which a stalled fight on him is not taken up again
        self.sleep_block = {}          # contact id -> tick until which a doll that cannot take LIFE leaves him lying
        self.unspawned_t = None        # tick since which a round runs (phase 1 / 2) and the doll has no soldier
        self.offmesh = None            # walking back onto the mesh (BT2)
        self.pnt, self.pnt_n, self.pnt_quiet_until = None, 0, 0     # the game not taking the stick (BT3)
        self.stun_t = None             # tick its own stun began
        self.stun_flicks = self.stun_off = 0
        self.phase_prev = None
        self.round_c = (0, 0)          # counters 11 / 21 at the round's start (round won)
        self.seat_deadline = None      # a seat leave's 30 s
        self.cmd_order = None          # the program's standing order
        self.kick_q, self.kick_fail, self.kick_done_names, self.kick_cool = [], {}, set(), 0
        self.kick_now, self.kick_cover = set(), None
        self.list_gone = {}                       # the lists: name -> ticks without a character
        self.list_stay = {}                       # the lists: name -> (user id, since) of his present stay
        self.room_file, self.room_mtime, self.room_real, self.room_play = None, None, None, False
        self.waiting = Waiting(self)              # nobody real in the room: how the bots wait
        self.told_names, self.told_teams, self.told_failed = {}, {}, False
        self.lists_file, self.lists_mtime, self.lists = None, None, None
        self.seat_leave_t = None       # a leave ordered (seat signal or command file), started on the room's stage
        self.stun_seen = {}            # enemy id -> tick he was seen going down
        self.offmesh_cells = set()
        self.island_tried = []         # island exits already walked to
        self.last_on_mesh = None
        self.spawn_fwd = None          # the way it faced at its last spawn (x, z)
        self.nopath_n, self.nopath_log, self.nopath_until = 0, -10 ** 6, 0
        self.path = []
        self.wp = 0
        self.path_tick = -999
        self.stuck = 0
        self.stuck_n = 0
        self.unstuck_until = -1
        self.unstuck_dir = None
        self.moves = []          # (tick, pos)
        self.last_stick = (0.0, 0.0)
        self.stick_hold = 0
        self.prev_me = None
        self.weapon = (0, 0, 0)  # id, magazine, reserve
        self.weapon_tick = -999
        self.dead_since = None
        self.alive_prev = None
        self.deaths = []
        self.fultons = []
        self.pending_loss = 0
        self.flag = None         # white flag sequence state
        self.flags_raised = []
        self.counters_prev = None
        self.events = []
        self.log_f = None
        self.errors, self.error_kinds = 0, {}
        self.log_level = 'full'                   # 'full' (tests: the judge and the audits read it) or 'lean' (run.py --log)
        self.log_mb = 0                           # the file's limit before it is turned over; 0 = LOG_MB
        self.log_beat = -1e9
        self.last_log_s = -1
        self.shots_taken = 0
        self.last_shot_t = -1
        self.ticks = 0
        self.play_ticks = 0
        self.t_brain = []
        self.leave_req = False
        self.leave_at = 0.0
        self.held = set()
        self.status_line = {}
        self.read_ms = []
        self.pending_events = []
        self.calib_t = 0
        self.clock_last = None
        self.fulton_check = None
        self.flag_cool = 0
        self.unit_size = self.unit_size_arg
        self.life_prev = None
        self.hit_tick = -1
        self.extract_drawn = -2
        self.extract = None
        self.loss_check = None
        self.flag_verify = None
        self.clock_tick = -999
        self.clock_ran = False                   # the round's clock went down in this phase 2 (overtime at 0:00)
        self.overtime_t = None
        self.equip = None
        self.equip_tries = 0
        self.barred, self.barred_tick = (frozenset(), frozenset()), -999
        self.loadout = []
        self.low_ticks = 0
        self.cross_tick = -999
        self.fulton = None
        self._shot_now = False
        self.last_stick_cmd = (0.0, 0.0)

    # ------------------------------------------------------------------ ranges
    @property
    def ranges(self):
        return tuple(Range(n, a, z) for n, a, z in self.layout.fixed(self.ticks + 1))

    # ------------------------------------------------------------------ lifecycle
    def on_start(self, ctx):
        if getattr(self, 'started', False):
            # the runtimes (harness/doll.py, brain/channel.py) call on_start at every launch: a second call is a new
            # instance after a crash (NET soak)
            self.on_instance_restart(ctx, 'a new instance launched by the runtime')
            return
        self.started = True
        if self.script:
            self.script.on_start(ctx)
        if self.log_dir:
            self.log_f = LineLog(os.path.join(self.log_dir, 'decisions.jsonl'),
                                 max_bytes=int((self.log_mb or LOG_MB[self.log_level]) * 1048576), keep=2, tell=ctx.log)
        if self.shot_dir:
            try:
                os.makedirs(self.shot_dir, exist_ok=True)
            except OSError as e:
                ctx.log('no pictures: %s' % e)
                self.shot_dir = None
        ctx.log('mpo brain: level %s%s, disc %s' % (self.level.base, ' AUTO' if self.level.auto else '', self.disc))

    def on_command(self, ctx, line):
        w = line.split()
        if w[0] == 'level' and len(w) > 1:
            if w[1].lower() == 'auto':
                self.level.auto = True
            else:
                self.level.auto = False
                self.level.base = max(1, min(10, int(w[1])))
            self.event('level', level=self.level.base, auto=self.level.auto)
        elif w[0] == 'order' and len(w) > 1:
            self._order(w[1].lower(), line.split(None, 2)[2].strip() if len(w) > 2 else '')
        elif w[0] == 'kick' and len(w) > 1:
            # the host bot ejects a player by name (HOST-ONLY MENU, EJECT PLAYER; the audit of 21/12)
            name = line.split(None, 1)[1].strip()
            if self.kick.order(name, 'command'):
                self.kick_q.append(name)
        elif w[0] == 'kick-now' and len(w) > 1:
            # as `kick`, at once: the host does not go to cover first
            name = line.split(None, 1)[1].strip()
            if self.kick.order(name, 'command, at once'):
                self.kick_q.insert(0, name)
                self.kick_now.add(name.lower())
        elif w[0] == 'vote':
            # MEMORY_MAP 16.3: the only vote is AGAINST an ejection the host started; in our rooms the host is the
            # host bot acting on the owner's order: the dolls never vote (no policy to set)
            self.event('order_refused', order=line.strip(), why='dolls never vote (MEMORY_MAP 16.3)')
        elif w[0] == 'leave':
            # the manager's leave through the command file (a slot removed, no seat signal): exactly as the seat
            # signal's (it was ignored 30 s while the doll played)
            self.event('leave_requested', how='command')
            self._order_leave(self.snap, 'command', in_room=None)
        elif self.roomtools.on_command(line):
            pass                                  # restart-game, warn NAME, notices on|off, notice WORD (roomtools.py)
        elif self.script:
            self.script.on_command(ctx, line)

    # Orders from the program (DESIGN 3.8; the panel / an agent writes `order ...` to the instance's command file):
    # free | objective | hide | defend | follow NAME | target NAME | team red|blue|auto. `loadout` is not an in-match
    # order: the unit's weapons are set in the save before the doll joins (tools/units), so it is refused.
    ORDERS = ('free', 'objective', 'hide', 'defend', 'follow', 'target', 'team', 'loadout')

    def _order(self, what, arg):
        if what not in self.ORDERS:
            self.event('order_refused', order=what, why='unknown')
            return
        if what == 'loadout':
            self.event('order_refused', order=what, why='set in the unit before the match (tools/units), not in play')
            return
        if what == 'team':
            if arg.lower() in ('red', 'blue', 'auto'):
                self.sides.order(arg.lower())
            else:
                self.event('order_refused', order=what, why='team red | blue | auto')
            return
        self.cmd_order = dict(kind=what, arg=arg, t=self.ticks)
        self.event('order', order=what, arg=arg)
        if what == 'free':
            self.cmd_order = None
            self.social.order = None

    def _cmd_order_goal(self, snap, me):
        """The program's standing order, where it makes the doll go (None: as it would). hide: the nearest cover place
        of the stage (nav cover.tsv), crouched there; defend: where it stood when ordered; follow NAME: 3 m behind that
        player; objective: the capture rules' objective (the brain's own capture logic); target NAME: his last known
        place (and he is the preferred target, see _choose_target)."""
        o = self.cmd_order
        if o is None:
            return None
        k = o['kind']
        if k == 'defend':
            o.setdefault('at', tuple(me.pos))
            return 'hold' if dist2d(me.pos, o['at']) < 2500 else o['at']
        if k == 'hide':
            if 'at' not in o:
                cov = [c for c in (self.nav.cover if self.nav else ()) if len(c) >= 3]
                row = min(cov, key=lambda c: dist2d(c, me.pos)) if cov else None
                o['at'] = row[:3] if row else tuple(me.pos)
                o['row'] = row
            return 'hide' if dist2d(me.pos, o['at']) < 1200 else o['at']
        pid = self._pid_of(snap, o['arg']) if o['arg'] else None
        if k == 'follow' and pid is not None:
            w = next((x for x in snap.works if x.id == pid), None)
            if w is not None and w.life > 0:
                d = dist2d(me.pos, w.pos)
                if d < 3000:
                    return 'hold'
                k2 = 1.0 - 3000.0 / d
                return tuple(me.pos[i] + (w.pos[i] - me.pos[i]) * k2 for i in range(3))
        if k == 'target' and pid is not None and pid in self.perc.contacts:
            c = self.perc.contacts[pid]
            return c.pos if c.pos is not None else None
        return None

    def _pid_of(self, snap, name):
        n = name.strip().lower()
        return next((p.id for p in snap.psets.values() if p.name and p.name.strip().lower() == n), None)

    def event(self, _kind, **kw):
        if 'kind' in kw:
            kw['technique'] = kw.pop('kind')
        e = dict(kind=_kind, tick=self.ticks, **kw)
        if _kind in ('order', 'order_refused', 'side_changed', 'side_not_changed'):
            self.said = dict(e, at=int(time.time()))        # status.json brain.said: what became of the program's last order
        self.events.append(e)
        if len(self.events) > 400:
            del self.events[:100]
        self.pending_events.append(e)

    # ------------------------------------------------------------------ tick
    def _tell_error(self, ctx, e):
        """A fault of one tick, for the owner's log: each distinct one (its type and place) in full the first time, after that its count, at
        most one line a minute: a fault in every tick would fill his disk (20 lines a second; the audits of 21 and 22/12). All are counted
        in the status."""
        import traceback
        self.errors += 1
        at = e.__traceback__
        while at.tb_next is not None:
            at = at.tb_next
        k = (type(e).__name__, os.path.basename(at.tb_frame.f_code.co_filename), at.tb_lineno)
        if k not in self.error_kinds and len(self.error_kinds) >= 200:
            return
        now = time.monotonic()
        n, told = self.error_kinds.get(k, (0, None))
        if told is None:
            ctx.log('brain error %d: %s' % (self.errors, ''.join(traceback.format_exception(e)).replace('\n', ' | ')[-700:]))
        elif now - told >= 60.0:
            ctx.log('brain error %s at %s:%d again: %d times' % (*k, n + 1))
        self.error_kinds[k] = (n + 1, now if told is None or now - told >= 60.0 else told)

    def on_tick(self, ctx, mem):
        try:
            self._on_tick(ctx, mem)
        except (ConnectionError, TimeoutError):
            raise                               # transport: the runtime reconnects or restarts
        except Exception as e:  # noqa: BLE001 (a bug in one tick must not restart the instance)
            if isinstance(e, OSError) and e.errno in SOCKET_ERRNOS:
                raise                           # the debugger's socket. Any other OSError is a file's (a full disk, no
                #                                 rights): it must never end the room (the audit of 21/12)
            self._tell_error(ctx, e)
            ctx.pad.release()
            ctx.pad.stick(0, 0)

    def on_instance_restart(self, ctx, how='the runtime restarted the instance'):
        """NET's soak: the runtime restarted the game instance under the brain (a crash); the new one
        sits on the title screen and the brain's menu path, room, squad and match state are gone. The brain ends its
        run (runtime exit code 3, as for any return), so that the owner (mpodoll-manager / HOSTOPS) starts the doll
        fresh, on its other instance with its own address."""
        if self.exit_req is None or not str(self.exit_req).startswith('instance restarted'):
            self.event('instance_restarted', how=how, stage=self.stage, ticks=self.ticks, mode=self.mode)
            self.exit_req, self.exit_at = 'instance restarted under the brain (%s): start fresh' % how, self.ticks
            self.exit_code = self.EXIT_RESTARTED

    def _on_tick(self, ctx, mem):
        t0 = time.perf_counter()
        self.ticks += 1
        # a new instance under the brain (also told by on_start's second call): its emulated clock starts again
        us = getattr(ctx, 'us', None)
        if isinstance(us, (int, float)):
            if self.us_prev is not None and us < self.us_prev - 10_000_000:
                self.on_instance_restart(ctx, 'the emulated clock went back from %.0f s to %.0f s'
                                         % (self.us_prev / 1e6, us / 1e6))
            self.us_prev = us
        if self.exit_req is not None and str(self.exit_req).startswith('instance restarted'):
            ctx.pad.release()
            ctx.pad.stick(0, 0)
            return
        if self.leave_at and not self.leave_req and time.monotonic() >= self.leave_at:
            self.leave_req = True
            self.event('leave_requested', how='timer')
        snap = self.layout.decode(mem, ctx.read)
        self.snap = snap
        self._pad_seen(ctx, snap)
        if self.script is not None and not self._script_done() and \
                (self.seat_leave_t is not None and self._on_map(snap) or self.waiting.cut_join(snap)):
            # a leave ordered while joining: the join's last steps (rule card, team) are cut short, END BATTLE now; nobody
            # real in the room: they would answer the card the doll waits at (waiting.py)
            st = self.script.gate_state
            self.event('join_cut_short', step=st['i'] if st else None, of=len(self.script.gated))
            if st is None:
                self.script.gate_state = st = {'i': 0, 'phase': 'pre', 'next_shot': 0}
            st['i'] = len(self.script.gated)
        script_busy = self.script is not None and not self._script_done()
        self._no_room(snap)
        self._port_refused(ctx, snap)
        self._tell_names(snap)
        if self.ticks % 20 == 0:
            self._score_table(snap)
        if self.seat_file and self.ticks % 10 == 0:
            self._seat_signal(ctx, snap)
        if self.probe_items and snap.in_match and self.nav and self.nav.dir:
            self._probe_items(ctx, snap)
        if not script_busy and self._room_rules(ctx, snap):
            if self.social.proc is not None:
                self.social.abort('room rule')
            self.mode = 'room'
            self.idle_since = self.ticks          # menu presses
            held = self.taps.apply(set())
            ctx.pad.release()
            if held:
                ctx.pad.hold(*held)
            ctx.pad.stick(0, 0)
            self._shots(ctx, snap)
            self._log(ctx, snap)
            return
        if script_busy or not snap.in_match or not self.play:
            if self.script and script_busy:
                self.script.on_tick(ctx, mem)
                self.mode = 'menu'
            else:
                self.mode = 'menu' if not snap.in_match else 'idle'
                # the team menu waits for every player, a standing host (--no-play) too
                if self.script is not None and self._script_done() and self.waiting.hold(snap):
                    self.mode = 'waiting'
                elif self.script is not None and self._script_done() and self.teammenu.step(ctx, snap):
                    self.mode = 'team'
                else:
                    self._menu_idle(ctx, snap)
                held = self.taps.apply(set())
                held, st = self._anti_idle(snap, held, (0.0, 0.0)) if not script_busy else (held, (0.0, 0.0))
                ctx.pad.release()
                if held:
                    ctx.pad.hold(*held)
                ctx.pad.stick(*st)
                if snap.in_match or (self.script is not None and self._script_done()):
                    self._shots(ctx, snap)
            self._log(ctx, snap)
            return
        if not self.aligned:
            self.aligned = True
            try:
                ctx.align_on_change(self.layout.a['tick'], offset_us=1000)
            except Exception as e:  # noqa: BLE001
                ctx.log('align failed: %s' % e)
        if snap.stage != self.stage:
            self._stage(ctx, snap)
        if self.teammenu.in_play(ctx, snap):
            self.mode = 'team'
            self.idle_since = self.ticks
            ctx.pad.release()
            held = self.taps.apply(set())
            if held:
                ctx.pad.hold(*held)
            ctx.pad.stick(0, 0)
            self._shots(ctx, snap)
            self._log(ctx, snap)
            return
        self.play_ticks += 1
        held = set()
        sx = sy = 0.0
        try:
            held, (sx, sy) = self._play(ctx, snap)
            look = self.gaze.dpad(snap, snap.me, self.sk_now, held) if self.sk_now is not None and snap.me is not None else None
            if look:
                held = set(held) | {look}
        except Exception as e:  # noqa: BLE001 (one bad tick must not stop the doll)
            self._tell_error(ctx, e)
        held = self.taps.apply(set(held))
        if 'cross' in held and not getattr(self, 'rolling', False):
            sx = sy = 0.0                      # CROSS with the stick held is a roll: only on purpose
        if self._pad_not_taking(snap, (sx, sy), ctx):
            held, sx, sy = set(), 0.0, 0.0
        self._own_ejection(snap)
        held, (sx, sy) = self._anti_idle(snap, held, (sx, sy))
        ctx.pad.release()
        if held:
            ctx.pad.hold(*held)
        ctx.pad.stick(sx, sy)
        self.held = held
        self.last_stick_cmd = (sx, sy)
        self.t_brain = (self.t_brain + [time.perf_counter() - t0])[-200:]
        if self.track and snap.me is not None:             # (test only, MPO_BRAIN_TRACK=FILE: where everybody is in this game, every tick, by the wall clock)
            self.track.write(json.dumps([round(time.time(), 4), self.ticks, snap.my_id, [int(v) for v in snap.me.pos], snap.me.life, snap.me.act, me_look(snap.me),
                                         [[w.id, [int(v) for v in w.pos], [int(v) for v in w.head], w.life, w.act] for w in snap.works if w.id not in (0xFF, snap.my_id)]]) + '\n')
        self._shots(ctx, snap)
        self._log(ctx, snap)

    # brain/run.py's exit codes besides 0 stopped, 2 restart budget spent, 3 the brain ended the game (agreed with
    # HOSTOPS, 21/12): ejected = the seat stays empty until the owner asks; restarted = a crash, a fresh start
    EXIT_EJECTED, EXIT_RESTARTED, EXIT_NO_ROOM, EXIT_PORT = 4, 5, 6, 11        # (7 to 10: mpohost-run's own)
    LEAVE_REASONS = {0x1389: 'host connection lost', 0x138A: 'kicked by the host', 0x138B: 'inactivity',
                     0x138C: 'killing teammates'}
    EJECT_REASONS = (0x138A, 0x138B, 0x138C)

    def _own_ejection(self, snap):
        """An ejected doll ends its run with its own exit code (4): its seat stays empty until the owner adds it again. The game shows a member nothing
        but the nomination line: m26's BRDOLLA, ejected, stayed on the map alone for 3.5 minutes, no screen, the clock
        running. So: kill feed 0x31 from itself (nominated) and no 0x33 (voted down)
        within 8 s (the vote runs 5 s, MEMORY_MAP 16.3, m26); or an 0x14 line to itself. With KICK TYPE
        IMMEDIATE only the match manager's leave reason tells it."""
        if self.host or self.exit_req is not None:
            return
        if self.leave_req or self.seat_leave_t is not None or self.room_proc is not None \
                or not (snap.ok and snap.in_match):
            self.nominee_t = None                # leaving by END BATTLE, or the room ended: never an ejection
            return
        # the game's own word (RE 21/12, not seen in a run yet): the match manager's leave reason, on both KICK
        # TYPEs; the first one is kept. A lost host is not an ejection: that end is left to the rules above it
        r = getattr(snap, 'leave_reason', 0)
        if r and self.leave_reason is None:
            self.leave_reason, self.leave_tick = r, self.ticks
            self.event('leave_reason', code=hex(r), why=self.LEAVE_REASONS.get(r, 'unknown'), stage=self.stage)
            self._shot_now = True
            if r in self.EJECT_REASONS:
                self.nominee_t = self.ticks - 160
        for e in self.pending_events:
            if e.get('kind') != 'message_heard' or e.get('list') != 'system':
                continue
            c = e.get('code')
            if c == 0x31 and e.get('sender') == snap.my_id:
                self.nominee_t = self.ticks
            elif c == 0x33 and e.get('sender') == snap.my_id:
                self.nominee_t = None
            elif c == 0x14 and e.get('target') == snap.my_id:
                self.nominee_t = self.ticks - 160
        if self.nominee_t is not None and self.ticks - self.nominee_t >= 160:
            self.nominee_t = None
            self.event('ejected', stage=self.stage, mode=self.mode)
            self._shot_now = True
            self.exit_req, self.exit_at, self.exit_code = 'ejected from the room', self.ticks + 20, self.EXIT_EJECTED

    def _no_room(self, snap):
        """Not in a room any more, or never got in, and nobody asked for it (the code audit's M2: such a doll stood in the
        lobby to the end of the run, counted as running): its run ends with its own exit code (6), so that the owner
        starts it again. 20 s back in the lobby after a map; 2 minutes in it after the join's last step; 20 s on the map
        after the game's word that the host is gone."""
        if self.exit_req is not None or self.room_proc is not None or not snap.ok:
            return
        if self.script is not None and getattr(self.script, 'failed', None):
            self._end_without_room('the menus: ' + self.script.failed)
            return
        lobby = snap.stage == 'ntmenu2' and self.script is not None and self._script_done()
        if not lobby:
            self.lobby_t = None
            self.been_on_map = self.been_on_map or bool(snap.in_match)
            if self.leave_reason == 0x1389 and self.ticks - self.leave_tick >= 400:
                self._end_without_room('the connection to the host was lost')
            return
        if self.lobby_t is None:
            self.lobby_t = self.ticks
        if self.ticks - self.lobby_t >= (400 if self.been_on_map else 2400):
            self._end_without_room('back in the lobby without an order' if self.been_on_map else
                                   'the join did not lead into a room')

    def _port_refused(self, ctx, snap):
        """P519, "Cannot create game in the current network environment": the game tested its UDP port while connecting and
        stays on that message, never at the lobby (NET, hostnet/natstatus.py).
        The host's run ends with exit code 11 and says so. A doll's test goes to the doll gate next to it."""
        if self.host is False or snap.stage != 'ntmenu2' or self.ticks % 20 or self.exit_req is not None \
                or getattr(self, 'been_on_map', False):
            return
        at = self.layout.t.a.get('stage_base')
        try:
            u32 = lambda a: struct.unpack('<I', ctx.read(a, 4))[0]
            st = natstatus.nat_status(u32, lambda a: struct.unpack('<H', ctx.read(a, 2))[0], u32(at), self.disc) if at else None
        except (ConnectionError, TimeoutError):
            raise
        except Exception:  # noqa: BLE001 (a read across a module change)
            return
        self.nat_bad = self.nat_bad + 1 if natstatus.refused(st) else 0
        if st and st != self.nat_last:
            self.nat_last = st
            self.event('port_test', status=hex(st), says=natstatus.words(st), refused=natstatus.refused(st))
        if self.nat_bad >= 3:
            why = 'the game refused its network (%s): %s' % (natstatus.code(st), natstatus.words(st))
            self.event('port_refused', status=hex(st), says=natstatus.words(st))
            self._shot_now = True
            self.exit_req, self.exit_at, self.exit_code = why, self.ticks + 20, self.EXIT_PORT

    def _end_without_room(self, why):
        self.event('no_room', why=why, leave_reason=self.leave_reason, stage=self.stage)
        self._shot_now = True
        self.exit_req, self.exit_at, self.exit_code = why, self.ticks + 20, self.EXIT_NO_ROOM

    def _pad_not_taking(self, snap, stick, ctx=None):
        """BT3 (map audit, room 0506): the host pushed the stick for 28 s standing (action 0x1) without moving, after
        the other player had left, its unstuck pressing TRIANGLE every 2.5 s. Pushed 6 s (the unstuck's random ways
        included: a wall lets one of them move) with the action standing and not 15 cm moved: the game does not take the
        pad (a lone player held, a screen up, no floor under it). Logged with what the doll sees, then no input for 5 s,
        and again; the stall rule (rule 3) ends a battle left with one side."""
        me = snap.me
        if self.ticks < self.pnt_quiet_until:
            return True
        pushing = math.hypot(*stick) >= 0.5
        if me is None or me.act != self.layout.t.act_stand or (self.pnt is not None and
                                                                dist2d(self.pnt[1], me.pos) > 150):
            self.pnt = None
            return False
        if self.pnt is None:
            if pushing:
                self.pnt = [self.ticks, me.pos, self.ticks]
            return False
        if pushing:
            self.pnt[2] = self.ticks
        elif self.ticks - self.pnt[2] > 20:
            self.pnt = None                      # stopped pushing on its own (a fight, a menu procedure)
            return False
        if self.ticks - self.pnt[0] < 120:
            return False
        self.pnt_n += 1
        if self.pnt_n == 1 or self.pnt_n % 10 == 0:
            self.event('pad_not_taking', n=self.pnt_n, pos=[int(v) for v in me.pos], phase=snap.room.phase if snap.room
                       else None, secs_left=snap.room.secs_left if snap.room else None,
                       clock_running=self._clock_live(snap.room), playing=len(self._playing(snap)),
                       mode=self.mode, offmesh=self.offmesh is not None,
                       menu=self.pausemenu.brief(self.pausemenu.read(ctx)) if ctx is not None else None)
            self._shot_now = True
        self.pnt = None
        self.pnt_quiet_until = self.ticks + 100
        return True

    IDLE_LIMIT = 2400            # 120 s: the game ejects a player still for 300 s when EJECT FOR BEING INACTIVE is on,
    #                              whether the round's clock runs or not

    def _anti_idle(self, snap, held, stick):
        """No state may leave the doll without input in a room for long: waiting for a round, spectating, out of
        soldiers, standing as the host's target. After IDLE_LIMIT ticks without input on the map: a few steps in a
        random direction (8 ticks of stick), logged."""
        if held or abs(stick[0]) > 0.2 or abs(stick[1]) > 0.2:
            self.idle_since = self.ticks
            return held, stick
        if not (snap.ok and snap.in_match):
            self.idle_since = self.ticks
            return held, stick
        if getattr(self, 'idle_since', None) is None:
            self.idle_since = self.ticks
        # the game's own warning on the doll's kill feed: "You will be ejected in 10 seconds (inactivity)" (list 2,
        # code 0x15, targeted at it): move at once
        for e in self.pending_events:
            if e.get('kind') == 'message_heard' and e.get('code') == 0x15 and e.get('list') == 'system' \
                    and e.get('target') == snap.my_id and self.ticks - self.idle_since < self.IDLE_LIMIT:
                self.idle_since = self.ticks - self.IDLE_LIMIT
                self.event('idle_warning_heard')
        idle = self.ticks - self.idle_since
        if idle >= self.IDLE_LIMIT:
            if idle == self.IDLE_LIMIT:
                a = self.rng.uniform(0, 2 * math.pi)
                self.idle_dir = (math.sin(a), math.cos(a))
                self.event('anti_idle', idle_s=round(idle / 20.0), mode=self.mode)
            if idle < self.IDLE_LIMIT + 8:
                return held, getattr(self, 'idle_dir', (0.0, 1.0))
            self.idle_since = self.ticks
        return held, stick

    def _script_done(self):
        s = self.script
        if getattr(getattr(s, 'way', None), 'done', False):       # (whatever steps the scenario lists: with none this never said yes,
            return True                                          # and the bots stood still in HOSTOPS's f_plus1 and f_mpo2)
        if s.gated:
            st = s.gate_state
            return st is not None and st['i'] >= len(s.gated)
        return False

    def _social_call(self, name, *a):
        """The social module's calls: one fault turns it off for the match (logged), the doll plays on."""
        if self.social.disabled:
            return None
        try:
            return getattr(self.social, name)(*a)
        except Exception:  # noqa: BLE001
            import traceback
            self.social.disabled = True
            self.social.proc = None
            self.event('social_error', call=name, error=traceback.format_exc().replace('\n', ' | ')[-500:])
            return None

    def _menu_idle(self, ctx, snap):
        """After the menu script, on a map stage but not playing: at a round's end (room phase past 2: results,
        the next round's card) CIRCLE now and then, as a player confirms the screens."""
        if not (self.script is not None and self._script_done() and snap.ok and snap.room
                and snap.stage not in ('ntmenu2', '')):
            self.unspawned_t = None
            return
        if snap.in_match:
            self.unspawned_t = None
            return
        if snap.room.phase in (1, 2):
            # a round begun but no soldier of its own for 5 s: a card waits for its OK (m13's host, round 3 of a
            # SHOOTING RANGE: not spawned 50 s at phase 2, the clock stopped, until a CIRCLE of the room rule)
            if self.unspawned_t is None:
                self.unspawned_t, self.card_t = self.ticks, None
            # the card read as up: its OK 1 s later, as somebody who knows it, then every second. The soldier spawns 2.5 s
            # after the map instead of 9 (BRAIN's probes ml2 / ml3). Not readable: after 5 s, every 4 s
            up = self._card_up(ctx)
            self.card_t = None if not up else self.card_t if self.card_t is not None else self.ticks
            if up and self.ticks - self.card_t >= 20 and (self.ticks - self.card_t) % 20 == 0 or \
                    up is None and self.ticks - self.unspawned_t >= 100 and self.ticks % 80 == 0:
                self.taps.tap('circle')
                self.event('confirm_screen', phase=snap.room.phase, why='not spawned')
                self._shot_now = True
            return
        self.unspawned_t = None
        if self.play and self.ticks % 80 == 0 and self._card_up(ctx) is not False:
            self.taps.tap('circle')
            self.event('confirm_screen', phase=snap.room.phase)
            self._shot_now = True

    def _card_up(self, ctx):
        """Whether one of the big screens (rule card, results) waits for its OK, by the pause screen's own word (MEMORY_MAP
        16.4); None where it cannot be read (MPO classic)."""
        m = None if self.layout.t.classic else self.pausemenu.read(ctx)
        return None if m is None else bool(m.get('busy', 0) & BIG_SCREENS)

    def _stage(self, ctx, snap):
        self.stage = snap.stage
        d, version, sha = None, '', ''
        try:
            d, version, sha = stage_mesh(snap.stage, self.disc, self.game_stick) if self.game_stick else (stage_dir(snap.stage, self.disc), '', '')
            if sha and not d:
                ctx.log('nav: no mesh for this version of %s (%s)' % (snap.stage, sha[:12]))
                self.event('map_unknown', stage=snap.stage, sha256=sha)
            if self.nav is None:
                self.nav = Nav()
            if d:
                r = self.nav.load(d)
                ctx.log('nav %s: %s' % (d, r))
        except (OSError, RuntimeError, ValueError) as e:
            ctx.log('nav %s: %s' % (d, e))
            self.event('nav_failed', dir=d, error=str(e)[:160])
            d = None
        if not d:
            ctx.log('no nav data for stage %s: the doll walks by sight only' % snap.stage)
            if self.nav is not None:
                self.nav.dir = None
        self.perc = Perception(self.nav if d else None, self.rng)
        self.path, self.goal = [], None
        self.traps.reset()
        self.match_tick0 = self.ticks
        self.event('stage', stage=snap.stage, nav=d, **({'version': version, 'sha256': sha} if sha else {}))

    # ------------------------------------------------------------------ play
    def _play(self, ctx, snap):
        me = snap.me
        self.ctx_now = ctx
        rule = snap.rule
        foe = self.fight.target.id if self.fight else None
        sk = self.level.skill(foe)
        if self.host and self.host_late:
            sk = replace(sk, react=sk.react + self.host_late)
        self.sk_now = sk
        self._weapon(ctx, me)
        self._counters(snap)
        self._auto_level(snap)
        self._social_call('tick', ctx, snap)
        if self.gren_watch is not None:
            self._grenade_watch(ctx, snap, me)
        # own life and death (Real Combat first: the fulton window is short)
        alive = not me.dead
        if self.life_prev is not None and 0 < me.life < self.life_prev:
            self.hit_tick = self.ticks
            self.hit_ticks = (getattr(self, 'hit_ticks', []) + [self.ticks])[-6:]
            self.hit_log = (self.hit_log + [(self.ticks, self.life_prev - me.life)])[-10:]
        self.life_prev = me.life
        if self.alive_prev is True and not alive:
            self._on_death(ctx, snap)
        if self.alive_prev is False and alive:
            # death -> respawn in game ticks (the brain's ticks follow the game's clock): the game's own delay, about
            # 200 ticks (m14, m15); the victims' death camera lasts this long
            dt = getattr(self, 'death_tick', None)
            self.event('respawn', pos=[int(v) for v in me.pos], life=me.life,
                       after_ticks=None if dt is None else self.ticks - dt)
            self.death_tick = None
            self.spawn_fwd = (me.facing[0], me.facing[2]) if me.facing else None
            self.offmesh = None
            # after a death the next available member of the squad comes in; the dead one is
            # whole again in VR, lost in Real Combat (its flag 0x200)
            self.squad_life[self.squad_cur] = 1.0
            sq = self._squad(ctx) if self.layout.t.member_change else None
            if sq:
                avail = [i for i, f in enumerate(sq) if f & 0x100 and not f & 0x200]
                nxt = [i for i in avail if i > self.squad_cur] + [i for i in avail if i <= self.squad_cur]
                if nxt:
                    self.squad_cur = nxt[0]
            if getattr(me, 'member', None) is not None and self.layout.t.member_change:
                self.squad_cur = me.member               # as the game has it (work +0xF98)
            self.moves = []
            self.prev_me = None
            self.stuck = 0
            self.equip, self.equip_tries = None, 0
            self.weapon_tick = -999
            self.dead_since = None
            self.fight = None
            self.gren = None
            self.answer.on = None
            self.roll, self.rolling, self.down_t = None, False, None
            self.path = []
            self.look.reset()
            self.taps.clear()
        self.alive_prev = alive
        if self.spawn_fwd is None and alive and me.facing:
            self.spawn_fwd = (me.facing[0], me.facing[2])
        rc = self._real_combat(ctx, snap)
        if rc is not None:
            self.mode = 'realcombat'
            return rc
        # the round's clock: players are frozen until it runs (room phase 2, seconds left moving); once it
        # has run, 0:00 still in phase 2 is the game's overtime (BT5: a tied TEAM CAPTURE MISSION round stays in
        # play at 0:00): live play, the capture rules push hardest then
        clk = self._clock(snap.room)
        if clk == 'overtime' and self.overtime_t is None:
            self.overtime_t = self.ticks
            ps0 = snap.psets.get(snap.my_id)
            self.event('overtime', rule=snap.rule, stage=self.stage,
                       counters=[ps0.round[11], ps0.round[21]] if ps0 else None)
            self._shot_now = True
        elif clk != 'overtime':
            self.overtime_t = None
        # the round's end (phase 2 -> 4): a VICTORY or a BITTER DEFEAT by the result (A16, the audit of 21/12)
        ph = snap.room.phase if snap.room else None
        ps = snap.psets.get(snap.my_id)
        if ph == 2 and self.phase_prev != 2 and ps is not None:
            self.round_c = (ps.round[11], ps.round[21])
        if ph == 4 and self.phase_prev == 2 and alive:
            self._social_call('end_of_round')
        self.phase_prev = ph
        self.cap.track(ctx, snap)                 # capture rules: the Kerotan, each tick (brain/capture.py)
        if not snap.room or snap.room.phase != 2 or clk == 'frozen':
            self.mode = 'wait'
            if alive and ph in (3, 4) and (self.social.proc is not None or self.social.queue):
                r = self._social_call('step', ctx, snap, me) if self.social.proc is not None \
                    else self._social_call('want', ctx, snap, me)
                if r is not None:
                    self.mode = 'social'
                    return r
            return set(), (0.0, 0.0)
        if self.mchange:
            return self._member_change_step(ctx, snap, me)
        if self.social.proc is not None:
            r = self._social_call('step', ctx, snap, me)
            if r is not None:
                self.mode = 'social'
                return r
        if not alive:
            self.mode = 'dead'
            if self.dead_since is None:
                self.dead_since = self.ticks
            if self.test_member_change and not self.mc_tests['dead'] and self.ticks - self.dead_since > 40 \
                    and self._member_change_ok(ctx, snap, dead=True):
                self.mc_tests['dead'] = True
                return self._start_member_change(ctx, snap, me, 'test: while dead')
            r = self._social_call('dead', ctx, snap, me)        # a look at the pause menu now and then (chatter.py)
            if r is not None:
                self.mode = 'social'
                return r
            # DEATHMATCH: the next soldier spawns by himself about 10.5 s after a death, no menu;
            #  a screen still up after 20 s gets a CIRCLE now and then
            if self.ticks - self.dead_since > 400 and self.ticks % 60 == 0:
                self.taps.tap('circle')
            return set(), (0.0, 0.0)
        nf = len(self.perc.firsts)
        noises = None
        if self.noise_list or self.log_others:
            noises = read_noises(ctx, self.disc)
            if self.log_others and noises:
                self.noise_log = (self.noise_log + [(self.ticks, lv, [int(v) for v in p]) for lv, p in noises])[-40:]
        if self.ticks % 4 == 0:                                     # they stand for seconds: a few reads, 5 times a second
            self.clouds = smoke.read(ctx, self.layout.t, self.disc, self.stage)
        clouds = self.clouds
        if self.ticks % 2 == 0:
            w = flash.white(ctx, self.layout.t, self.disc, self.stage)
            if (w > 0) != (self.white > 0):
                self.event('flashed' if w > 0 else 'flash_over', opacity=round(w))
            self.white = w
        self.own = status.read(ctx, self.disc, me.slot)
        self.ready_seen = self.ready_seen or bool(self.own and self.own.ready)
        self.load_seen = self.load_seen or bool(self.own and self.own.loading)
        self.step_now = status.step(ctx, me) if self.fight else None
        # for the record of a shot: how long each is in play (no damage given or taken in the first 20 ticks after a spawn)
        gone = (self.layout.t.act_dead, self.layout.t.act_unspawned)
        self.in_play = {w.id: self.in_play.get(w.id, self.ticks) for w in list(snap.works) + [me] if w.act not in gone and w.life > 0}
        if self.ticks % 100 == 0 or self.knife_grade is None and self.ticks % 10 == 0:
            self.knife_grade = status.knife(ctx, me)
            self.throw_factor = status.throw_factor(ctx, me, self._status_word(ctx))
        if bool(clouds) != self.smoke_seen:
            self.smoke_seen = bool(clouds)
            self.event('smoke', clouds=[[int(v) for v in c] + [int(r), life] for c, r, life in clouds])
        self.gaze.see(snap)
        self.perc.update(self.ticks, snap, sk, noises if self.noise_list else None, clouds, flash.sees(self.white))
        for tk, pid, why, d, part, eye, at in self.perc.firsts[nf:]:
            # the audit's record: a probe re-tests the line offline
            self.event('first_sight', target=pid, how=why, dist=d, line_to=part, eye=list(eye), at=list(at),
                       stage=self.stage, sight=N.SIGHT_NAMES[N.SIGHT], fpv=me.fpv, view=self._view_of(snap, me))
            self._social_call('first_sight', snap, pid)
        self._observe_motion(snap, me)
        self._stuns(snap, me)
        self._feel(me)
        self._watch_shot(ctx, snap, me)
        if self.stun_t is not None and (me.act in self._stun_acts() or me.down):
            self.mode = 'down'
            return set(), self._shake_off(sk)
        self._last_unstick(snap, me)
        self.sides.tick(snap, me, ctx)
        r = self.ladders.hang(me) or self.hanging.step(snap, me)      # before the off-mesh rule, a fight, any CROSS: that lets go
        if r is not None:
            self.mode = 'ladder'
            return r
        if self.leave_req and not self.flag:
            pass
        if self.stick.samples[1.0][2] < 6 and self.calib_t < 24 and not self.perc.visible():
            # learn the stick's world mapping first (an earlier bot of the project: two pushes): up, then right, held still
            self.calib_t += 1
            self.mode = 'calib'
            st = (0.0, 1.0) if self.calib_t <= 12 else (1.0, 0.0)
            self._remember_stick(st)
            if self.calib_t == 24:
                self.event('stick_calibrated', hand=self.stick.hand, offset_deg=round(math.degrees(self.stick.offset), 1),
                           samples=self.stick.samples[1.0][2])
            return set(), st
        mc = self._maybe_member_change(ctx, snap, me, sk)
        if mc is not None:
            return mc
        ex = self._maybe_extract(snap, me, sk)
        if ex is not None:
            self.mode = 'realcombat'
            return ex
        eq = self._equip(snap, me)
        self._item_in_hand(ctx, me)
        if eq is None and self.items.step(snap, me):
            eq = self._equip(snap, me)           # an item's wheel, the same presses as a weapon's
        if eq is not None:
            self.mode = 'equip'
            return self._while_walking(snap, me, sk, eq)

        self._reload(me)
        if self.load_left > 0 and not (self.weapon[0] == SAA and self._runs(me)):
            self.load_left -= 1
        if self.sky is not None:
            self.mode, self.fight = 'realcombat', None
            return self._to_sky(snap, me, sk)

        if self.items.test is not None:
            self.fight, self.mode = None, 'test item'      # test only (--test-item): stands still with it
            return set(), (0.0, 0.0)
        if not self.seat_play():
            # no real player in the room (seat signal `play` false): the dolls do not play a round alone (DESIGN
            # 2.4); a few steps every 2 minutes so that EJECT FOR BEING INACTIVE (5 minutes still) never fires
            self.fight = None
            self.mode = 'spectate'
            if self.ticks % 2400 < 24:
                if self.ticks % 2400 == 0:
                    a = self.rng.uniform(0, 2 * math.pi)
                    self.spectate_dir = (math.sin(a), math.cos(a))
                return self._move_dir(snap, me, getattr(self, 'spectate_dir', (0.0, 1.0)), set())
            return set(), (0.0, 0.0)
        if rule in (G.CHAT, 6) or self.roam_only:
            # CHAT ROOM: free movement, no winner, no fight; the id is 6
            self.fight = None
            r = self._social_call('want', ctx, snap, me)
            if r is not None:
                self.mode = 'social'
                return r
            self.mode = 'roam'
            return self._move_to_goal(snap, me, sk, 'roam')
        if self.white >= flash.BLIND:
            return self._blind(snap, me, sk)
        self.blind_to = None
        if rule == G.SR:
            # SHOOTING RANGE: two teams shoot the 32 targets. A kill gives no point, but who loses a soldier loses two of his team's
            # locked targets, and the players do fight there: a doll that did not looked empty (24/12, two players)
            if not self._range_fight(me, sk):
                self.fight = None
                return self.range.step(ctx, snap, me, sk)
            self.range.leave()
        if rule in (G.CM, G.TCM) and self.nav and self.nav.dir:
            self.cap.decide(snap, me)
        # targets
        if self.perc.visible() or not self.sight_t:
            self.sight_t, self.noise_walks, self.floor = self.ticks, 0, None
        vis = [c for c in self.perc.visible() if self.perc.reacted(c, self.ticks, self._react(me, c, sk))]
        if rule in (G.CM, G.TCM):
            vis = self.cap.targets(me, vis)       # bringing or fetching the Kerotan: only the enemies in its way
        if self.test_grenade:
            vis = []                              # test only: no gunfight (the grenade throws' proof)
        w = self.gren_watch
        if w is not None and self.gren is None and not vis and self.ticks - w['release'] <= GREN_LEAVE + GREN_FUSE + 2 \
                and dist2d(me.pos, w['rest']) < GREN_CLEAR:
            # its own grenade has not burst yet: no way back toward it (m36: three of 15 times within 2.4 m of its place at the blast, five within 4 m)
            self.mode = 'grenade'
            return self._move_dir(snap, me, (me.pos[0] - w['rest'][0], me.pos[2] - w['rest'][2]), set())
        if self.gren is not None:
            r = self._grenade_step(snap, me, sk, vis)
            if r is not None:
                self.mode = 'grenade'
                return r
        self.traps.look(ctx, snap, me)
        r = self.traps.step(snap, me, vis) or self.rocket.step(snap, me, vis)
        if r is not None:
            self.mode = 'trap'
            return r
        r = self._get_up(snap, me, sk)
        if r is not None:
            self.mode = 'down'
            return r
        if getattr(self, 'roll', None) is not None:
            r = self._roll_step(snap, me)
            if r is not None:
                self.mode = 'roll'
                return r
        r = self._maybe_roll(snap, me, sk, vis)
        if r is not None:
            self.mode = 'roll'
            return r
        if self.fight and (self.fight.target.id not in self.perc.contacts or
                           self.ticks - self.perc.contacts[self.fight.target.id].tick > (30 if self.fight.kind != 'THROW' else 90) or
                           self.perc.contacts[self.fight.target.id].dead):
            # lost from sight, or dead (a player stops shooting a body; the taunt / T-bag come right after)
            dead = self.fight.target.id in self.perc.contacts and self.perc.contacts[self.fight.target.id].dead
            self.event('fight_end', target=self.fight.target.id, why='dead' if dead else 'lost', kind=self.fight.kind,
                       shots=self.fight.shots, trigger=getattr(self.fight, 'yield_', None))
            self.fight = None
            self.look.reset()
        # a fight that lands nothing (map audit, REX HANGAR: the host 61 s in one fight on a target above it, seen in
        # flashes, 3 shots): after 6 s without a shot it moves on toward his last seen place for 3 s,
        # without fighting him again meanwhile unless he is within 5 m
        vis = [c for c in vis if self.fight_block.get(c.id, -1) < self.ticks or dist(me.pos, c.pos) < 5000]
        vis = [c for c in vis if not self._ghost(c)]
        if self.fight and self._ghost(self.fight.target):
            self.event('fight_end', target=self.fight.target.id, why='no effect', kind=self.fight.kind, shots=self.fight.shots, trigger=None)
            self.fight = None
            self.look.reset()
        if not knives.takes_life(self, NOT_GUNS):
            # (a stun knife, a tranquilizer or bare hands: nothing more to do to a man who lies stunned; on to the next one)
            for c in vis:
                if self._asleep(snap, c):
                    if self.sleep_block.get(c.id, -1) < self.ticks:
                        self.event('left_lying', target=c.id, weapon=self.weapon[0])
                    self.sleep_block[c.id] = self.ticks + 60
                else:
                    self.sleep_block.pop(c.id, None)
            vis = [c for c in vis if c.id not in self.sleep_block]
            if self.fight and self.fight.target.id in self.sleep_block and self.fight.kind != 'THROW':
                self.event('fight_end', target=self.fight.target.id, why='lies', kind=self.fight.kind, shots=self.fight.shots, trigger=None)
                self.fight = None
                self.look.reset()
        if vis:
            tgt = self._choose_target(me, vis, sk)
            if self.fight is None or (self.fight.target.id != tgt.id and self._may_switch(me, tgt)
                                      and self.rng.random() < sk.decide * 0.2):
                self._start_fight(snap, me, tgt, sk)
            else:
                self.fight.target = self.perc.contacts[self.fight.target.id]
        if self.fight:
            f = self.fight
            if f.shots != getattr(f, 'shots_seen', 0) or not hasattr(f, 'last_shot'):
                f.shots_seen, f.last_shot = f.shots, self.ticks
            # (CQC: closing in is progress; m17b's empty-handed doll had 48 CQC fights cut at 0.6 to 1.3 m)
            d_now = dist(me.pos, f.target.pos)
            if f.kind == 'CQC' and d_now < getattr(f, 'cqc_best', 1e9) - 300:
                f.cqc_best, f.last_shot = d_now, self.ticks
            if getattr(f, 'scope', False) and self.equip is None and self._scope_over(f, d_now):
                self.fight = None                # too near for the scope, or it never came to hand: another technique
                self.look.reset()
                return set(), (0.0, 0.0)
            if self.ticks - f.last_shot > (120 if f.kind != 'CQC' else 200) and f.kind not in ('RPGSAA', 'THROW') \
                    and not self.test_rpgsaa:
                c = f.target
                self.event('fight_stall', target=c.id, kind=f.kind, secs=round((self.ticks - f.t0) / 20.0, 1),
                           shots=f.shots, dist=int(dist(me.pos, c.pos)))
                self.fight_block[c.id] = self.ticks + 60
                self.fight = None
                self.look.reset()
                g = c.seen_head or c.pos
                if g is not None:
                    self._set_goal((g[0], c.pos[1], g[2]), 'hunt %d' % c.id)
                    self.hunt_src = c.pos
                self.mode = 'hunt'
                return set(), (0.0, 0.0)
            self.mode = 'fight'
            if self.weapon[0] in TRANQ and (f.target.down or self._asleep(snap, f.target)) and self.equip is None \
                    and not getattr(f, 'finish', False):
                lethal = [x for x in self.loadout if x[1] and x[1] not in TRANQ and x[1] not in NOT_GUNS
                          and x[1] not in (RPG7, knives.STUN) and (x[3] or x[4])]
                if lethal:
                    f.finish = True
                    self.event('tranq_finish', target=f.target.id, weapon=lethal[0][1])
                    self._select(lethal[0][0], 'finish the sleeper')
                    return set(), (0.0, 0.0)
            r = self._fight(snap, me, sk)
            if f.locked and r and 'ltrigger' in r[0]:
                f.lock_tick = self.ticks
            if self.fight_ticks:
                self._fight_tick(me, f, r)
            return self.cap.leashed(snap, me, r) if r and rule in (G.CM, G.TCM) else r
        r = self.answer.step(snap, me, sk)
        if r is not None:
            self.mode = 'answer'
            return r
        if self.ticks < self.leave_until:
            if self.still_anchor is not None and self.goal is not None:
                self.mode = 'roam'
                return self._move_to_goal(snap, me, sk, 'roam')
            self.leave_until = 0                 # out of there
        r = self._social_call('want', ctx, snap, me)
        if r is not None:
            self.mode = 'social'
            return r
        g = self._maybe_grenade(snap, me, sk)
        if g is not None:
            self.mode = 'grenade'
            return g
        if self.traps.maybe(snap, me) or self.rocket.maybe(snap, me, sk):
            self.mode = 'trap'
            return set(), (0.0, 0.0)
        if self.test_grenade:
            # test only (the throws' proof): walk to the nearest enemy's true place and stop 4.5 to 5.6 m from him;
            # the throw itself needs what the doll saw or heard (_maybe_grenade), as always
            en = [w for w in snap.works if w.id not in (snap.my_id, 0xFF) and snap.is_enemy(w.id) and w.life > 0]
            if en:
                w = min(en, key=lambda w: dist2d(w.pos, me.pos))
                dd = dist2d(w.pos, me.pos)
                self.mode = 'hunt'
                if dd > 5600:
                    if self.goal_why != 'test target' or dist2d(self.goal or w.pos, w.pos) > 2000:
                        self._set_goal(w.pos, 'test target')
                    return self._move_to_goal(snap, me, sk, 'hunt')
                if dd < 4500:
                    return self._move_dir(snap, me, (me.pos[0] - w.pos[0], me.pos[2] - w.pos[2]), set())
                if self.ticks % 20 < 2:
                    return self._move_dir(snap, me, (w.pos[0] - me.pos[0], w.pos[2] - me.pos[2]), set())
                return set(), (0.0, 0.0)
        if self.test_rpgsaa and not self.fight:
            # test only (the combo's proof run): walk to the nearest enemy's true place and stop 15 m short, so that
            # the first sight comes beyond the rocket's own blast range; the fight itself needs the sight as always
            en = [w for w in snap.works if w.id not in (snap.my_id, 0xFF) and snap.is_enemy(w.id) and w.life > 0]
            if en:
                w = min(en, key=lambda w: dist2d(w.pos, me.pos))
                self.mode = 'hunt'
                # a vantage point: a mesh point 10 to 14 m from him with a clear line to his head (m11d: it stood 15 m
                # from the host up on the tower, 5 m below him, for 5 minutes without a sight); test only
                vp = getattr(self, 'test_vantage', None)
                if vp is None or dist2d(vp[1], w.pos) > 3000:
                    vp = self.test_vantage = (self._vantage(me, w), w.pos)
                    if vp[0] is not None:
                        self.event('test_vantage', at=[int(v) for v in vp[0]], target=[int(v) for v in w.pos])
                if vp[0] is not None and dist2d(vp[0], me.pos) > 1200:
                    if self.goal_why != 'test vantage' or dist2d(self.goal or vp[0], vp[0]) > 500:
                        self._set_goal(vp[0], 'test vantage')
                    return self._move_to_goal(snap, me, sk, 'hunt')
                dd = dist2d(w.pos, me.pos)
                if dd < 15000 or vp[0] is not None:
                    # stand, with a two-tick push toward him now and then so that the character (and the camera
                    # behind it) turns his way (m11c: it stood 10 m from him, looking away, for 3 minutes); once he is
                    # seen the fight steps back out of the rocket's blast range if needed
                    if self.ticks % 20 < 2:
                        return self._move_dir(snap, me, (w.pos[0] - me.pos[0], w.pos[2] - me.pos[2]), set())
                    return set(), (0.0, 0.0)
                if self.goal_why != 'test target' or dist2d(self.goal or w.pos, w.pos) > 3000:
                    self._set_goal(w.pos, 'test target')
                return self._move_to_goal(snap, me, sk, 'hunt')
        ordered = self.cmd_order is not None and self.cmd_order['kind'] in ('hide', 'defend', 'follow') and self.cap_state != 'carry'
        if rule in (G.CM, G.TCM) and not ordered:         # the owner's standing order goes before the capture (PANEL match14 run2: DEFEND did nothing)
            r = self.cap.step(snap, me, sk)       # the capture rules' own moves: take, bring, hold, defend, chase ...
            if r is not None:
                return r
        # the program's order (free / hide / defend / follow / target / objective)
        cg = self._cmd_order_goal(snap, me) if self.cmd_order is not None else None
        if cg in ('hold', 'hide'):
            self.mode = 'order'
            if cg == 'hide':
                if me.act == ACT_BOX:
                    return set(), (0.0, 0.0)     # in the cardboard box: still
                return self._cover_hold(snap, me, self.cmd_order.get('row'))
            return set(), (0.0, 0.0)
        if cg is not None:
            self.mode = 'order'
            self.order_still_t = self.ticks      # on its way: the cardboard box only 3 s after it stands there
            if self.goal_why != 'program order' or dist2d(self.goal or cg, cg) > 2000:
                self._set_goal(cg, 'program order')
            return self._move_to_goal(snap, me, sk, 'order')
        # a teammate's radio order obeyed (A15.2): follow / stay together (to 3 m of him), hold, defend
        og = self._social_call('order_goal', snap, me)
        if og == 'hold':
            self.mode = 'order'
            return set(), (0.0, 0.0)
        if og is not None:
            self.mode = 'order'
            if self.goal_why != 'order' or dist2d(self.goal or og, og) > 2000:
                self._set_goal(og, 'order')
            return self._move_to_goal(snap, me, sk, 'order')
        # a contact whose place cannot be reached is not hunted for a while (m5b: a radar arc's rough place off the
        # mesh gave "no path" every tick and the doll stood at its spawn for 14 s)
        # shot by somebody it does not see: to the nearest cover place within 10 m for 4 s (COVERAGE I7)
        if any(sk.react <= self.ticks - t < sk.react + 3 for t in getattr(self, 'hit_ticks', [])) and self.nav and getattr(self.nav, 'cover', None) \
                and self.ticks >= getattr(self, 'cover_next', 0) and self.rng.random() < sk.decide:
            self.cover_next = self.ticks + 300
            cov = [tuple(c[:3]) for c in self.nav.cover if len(c) >= 3 and 800 < dist2d(c, me.pos) < 10000]
            if cov:
                cp = min(cov, key=lambda c: dist2d(c, me.pos))
                row = next((c for c in self.nav.cover if tuple(c[:3]) == cp), None)
                self.cover_goal = (cp, self.ticks + 80, row)
                self.event('take_cover', at=[int(v) for v in cp], why='hit, no enemy in sight')
        cg = getattr(self, 'cover_goal', None)
        if cg is not None and self.ticks < cg[1]:
            self.mode = 'cover'
            if dist2d(me.pos, cg[0]) < 800:
                return self._cover_hold(snap, me, cg[2] if len(cg) > 2 else None)
            if self.goal_why != 'cover':
                self._set_goal(cg[0], 'cover')
            return self._move_to_goal(snap, me, sk, 'cover')
        known = [c for c in self.perc.known(self.ticks) if (c.seen or self.hunt_block.get(c.id, -1) < self.ticks) and self.sleep_block.get(c.id, -1) < self.ticks]
        if known:
            c = min(known, key=lambda c: dist2d(c.pos, me.pos))
            self.mode = 'hunt'
            r = self._other_floor(snap, me, sk, c)
            if r is not None:
                return r
            # (steps right over him or behind the wall: every new noise turned him on the spot for 8 s and more)
            if self.ticks < self.nobody_at[1]:
                known = [k for k in known if k.id >= 0 or min(dist2d(k.pos, self.nobody_at[0]), dist2d(k.pos, me.pos)) >= 3000]
        if known:
            c = min(known, key=lambda c: dist2d(c.pos, me.pos))
            if not self.goal or self.goal_why != 'hunt %d' % c.id or dist2d(self.hunt_src or self.goal, c.pos) > 3000:
                fp = self._flank_point(snap, me, c, sk)
                self._set_goal(fp or c.pos, 'hunt %d' % c.id)
                self.hunt_src = c.pos
            held, st = self._move_to_goal(snap, me, sk, 'hunt')
            # the stalk walk (TRIANGLE held + stick: no noise arc on his radar, COVERAGE G6) with 10 m or less left to where
            # he was, level 5+, not next to a link (TRIANGLE climbs there). By the way he has to walk: on n15 (three storeys)
            # they crept 40 m of stairs toward a noise overhead and met nobody for 154 s
            if me.act in self.ACT_ON_WALL:
                self.stalk_off = self.ticks + 30        # next to a wall TRIANGLE presses him to it (428 stays, 13 s the longest):
                #                                          up with it, on at a run, creeping again later
            if dist2d(me.pos, c.pos) < 10000 and self._way_left(me) < 12000 and self.ticks >= self.stalk_off and self.level.now(c.id) >= 4.5 and (st[0] or st[1]) \
                    and not getattr(self, 'link_try', None) and not getattr(self, 'crawl_want', False) \
                    and me.stance == 'stand':
                held = set(held) | {'triangle'}
                if getattr(self, 'stalk_id', None) != c.id:
                    self.stalk_id = c.id
                    self.event('stalk', target=c.id, dist=int(dist2d(me.pos, c.pos)))
            return held, st
        sg = self._sniper_goal(snap, me)
        if sg is not None:
            self.mode = 'snipe'
            if dist2d(me.pos, sg) < 1000:
                # on the spot: still, a turn to look around now and then (fights come from sight as always); the rifle comes
                # to hand here and stays until the next spot
                sp, rifle = self.snipe, self._rifle()
                sp['hold'] = max(sp.get('hold', 0), self.ticks + 5)
                if self.weapon[0] != rifle[1] and self.equip is None and self.ticks >= sp.get('sel', 0):
                    sp['sel'], sp['hold'] = self.ticks + 200, self.ticks + 100
                    self._select(rifle[0], 'sniper spot')
                    return set(), (0.0, 0.0)
                if me.fpv:                       # the stick turns the look: a slow sweep, the other way each time
                    k = self.ticks // 160
                    return set(), ((0.5 if k % 2 else -0.5) if self.ticks % 160 < 20 else 0.0, 0.0)      # (0.4 turned nothing: under 0.48 the look stands still)
                if self.ticks % 160 < 3:
                    a = self.rng.uniform(0, 2 * math.pi)
                    return self._move_dir(snap, me, (math.sin(a), math.cos(a)), set())
                return set(), (0.0, 0.0)
            if self.goal_why != 'sniper spot':
                self._set_goal(sg, 'sniper spot')
            return self._move_to_goal(snap, me, sk, 'snipe')
        # teammates spread out (COVERAGE I7): 2 s within 2.5 m of a teammate while roaming -> another way, away from him
        if snap.rule in snap.team_rules and self.perc.allies and self.nav and self.nav.dir:
            close = [p for p in self.perc.allies.values() if dist2d(p, me.pos) < 2500]
            self.stack_t = getattr(self, 'stack_t', 0) + 1 if close else 0
            if self.stack_t > 40:
                self.stack_t = 0
                g = self.nav.random_goal(snap.rule, self.rng, far_from=close[0])
                if g is not None:
                    self._set_goal(g, 'roam')
                    self.event('spread', mate_at=[int(v) for v in close[0]])
        self.mode = 'roam'
        return self._move_to_goal(snap, me, sk, 'roam')

    def _cover_hold(self, snap, me, row):
        """At a cover place (nav cover.tsv: x y z dirx dirz top kind; dir toward the obstacle): a full-height one ->
        pressed to the wall (TRIANGLE held + the stick into it, +0x60 = 0x60) and a peek along it now
        and then (0x62 sliding); a low one -> crouched, still. The third-person camera looks round on the d-pad now and
        then (COVERAGE G7, G8)."""
        try:
            dx, dz, kind = float(row[3]), float(row[4]), str(row[6]).strip()
        except (TypeError, ValueError, IndexError):
            dx = dz = 0.0
            kind = 'low'
        if self.ticks % 90 == 0 and self.rng.random() < 0.6 and not self.taps.busy('left') \
                and not self.taps.busy('right'):
            self.taps.tap(self.rng.choice(('left', 'right')), 2, 2)
        fwd = snap.cam_forward()
        if kind == 'full' and (dx or dz) and fwd:
            if me.stance != 'stand':
                self._stand_first(me, set())
                return set(), (0.0, 0.0)
            pressed = me.act in (0x60, 0x62)
            if pressed and getattr(self, 'press_logged', None) != self.ticks // 2000:
                self.press_logged = self.ticks // 2000
                self.event('wall_press', act=me.act, at=[int(v) for v in me.pos])
            d = (dx, dz)
            if pressed and (self.ticks // 20) % 6 == 5:
                side = 1.0 if (self.ticks // 120) % 2 else -1.0
                d = (-dz * side, dx * side)          # a peek: slide along the wall a moment
            return {'triangle'}, self.stick.stick_for(d, fwd)
        if me.stance == 'stand' and not self.taps.busy('cross') and self.ticks - self.cross_tick >= 12:
            self.taps.tap('cross', 2, 3)
            self.cross_tick = self.ticks
        return set(), (0.0, 0.0)

    def _other_floor(self, snap, me, sk, c):
        """A noise's arc tells no height, so its place is looked for on the doll's own floor first. Then a player tries another one: when
        the noise is within 5 m for 3 s and nobody is there (right over or under him), after two of its places without anybody, or 25 s
        after noises without a sight.
         The nearest floor there where he has not been in the last 40 s, with a way to it;
        new noises do not turn him back on the way."""
        y = me.feet[1]
        if self.ticks % 20 == 0:
            self.floors = [f for f in self.floors if self.ticks - f[1] < 800 and abs(f[0] - y) >= 1500] + [(y, self.ticks)]
        if self.floor is not None:
            p, until = self.floor
            if self.ticks < until and dist2d(p, me.pos) + 2 * abs(p[1] - y) > 1500 and self.goal is not None and self.goal_why == 'other floor':
                return self._move_to_goal(snap, me, sk, 'hunt')
            self.floor, self.goal, self.noise_walks, self.sight_t, self.over_me = None, None, 0, self.ticks, 0
            return None
        self.over_me = self.over_me + 1 if c.id < 0 and dist2d(c.pos, me.pos) < 5000 else 0
        secs = (self.ticks - self.sight_t) // 20
        if c.id >= 0 or not self.nav or not self.nav.dir or self.ticks < getattr(self, 'floor_next', 0) or secs < 8 \
                or not (self.over_me >= 60 or self.noise_walks >= NOISE_WALKS or secs >= NOISE_SECS):
            return None
        self.floor_next = self.ticks + 100
        found = {}                               # height -> (when he was last there, how far up or down, place)
        for dy in range(-12500, 12501, 2500):
            for dx, dz in ((0, 0), (3000, 0), (-3000, 0), (0, 3000), (0, -3000)) if dy else ():
                q = self.nav.near((c.pos[0] + dx, y + dy, c.pos[2] + dz))[0]
                if q is None or abs(q[1] - y) < 1800 or any(abs(h - q[1]) < 1500 for h in found):
                    continue
                was = max((t for h, t in self.floors if abs(h - q[1]) < 1500), default=-1)
                found[q[1]] = (was, abs(q[1] - y), q)
        for was, _, q in sorted(found.values()):
            way, n = self.nav.path(me.feet, q)
            if way and dist2d(way[-1].p, q) < 1500 and abs(way[-1].p[1] - q[1]) < 1000:
                self._set_goal(q, 'other floor')
                self.floor = (q, self.ticks + max(200, min(900, n // 150)))
                self.event('other_floor', at=[int(v) for v in q], feet=int(y), walks=self.noise_walks, over=self.over_me, secs=secs, way=n,
                           floors=sorted(int(h) for h in found))
                return self._move_to_goal(snap, me, sk, 'hunt')
        return None

    def _flank_point(self, snap, me, c, sk):
        """Team rules (COVERAGE I7): a teammate already nearer the enemy it hunts -> come at him from the side, 6 m off
        the teammate's line (the side the doll is on), on the mesh; by the level's decision quality."""
        if snap.rule not in snap.team_rules or not self.perc.allies or not self.nav or self.rng.random() >= sk.decide:
            return None
        dme = dist2d(me.pos, c.pos)
        mates = [p for p in self.perc.allies.values() if dist2d(p, c.pos) < dme + 2000 and dist2d(p, me.pos) < 15000]
        if not mates or dme < 6000:
            return None
        m = min(mates, key=lambda p: dist2d(p, c.pos))
        ux, uz = c.pos[0] - m[0], c.pos[2] - m[2]
        n = math.hypot(ux, uz) or 1.0
        ux, uz = ux / n, uz / n
        px, pz = -uz, ux
        side = 1.0 if (me.pos[0] - c.pos[0]) * px + (me.pos[2] - c.pos[2]) * pz >= 0 else -1.0
        fp = (c.pos[0] + px * side * 6000 - ux * 1500, c.pos[1], c.pos[2] + pz * side * 6000 - uz * 1500)
        try:
            q, _, _ = self.nav.near(fp)
        except Exception:  # noqa: BLE001
            return None
        if q is None or dist2d(q, fp) > 2000:
            return None
        self.event('flank', target=c.id, at=[int(v) for v in q], mate_at=[int(v) for v in m])
        return q

    # weapon wheel: hold CIRCLE, a four-way wheel (instance 0 UP, 1 RIGHT, 2 DOWN, 3
    # LEFT; DOWN / LEFT for slots 2 / 3), press the d-pad direction, release CIRCLE; work +0x1054 then points to
    # the chosen instance. At spawn the hand is empty (the static "no weapon" instance, id 0). Measured on
    # the doll in m3: CIRCLE 0.5 s, UP -> AK-47 in hand within 0.4 s; the same again -> empty hand (toggle).
    WHEEL = ('up', 'right', 'down', 'left')

    def _select(self, slot, why):
        want = next((x[1] for x in self.loadout if x[0] == slot), None)
        if want is not None and want == self.weapon[0]:
            return                              # in hand already: choosing it again would put it away
        if self.equip is None:
            d = self.WHEEL[slot % 4]
            #: the wheel opens after CIRCLE is held about 0.5 s; the weapon changes while the
            # direction is pressed; choosing the weapon in hand again puts it away (a toggle): the hand is read again
            # before the first press, and after it until the wanted weapon is there (the audit of 21/12: 91 of 1,774
            # "selected" weapons were another one, 86 of them the empty hand)
            quick = self._quick_steps(slot)
            self.equip = dict(slot=slot, why=why, want=want, steps=quick or self._wheel_steps(d), n=0, wait=6, t=self.ticks,
                              read_from=self.ticks, tries=1, quick=len(quick) // 2)
            self.weapon_tick = -999
            self.event('select_weapon', slot=slot, dir=d, why=why,
                       loadout=[[x[1], x[3]] for x in self.loadout])

    def _equip(self, snap, me):
        """Runs a wheel selection in progress; starts one when the hand is empty (the main gun: the first slot with a
        firearm that has ammunition)."""
        if self.equip is None and self.fight and self.fight.kind == 'THROW':
            return None                          # the empty hand is meant (_throw)
        if self.equip is None:
            if self.equip_tries >= 5 and self.ticks - getattr(self, 'equip_try_tick', 0) > 200:
                self.equip_tries = 0             # still empty-handed 10 s after five tries: again
            # a grenade still in hand after a throw (or an aborted one) counts as an empty hand; so does a shoulder
            # weapon outside its use (BT6, MPO+ EU eu_s1_1221: the players stood half their play with the RPG-7 at the
            # eye, after two failed wheels to the main gun)
            spare = (self.weapon[0] in NOT_GUNS and self.gren is None and self.traps.proc is None) or \
                (self.weapon[0] in SHOULDER and not self._shoulder_use()) or \
                (self.weapon[0] == SAA and not (self.fight and (self.fight.kind == 'RPGSAA' or getattr(self.fight, 'sidearm', False)))
                 and any(x[1] != SAA and x[1] not in TRANQ for x in self._walk_guns())) or \
                (self.weapon[0] not in MELEE and not self.weapon[1] and not self.weapon[2]
                 and bool(self._walk_guns() or knives.rows(self))) or \
                (self.weapon[0] in MELEE and not self.fight and bool(self._walk_guns()))
            in_hand = self.weapon[0] != 0 and not spare
            if self.weapon_tick < 0 or in_hand or self.equip_tries >= 5 or not self.loadout \
                    or self.ticks < getattr(self, 'after_extract', 0):
                return None
            guns = self._walk_guns()
            pref = [x for x in guns if x[1] != SAA] or guns or knives.rows(self)
            if not pref:
                # neither a gun to walk with nor a knife: empty-handed (CQC) rather than stuck
                if spare and self._put_away():
                    self.equip_tries += 1
                    self.equip_try_tick = self.ticks
                return None if self.equip is None else (set(), (0.0, 0.0))
            # the main gun twice (m4b: the first wheel just after a spawn did nothing), then the others
            rpg_slots = {x[0] for x in self.loadout if x[1] in SHOULDER}
            order = [pref[0][0], pref[0][0]] + [x[0] for x in guns if x[0] != pref[0][0]] + \
                [i for i in (0, 1, 2, 3) if i not in rpg_slots]
            slot = order[min(self.equip_tries, len(order) - 1)]
            self.equip_tries += 1
            self.equip_try_tick = self.ticks
            self._select(slot, 'empty hand')
        e = self.equip
        if e is None:
            return None
        if e['steps'] and not e.get('begun') and self._loading() and self.ticks - e['t'] < 120:
            # while a gun loads the game changes none (its flag 0x27; six wheels in a row lost in the 4 s the SAA loads):
            #  on with the play until it has loaded, then the wheel
            self.weapon_tick, e['read_from'] = -999, self.ticks
            return None
        if e.get('item') is None:
            fresh = self.weapon_tick > e['read_from']                 # the hand as read since the last press
            if fresh and self._in_hand(e):
                self.event('weapon_selected', slot=e['slot'], weapon=self.weapon[0], magazine=self.weapon[1],
                           reserve=self.weapon[2], tries=e['tries'], ticks=self.ticks - e['t'],
                           quick=e.get('quick', 0) if e['tries'] == 1 else 0)
                self._shot_now = True
                self.equip = None
                return set(), (0.0, 0.0)
            if not e.get('begun') and not fresh and self.ticks - e['read_from'] < 4:
                self.weapon_tick = -999
                return set(), (0.0, 0.0)
        if e['steps']:
            names, n = e['steps'][0]
            e['begun'] = True
            e['n'] += 1
            if e['n'] >= n:
                e['steps'].pop(0)
                e['n'] = 0
                if not e['steps']:
                    e['wait'], e['read_from'] = 6, self.ticks
            return set(names.split('+')) - {''}, (0.0, 0.0)
        e['wait'] -= 1
        if e.get('item') is None:
            self.weapon_tick = -999              # the hand again on the next tick
        if e['wait'] <= 0:
            if e.get('item') is not None:
                self.equip = None                # items.py reads what is in hand itself
            else:
                more = e['tries'] < self.WHEEL_TRIES
                self.event('weapon_not_taken', slot=e['slot'], asked=e['want'], weapon=self.weapon[0], tries=e['tries'],
                           again=more)
                if more:                         # the hand was just read: the same choice cannot put the weapon away
                    e.update(steps=self._wheel_steps(self.WHEEL[e['slot'] % 4]), n=0, begun=False, tries=e['tries'] + 1,
                             read_from=self.ticks)
                else:
                    self.equip = None
        return set(), (0.0, 0.0)

    def _while_walking(self, snap, me, sk, eq):
        """The wheel works while he runs: no standing about with it, 1.5 s after every spawn [Snake's room, 23/12]. Before
        an enemy across his line, else on his way, as long as the way needs no button."""
        held, st = eq
        if not sk.still or not self.moves_on or st != (0.0, 0.0) or held - {'circle', 'up', 'down', 'left', 'right'} or me.stance != 'stand' or me.fpv \
                or self.ladders.ride is not None or self.weapon[0] in SHOULDER or self.fight is not None or self.equip and self.equip.get('want') in SHOULDER:
            return eq                            # (in a fight he stays turned to the man: 0.4 s)
        foe = min(self.perc.visible(), key=lambda c: dist(c.pos, me.pos), default=None)
        if foe is not None:
            f = self.equip_walk = getattr(self, 'equip_walk', None) or types.SimpleNamespace(side=self.rng.choice((-1.0, 1.0)), way=None, t=-99)
            if self.ticks - f.t >= 10 or f.way is None:
                f.way, f.t = moves.way(self, me, f, foe, dist(foe.pos, me.pos), f.side), self.ticks
            w = moves.line(me, foe, f.way) if f.way is not None else None
            if w is None:
                return eq
            h, st = self._move_dir(snap, me, w, set())
        elif self.goal is not None:
            h, st = self._move_to_goal(snap, me, sk, 'roam')
        else:
            return eq
        return (held, st) if not h else eq

    WHEEL_TRIES = 3

    def _quick_steps(self, slot):
        """The presses that bring this slot by the quick change, or [] when the wheel is as good: with the option Quick Change on Loop a
        CIRCLE of 1 to 3 updates takes the next usable weapon after the one in hand, in the order 0, 1, 2, 3, empty hand, 0 (items,
        prohibited and empty slots left out); it acts when CIRCLE goes up. The game's default, Insert/Eject, only puts the gun away
        and takes it out again."""
        if not self.quick_loop or self.weapon_tick < 0:
            return []
        ring = [x[0] for x in sorted(self.loadout) if x[1]] + [None]
        now = next((x[0] for x in self.loadout if x[1] and x[1] == self.weapon[0]), None)
        if slot not in ring or now not in ring:
            return []
        k = (ring.index(slot) - ring.index(now)) % len(ring)
        return [('circle', QUICK_TAP), ('', QUICK_GAP)] * k if 0 < k <= 2 else []

    def _status_word(self, ctx):
        try:
            return struct.unpack('<I', ctx.read(self.layout.a['status'] + 0x10, 4))[0]
        except Exception:  # noqa: BLE001
            return None

    def _read_quick(self, ctx):
        """The doll's own option (its save, GV + 0xC bit 0x400: Loop); an ORIGINAL room (both bits 0x6000 of the status word) always
        does Insert/Eject. MPO classic: not mapped, the wheel."""
        t = self.layout.t
        self.quick_loop = False
        if t.classic or 'gv' not in self.layout.a:
            return
        try:
            gv = struct.unpack('<I', ctx.read(self.layout.a['gv'], 4))[0]
            if G.is_ram(gv) and struct.unpack('<I', ctx.read(gv + 0xC, 4))[0] & 0x400:
                room = struct.unpack('<I', ctx.read(self.layout.a['status'] + 0x10, 4))[0]
                self.quick_loop = room & 0x6000 != 0x6000
        except Exception:  # noqa: BLE001 (a read across a stage change)
            pass

    def _wheel_steps(self, d):
        """CIRCLE alone, then with the direction. The window opens at the 5th update and takes a direction from the 7th on; the weapon is in
        the hand one update after the direction, standing or running (28 of 28; fewer than 6 updates before the
        direction: nothing happens). With the gun raised, L or R down, neither it nor the quick change does anything (24 of 24):
         both are up while a change runs. A skilled hand needs 7, a beginner 10."""
        lv = self.level.now(None)
        return [('circle', 7 if lv >= 6.5 else 8 if lv >= 3.5 else 10), ('circle+' + d, 2)]

    def _reload(self, me):
        """An empty magazine is filled by a press of SQUARE, not by itself.
         Outside a fight nothing pressed it:
        dolls walked on with an empty gun. With the gun lowered SQUARE is a blow with it, 1.35 s, and nothing loads: L until the gun is
        ready, then SQUARE with L still down; the loading goes on when L is let go. The next
        press after 1.5 s if it is still empty; L down for a second at most, then a second without."""
        w = self.weapon
        # (the tube just fired: the SAA is wanted now, and while a gun loads or is raised the game changes none: 21 first wheels lost in the rooms of 22/12)
        if w[0] in MELEE or w[0] in NOT_GUNS or not w[0] or w[1] or not w[2] or self.equip is not None or self.gren is not None \
                or self.cap_state == 'carry' or w[0] == RPG7 and self.rocket.proc is None:
            self.reload_t = self.reload_from = None
            return
        self.weapon_tick = -999                  # the magazine is read every tick now: no round wasted on a full one
        if self.reload_from is None:
            self.reload_from, self.reload_up = self.ticks, 0
            self.event('reload', weapon=w[0], reserve=w[2])
        if me.act == ACT_GUN_BLOW or self._loading() or self.taps.busy('square') or self.reload_t is not None and self.ticks - self.reload_t < 30 \
                or (self.ticks - self.reload_from) % 40 >= 20 or self.ladders.ride is not None:
            self.reload_up = 0
            return
        self.taps.tap('ltrigger', 2, 0)
        self.reload_up += 1
        if self.own.ready if self.own is not None and self.ready_seen else self.reload_up > 8:
            self.reload_t = self.ticks
            self.taps.tap('square', 2, 2)

    def _walk_guns(self):
        """The guns with rounds that a soldier can walk with."""
        return [x for x in self.loadout if x[1] and x[1] not in MELEE and x[1] not in NOT_GUNS and x[1] not in SHOULDER
                and (x[3] or x[4])]

    def _rifle(self):
        """The loadout's row of a sniper rifle with rounds, when it is the soldier's main gun (the first but the SAA)."""
        guns = [x for x in self.loadout if x[1] and x[1] not in MELEE and x[1] not in NOT_GUNS and x[1] != RPG7
                and (x[3] or x[4])]
        pref = [x for x in guns if x[1] != SAA] or guns
        return pref[0] if pref and pref[0][1] in SNIPER_RIFLES else None

    def _shoulder_use(self):
        """Is the shoulder weapon in hand in use: the rocket's technique, a fight through the scope, a sniper spot held."""
        f = self.fight
        if self.weapon[0] == RPG7:
            return bool(f and f.kind == 'RPGSAA') or self.rocket.proc is not None
        if f is not None:
            return bool(getattr(f, 'scope', False))
        sp = getattr(self, 'snipe', None)
        return bool(sp) and sp.get('hold', -1) >= self.ticks

    def _scope_over(self, f, d):
        if self.weapon[0] not in SNIPER_RIFLES and not getattr(f, 'finish', False) and self.ticks - f.t0 > 3:
            self.scope_block = self.ticks + 200  # the wheel did not bring it
            return True
        return d < SCOPE_ALONE and f.phase in ('start', 'lock', 'fpv', 'release', 'turn')

    def _put_away(self):
        """The weapon in hand back into its slot: its own direction on the wheel once more.
        """
        slot = next((x[0] for x in self.loadout if x[1] == self.weapon[0]), None)
        if slot is None or self.equip is not None:
            return False
        self.equip = dict(slot=slot, why='put away', want=0, empty=True, steps=self._wheel_steps(self.WHEEL[slot % 4]), n=0,
                          wait=6, t=self.ticks, read_from=self.ticks, tries=1)
        self.weapon_tick = -999
        self.event('select_weapon', slot=slot, dir=self.WHEEL[slot % 4], why='put away',
                   loadout=[[x[1], x[3]] for x in self.loadout])
        return True

    def _in_hand(self, e):
        if e.get('empty'):
            return self.weapon[0] == 0
        return self.weapon[0] == e['want'] if e['want'] else self.weapon[0] != 0

    # RECOVERY SPEED (set 22 + 4): how fast a stunned soldier gets his stamina back and wakes up (not the respawn delay).
    #  Every
    # update adds stamina, more for each new press among the last 32 updates: ticks until he is awake at speeds 1 to 5, for one
    # who does nothing and for one who presses every second update. A real player presses: the doll counts on the second row.
    # MPO classic has no such room setting: speed 1's rate, unless the stage says otherwise.
    STUN_IDLE = {1: 1250, 2: 625, 3: 417, 4: 313, 5: 250}
    STUN_PRESSING = {1: 427, 2: 219, 3: 149, 4: 115, 5: 94}
    STUN_ACTS = (59, 171, 173, 176, 180, 182)          # lying stunned, then the waking wobble
    # MPO classic: the numbers from 0xAA to 0xC4 are 6 lower than on MPO+, those up to 0xA3 the same (both games' motion lists by name);
    #  180 is there a man who throws
    STUN_ACTS_CLASSIC = (59, 165, 167, 170, 174, 176)

    def _stun_acts(self):
        return self.STUN_ACTS_CLASSIC if self.layout.t is not None and self.layout.t.classic else self.STUN_ACTS


    def _clock(self, room):
        """The round's clock: 'run' (phase 2, the seconds left changed within 40 ticks), 'overtime' (phase 2 at 0:00
        after the clock ran down in this phase: BT5, the game plays on), else 'frozen' (before the first second, or
        between rounds); 'none' without a room."""
        if room is None:
            return 'none'
        if room.phase != 2:
            self.clock_ran = False
        if room.secs_left != self.clock_last:
            if room.phase == 2 and self.clock_last is not None:
                # down: the clock runs; up: the next round's clock, not started yet
                self.clock_ran = room.secs_left < self.clock_last
            self.clock_last = room.secs_left
            self.clock_tick = self.ticks
        if room.phase == 2 and self.ticks - self.clock_tick <= 40:
            return 'run'
        if room.phase == 2 and self.clock_ran and room.secs_left == 0:
            return 'overtime'
        return 'frozen'

    def _clock_live(self, room):
        return room is not None and room.phase == 2 and (self.ticks - self.clock_tick < 40 or
                                                         (self.clock_ran and room.secs_left == 0))

    def _round_won(self, snap):
        """The round just ended in its favour: its round-win counters went up (11 / 21, the winner's at the round's
        end), or in DEATHMATCH it leads the table (counter 32, rank 1)."""
        ps = snap.psets.get(snap.my_id) if snap else None
        if ps is None:
            return False
        if ps.round[11] > self.round_c[0] or ps.round[21] > self.round_c[1]:
            return True
        return snap.rule == G.DM and ps.round[32] == 1

    def _recovery_speed(self, snap):
        return snap.set22[4] if snap.set22 and len(snap.set22) > 4 else None

    def _stun_left(self, snap, c):
        """Ticks a seen-stunned enemy should still stay down (None: not known stunned)."""
        t0 = self.stun_seen.get(c.id)
        if t0 is None:
            return None
        return self.STUN_PRESSING.get(self._recovery_speed(snap) or 1, 149) - (self.ticks - t0)

    def _shake_off(self, sk):
        """Stunned: the stick thrown from side to side, as a player hammers his pad to wake up sooner. The game counts a push
        90 degrees or more away from the last one; buttons are left alone, the last one would act on waking. 3.3 a second at
        level 1, 5 at 5, 10 at 10, after the level's reaction."""
        age = self.ticks - self.stun_t - sk.react
        if age < 0:
            return 0.0, 0.0
        k = max(2, round(6 - 0.42 * (self.level.now(None) - 1)))
        self.stun_flicks = age // k + 1
        return (1.0 if (age // k) % 2 == 0 else -1.0), 0.0

    def _stuns(self, snap, me):
        """Stun -> wake in ticks with the room's RECOVERY SPEED: its own (stamina 0 lying) and the enemies' it sees go
        down (a stunned soldier lies, then wobbles up: what a player sees)."""
        rs = self._recovery_speed(snap)
        if me.stamina == 0 and not me.dead and (me.act in self._stun_acts() or me.down):
            if self.stun_t is None:
                self.stun_t, self.stun_flicks, self.stun_off = self.ticks, 0, 0
                self.event('stunned', act=me.act, recovery_speed=rs)
        elif self.stun_t is not None and me.act == self.layout.t.act_stand:
            self.event('woke', ticks=self.ticks - self.stun_t, recovery_speed=rs, flicks=self.stun_flicks)
            self.stun_t = None
        elif self.stun_t is not None and (me.dead or not (me.act in self._stun_acts() or me.down)):
            self.stun_off += 1
            if self.stun_off > 40:                    # up in another posture
                self.stun_t = None
        else:
            self.stun_off = 0
        for c in self.perc.contacts.values():
            if c.dead:
                self.stun_seen.pop(c.id, None)
                continue
            if c.down and c.seen and c.id not in self.stun_seen and self.ticks - c.tick < 3:
                self.stun_seen[c.id] = self.ticks
                self.event('enemy_down_seen', target=c.id, recovery_speed=rs)
            elif not c.down and c.id in self.stun_seen and self.ticks - c.tick < 3:
                self.event('enemy_up_seen', target=c.id, ticks=self.ticks - self.stun_seen.pop(c.id), recovery_speed=rs)

    def _may_switch(self, me, new):
        """Whether to leave the enemy it fights for another one. A player stays on his man: m31's doll 2 changed seven times in
        six seconds between two enemies 13 m away (the lock takes the nearest, the choice wanted the other), began its aim
        anew each time and died without a shot. So: not within the first second, not in the middle of an aim, and
        only for one that matters more (the order's, the Kerotan's carrier), one much nearer, or when this one is hidden."""
        f = self.fight
        cur = self.perc.contacts.get(f.target.id)
        if f.kind == 'THROW' or f.kind in ('QHS', 'FPVAIM', 'RPGSAA') and f.phase not in ('start', 'lock', 'face', 'turn', 'release'):
            return False
        if cur is None or not cur.seen or cur.dead:
            return True
        if self.ticks - f.t0 < 20:
            return False
        want = self._pid_of(self.snap, self.cmd_order['arg']) if self.cmd_order and self.cmd_order['kind'] == 'target' \
            and self.snap is not None else None
        if new.id in (want, getattr(self, 'cap_carrier', None)):
            return True
        return dist(me.pos, new.pos) < 0.6 * dist(me.pos, cur.pos)

    def _choose_target(self, me, vis, sk):
        snap = self.snap
        up = [c for c in vis if not c.down]

        tgt_pref = self._pid_of(snap, self.cmd_order['arg']) if (self.cmd_order and self.cmd_order['kind'] == 'target'
                                                                 and snap is not None) else None

        carrier = getattr(self, 'cap_carrier', None)
        leader = self._dm_leader(snap) if snap is not None else None

        def score(c):
            d = dist(me.pos, c.pos)
            s = d
            if c.id == tgt_pref:
                s -= 30000                      # the program's target first
            if c.id == carrier:
                s -= 20000                      # the enemy carrying the Kerotan (seen with it): stop him first
            if c.id == leader:
                s -= 5000                       # DEATHMATCH: the leader of the score table (the pause screen's)
            if c.down:
                left = self._stun_left(snap, c) if snap is not None else None
                if up and left is not None and left > 60:
                    s += 6000                   # he stays down a while (RECOVERY SPEED): the one standing first
                else:
                    s -= 4000                   # alone, or about to get up: the easiest headshot, finish him
            if c.head_clear:
                s -= 2000
            return s
        if self.rng.random() < sk.decide:
            return min(vis, key=score)
        return self.rng.choice(vis)

    def _asleep(self, snap, c):
        """A tranquilized or stunned enemy lying asleep (his action among the stun states a player sees: lying still,
        the waking wobble; RE 12 will tell the sleep state of a remote work apart)."""
        w = next((x for x in snap.works if x.id == c.id), None) if snap is not None else None
        return w is not None and w.act in self._stun_acts()

    def _sniper_goal(self, snap, me):
        """The SVD's role (COVERAGE E6): out of a fight, hold one of the stage's sniper spots (nav sniper.tsv) a minute,
        then another; DEATHMATCH and TEAM DEATHMATCH only."""
        if self._rifle() is None or snap.rule not in (0, 1) or not self.nav or not self.nav.sniper:
            return None
        sp = getattr(self, 'snipe', None)
        if sp is None or self.ticks - sp['t'] > 1200:
            spots = [tuple(x[:3]) for x in self.nav.sniper]
            far = [p for p in spots if sp is None or dist2d(p, sp['p']) > 3000] or spots
            sp = self.snipe = dict(p=self.rng.choice(far), t=self.ticks, at=None)
            self.event('sniper_spot', at=[int(v) for v in sp['p']])
        return sp['p']

    def _dm_leader(self, snap):
        """DEATHMATCH (COVERAGE C2): the enemy at the top of the score table a player sees on the pause screen (kills),
        at least 3 and ahead of the next by 1; None otherwise."""
        if snap.rule != 0:
            return None
        ks = sorted(((getattr(p, 'kills', 0) or 0, p.id) for p in snap.psets.values()
                     if p.name and p.id != snap.my_id), reverse=True)
        if not ks or ks[0][0] < 3 or (len(ks) > 1 and ks[0][0] <= ks[1][0]):
            return None
        return ks[0][1] if snap.is_enemy(ks[0][1]) else None

    def _start_fight(self, snap, me, tgt, sk):
        d = dist(me.pos, tgt.pos)
        if self.weapon[0] in MELEE or (self.weapon[0] == 0 and self.weapon_tick > 0):
            kind = 'CQC'
        elif d < (NEAR_QHS if sk.qhs else NEAR_FIGHT):
            kind = 'STRAFF' if sk.strafe else 'LOCKFIRE'
        elif tgt.head_clear and self.rng.random() < sk.head:
            # headshot first: QHS with the lock (level 6+), else a first person aim at the head (FPVAIM)
            kind = 'QHS' if sk.qhs and d <= self._lock_range() else 'FPVAIM'
        elif d > self._lock_range() and sk.head > 0.3:
            kind = 'FPVAIM'
        elif sk.strafe:
            kind = 'STRAFF'
        else:
            kind = 'LOCKFIRE'
        rifle, scope = self._rifle(), False
        if rifle is not None and self.ticks >= getattr(self, 'scope_block', 0) and (tgt.head_clear or tgt.chest_clear) \
                and not (tgt.down and rifle[1] in TRANQ):
            walk = self._walk_guns()
            scope = d > (SCOPE_ALONE if not walk else SCOPE_NEAR if self.weapon[0] == rifle[1] else SCOPE_FAR)
        if scope:
            kind = 'FPVAIM'                      # the scope (no lock-on spray with a sniper rifle)
        elif self.weapon[0] in SHOULDER and not self._walk_guns():
            kind = 'CQC'                         # too near for the scope and no other gun: bare hands (_equip puts it away)
        rpg = [x for x in self.loadout if x[1] == RPG7 and x[3]]           # (in the tube: to load one takes 1.5 to 2 s before him)
        saa = [x for x in self.loadout if x[1] == SAA and (x[3] or x[4])]
        lv = self.level.now(tgt.id)
        # (a lying man: the SAA only when it is in hand; the change took 0.7 s after a throw and he was up)
        if RPG_SAA_PROVEN and sk.rpg_saa and saa and (tgt.down and self.weapon[0] == SAA or (rpg and not tgt.down and RPG_MIN_RANGE < d < 40000
                                                                    and not tgt.head_clear and tgt.chest_clear)):
            kind = 'RPGSAA'
        elif RPG_SAA_PROVEN and sk.rpg_saa and rpg and saa and RPG_MIN_RANGE + 1500 < d < 30000 and tgt.chest_clear \
                and not self._ally_in_line(snap, me, tgt) and self._looks_away(me, tgt) and self.rng.random() < 0.25 + 0.35 * (lv - 7) / 3:
            # free play (the audit of 21/12: never chosen in m14 to m21): a rocket in hand and the SAA with rounds, the
            # enemy 9.5 to 30 m away in sight, no teammate in the line: Snake's combo 25 % of the fights at level 7,
            # 60 % at 10 (it knocks him down, then the SAA on the head of the lying man: proven in m11e). Only at one who looks
            # elsewhere: the two weapons take 2 to 5 s to bring up, and of 94 such fights in the rooms of 21 and 22/12 he won 16 %
            # and died in 49 %
            kind = 'RPGSAA'
        elif self.test_rpgsaa and rpg and saa and RPG_MIN_RANGE + 500 < d < 40000 and tgt.chest_clear:
            kind = 'RPGSAA'                      # test only: the combo at every fight that is far enough off for it
        self.fight = Fight(kind, tgt, self.ticks)
        self.fight.want_head = tgt.head_clear and self.rng.random() < sk.head
        self.fight.scope = scope and kind == 'FPVAIM'
        if self.fight.scope and self.weapon[0] != rifle[1] and self.equip is None:
            self._select(rifle[0], 'the scope')
        self.fight.side = self.rng.choice((-1.0, 1.0))
        e = math.radians(sk.err)
        self.fight.err = (self.rng.gauss(0, e), self.rng.gauss(0, e * 0.6))
        self.look.reset()
        if kind == 'QHS' and moves.moving(self, sk, self.fight) and d < moves.FIRE_NEAR and not tgt.down and not self._looks_away(me, tgt) and sk.decide < 0.88 and self.rng.random() < 0.3:
            kind = self.fight.kind = 'STRAFF'    # strafing and firing first, the head from there (want_head)
        if moves.moving(self, sk, self.fight):
            self.fight.want_head = self.fight.want_head or kind == 'STRAFF' and sk.qhs and self.rng.random() < sk.head
        self.event('fight', target=tgt.id, name=tgt.name, kind=kind, dist=int(d), source=tgt.source,
                   head_clear=tgt.head_clear, level=round(self.level.now(tgt.id), 2))
        self.fight.stop_t = self.ticks
        if self.answer.on is not None:
            self.answer.end('fight')
            if me.fpv and kind in ('QHS', 'FPVAIM'):         # (the view is up already, on him: the aim at once)
                self.fight.phase, self.fight.pt, self.fight.locked = 'aim', self.ticks, bool(me.locked)
                self.fight.still, self.fight.errs, self.fight.lock_seen = 0, [], bool(me.locked)

    GHOST_VOLLEYS, GHOST_TICKS = 4, 600

    def _ghost(self, c):
        """A man who stands in one place and takes volley after volley without falling is not there any more: his game is off, and the room keeps his
        figure for up to 30 s. Left alone while he does not move."""
        g = self.ghosts.get(c.id)
        if g is None or g[2] <= self.ticks or c.pos is None:
            return False
        if dist(c.pos, g[1]) > 300.0 or self.hit_tick > g[2] - self.GHOST_TICKS:       # (he moves, or somebody shoots: it may be he)
            del self.ghosts[c.id]
            return False
        return True

    def _volley(self, c):
        """A press with the sights on his head: counted while he stands where he stood at the last one."""
        g = self.ghosts.get(c.id)
        g = [g[0] + 1, g[1], 0] if g is not None and dist(c.pos, g[1]) <= 150.0 else [1, tuple(c.pos), 0]
        if g[0] >= self.GHOST_VOLLEYS:
            g[2] = self.ticks + self.GHOST_TICKS
            self.event('no_effect', target=c.id, volleys=g[0], at=[int(v) for v in c.pos])
        self.ghosts[c.id] = g

    def _react(self, me, c, sk):
        """Ticks between what he sees and what he does about it. Somebody he looks for over there already, by his steps, his shots or because he was
        there two seconds ago, is no surprise: a person answers that in about 0.15 s instead of 0.25."""
        if sk.still and self.moves_on and (self.answer.on is not None or self.gaze.expects(me, c)):
            return max(2, int(round(0.6 * sk.react)))
        return sk.react

    def _fight_tick(self, me, f, r):
        """Test only (--fight-ticks): every tick of a fight, to see where the time goes: what he pressed, what the game had made of the presses before."""
        c = f.target
        y, p = self.look.current(me.facing)
        self.fight_ticks.write(json.dumps([self.ticks, f.kind, f.phase, sorted(r[0]) if r else None, [round(v, 2) for v in r[1]] if r else None, me.act, int(me.locked),
                                           int(me.fpv), int(self.own.ready) if self.own else None, round(math.degrees(y), 1), round(math.degrees(p), 1),
                                           round(math.degrees(me.yaw()), 1), [int(v) for v in me.pos], [int(v) for v in c.pos], self.ticks - c.seen_tick,
                                           int(math.degrees(facing_toward(me.pos, c.pos))), me.life,
                                           int(math.degrees(yaw_of(me.lock_dir[0], me.lock_dir[2]))) if getattr(me, 'lock_dir', None) else None,
                                           hex(me.held), [hex(v) for v in me.aim_bits]]) + '\n')

    def _runs(self, me):
        return me.act in RUN_ACTS or self.weapon[0] == FAMAS and me.act in FAMAS_RUNS

    @staticmethod
    def _looks_away(me, c):
        """He does not look the doll's way (more than 60 degrees off, as his figure shows it)."""
        if c.facing is None:
            return False
        return abs(math.degrees(wrap(yaw_of(c.facing[0], c.facing[2]) - facing_toward(c.pos, me.pos)))) > 60.0

    # ------------------------------------------------------------------ techniques
    def _ally_in_line(self, snap, me, tgt):
        if snap.rule not in snap.team_rules or not self.perc.allies:
            return False
        a = facing_toward(me.pos, tgt.pos)
        dt = dist2d(me.pos, tgt.pos)
        for pid, p in self.perc.allies.items():
            if dist2d(me.pos, p) < dt and abs(math.degrees(wrap(facing_toward(me.pos, p) - a))) < 8:
                return True
        return False

    # The last unstick (Snake's D11 a, the project's default): in a VIRTUAL room only, 30 s within 3 m while trying to move
    # (roam, hunt, capture, order ...) with 3 unstucks or more in that time: the pause menu's SUICIDE (row 3 for the
    # host, 2 for a guest; "Really kill your player?" NO highlighted: LEFT, CIRCLE [MEMORY_MAP 8]); a death costs a
    # point in DEATHMATCH, never a soldier (VR); never in SHOOTING RANGE or a CHAT ROOM
    MOVING_MODES = ('roam', 'hunt', 'capture', 'order', 'offmesh', 'snipe', 'cover')

    def _last_unstick(self, snap, me):
        if snap.room is None or snap.room.real_combat or self.room_proc is not None or me.dead \
                or snap.rule in (G.SR, G.CHAT, 6) or self.mode not in self.MOVING_MODES:
            self.still_anchor = None
            return
        a = getattr(self, 'still_anchor', None)
        if a is None or dist2d(me.pos, a[0]) > 3000:
            self.still_anchor = (me.pos, self.ticks, self.stuck_n)
            return
        if self.ticks - a[1] >= 360 and self.stuck_n - a[2] >= 3 and self.leave_from != a[1]:
            # before that, 12 s of nothing but a way out: all SUICIDEs so far were of
            # soldiers who ran 28 to 37 m in those 30 s, back each time to the same noise or Kerotan. Who can walk is out of
            # the 3 m in a second or two
            self.leave_from, self.leave_until = a[1], self.ticks + 240
            self._set_goal(self.nav.random_goal(snap.rule, self.rng, far_from=me.pos) if self.nav else None, 'roam (away from here)')
            self.event('leave_spot', pos=[int(v) for v in me.pos], unsticks=self.stuck_n - a[2])
        if self.ticks - a[1] >= 600 and self.stuck_n - a[2] >= 3:
            self.still_anchor = None
            pm = self.pausemenu
            how = 'pause menu SUICIDE by its id, YES read'
            self.room_proc = {'kind': 'suicide', 'try': 1, 'how': how, 't': self.ticks,
                              'steps': pm.open() + pm.goto('SUICIDE') + pm.choose() + pm.yes()}
            self.event('suicide_start', why='stuck 30 s within 3 m, %d unsticks' % (self.stuck_n - a[2]),
                       pos=[int(v) for v in me.pos], how=how)
            self._shot_now = True

    def _crawl_now(self, me):
        """Low on purpose: following a path through a crawl-only passage this very tick, or standing in one (the mesh
        under it is AREA_CRAWL: a fight there cannot stand up). m28: the flag kept from the path made the host fight
        crouched in the open after the passage, and die prone."""
        if self.burrow.under(me):
            return True                          # no room over him to stand up, whatever the mesh calls the place
        if getattr(self, 'crawl_want', False) and self.ticks - getattr(self, 'crawl_set_t', -999) <= 2 \
                or self.ticks < self.low_until:
            return True
        if not self.nav or not getattr(self.nav, 'dir', None):
            return False
        if self.ticks - getattr(self, 'crawl_area_t', -999) >= 10:
            self.crawl_area_t = self.ticks
            try:
                q, area, _ = self.nav.near(me.feet)
            except Exception:  # noqa: BLE001
                q, area = None, 0
            self.crawl_area = q is not None and area == AREA_CRAWL and dist2d(q, me.feet) < 400
        return getattr(self, 'crawl_area', False)

    LOW_WAYS = (0.0, math.pi, math.pi / 2, -math.pi / 2)

    def _low_stuck(self, snap, me):
        """Lying or crouched in a passage and not 0.3 m in 3 s although the game reads the stick: a lying body moves along its own
        length only, so forward, then back, then the sides, 1.5 s each. (SPEED cap2_B: n15's crawl passage, the
        host pushed 160 s to its side, to the round's end: the stuck count was for a standing soldier only.)"""
        if self.low_at is None or dist2d(self.low_at, me.pos) > 2500:
            self.low_at, self.low_n = me.pos, 0
        if me.stance == 'stand' or len(self.moves) < 60 or me.fpv or self.taps.busy('cross') \
                or not (me.held & STICK_BITS or not self.stick_seen) or not self._crawl_now(me) \
                or dist2d(self.moves[-60][1], me.pos) >= 300:
            return False
        if self.low_n and self.unstuck_dir and dist2d(self.low_at, me.pos) > 600:
            way = self.unstuck_dir               # that way he moved: on with it
        else:
            y = me.yaw() + self.LOW_WAYS[self.low_n % 4]
            way = (math.sin(y), math.cos(y))
            self.low_n += 1
        self.stuck_n += 1
        self.moves, self.path, self.low_at = [], [], me.pos
        self.unstuck_dir, self.unstuck_until = way, self.ticks + 30
        self.low_until = self.ticks + 32
        self.event('unstuck', n=self.stuck_n, pos=[int(v) for v in me.pos], act=me.act, low=self.low_n, link=False)
        if self.low_n % 4 == 0:
            self._set_goal(self.nav.random_goal(snap.rule, self.rng, far_from=me.pos) if self.nav else None, 'roam (stuck)')
        return True

    def _loading(self):
        if (self.ready_seen or self.load_seen) and self.own is not None:
            return self.own.loading              # the game's own word (status.py), whatever the soldier's grade makes of the time
        return self.load_left > 0

    def _not_ready(self, f):
        """The gun is not ready to fire yet (being raised, or his last shot still plays): a press now is lost."""
        if not self.ready_seen or self.own is None or self.own.ready is not False:
            return False
        f.unready = getattr(f, 'unready', 0) + 1
        return f.unready <= UNREADY_MOST

    def _barrel(self):
        """The next round of an aim in first person flies along the barrel, not to the point the view meets."""
        if self.weapon[0] in BARREL_GUNS:
            return True
        # (on MPO classic the bit is not checked: by the time since the last round)
        return self.own.swing if self.own is not None and self.layout.t is not None and not self.layout.t.classic else self.ticks - self.round_t < BARREL_TICKS

    def _arms_swing(self, me, sk, f, c, d):
        """On target, but his arms still swing from the last round, as he sees on his screen: a good player lets them come to rest first when
        the man stands, has not hit him, and looks elsewhere or is farther than 12 m. How often he does is the level's. (Before one who faces him
        he fires at once: a choice, not a finding; not through a scope, where the barrel is a degree off even at rest. In m48 five of six waits of 0.4 s and more ended in a kill and four in his own death; without a
        wait, beyond 6 m, five and three of ten.)"""
        if d < HOLD_NEAR or self.own is None or self.layout.t is None or self.layout.t.classic or not self.own.swing or self.weapon[0] in BARREL_GUNS \
                or math.hypot(c.vel[0], c.vel[2]) >= STILL or c.down \
                or d < HOLD_FAR and self.weapon[0] not in SNIPER_RIFLES and not self._looks_away(me, c) \
                or self.hit_tick >= max(0, f.pt - 20):
            return False
        if getattr(f, 'swung', 0) == 0:
            # (on the move he does not stand and wait for them before one who may look his way: that is what got the dolls killed on 23/12)
            f.patient = self.rng.random() < 2.0 * sk.decide - 1.0 and (not moves.moving(self, sk, f) or self._looks_away(me, c))
        f.swung = getattr(f, 'swung', 0) + 1
        return f.patient and f.swung <= (ARMS_MOVING if moves.moving(self, sk, f) else BARREL_TICKS)

    def _feel(self, me):
        """Own hits, for the record: one event a burst, each hit with the LIFE it took, his action, whether the gun was ready and R held."""
        if me.dead:
            self.hurt = None
        elif self.hit_tick == self.ticks:
            h = self.hurt = self.hurt or dict(t0=self.ticks, hits=[])
            h['hits'].append([self.ticks - h['t0'], self.hit_log[-1][1] if self.hit_log else None, me.act, 1 if self.own and self.own.ready else 0, 1 if me.fpv else 0])
        elif self.hurt is not None and self.ticks - self.hit_tick >= 30:
            self.event('hurt', hits=self.hurt['hits'], life=me.life)
            self.hurt = None

    @staticmethod
    def _item_in_hand(ctx, me):
        """MPO classic keeps no id of it in the work: the id byte (+0x10) of the instance the work points to."""
        if getattr(me, 'item', None) is None and getattr(getattr(me, 't', None), 'classic', False) and G.is_ram(getattr(me, 'item_ptr', 0)):
            try:
                me.item = ctx.read(me.item_ptr + 0x10, 1)[0]
            except Exception:  # noqa: BLE001 (a read across a stage change)
                pass

    def _gun(self, ctx, me):
        """Rounds in the magazine now, read for the record of a shot; None when there is no gun."""
        try:
            n = int.from_bytes(ctx.read(me.weapon_ptr + 0x1C, 4), 'little') if G.is_ram(me.weapon_ptr) else None
        except Exception:  # noqa: BLE001
            return None
        if n is not None:
            if self.gun_was[0] == me.weapon_ptr and n < self.gun_was[1]:
                self.round_t = self.ticks
            self.gun_was = me.weapon_ptr, n
        return n

    def _watch_shot(self, ctx, snap, me):
        """For the record only, never for a decision: where his head really is, against the line of the gun, in each of the 8 ticks
        after a press. `x` (mm) along his own movement across the line: more than 0 = the bullet passes behind him; `y` (mm): more
        than 0 = below the point aimed at. Each row: tick, x, y, magazine, his action, ready, the view's turn since the press (mm at his
        distance, along his movement and up), his own way across since the press (mm), his LIFE."""
        s = self.shot_watch
        if s is None:
            return
        n = self.ticks - s['t']
        w = next((x for x in snap.works if x.id == s['id']), None)
        if w is not None and me.fpv:
            eye, (yaw, pitch) = self._eye(me), self.look.current(me.facing)
            v = sub(tuple(a + o for a, o in zip(w.head, s['off'])), eye)
            d = math.hypot(v[0], v[2])
            x = d * math.sin(wrap(yaw_of(v[0], v[2]) - yaw))
            s['rows'].append([n, int(x * s['side']), int(v[1] - d * math.tan(pitch)), self._gun(ctx, me), w.act,
                              1 if self.own and self.own.ready else 0,
                              int(d * wrap(yaw - s['yaw']) * s['side']), int(d * (pitch - s['pitch'])),
                              int(((w.pos[0] - s['at'][0]) * math.cos(s['yaw']) - (w.pos[2] - s['at'][2]) * math.sin(s['yaw'])) * s['side']), w.life])
        if n >= 14 or w is None or n >= 8 and not me.fpv:
            g = [r for r in s['rows'] if r[3] is not None and s['mag'] is not None and r[3] < s['mag']]
            if g and s['waited'] <= 1:
                self.leaves[s['w']] = self._leaves(s['w']) + 0.3 * (g[0][0] - self._leaves(s['w']))
            self.event('shot_track', target=s['id'], dist=s['d'], across=s['across'], left=g[0][0] if g else None,
                       off=g[0][1:3] if g else None, rows=s['rows'], waited=s['waited'], spawned=s['spawned'], note='his place, LIFE and time in play logged only')
            self.shot_watch = None

    def _leaves(self, w=None):
        w = self.weapon[0] if w is None else w
        return self.leaves.get(w, LEAVES.get(w, LEAVES_GUESS))

    def _shot_leaves(self, ctx, me, f, c, d, eye):
        """The press of an aimed shot: _watch_shot follows it."""
        f.mag0 = f.fire_mag = self._gun(ctx, me)
        f.kick = False
        a = yaw_of(c.seen_head[0] - eye[0], c.seen_head[2] - eye[2])
        vx = c.vel[0] * math.cos(a) - c.vel[2] * math.sin(a)          # his speed across the line, + to the side the yaw grows to
        self.shot_watch = dict(t=self.ticks, id=c.id, w=self.weapon[0], d=int(d), off=f.off, side=-1 if vx < 0 else 1, across=int(vx), rows=[],
                               yaw=self.look.current(me.facing)[0], pitch=self.look.current(me.facing)[1], at=c.pos,
                               mag=self._gun(ctx, me), waited=getattr(f, 'unready', 0),
                               spawned=[self.ticks - self.in_play.get(i, self.ticks) for i in (me.id, c.id)])
        f.unready = 0

    def _break_off(self, me, sk, f, c, d):
        """Hit while it aims for the head: finish the shot or leave the aim? A hit does not stop a soldier from firing (RE 22/12), so he
        finishes when the shot comes before his last LIFE is gone: LIFE left, what the last hits took and how fast they came tell it to a
        player as to a doll, from the second hit on; the level says how well he judges it. Leaving: to cover within 4 m, else STRAFF with
        the lock, else a run across his line and a new aim."""
        h = [x for x in self.hit_log if sk.react <= self.ticks - x[0] <= 60 + sk.react]
        if len(h) < 2 or getattr(f, 'broke', 0) >= 3:
            return False
        gaps = sorted(b[0] - a[0] for a, b in zip(h, h[1:]))
        gap, loss = gaps[len(gaps) // 2], sum(x[1] for x in h) / len(h)
        left = gap * math.ceil(me.life / max(1.0, loss))             # ticks until the hit that kills him
        err = getattr(f, 'left', None) if f.phase == 'aim' else None
        need = self.look.ticks_for(err) + 3 if err else 10
        judged = need * math.exp(self.rng.gauss(0.0, 1.0 - sk.decide))
        out = judged > left
        to = None
        if out:
            cov = self._cover_from(me, c, 4000.0) if self.rng.random() < sk.decide else None
            to = 'cover' if cov else 'STRAFF' if sk.strafe and d <= self._lock_range() and self.weapon[0] not in SHOULDER else 'run'
            f.broke = getattr(f, 'broke', 0) + 1
            if cov:
                self.cover_goal = (tuple(cov[:3]), self.ticks + 60, cov)
                self.fight_block[c.id] = self.ticks + 40
                self.fight = None
            elif to == 'STRAFF':
                f.kind, f.phase, f.locked = 'STRAFF', 'start', False
            else:
                f.phase, f.pt, f.side, f.run = 'dodge', self.ticks, self.rng.choice((-1.0, 1.0)), self.rng.randint(8, 14)
            self.look.reset()
        self.event('hit_in_aim', target=c.id, gap=gap, loss=int(loss), left=left, need=need, judged=round(judged, 1), dist=int(d), then=to or 'goes on')
        return out

    def _cover_from(self, me, c, most):
        """The nearest cover place within `most` that his line does not reach, or None."""
        if not self.nav or not getattr(self.nav, 'cover', None) or c.seen_head is None:
            return None
        near = sorted((dist2d(r, me.pos), i) for i, r in enumerate(self.nav.cover) if len(r) >= 3 and 500 < dist2d(r, me.pos) < most)[:6]
        rows = [self.nav.cover[i] for _, i in near]
        rows = [r for r in rows if abs(r[1] - me.feet[1]) < 1000]
        if not rows:
            return None
        free = self.nav.clear_many([(c.seen_head, (r[0], r[1] + 900.0, r[2])) for r in rows])
        return next((r for r, seen in zip(rows, free) if not seen), None)

    def _range_fight(self, me, sk):
        """SHOOTING RANGE: whether an enemy comes before the targets now: one it sees within RANGE_FIGHT, one that shoots at it, and the
        fight it is in until he is out of sight for RANGE_LOST. Then the targets again."""
        if self.ticks - self.hit_tick < RANGE_HIT and self.hit_tick >= 0:
            return True
        f = self.fight
        if f is not None and f.target.id in self.perc.contacts:
            c = self.perc.contacts[f.target.id]
            if not c.dead and self.ticks - c.tick <= RANGE_LOST:
                return True
        return any(dist(me.pos, c.pos) < RANGE_FIGHT and not self._ghost(c) and self.perc.reacted(c, self.ticks, self._react(me, c, sk))
                   for c in self.perc.visible())

    def _blind(self, snap, me, sk):
        """The white of a stun grenade before its eyes (flash.py): no aim, no lock, no shot. Out of the last enemy's line to a cover
        place near by, else a few steps across it. With nobody known the same: who threw it is near (until m43 he stood still for 10 s and
        was shot); he knows the ground around him from before, as a player does."""
        self.fight, self.gren, self.mode = None, None, 'blind'
        if self.blind_to is None:
            last = max((c for c in self.perc.contacts.values() if c.seen_tick >= 0 and self.ticks - c.seen_tick <= 100),
                       key=lambda c: c.seen_tick, default=None)
            if last is None:
                near = [c for c in getattr(self.nav, 'cover', None) or [] if len(c) >= 3 and abs(c[1] - me.feet[1]) < 1500 and dist2d(c, me.pos) < 8000]
                cov, a = min(near, key=lambda c: dist2d(c, me.pos), default=None), me.yaw() + self.rng.uniform(-0.6, 0.6)
            else:
                cov = self._cover_from(me, last, 8000.0)
                a = facing_toward(last.pos, me.pos) + self.rng.choice((-1.0, 1.0)) * math.radians(self.rng.uniform(50, 80))
            self.blind_to = ('cover', cov) if cov else ('run', (math.sin(a), math.cos(a)), self.ticks + 30)
            self.event('blind', opacity=round(self.white), then=self.blind_to[0])
        if self.blind_to[0] == 'cover':
            cov = self.blind_to[1]
            if dist2d(me.pos, cov) < 800:
                return self._cover_hold(snap, me, cov)
            if self.goal_why != 'blind':
                self._set_goal(tuple(cov[:3]), 'blind')
            return self._move_to_goal(snap, me, sk, 'cover')
        return self._move_dir(snap, me, self.blind_to[1], set()) if self.ticks < self.blind_to[2] else (set(), (0.0, 0.0))

    def _fire(self, held, auto_ok=True):
        if self.weapon[0] in AUTO_WEAPONS and auto_ok:
            held.add('square')
        else:
            self.taps.tap('square', 2, 2)
        if self.fight:
            self.fight.shots += 1

    def _stand_first(self, me, held):
        """Never crawl into a death (killed lying: no fulton) and never roll by mistake: CROSS only with the stick at
        rest, once the low posture has held 3 ticks (the hips' height is noisy in a transition) and 12 ticks after the
        last CROSS (m3: CROSS taps while the posture changed made the doll roll and crawl for minutes)."""
        if self.ladders.ride is not None:
            self.low_ticks = 0                      # hanging on a ladder reads as a crawl; CROSS lets go
            return False
        low = me.stance in ('crawl', 'prone', 'crouch')
        if low and self.fight and self.fight.crouch_until > self.ticks:
            return True                         # a STRAFF crouch on purpose: stay still
        if self._crawl_now(me):
            # a crawl-only passage of the path (nav AREA_CRAWL, COVERAGE G4): get low with the stick at rest, then move
            if low:
                return False
            if not self.taps.busy('cross') and self.ticks - self.cross_tick >= 12:
                self.taps.tap('cross', 2, 3)
                self.cross_tick = self.ticks
            return True
        self.low_ticks = self.low_ticks + 1 if low else 0
        if not low:
            self.rises = 0
        if self.taps.busy('cross') or self.ticks - self.cross_tick < 12:
            return low or self.taps.busy('cross')
        if self.low_ticks >= 3:
            self.rises += 1
            if self.rises > 4:
                # CROSS four times and still low: no room to stand here, whatever the mesh says: on, low, for 5 s
                self.rises, self.low_until = 0, self.ticks + 100
                self.event('no_room_to_stand', pos=[int(v) for v in me.pos], stance=me.stance)
                return False
            self.taps.tap('cross', 2, 3)
            self.cross_tick = self.ticks
            return True
        return low

    def _fight(self, snap, me, sk):
        f = self.fight
        c = f.target
        aim.saw(self, c)
        held = {'ltrigger'}
        tgt_pos = c.pos
        d = dist(me.pos, tgt_pos)
        to_yaw = facing_toward(me.pos, tgt_pos)
        face_err = abs(math.degrees(wrap(me.yaw() - to_yaw)))
        fwd = snap.cam_forward()
        ally_block = self._ally_in_line(snap, me, c)
        f.still_n = getattr(f, 'still_n', 0) + 1 if math.hypot(c.vel[0], c.vel[2]) < STILL and self.ticks - c.seen_tick <= 2 else 0
        reach = self._lock_range()
        lost = self.ticks - c.seen_tick > 2 if c.seen_tick >= 0 else True
        if f.kind in ('LOCKFIRE', 'STRAFF', 'QHS'):
            if f.locked and (lost or self.ticks - f.lock_tick > 1):
                f.locked = False                 # the line broken, or L released
            f.can_lock = f.locked or (d <= reach and face_err <= LOCK_CONE and not lost)
        if f.kind == 'THROW':
            return self._throw(snap, me, sk, f, c, d, face_err, fwd)
        if self._to_sidearm(me, sk, f, c, d, lost):
            return set(), (0.0, 0.0)
        if self.weapon[0] in MELEE and f.kind != 'CQC':
            f.kind, f.phase, f.pt, f.locked = 'CQC', 'start', self.ticks, False        # (a knife to finish a sleeper, or no gun left)
        if f.kind == 'CQC':
            if me.act in self._throw_acts():         # the other one threw him: nothing helps until it is over
                f.last_shot = self.ticks
                return set(), (0.0, 0.0)
            return knives.fight(self, snap, me, sk, f, c, d, face_err)
        if d > FAR_RANGE.get(self.weapon[0], FIRE_RANGE) and not getattr(f, 'scope', False) or (d > reach and not f.locked and f.kind in ('LOCKFIRE', 'STRAFF')) or \
                (self.weapon[0] in SHOTGUNS and d > SHOTGUN_RANGE):
            # too far for the lock (or for a shotgun's spread, 9 m): close in on him
            self._set_goal(tgt_pos, 'close %d' % c.id)
            return self._move_to_goal(snap, me, sk, 'close')
        if f.kind == 'RPGSAA':
            return self._rpgsaa(snap, me, sk, f, c, d, ally_block)
        r = moves.load(self, snap, me, sk, f, c, d)
        if r is not None:
            return r
        mv = moves.moving(self, sk, f)
        if f.kind in ('QHS', 'FPVAIM') and d < 0.8 * (NEAR_QHS if sk.qhs else NEAR_FIGHT) and f.phase in ('start', 'lock', 'face', 'turn') \
                and not getattr(f, 'scope', False) and self.weapon[0] not in SHOULDER and not c.down:
            f.kind, f.phase = 'STRAFF' if sk.strafe else 'LOCKFIRE', 'start'
            self.event('technique_switch', target=c.id, technique=f.kind, why='near', dist=int(d))
        if f.kind in ('QHS', 'FPVAIM'):
            return self._qhs(snap, me, sk, f, c, d, ally_block)
        # LOCKFIRE / STRAFF
        # from 4 m on the head again, once he has been there for the reaction's time (2 s after an aim that would not hold him): in the
        # rooms of 21 and 22/12 a headshot fight at 5 to 16 m killed in 1.3 s (median; 457 fights, 53 % won, 34 % lost), a lock fight in
        # 5.1 s (71 fights, 18 % and 15 %)
        f.calm = getattr(f, 'calm', 0) + 1 if d > 1.6 * (NEAR_QHS if sk.qhs else NEAR_FIGHT) and not lost and c.head_clear else 0
        if mv and getattr(f, 'pop', None) is None:
            f.pop = self.rng.randint(12, 36)             # he strafes and fires that long before he goes for the head
        if getattr(f, 'want_head', False) and f.calm >= (40 if getattr(f, 'timeouts', 0) >= 2 else f.pop if mv else max(4, sk.react)) \
                and self.weapon[0] not in SHOTGUNS:
            f.kind, f.phase, f.pt, f.locked, f.calm, f.timeouts = 'QHS' if sk.qhs and d <= reach else 'FPVAIM', 'start', self.ticks, False, 0, 0
            f.pop, f.stop_t = None, self.ticks
            self.event('technique_switch', target=c.id, technique=f.kind, why='room for the head', dist=int(d))
            return set(), (0.0, 0.0)
        stick = (0.0, 0.0)
        if getattr(f, 'cstate', None) is None and self._stand_first(me, held):
            return held, (0.0, 0.0)
        if not hasattr(f, 'knows'):
            f.knows = self.rng.random() < sk.decide               # whether he fights it near as he should (the level)
        if not lost and self._throw_pays(me, f, c, d):       # (he need not face him yet: the grab turns him)
            f.kind, f.phase, f.pt, f.locked, f.tries = 'THROW', 'empty', self.ticks, False, 0
            self.event('throw_start', target=c.id, dist=int(d), grade=self.knife_grade, life=me.life)
            return self._throw(snap, me, sk, f, c, d, face_err, fwd)
        if not f.can_lock and face_err > LOCK_CONE:
            # L would take nobody (or somebody else): a short run his way first, without L
            return self._turn_to(snap, me, tgt_pos, d)
        self._take_lock(me, f)
        if not f.locked:
            return held - {'ltrigger'}, (0.0, 0.0)      # his line just broke: L up, pressed again when he shows
        # (the man past him or another one in the lock: he stood 3 s with his back to him, 1.4 m away: L up, turned, L again)
        helpless = me.act in self._throw_acts() or me.down or 0x34 <= me.act <= 0x3E        # thrown, down, getting up: nothing to let go of
        f.astray = getattr(f, 'astray', 0) + 1 if face_err > LOCK_CONE and not helpless and not self._lock_on(me, tgt_pos) else 0
        if f.astray >= LOCK_ASTRAY:
            self.event('lock_astray', target=c.id, dist=int(d), face=int(face_err), locked=me.locked)
            f.locked, f.astray, f.idle = False, 0, 0
            return held - {'ltrigger'}, (0.0, 0.0)
        if d < (NEAR_STAND if not mv else BACK_TO if getattr(f, 'way', None) is not None else TOO_NEAR) and getattr(f, 'cstate', None) is None:
            f.blank = getattr(f, 'blank', 0) + 1 if d < POINT_BLANK else 0
            f.off_him = d < TOO_NEAR and (getattr(f, 'off_him', False) or f.blank >= BLANK_SEES)
            stick = self._near_step(snap, me, f, tgt_pos, d) if f.knows or f.off_him else (0.0, 0.0)
        elif self._runs(me) and me.locked:
            stick = (0.0, 0.0)                   # the lock came while he ran: at rest first, then the armed step
        elif mv and not me.locked and f.unlocked < moves.LOCK_WAIT:
            f.unlocked += 1                      # the lock first, then the stick (moves.step)
        elif f.kind == 'STRAFF':
            if self.ticks >= f.side_until:
                f.side = -f.side
                # (the AK-47 gives 6.7 rounds a second in the open, standing, back or to one side; what a change of side costs is not
                # measured; until then he changed every 6 to 20 ticks)
                f.side_until = self.ticks + (moves.next_side(self, sk) if mv else self.rng.randint(12 + int(18 * sk.decide), 24 + int(36 * sk.decide)))
            cs = getattr(f, 'cstate', None)
            if cs is None and sk.crouch and self.rng.random() < 0.006 and f.shots > 4 and me.stance == 'stand':
                f.cstate, f.cstart, f.cdur = 'down', self.ticks, self.rng.randint(8, 20)
                f.crouch_until = self.ticks + 40
                self.taps.tap('cross', 2, 2)          # stick at rest on this tick: crouch, not a roll
                f.cycles += 1
                cs = 'down'
            if cs == 'down':
                stick = (0.0, 0.0)
                if self.ticks - f.cstart >= f.cdur and not self.taps.busy('cross'):
                    self.taps.tap('cross', 2, 2)      # stand up again, stick at rest
                    f.cstate, f.cstart = 'up', self.ticks
            elif cs == 'up':
                stick = (0.0, 0.0)
                if self.ticks - f.cstart >= 6:
                    f.cstate = None
                    f.crouch_until = -1
            elif fwd:
                px, pz = -(tgt_pos[2] - me.pos[2]), tgt_pos[0] - me.pos[0]
                n = math.hypot(px, pz) or 1.0
                wd = (px / n * f.side, pz / n * f.side)
                if mv and self.ticks % 5 == 0 and not self._room(me, wd[0], wd[1], 700.0) and self._room(me, -wd[0], -wd[1], 700.0):
                    f.side, wd = -f.side, (-wd[0], -wd[1])       # a wall or a drop: the other way
                    f.side_until = self.ticks + moves.next_side(self, sk)
                stick = self.stick.stick_for(wd, fwd)
                self._remember_stick(stick)
        if (face_err < 15 or self._lock_on(me, tgt_pos)) and not ally_block:
            b_len = sk.burst * 2 if self.weapon[0] == M63 else sk.burst      # the M63: long bursts (100 rounds)
            # (near, the trigger stays down: at 1 m the pauses only give him time; full pauses from 8 m on)
            # (a weak doll keeps some of its pauses near, too)
            pause = int(round(sk.pause * max(min(1.0, d / 8000.0), 0.5 * (1.0 - sk.decide))))
            burst = (self.ticks - f.t0) % (b_len + (pause if pause > 1 else 0))
            if burst < b_len:
                self._fire(held)
        # what the trigger yields: ticks in this lock, with SQUARE down, with the gun ready, with a wall at the muzzle; rounds gone
        y = f.yield_ = getattr(f, 'yield_', None) or [0, 0, 0, 0, 0]
        mag, was = self._gun(self.ctx_now, me), getattr(f, 'mag', None)
        f.mag = mag
        for i, v in enumerate((True, 'square' in held, self.own and self.own.ready, self.step_now == status.BLOCKED, mag is not None and was is not None and mag < was)):
            y[i] += bool(v)
        loads = self._loading()
        f.loads = getattr(f, 'loads', 0) + 1 if loads else 0
        busy = loads and f.loads <= 120                     # (the longest loading takes 79 ticks)
        f.idle = getattr(f, 'idle', 0) + 1 if mag and mag == was and not busy and not ally_block else 0
        if f.idle >= IDLE_MOST:
            return self._let_go(snap, me, f, c, d, face_err, 'square' in held, mag)
        if self.step_now == status.BLOCKED:
            f.blocked = getattr(f, 'blocked', 0) + 1
        if getattr(f, 'blocked', 0) >= 4 and fwd:            # a wall right before the gun: three steps to the side with the clearer line
            stick, f.blocked = self._past_the_wall(snap, me, f, c), f.blocked + 1
            if f.blocked > 16:
                f.blocked = 0
        return held, stick

    def _qhs(self, snap, me, sk, f, c, d, ally_block):
        """QHS (Snake / GAMEPLAY 10.4): lock (L), quick R into first person, raise the view to the head, fire, release
        everything, turn on the spot moving left / right, again. FPVAIM: the same without the lock (out of lock range).
        L goes up once first person is on: with L still held the look turns four times slower (, the cause of
        two thirds of all aim timeouts)."""
        held = set() if f.kind == 'FPVAIM' else {'ltrigger'}
        if f.phase in ('lock', 'fpv', 'aim') and any(t == self.ticks - sk.react for t, _ in self.hit_log) and self._break_off(me, sk, f, c, d):
            return set(), (0.0, 0.0)
        ph = f.phase
        age = self.ticks - f.pt
        mv = moves.moving(self, sk, f) and not c.down

        def go(p):
            f.phase, f.pt = p, self.ticks
        if ph == 'slip':
            r = moves.step(self, snap, me, sk, f, c, d, ally_block, self.ticks - c.seen_tick > 2)
            if r is not None:
                return r
            go('start')
            ph, age, f.stop_t = 'start', 0, self.ticks
        if mv and ph in ('lock', 'fpv', 'aim'):
            left = getattr(f, 'left', None) if ph == 'aim' else None
            if moves.stood_too_long(self, sk, f, left is not None and sum(left) < 0.012 * TURN and age > 1):
                f.timeouts = getattr(f, 'timeouts', 0) + 1
                if ph == 'aim':
                    self.event('aim_timeout', target=c.id, dist=int(d), trace=getattr(f, 'trace', [])[-20:], look=[self.look.sign_yaw, self.look.vec_pitch], began=getattr(f, 'began', None))
                f.trace = []
                if f.timeouts >= 3 and sk.strafe and d <= self._lock_range():
                    self.event('technique_switch', target=c.id, technique='STRAFF', why='aim timeouts')
                    f.kind, f.phase = 'STRAFF', 'start'
                    self.look.reset()
                    return set(), (0.0, 0.0)
                moves.slip(self, me, sk, f, c, d, 'too long')
                return set(), (0.0, 0.0)
        if ph == 'start':
            if self._stand_first(me, held):
                return held, (0.0, 0.0)
            go('lock')
            f.stop_t = self.ticks
            ph, age = 'lock', 0
        if ph == 'lock':
            face_err = abs(math.degrees(wrap(me.yaw() - facing_toward(me.pos, c.pos))))
            if f.kind == 'QHS' and f.can_lock:
                self._take_lock(me, f)
            if f.kind == 'QHS' and not f.locked:
                held.discard('ltrigger')        # L only takes somebody at the press: up until he is there to take
            if f.kind == 'QHS' and not f.locked and face_err > LOCK_CONE and age < 6:
                age = 6                         # outside L's cone: waiting for the lock is lost time, face him now
            # no lock to be had (too far for L, or it did not take him): first person begins where the BODY looks,
            #  and the body turns by itself within some ticks of a push of the stick (gaze.py)
            if mv and self.weapon[0] not in SHOULDER and face_err > PUSH_FROM and getattr(f, 'pushes', 0) < PUSHES \
                    and (f.kind == 'FPVAIM' or not f.locked and (age >= 4 or face_err > LOCK_CONE)):
                f.pushes = getattr(f, 'pushes', 0) + 1
                f.stop_t = self.ticks           # (a run: he does not stand)
                return self._move_dir(snap, me, (c.pos[0] - me.pos[0], c.pos[2] - me.pos[2]), set())
            if mv and getattr(f, 'pushes', 0) >= PUSHES and f.kind == 'QHS' and not f.locked and f.can_lock:
                f.pushes, age, f.pt = 0, 0, self.ticks           # turned to him: L again
                self._take_lock(me, f)
                return {'ltrigger'}, (0.0, 0.0)
            # (first person begins exactly on the man the lock has, wherever the body still looks: R a tick
            # after L, no waiting until he has turned; it was 0.2 s of every first shot)
            if f.kind == 'QHS' and f.locked and age >= 1 or face_err < 10 and f.kind != 'QHS' or (f.kind == 'FPVAIM' or age >= 6) and face_err < 40 or self.weapon[0] in SHOULDER:
                go('fpv')                       # (at the scope there is no run to face him: the look turns)
            elif f.kind == 'FPVAIM' or age >= 6:
                # the lock did not turn it (m14 / m15: every aim timeout but a few began 30 to 180 deg off the target,
                # every shot within 5 deg; the look's ramp turns about 30 deg in the aim's 20 ticks): face him with
                # a short run his way (no L: with L the stick strides sideways), then lock again; twice, then STRAFF
                f.turns = getattr(f, 'turns', 0) + 1
                if f.turns > 2:
                    if sk.strafe:
                        self.event('technique_switch', target=c.id, technique='STRAFF', why='could not face him')
                        f.kind, f.phase = 'STRAFF', 'start'
                        return set(), (0.0, 0.0)
                    go('fpv')
                    return held, (0.0, 0.0)
                go('face')
            return held, (0.0, 0.0)
        if ph == 'dodge':
            if age >= f.run:
                go('start')
                return set(), (0.0, 0.0)
            return self._move_dir(snap, me, (-(c.pos[2] - me.pos[2]) * f.side, (c.pos[0] - me.pos[0]) * f.side), set())
        if ph == 'face':                        # (named 'turn' until 21/12: it hid the turn after a shot below)
            if age >= 5 or f.kind == 'QHS' and age >= 2 and abs(math.degrees(wrap(me.yaw() - facing_toward(me.pos, c.pos)))) < LOCK_CONE - 5:
                go('lock')
                f.stop_t = self.ticks            # (a run: he did not stand)
                return held, (0.0, 0.0)
            return self._turn_to(snap, me, c.pos, d)
        if ph == 'fpv':
            held.add('rtrigger')
            if age <= 1:
                f.lock_seen = bool(me.locked)
            if getattr(f, 'pushes', 0) and not me.fpv and not me.locked:
                off = abs(math.degrees(wrap(me.yaw() - facing_toward(me.pos, c.pos))))
                if age <= 2 and off > 5.0:      # (the stick stays that way until first person is on: the body goes on turning)
                    return {'rtrigger'}, self._move_dir(snap, me, (c.pos[0] - me.pos[0], c.pos[2] - me.pos[2]), set())[1]
            if me.fpv or age >= 10:
                f.pushes = 0
                go('aim')
                self.look.reset()
                f.still, f.errs = 0, []
            return held, (0.0, 0.0)
        if ph == 'aim':
            held.add('rtrigger')
            held.discard('ltrigger')
            if not me.fpv and age > 3:
                go('release')
                return set(), (0.0, 0.0)
            # the head (lead for his motion at the level's share), plus this aim's error, settling over 10 ticks
            # the aim point is where he was last SEEN, moved on by his seen motion (never a sound's rough place:
            # m4b, noise contacts made the aim chase a jittered point)
            since = self.ticks - c.seen_tick if c.seen_tick >= 0 else 99
            if since > 10 or c.seen_head is None:
                go('release')
                return set(), (0.0, 0.0)
            eye = self._eye(me)
            if age <= 1:                         # (an aim is 1 tick old when it comes here first)
                f.swung = f.held_on = 0
            return self._aim_on(snap, me, sk, f, c, d, ally_block, age, eye, held, mv)
        if ph == 'fire':
            held.add('rtrigger')
            held.discard('ltrigger')
            # an automatic weapon: a short burst on the head (SQUARE held 6 ticks), the look still corrected; on one who lies, until half a
            # second after he is up: a lying man takes body hits, the most near the head (the SAA's 48), and the head he raises comes
            # into the burst
            if c.down:
                f.lay = self.ticks
            most = 6 if self.ticks - c.seen_tick > 4 or not self.weapon[1] else 60 if self.ticks - getattr(f, 'lay', -999) <= 10 \
                else moves.volley(self, sk, f, d) if mv and sk.decide >= 0.6 and self.weapon[0] not in BARREL_GUNS else self._hold_for(sk, f, d)
            now, was = self._gun(self.ctx_now, me), getattr(f, 'fire_mag', None)
            kicked, f.kick = getattr(f, 'kick', False), now is not None and was is not None and now < was
            f.fire_mag = now
            if self.weapon[0] in AUTO_WEAPONS and age < most:
                held.add('square')
                # the view stays on him from round to round (the kick of one is gone the tick after)
                f.fire_stick = aim.follow(self, me, sk, f, c, d, 10, self._eye(me), steady=not kicked)[0]
                return held, f.fire_stick
            # any other gun: R down until the round has left. With R up after 3 ticks 7 of 13 presses of the SAA, whose round takes 5,
            # fired nothing; the AK-47, the M16 and the M870 lost 13 of 518
            mag, mag0 = now, getattr(f, 'mag0', None)
            left = mag is not None and mag0 is not None and mag < mag0
            if age >= (most + 1 if self.weapon[0] in AUTO_WEAPONS else 3 if left else self._leaves() + 4):
                # test option --stay-aims N (0: Snake's QHS, the gun down after every press): N times more from the eye while he is in sight
                f.stays = getattr(f, 'stays', 0) + 1
                if f.stays <= self.stay_aims and me.fpv and not c.dead and self.ticks - c.seen_tick <= 2 and self.weapon[1] \
                        and me.life > 0.35 * (me.life_max or 1):
                    go('fpv')
                    e = math.radians(sk.err)
                    f.err = (self.rng.gauss(0, e), self.rng.gauss(0, e * 0.6))
                    return held, (0.0, 0.0)
                f.stays = 0
                go('release')
                if mv:                           # three rounds, and off again
                    moves.slip(self, me, sk, f, c, d, 'shot')
                    return set(), (0.0, 0.0)
            return held, (0.0, 0.0)
        if ph == 'release':
            if mv:
                moves.slip(self, me, sk, f, c, d, 'released')
                return set(), (0.0, 0.0)
            if self.weapon[0] in SHOULDER:       # R, or the weapon itself, keeps the eye at the scope: the next aim at once
                if age >= 2:
                    go('fpv')
                    e = math.radians(sk.err)
                    f.err = (self.rng.gauss(0, e), self.rng.gauss(0, e * 0.6))
                    f.cycles += 1
                return {'rtrigger'}, (0.0, 0.0)
            if age >= 2:
                go('turn')
                f.side = self.rng.choice((-1.0, 1.0))
                f.cycles += 1
            return set(), (0.0, 0.0)
        if ph == 'turn':
            fwd = snap.cam_forward()
            stick = (0.0, 0.0)
            if fwd:
                px, pz = -(c.pos[2] - me.pos[2]), c.pos[0] - me.pos[0]
                n = math.hypot(px, pz) or 1.0
                stick = self.stick.stick_for((px / n * f.side, pz / n * f.side), fwd)
                self._remember_stick(stick)
            if age >= max(3, 10 - int(sk.decide * 6)):
                go('start')
                e = math.radians(sk.err)
                f.err = (self.rng.gauss(0, e), self.rng.gauss(0, e * 0.6))
            return set(), stick
        go('start')
        return held, (0.0, 0.0)

    def _aim_on(self, snap, me, sk, f, c, d, ally_block, age, eye, held, mv):
        """The aim of a headshot, one tick: the view on his head as it moves (aim.py), and SQUARE as soon as the round will find it."""
        stick, on, err, tol = aim.follow(self, me, sk, f, c, d, age, eye)
        if age <= 1:
            f.began = [int(err[0]), int(err[1]), getattr(f, 'lock_seen', None)]
        f.trace = (getattr(f, 'trace', []) + [(age, int(err[0]), int(err[1]), round(stick[0], 2), round(stick[1], 2))])[-40:]
        f.errs, f.left = (getattr(f, 'errs', []) + [err[0] + err[1]])[-12:], err
        if self._loading():
            f.pt = self.ticks - min(age, 10)          # (he stands, too: the SAA loads only while he does not run)
            return held, stick
        if on and ally_block and mv:
            f.behind = getattr(f, 'behind', 0) + 1
            if f.behind >= 4:                    # a teammate in the line: a step aside, not a wait
                f.behind = 0
                moves.slip(self, me, sk, f, c, d, 'a teammate')
                return set(), (0.0, 0.0)
        if on and not ally_block:
            if self._not_ready(f) or self._arms_swing(me, sk, f, c, d):
                return held, stick
            f.held_on = getattr(f, 'held_on', 0) + 1
            if f.held_on <= sk.steady and not f.spot and not c.down:           # (one who runs into the aim: at once)
                return held, stick
            f.phase, f.pt = 'fire', self.ticks
            self._volley(c)
            self._shot_leaves(self.ctx_now, me, f, c, d, eye)
            f.turns = f.timeouts = 0
            self._fire(held)
            w = next((x for x in snap.works if x.id == c.id), None)
            self.event('shot', target=c.id, kind=f.kind, dist=int(d), aim_err_units=[int(err[0]), int(err[1])], up=round(f.off[1]),
                       beside=round(math.hypot(f.off[0], f.off[2])), barrel=self._barrel(), swing=self.own.swing if self.own else None,
                       swung=getattr(f, 'swung', 0), stance=c.stance, act=getattr(w, 'act', None), head_read=getattr(w, 'head_read', None),
                       eye_h=round(eye[1] - me.feet[1]), tol=int(tol), weapon=self.weapon[0], aimed=age, stood=self.ticks - getattr(f, 'stop_t', self.ticks),
                       fast=f.spot, began=getattr(f, 'began', None), trace=f.trace[-12:])
            f.trace = []
            return held, stick
        if not mv and age > (45 if self.weapon[0] in SHOULDER else 24):
            self.event('aim_timeout', target=c.id, dist=int(d), trace=f.trace[-20:], look=[self.look.sign_yaw, self.look.vec_pitch])
            f.trace, f.timeouts = [], getattr(f, 'timeouts', 0) + 1
            self.look.reset()
            if f.timeouts >= 2 and getattr(f, 'scope', False):
                self.scope_block, self.fight = self.ticks + 100, None          # the scope cannot hold him: the next technique without it
            elif f.timeouts >= 2 and sk.strafe:
                self.event('technique_switch', target=c.id, technique='STRAFF', why='aim timeouts')
                f.kind, f.phase = 'STRAFF', 'start'
            else:
                f.phase, f.pt = 'release', self.ticks
            return set(), (0.0, 0.0)
        return held, stick

    @staticmethod
    def _lock_on(me, to):
        """The game's own lock points at him (work +0x960). His hips may stand 16 to 30 degrees off then, crouched or after a climb: two
        men stood locked for 3 and for 100 s without a press, for the brain looked at the hips."""
        v = getattr(me, 'lock_dir', None)
        return bool(me.locked and v is not None and math.hypot(v[0], v[2]) > 0.1
                    and abs(math.degrees(wrap(yaw_of(v[0], v[2]) - yaw_of(to[0] - me.pos[0], to[2] - me.pos[2])))) < 15)

    def _let_go(self, snap, me, f, c, d, face_err, square, mag):
        """L and SQUARE up, a few steps to an open side (none: toward him), then the lock anew."""
        n = f.idle - IDLE_MOST
        if n == 0:
            self.event('gun_idle', target=c.id, dist=int(d), mag=mag, square=square, face=int(face_err), locked=me.locked, act=me.act,
                       ready=self.own.ready if self.own else None, loading=self.own.loading if self.own else None, step=self.step_now)
            dx, dz = me.pos[0] - c.pos[0], me.pos[2] - c.pos[2]
            q = math.hypot(dx, dz) or 1.0
            f.let_way = next(((-dz / q * sd, dx / q * sd) for sd in (f.side, -f.side) if self._room(me, -dz / q * sd, dx / q * sd, 1000.0)), (-dx / q, -dz / q))
            f.side = -f.side
        if n >= IDLE_STEPS + 2:
            f.idle, f.locked, f.blocked = 0, False, 0
        return (set(), (0.0, 0.0)) if n < 2 else self._move_dir(snap, me, f.let_way, set())

    def _past_the_wall(self, snap, me, f, c):
        dx, dz = c.pos[0] - me.pos[0], c.pos[2] - me.pos[2]
        n = math.hypot(dx, dz) or 1.0
        if f.blocked <= 5 or not hasattr(f, 'past'):
            ok = []
            for sd in (1.0, -1.0):
                p = (me.pos[0] - dz / n * 900 * sd, me.pos[1] + 400, me.pos[2] + dx / n * 900 * sd)
                ok.append(self._room(me, -dz / n * sd, dx / n * sd, 900.0) and (not self.nav or self.nav.clear_many([(p, c.seen_chest or c.pos)])[0]))
            f.past = 1.0 if ok[0] or not ok[1] else -1.0
        return self.stick.stick_for((-dz / n * f.past, dx / n * f.past), snap.cam_forward())

    def _hold_for(self, sk, f, d):
        """Ticks the trigger stays down after an aimed press on one who stands: as long as the later rounds still find the head. Under level 5
        always the same short burst."""
        if sk.decide < 0.6 or self.weapon[0] in BARREL_GUNS and d > HOLD_FAR:
            return BURST_TICKS
        if d > HOLD_FAR:
            return ONE_ROUND
        if max(self.throws_seen.values(), default=-1) >= f.pt:       # a grenade is thrown: off, not on the spot
            return BURST_TICKS
        return HOLD_TICKS if d <= HOLD_NEAR else BURST_STILL if self.hit_tick < f.pt else BURST_TICKS

    def _to_sidearm(self, me, sk, f, c, d, lost):
        """The magazine empty with the enemy in sight: a loading takes 1.4 to 2 s, in which he neither fires nor changes; three of
        the eight deaths of m45's host (level 6) came in one. The SAA is in the hand after 0.4 s, ready 0.2 s later, and its round to the
        head kills (4 of 4 in m36). Before SQUARE starts the loading, from level 6 up."""
        if sk.decide < 0.7 or lost or c.down or getattr(f, 'sidearm', False) or not 1200.0 < d < 15000.0 or self.equip is not None or f.kind in ('RPGSAA', 'CQC') \
                or getattr(f, 'scope', False) or self.weapon[0] not in AUTO_WEAPONS or self._loading() or self._gun(self.ctx_now, me) != 0:
            return False
        slot = next((x[0] for x in self.loadout if x[1] == SAA and x[3]), None)
        if slot is None:
            return False
        f.sidearm, f.kind, f.phase, f.pt, f.locked = True, 'QHS' if sk.qhs and d <= self._lock_range() else 'FPVAIM', 'start', self.ticks, False
        self.event('sidearm', target=c.id, dist=int(d), life=me.life, empty=self.weapon[0])
        self.taps.q.pop('square', None)          # a press still under way would start the loading
        self._select(slot, 'magazine empty')
        return True

    def _throw_pays(self, me, f, c, d):
        """Level 7 up, in close combat with one enemy who stands: the throw. For four seconds he lies and does not shoot back."""
        # (three seconds without a gun: with 53 and 103 LIFE left he died in or after it)
        if me.life_max and me.life < 0.5 * me.life_max:
            return False
        if d > THROW_FROM or not f.knows or c.down or self.ticks < self.throw_next or self.quick_loop or self.equip is not None \
                or (self.knife_grade or 0) < THROW_GRADE or self.weapon[0] in NOT_GUNS or self.weapon[0] in SHOULDER:
            return False
        if (c.vel[0] * (c.pos[0] - me.pos[0]) + c.vel[2] * (c.pos[2] - me.pos[2])) / max(1.0, d) > THROW_OFF:
            return False
        lv = self.level.now(c.id)
        return lv >= 6.5 and len(self.perc.visible()) == 1

    def _throw_acts(self):
        return THROW_ACTS[bool(self.layout.t is not None and self.layout.t.classic)]

    def _throw(self, snap, me, sk, f, c, d, face_err, fwd):
        """The gun away (a tap of CIRCLE, the option's default Insert/Eject), up to him, the grab, then the gun again and the head of the
        man at his feet in first person."""
        ph, age = f.phase, self.ticks - f.pt

        def go(p):
            f.phase, f.pt = p, self.ticks

        def off(why):
            self.event('throw_off', target=c.id, why=why, phase=ph, dist=int(d))
            self.throw_next = self.ticks + 200
            f.why = why
            go('gun')
            return set(), (0.0, 0.0)
        to_him = (c.pos[0] - me.pos[0], c.pos[2] - me.pos[2])
        self.weapon_tick = -999                              # the hand is read every tick
        w = next((x for x in snap.works if x.id == c.id), None)
        throws, held, missed = self._throw_acts()
        if ph != 'throwing' and me.act == held:              # the other one was quicker: nothing to press until he lies
            f.pt, f.caught = self.ticks, True
            return set(), (0.0, 0.0)
        if getattr(f, 'caught', False):
            f.caught = False
            return off('thrown himself')
        if ph == 'empty':
            if self.weapon[0] == 0 or self.weapon[0] in MELEE:
                go('reach')
            elif age in (2, 7, 12):                           # (with the gun raised, L or R down, the game changes nothing)
                self.taps.tap('circle', 2, 2)
            elif age > 18:
                return off('the gun stayed in hand')
            return self._move_dir(snap, me, to_him, set()) if d > CQC_REACH else (set(), (0.0, 0.0))
        if ph == 'reach':
            if c.down:
                return off('he lies')
            if age > 30 or age > 8 and d > 1.4 * THROW_FROM:
                return off('not reached')
            if d > CQC_REACH + 200.0:
                return self._move_dir(snap, me, to_him, set())
            if d > CQC_REACH or face_err > 25:
                return self._turn_to(snap, me, c.pos, d)     # a push and a look: a run of three ticks goes past him
            self.taps.tap('square', THROW_HOLD, 2)
            f.tries += 1
            go('grab')
            return set(), (0.0, 0.0)
        if ph == 'grab':
            if me.act == throws or (w is not None and w.act == held):
                self.event('throw_holds', target=c.id, after_ticks=age, dist=int(d))
                go('throwing')
            elif me.act == missed:
                return off('missed')
            elif age > THROW_HOLD + 2:
                if f.tries >= 2:
                    return off('no hold')
                go('reach')
            return set(), (0.0, 0.0)
        if ph == 'throwing' and me.act == held and age <= 90:
            if not getattr(f, 'both', False):                # both grabbed at the same moment: he is thrown as well
                f.both = True
                self.event('thrown_both', target=c.id, after_ticks=age)
            return set(), (0.0, 0.0)
        if ph == 'throwing':
            if me.act != throws and age > 6 or age > 70:
                self.event('thrown', target=c.id, after_ticks=age, his_act=getattr(w, 'act', None), down=c.down)
                self.throw_next = self.ticks + 100
                f.why = None
                f.last_shot = self.ticks         # the watch for a fight without a shot starts anew
                go('gun')
            return set(), (0.0, 0.0)
        # 'gun': out again, and he stays where he is: 1.6 m off a lying man, who is up in about a second
        if self.weapon[0] and self.weapon[0] not in MELEE:
            f.kind, f.phase, f.pt = 'FPVAIM' if c.down and self.weapon[0] not in SHOTGUNS else 'STRAFF', 'start', self.ticks
            f.want_head = True
            self.look.reset()
            return set(), (0.0, 0.0)
        if age % 5 == 0 and age <= 15:                       # (the tap right after the throw was not taken; the hand is read every tick)
            self.taps.tap('circle', 2, 2)
        elif age > 20:
            f.kind, f.phase, f.pt = 'STRAFF', 'start', self.ticks      # the wheel brings it (_equip)
        return set(), (0.0, 0.0)

    def _near_step(self, snap, me, f, to, d):
        """The stick in close combat: at rest; at arm's length off him until there are 2 m between them, straight back or, with a wall or
        a drop behind, the open way nearest to that."""
        dx, dz = me.pos[0] - to[0], me.pos[2] - to[2]
        n = math.hypot(dx, dz)
        way = getattr(f, 'way', None)
        if d < TOO_NEAR and way is None or way is not None and (self.ticks % 5 == 0 or self.ticks - f.way_tick >= WAY_TICKS):
            way = self._way_off(me, f, dx / n, dz / n, d) if n > 1.0 and d < BACK_TO else None
        f.way = way if d < BACK_TO else None
        fwd = snap.cam_forward()
        # (a push back while he still runs keeps him running, his back to the enemy, no shot for a second; from a stand it is
        # the armed step 0x20)
        if f.way is None or not fwd or self._runs(me):
            return 0.0, 0.0
        stick = self.stick.stick_for(f.way, fwd)
        self._remember_stick(stick)
        return stick

    def _way_off(self, me, f, ux, uz, d):
        """The way off a man at arm's length as (x, z): the one he is on while it is open and brings him off, else straight back, else
        the open one nearest to it, a short one or one past him only where the muzzle is beyond him.
        """
        blank = d < POINT_BLANK
        late = getattr(f, 'way', None) is not None and self.ticks - f.way_tick >= WAY_TICKS
        if late:
            f.way_n = getattr(f, 'way_n', 0) + 1              # 2 s on that way and still here: the next one
        elif getattr(f, 'way', None) is not None and self._room(me, *f.way, 600.0):
            return f.way
        out = []
        for far in (1000.0, 600.0) if blank else (1000.0,):
            for deg in (0, 45, -45, 80, -80) + ((120, -120) if blank else ()):
                c, q = math.cos(math.radians(deg)), math.sin(math.radians(deg))
                w = (ux * c - uz * q, ux * q + uz * c)
                if self._room(me, *w, far):
                    out.append(w)
        f.way_tick = self.ticks
        if not out:
            if blank and not getattr(f, 'told', False):
                f.told = True
                self.event('near_no_way', target=f.target.id, dist=int(d), pos=[int(v) for v in me.pos])
            return None
        return out[getattr(f, 'way_n', 0) % len(out)]

    def _room(self, me, ux, uz, far):
        """Whether he can walk `far` that way: nothing in the way and floor there."""
        p = (me.feet[0] + ux * far, me.feet[1], me.feet[2] + uz * far)
        if not self.nav or not self._open(me, p):
            return False
        try:
            q = self.nav.near(p)[0]
        except Exception:  # noqa: BLE001
            return False
        return q is not None and dist2d(q, p) < 400 and abs(q[1] - p[1]) < 400

    def _turn_to(self, snap, me, to, d):
        """To face a point: a run toward it; near, a push of two ticks, which turns the soldier and moves him a step,
         then two ticks to see it. (Five ticks of running are 1 m: at less than 1.5 m he ran past his man, the cause of
        293 of 366 `could not face him`.)"""
        if d < NEAR_FIGHT:
            if self.ticks - getattr(self, 'push_t', -99) >= 4:
                self.push_t = self.ticks
            if self.ticks - self.push_t >= 2:
                return set(), (0.0, 0.0)
        return self._move_dir(snap, me, (to[0] - me.pos[0], to[2] - me.pos[2]), set())

    def _lock_range(self):
        return LOCK_RANGE_CLASSIC if self.layout.t is not None and self.layout.t.classic else LOCK_RANGE_PLUS

    def _take_lock(self, me, f):
        """L goes down on this tick: the game takes the nearest enemy in the cone, so the fight goes on with that one
        when it is not the enemy the doll had in mind. Keeps the lock's state while L is held."""
        if not f.locked:
            near = None
            for c in self.perc.contacts.values():
                if c.dead or c.pos is None or c.seen_tick < 0 or self.ticks - c.seen_tick > 2:
                    continue
                d = dist(me.pos, c.pos)
                if d <= self._lock_range() and abs(math.degrees(wrap(me.yaw() - facing_toward(me.pos, c.pos)))) <= LOCK_CONE \
                        and (near is None or d < near[0]):
                    near = (d, c)
            if near is None:
                return
            if near[1].id != f.target.id:
                self.event('lock_nearest', wanted=f.target.id, took=near[1].id, dist=int(near[0]))
                f.target = near[1]
            f.locked, f.lock_tick = True, self.ticks

    def _eye(self, me):
        s = self.snap
        return s.fpv_eye() if s is not None and s.me is me else G.ahead(me.feet, me.facing, G.EYES.get(me.stance, G.EYE_LYING))

    @staticmethod
    def _view_of(snap, me):
        """[x, y, z, forward x, forward z] of the view the doll sees by, for the audit of the screen's field."""
        f = (me.facing[0], me.facing[2]) if me.fpv else snap.cam_forward()
        o = me.pos if me.fpv else snap.cam_eye()
        return [int(v) for v in o] + [round(v, 4) for v in f] if f and o else None

    def _muzzle_off(self, eye, p):
        """How far beside the point to aim, as (x, y, z), for the round that starts under the eye and to its right: up and to the left. All of
        it for a round along the barrel; else less, the nearer the wall behind him, which is looked for along the look by a few line tests."""
        v = sub(p, eye)
        d, flat = dist(eye, p), math.hypot(v[0], v[2])
        if d < 1.0 or flat < 1.0:
            return 0.0, 0.0, 0.0
        k = 1.0
        if self.nav and getattr(self.nav, 'dir', None) and not self._barrel():
            beyond = (300.0, 800.0, 1500.0, 2500.0, 4000.0, 6500.0, 10000.0, 17000.0, 30000.0)
            ok = self.nav.clear_many([(eye, tuple(eye[i] + v[i] * (d + x) / d for i in range(3))) for x in beyond])
            n = next((i for i, free in enumerate(ok) if not free), None)
            if n is not None:
                k = 1.0 - d / (d + (beyond[n] + (beyond[n - 1] if n else 0.0)) / 2)
        right, under = MUZZLE_OF.get(self.weapon[0], MUZZLE)
        side = (right if self.muzzle_right is None else self.muzzle_right) * k / flat
        return v[2] * side, under * k, -v[0] * side

    def _aim_fpv(self, me, sk, f, point, d, age, eye=None):
        """First person look onto a world point (aim error settling over 10 ticks); returns (stick, on target)."""
        eye = eye or self._eye(me)
        v = sub(point, eye)
        settle = max(0.0, 1.0 - age / 10.0)
        ty = yaw_of(v[0], v[2]) + f.err[0] * (0.3 + 0.7 * settle)
        tp = pitch_of(v) + f.err[1] * (0.3 + 0.7 * settle)
        cap = min(1092.0, sk.turn / 360.0 * TURN)
        tol = max(25.0, math.degrees(math.atan2(110.0, max(500.0, d))) / 360.0 * TURN * 0.6)
        sx, sy, ey, ep = self.look.step(me.facing, ty, tp, cap, fine=max(15.0, 0.7 * tol))
        return (sx, sy), ey <= tol and ep <= tol, (int(ey), int(ep), int(tol))

    def _rocket_point(self, me, sk, c, d):
        """The floor at his feet, moved on by his seen motion for the rocket's way (at the level's share); the chest where the floor is hidden."""
        if c.seen_chest is None:
            return None
        t = sk.lead * (ROCKET_WAIT + d / ROCKET_SPEED)
        dx, dz = c.vel[0] * t, c.vel[2] * t
        feet = (c.pos[0] + dx, c.pos[1] - 1000.0, c.pos[2] + dz)
        if not self.nav or not getattr(self.nav, 'dir', None) or self.nav.clear_many([(self._eye(me), (feet[0], feet[1] + 150.0, feet[2]))])[0]:
            return feet
        return c.seen_chest[0] + dx, c.seen_chest[1], c.seen_chest[2] + dz

    def _rpgsaa(self, snap, me, sk, f, c, d, ally_block):
        """RPG-7 then SAA (Snake): the rocket at his body knocks him down, then the SAA in first person on the head of
        the lying enemy. Behind MPO_BRAIN_RPG_SAA=1 until the RE part proves the combo (WEAPONS.md)."""
        ph, age = f.phase, self.ticks - f.pt

        def go(p):
            f.phase, f.pt = p, self.ticks
            self.look.reset()
        rk = getattr(f, 'rocket', None)
        if rk is not None and (c.down or self.ticks - rk > 30):
            f.rocket = None
            self.event('rpg_knockdown' if c.down else 'rpg_no_knockdown', target=c.id, after_ticks=self.ticks - rk, weapon=self.weapon[0])
            if not c.down:
                f.kind = 'QHS'                   # he stands: the headshot technique with what is in hand
                go('start')
                return set(), (0.0, 0.0)
        slot_of = {x[1]: x[0] for x in self.loadout}
        if self.weapon[0] == SAA and self._loading() and any(x[1] != SAA for x in self._walk_guns()):
            f.kind = 'QHS'                       # its six rounds are gone: four seconds; the main gun takes one
            go('start')
            return set(), (0.0, 0.0)
        if ph == 'start':
            go('sel_saa' if c.down else 'sel_rpg')
            return set(), (0.0, 0.0)
        if ph in ('sel_rpg', 'sel_saa'):
            want = RPG7 if ph == 'sel_rpg' else SAA
            if self.weapon[0] == want:
                go('rpg_fpv' if want == RPG7 else 'saa_fpv')
            elif self.equip is None and age < 60:
                self._select(slot_of.get(want, 0), 'RPG-7 then SAA')
            elif age >= 60:
                f.kind = 'QHS'
                go('start')
            return set(), (0.0, 0.0)
        if ph in ('rpg_fpv', 'saa_fpv'):
            if me.fpv or age >= 12:
                go(ph.replace('fpv', 'aim'))
            return {'rtrigger'}, (0.0, 0.0)
        if ph == 'back':
            # test only: step back out of the rocket's own blast range (55 at 6 m) before firing
            if d > RPG_MIN_RANGE + 2000:
                go('rpg_fpv')
                return set(), (0.0, 0.0)
            if age > 80:
                f.cycles += 1
                go('sel_saa' if f.cycles >= 2 else 'rpg_fpv')     # could not get away (m11b): the SAA
                return set(), (0.0, 0.0)
            away = (me.pos[0] - c.pos[0], me.pos[2] - c.pos[2])
            held, stick = self._move_dir(snap, me, away, set())
            return held, stick
        if ph == 'saa_aim' and getattr(f, 'rocket', None) is not None and not c.down:
            return {'rtrigger'}, (0.0, 0.0)      # the SAA is up, the rocket still on its way
        if ph in ('rpg_aim', 'saa_aim'):
            if ph == 'rpg_aim' and d < RPG_MIN_RANGE:
                if self.test_rpgsaa and not c.down:
                    go('back')
                    return set(), (0.0, 0.0)
                go('sel_saa')                    # too close: its own blast would knock it down
                return set(), (0.0, 0.0)
            if ph == 'rpg_aim':
                point = self._rocket_point(me, sk, c, d)
            elif c.down and c.seen_head is not None and c.facing is not None:
                # lying: no headshot, but the most (48) near the head, 568 ahead of the body; 24 at the hips
                point = c.seen_head
            else:
                point = c.seen_head or c.seen_chest
            if point is None:
                return {'rtrigger'}, (0.0, 0.0)
            if ph == 'saa_aim':
                point = tuple(a + o for a, o in zip(point, self._muzzle_off(self._eye(me), point)))
            stick, on, err = self._aim_fpv(me, sk, f, point, d, age)
            if self._loading():
                f.pt = self.ticks - min(age, 10)
                return {'rtrigger'}, stick
            if ph == 'saa_aim' and self._gun(self.ctx_now, me) == 0 and any(x[1] != SAA and x[1] not in TRANQ for x in self._walk_guns()):
                f.kind = 'QHS'                   # empty: a press would load it, 4 s in which he can neither fire nor change
                go('start')
                return set(), (0.0, 0.0)
            if on and not ally_block:
                self.taps.tap('square', 2, 2)
                f.shots += 1
                self.event('shot', target=c.id, kind='RPG-7' if ph == 'rpg_aim' else 'SAA head', dist=int(d),
                           aim_err_units=list(err[:2]), tol=err[2], weapon=self.weapon[0], target_down=c.down)
                go('rpg_wait' if ph == 'rpg_aim' else 'saa_wait')
            elif age > 40:
                go('start')
            return {'rtrigger'}, stick
        if ph == 'rpg_wait':
            # in 31 of 122 presses of the rooms to 22/12 no rocket left the tube: held low, the RPG-7 is only raised by the first
            # SQUARE (about 11 ticks), so the view stays on him and the press comes again once it is ready
            gone = self.weapon[0] != RPG7 or not self.weapon[1]
            if gone:
                f.rocket = self.ticks
                go('sel_saa')                    # the SAA comes to hand while the rocket flies
                return set(), (0.0, 0.0)
            f.again = getattr(f, 'again', 0)
            if age >= 14 and f.again < 2 or age > 50:
                f.again += 1
                self.event('rpg_again' if f.again <= 2 else 'rpg_given_up', target=c.id, ready=self.own.ready if self.own else None)
                go('rpg_aim' if f.again <= 2 else 'sel_saa')
            return {'rtrigger'}, (0.0, 0.0)
        if ph == 'saa_wait':
            if age >= 6:
                if c.dead:
                    go('start')
                else:
                    go('saa_aim')               # again: a lying soldier of 210 needs three body hits
            return {'rtrigger'}, (0.0, 0.0)
        go('start')
        return set(), (0.0, 0.0)

    # ------------------------------------------------------------------ moving
    # ------------------------------------------------------------------ getting up, rolling (COVERAGE 4.2 item 2)
    # Getting up: after a knock-down the soldier lies (+0x60 = 0x32), then can
    # get up (0x3B) and does so on any counted press after 2.00 s of lying (0x3E getting up); without a press he stays
    # down. A stunned soldier (stamina 0: the same 0x3B among the stun states) wakes by the RECOVERY SPEED, not by a
    # press (RE 12 open): no press then. The press comes the level's reaction after 0x3B (1 tick at 10, about 1.4 s at
    # 1), CROSS with the stick at rest, again every 0.6 s while he still lies.
    ACT_LYING, ACT_CAN_RISE, ACT_RISING = 0x32, 0x3B, 0x3E
    ACT_ON_WALL = range(0x60, 0x6B)      # pressed to a wall, sliding along it, looking round its end
    ACT_THROW = 0x13                     # a grenade throw: what a player sees an enemy do

    def _get_up(self, snap, me, sk):
        if me.dead or me.act not in (self.ACT_LYING, self.ACT_CAN_RISE, self.ACT_RISING) or not me.down:
            if getattr(self, 'down_t', None) is not None:
                self.event('got_up', after_ticks=self.ticks - self.down_t, presses=self.getup_n)
            self.down_t = None
            return None
        if getattr(self, 'down_t', None) is None:
            self.down_t, self.getup_at, self.getup_n = self.ticks, None, 0
            self.event('knocked_down', act=me.act, life=me.life, stamina=me.stamina)
        if me.act == self.ACT_CAN_RISE and me.stamina > 0:
            if self.getup_at is None:
                self.getup_at = self.ticks + max(1, int(sk.react * 1.2 + self.rng.uniform(0, sk.react * 0.8)))
            if self.ticks >= self.getup_at and not self.taps.busy('cross'):
                self.taps.tap('cross', 2, 4)
                self.getup_n += 1
                self.getup_at = self.ticks + 12
                if self.getup_n == 1:
                    self.event('get_up_press', lying_ticks=self.ticks - self.down_t)
        return set(), (0.0, 0.0)

    # The roll (stick + CROSS while running, COVERAGE G5): out of a burst (hit twice within 1 s by a known shooter) or
    # away from a grenade an enemy in sight is throwing its way (his action 0x13, facing the doll, within 9 m: what a
    # player sees). From level 4 (15 % of the chances at 4, 50 % at 10 for a burst; 30 % to 90 % for a throw), one every
    # 5 s, standing and out of first person, the 2.5 m roll on the mesh with a clear line; never in Real Combat with a
    # quarter of LIFE or less (a roll ends low, a lost soldier costs the unit).
    def _see_throws(self, snap, vis):
        """The tick at which each enemy in sight began a grenade throw (his action: what a player sees, over the sights as well)."""
        for c in vis:
            w = next((x for x in snap.works if x.id == c.id), None)
            if w is not None and w.act == self.ACT_THROW and self.throws_seen.get(c.id, -999) < self.ticks - 30:
                self.throws_seen[c.id] = self.ticks

    def _maybe_roll(self, snap, me, sk, vis):
        self._see_throws(snap, vis)
        if getattr(self, 'roll', None) is not None or self.ticks < getattr(self, 'roll_next', 0):
            return None
        if me.dead or me.fpv or me.stance != 'stand' or self.cap_state == 'carry' or self.gren is not None \
                or self.equip is not None or not self.nav:
            return None
        f = self.fight
        if f is not None and (f.kind == 'THROW' or f.kind in ('QHS', 'FPVAIM', 'RPGSAA') and f.phase not in ('start', 'turn', 'face', 'release', 'slip')):
            return None                          # in an aim: not now
        if snap.room and snap.room.real_combat and me.life_max > 0 and me.life <= 0.25 * me.life_max:
            return None
        lv = self.level.now(f.target.id if f else None)
        if lv < 3.5:
            return None
        why, away = None, None
        drops = getattr(self, 'hit_ticks', [])
        if len([t for t in drops if sk.react <= self.ticks - t <= 20 + sk.react]) >= 2 and self.ticks - getattr(self, 'roll_burst_t', -999) > 20:
            self.roll_burst_t = self.ticks
            src = f.target if f is not None else (min(vis, key=lambda c: dist(me.pos, c.pos)) if vis else None)
            if src is not None and self.rng.random() < 0.15 + 0.35 * (lv - 4) / 6:
                why, away = 'burst', src.pos
        if why is None:
            for c in vis:
                w = next((x for x in snap.works if x.id == c.id), None)
                t0 = self.throws_seen.get(c.id, -999)
                if w is None or not sk.react <= self.ticks - t0 <= 30 or self.throws_judged.get(c.id) == t0:
                    continue
                self.throws_judged[c.id] = t0    # one look at each throw
                d = dist2d(me.pos, w.pos)
                fx, fz = (w.facing[0], w.facing[2]) if w.facing else (0.0, 0.0)
                tx, tz = (me.pos[0] - w.pos[0]) / max(1.0, d), (me.pos[2] - w.pos[2]) / max(1.0, d)
                if d < 9000 and fx * tx + fz * tz > 0.8 and self.rng.random() < 0.3 + 0.6 * (lv - 4) / 6:
                    why, away = 'grenade throw', w.pos
                    break
        if why is None:
            return None
        # sideways to the line from him, the side with mesh and a clear line 2.5 m on
        dx, dz = me.pos[0] - away[0], me.pos[2] - away[2]
        n = math.hypot(dx, dz) or 1.0
        px, pz = -dz / n, dx / n
        sides = [1.0, -1.0] if self.rng.random() < 0.5 else [-1.0, 1.0]
        for sd in sides:
            to = (me.feet[0] + px * sd * 2500, me.feet[1], me.feet[2] + pz * sd * 2500)
            try:
                q, _, _ = self.nav.near(to)
            except Exception:  # noqa: BLE001
                q = None
            if q is None or dist2d(q, to) > 600 or abs(q[1] - me.feet[1]) > 400:
                continue
            knee_a = (me.feet[0], me.feet[1] + 500, me.feet[2])
            if not self.nav.clear_many([(knee_a, (to[0], to[1] + 500, to[2]))])[0]:
                continue
            self.roll = dict(t=self.ticks, dir=(px * sd, pz * sd), why=why, start=me.pos, acts=[])
            self.roll_next = self.ticks + 100
            self.event('roll', why=why, dir=[round(px * sd, 2), round(pz * sd, 2)], level=round(lv, 2),
                       life=me.life)
            return self._roll_step(snap, me)
        return None

    def _roll_step(self, snap, me):
        r = self.roll
        age = self.ticks - r['t']
        r['acts'].append(me.act)
        if age >= 22 or me.dead:
            self.event('roll_done', moved=int(dist2d(me.pos, r['start'])), acts=sorted(set(r['acts'])),
                       stance=me.stance)
            self.roll = None
            self.rolling = False
            return None
        fwd = snap.cam_forward()
        if not fwd:
            return set(), (0.0, 0.0)
        stick = self.stick.stick_for(r['dir'], fwd)
        held = set()
        self.rolling = True                      # stick and CROSS together on purpose (_on_tick keeps the stick)
        if age in (3, 4):
            held.add('cross')
        return held, stick

    # ------------------------------------------------------------------ grenades (MEMORY_MAP 16.1, RE session 11)
    # Fair by construction: the place is only what the doll knows of the enemy (where it last saw him, or
    # the rough place a noise gave), the arc is the game's own flight model and must have a clear line all along (never
    # through a wall, a ceiling or a floor), no teammate near the landing place, never at its own feet. The level sets
    # whether it throws at all (4 and up), how often, and the aim's error.
    def _main_gun_slot(self):
        guns = self._walk_guns()
        pref = [x for x in guns if x[1] != SAA] or guns
        return pref[0][0] if pref else None

    def _maybe_grenade(self, snap, me, sk):
        if self.gren is not None or self.ticks < self.gren_next or self.ticks < self.gren_eval:
            return None
        self.gren_eval = self.ticks + 10
        if me.dead or me.fpv or me.stance != 'stand' or self.equip is not None or self.cap_state == 'carry' \
                or not self.nav or self.weapon_tick < 0:
            return None
        gs = [x for x in self.loadout if x[1] in GREN_THROWN and x[3] > 0]
        if not gs:
            return None
        g = min(gs, key=lambda x: GREN_THROWN.index(x[1]))
        cands = []
        for c in self.perc.known(self.ticks, 80):
            if c.dead or c.pos is None:
                continue
            if c.seen and not self.test_grenade:
                continue                          # in sight: the gun
            heard = c.source in ('noise', 'hit')
            if heard and self.ticks - c.tick > 40:
                continue                          # a noise's rough place goes stale sooner
            lv = self.level.now(c.id)
            if lv < 3.5 and not self.test_grenade:
                continue
            d = dist2d(me.pos, c.pos)
            far = grenade_reach(self.throw_factor)
            if c.source == 'noise' and far <= d < 10000:
                # a noise of the radar's second ring, 5 to 10 m away: as far that way as the grenade goes
                k, c0 = (far - 500.0) / d, c
                c = copy.copy(c0)
                c.pos = (me.pos[0] + (c0.pos[0] - me.pos[0]) * k, c0.pos[1], me.pos[2] + (c0.pos[2] - me.pos[2]) * k)
                d = far - 500.0
            if GREN_MIN - 300 < d < far and abs(c.pos[1] - me.pos[1]) < 2500:
                cands.append((d, c, lv))
        if not cands:
            return None
        d, c, lv = min(cands, key=lambda x: x[0])
        # two looks a second: about 15 % each at level 4, 75 % at 10
        share = 1.0 if self.test_grenade else 0.15 + 0.1 * (lv - 4)
        if self.rng.random() >= share:
            return None
        plan = self._grenade_plan(snap, me, c, sk, lv)
        if plan is None:
            return None
        plan.update(slot=g[0], gid=g[1], mag0=g[3], phase='select', pt=self.ticks, t0=self.ticks, tries=0)
        self.gren = plan
        self.event('grenade_plan', target=c.id, name=c.name, source=c.source, age=self.ticks - c.tick,
                   place=[int(v) for v in plan['place']], dist=int(plan['dist']), look_deg=plan['theta'],
                   arc=plan['kind'], flight=plan['flight'], land=[int(v) for v in plan['land']], grenade=g[1],
                   count=g[3], level=round(lv, 2), err_deg=[round(math.degrees(v), 2) for v in plan['err']])
        if self.weapon[0] != g[1]:
            self._select(g[0], 'grenade')
        r = self._grenade_step(snap, me, sk, [])
        return r if r is not None else (set(), (0.0, 0.0))

    def _grenade_plan(self, snap, me, c, sk, lv):
        # the floor under the place it knows: the mesh there, else the height his stance gives
        off = 1030.0 if c.stance == 'stand' else 540.0 if c.stance == 'crouch' else 300.0
        fy = c.pos[1] - off
        try:
            q, _, _ = self.nav.near((c.pos[0], fy, c.pos[2]))
        except Exception:  # noqa: BLE001
            q = None
        if q is not None and abs(q[1] - fy) < 700 and dist2d(q, c.pos) < 1500:
            fy = float(q[1])
        place = (c.pos[0], fy, c.pos[2])
        feet = me.feet
        D = dist2d(feet, place)
        if D < GREN_MIN - 300:
            return None
        yaw = yaw_of(place[0] - feet[0], place[2] - feet[2])
        want = D - GREN_ROLL                       # it rolls about 0.5 m past the first contact
        sols, prev = [], None
        fine = 1 if self.throw_factor <= 1.0 else 2          # (a faster one lands up to 0.5 m farther with each degree)
        for th in range(-30 * fine, 66 * fine):
            th /= fine
            arc, t = grenade_arc(feet, yaw, float(th), fy, factor=self.throw_factor)
            if t is None:
                prev = None
                continue
            L = dist2d(feet, arc[-1])
            cur = (th, arc, t, L)
            if prev is not None and (prev[3] - want) * (L - want) <= 0:
                sols.append(cur if abs(L - want) < abs(prev[3] - want) else prev)
            prev = cur
        sols = [x for x in sols if abs(x[3] - want) < 400][:2]
        if not sols:
            return None
        # the flat arc first, then the lob: the first with a clear line all along (one query for both)
        segs, spans = [], []
        eye = (feet[0], feet[1] + GREN_EYE, feet[2])
        for th, arc, t, L in sols:
            pts = [eye] + arc[:-1] + [(arc[-1][0], arc[-1][1] + 150.0, arc[-1][2])]
            a = len(segs)
            segs += [(tuple(int(v) for v in pts[i]), tuple(int(v) for v in pts[i + 1])) for i in range(len(pts) - 1)]
            spans.append((a, len(segs)))
        res = self.nav.clear_many(segs)
        pick = None
        for (a, b), sol in zip(spans, sols):
            if all(res[a:b]):
                pick = sol
                break
        if pick is None:
            if self.ticks - getattr(self, 'gren_noarc_t', -999) > 100:
                self.gren_noarc_t = self.ticks
                self.event('grenade_no_arc', target=c.id, dist=int(D), arcs=[x[0] for x in sols])
            return None
        th, arc, t, L = pick
        land = arc[-1]
        rest = (land[0] + math.sin(yaw) * GREN_ROLL, land[1], land[2] + math.cos(yaw) * GREN_ROLL)
        if dist2d(feet, rest) < GREN_MIN - 500:
            return None
        for pid, p in self.perc.allies.items():
            if dist(p, rest) < GREN_ALLY:
                return None                       # a teammate near the blast: no
        # the level's error on the look (none at 10): about 2 deg at 4, 0.6 at 7
        e = math.radians(sk.err * 1.5)
        err = (self.rng.gauss(0, e), self.rng.gauss(0, e))
        return dict(target=c.id, place=place, dist=D, yaw=yaw, theta=th, kind='flat' if pick is sols[0] else 'lob',
                    flight=t, land=land, rest=rest, err=err, lv=lv)

    def _grenade_step(self, snap, me, sk, vis):
        g = self.gren
        age = self.ticks - g['pt']

        def go(p):
            g['phase'], g['pt'] = p, self.ticks

        def abort(why):
            self.event('grenade_abort', why=why, phase=g['phase'], target=g['target'],
                       secs=round((self.ticks - g['t0']) / 20.0, 1))
            self.gren = None
            self.gren_next = self.ticks + 60
            self.look.reset()
            return set(), (0.0, 0.0)

        def thrown():
            self.event('grenade_thrown', target=g['target'], grenade=g['gid'], count_before=g['mag0'],
                       count_after=self.weapon[1] if self.weapon[0] == g['gid'] else None, look=g.get('look'),
                       aim_err_units=g.get('aim_err'), look_deg=g['theta'], arc=g['kind'],
                       land=[int(v) for v in g['land']], rest=[int(v) for v in g['rest']],
                       me=[int(v) for v in me.pos], level=round(g['lv'], 2))
        ph = g['phase']
        if me.dead:
            self.gren = None
            return None
        if vis and ph in ('select', 'fpv', 'aim'):
            return abort('enemy in sight')        # the gun, not a grenade
        if ph == 'select':
            if self.equip is not None:
                return None                       # the wheel runs (_equip)
            if self.weapon[0] == g['gid'] and self.weapon_tick >= 0:
                go('fpv')
                return {'rtrigger'}, (0.0, 0.0)
            if age > 40:
                if g['tries'] >= 1:
                    return abort('not selected')
                g['tries'] += 1
                g['pt'] = self.ticks
                self._select(g['slot'], 'grenade again')
            return set(), (0.0, 0.0)
        if ph == 'fpv':
            if me.fpv or age >= 12:
                go('aim')
                self.look.reset()
                g['still'] = 0
            return {'rtrigger'}, (0.0, 0.0)
        if ph == 'aim':
            held = {'rtrigger'}
            if not me.fpv and age > 3:
                return abort('no first person')
            ty = g['yaw'] + g['err'][0]
            tp = math.radians(g['theta']) + g['err'][1]
            cap = min(1092.0, sk.turn / 360.0 * TURN)
            sx, sy, ey, ep = self.look.step(me.facing, ty, tp, cap)
            tol = 0.5 / 360.0 * TURN
            g['still'] = g['still'] + 1 if abs(sx) < 0.05 and abs(sy) < 0.05 else 0
            if ey <= tol and ep <= tol or g['still'] >= 4 and ey <= 3 * tol and ep <= 3 * tol:
                cy, cp = self.look.current(me.facing)
                g['look'] = [round(math.degrees(cy), 2), round(math.degrees(cp), 2)]
                g['aim_err'] = [int(ey), int(ep)]
                go('throw')
                held.add('square')
                return held, (0.0, 0.0)
            if age > 50:
                return abort('aim timeout')
            return held, (sx, sy)
        if ph == 'throw':
            # SQUARE pressed 2 ticks and released (the throw starts at the release; no cooking); R held until the
            # grenade has left the hand (13 ticks), the look still
            held = {'rtrigger'}
            if age < 2:
                held.add('square')
            if age >= GREN_LEAVE + 3:
                tw = next((w for w in snap.works if w.id == g['target']), None)
                self.gren_watch = dict(release=g['pt'] + 2, target=g['target'], rest=g['rest'], my_life=me.life,
                                       their_life=tw.life if tw else None, trace=[], grenade=g['gid'],
                                       lives={x.id: x.life for x in snap.works if x.slot and x.id != 0xFF and x.life > 0})
                self._shot_now = True
                go('away')
                return set(), (0.0, 0.0)
            return held, (0.0, 0.0)
        if ph == 'away':
            r = g['rest']
            # the count drops well after it leaves the hand (m27: still 15 at 16 ticks after the release, 14 at 36; m28:
            # still 15 at 23): read 36 ticks after the release
            if age == 2 and sk.still and self.moves_on and self.perc.visible():
                # an enemy before him: the gun at once, the wheel works on the run (1.8 s without a gun at 2.4 m from him, dead in it)
                s = self._main_gun_slot()
                if s is not None:
                    g['gun'] = True
                    self._select(s, 'after grenade')
            if g.get('gun') and self.equip is None:
                thrown()
                self.gren, self.gren_next = None, self.ticks + int(400 - 20 * g['lv'])
                return None
            if age == 18:
                self.weapon_tick = -999
            if age == 20:
                thrown()
            if age < 21 or age < 26 and dist2d(me.pos, r) < 7000:
                return self._move_dir(snap, me, (me.pos[0] - r[0], me.pos[2] - r[2]), set())
            self.gren = None
            self.gren_next = self.ticks + (300 if self.test_grenade else int(400 - 20 * g['lv']))
            s = self._main_gun_slot()
            if s is not None:
                self._select(s, 'after grenade')
            return set(), (0.0, 0.0)
        self.gren = None
        return None

    # the grenade's own flight is not in the actor rings; while one flies the collision step writes a shared scratch
    # record (MEMORY_MAP 16.1, MPO+ US only): logged to check the arc model, never used for a decision
    GREN_SCRATCH = {'ULUS10290': (0x08A97B00, 0x089C8880)}

    def _grenade_watch(self, ctx, snap, me):
        w = self.gren_watch
        t = self.ticks - w['release']
        sc = self.GREN_SCRATCH.get(self.disc)
        if sc and GREN_LEAVE <= t <= GREN_LEAVE + GREN_FUSE + 2:
            try:
                i = int.from_bytes(ctx.read(sc[1], 4), 'little')
                if 0 <= i < 1024:
                    p = struct.unpack('<3f', ctx.read(sc[0] + 0x40 * i, 12))
                    q = [int(v) for v in p]
                    if not w['trace'] or w['trace'][-1][1:] != q:
                        w['trace'].append([t] + q)
            except Exception:  # noqa: BLE001
                pass
        if t == GREN_LEAVE + GREN_FUSE:
            self._shot_now = True                 # the blast's picture
        if t >= GREN_LEAVE + GREN_FUSE + 40:
            tw = next((x for x in snap.works if x.id == w['target']), None)
            self.event('grenade_result', target=w['target'], grenade=w['grenade'], rest=[int(v) for v in w['rest']],
                       their_life=[w['their_life'], tw.life if tw else None], my_life=[w['my_life'], me.life],
                       trace=w['trace'][-30:], hurt={x.id: [w['lives'][x.id], x.life, int(dist(x.pos, w['rest']))] for x in snap.works
                                                     if x.life < w['lives'].get(x.id, 0)}, note='lives and trace logged only')
            self.gren_watch = None


    def _remember_stick(self, stick):
        if abs(stick[0] - self.last_stick[0]) < 0.08 and abs(stick[1] - self.last_stick[1]) < 0.08:
            self.stick_hold += 1
        else:
            self.last_stick = stick
            self.stick_hold = 1

    def _observe_motion(self, snap, me):
        if self.prev_me is not None and self.stick_hold >= 3 and getattr(self, 'prev_fwd', None) and abs(self.gaze.v) < 1.0:
            dx, dz = me.pos[0] - self.prev_me[0], me.pos[2] - self.prev_me[2]
            self.stick.observe(self.last_stick, self.prev_fwd, (dx, dz), math.hypot(dx, dz))
        self.prev_me = me.pos
        self.prev_fwd = snap.cam_forward()
        self.moves = (self.moves + [(self.ticks, me.pos)])[-60:]
        self.stick_seen = self.stick_seen or bool(me.held & STICK_BITS)

    def _off_mesh_start(self, snap, me):
        """No path from where it stands three times in a row: is the mesh under it? If not (no mesh point within 0.6 m
        across and 1.5 m up or down), it walks back onto it by sight (BT2): toward the nearest mesh point found around
        it (rings at 1.5 and 3 m), else its last place on the mesh if the line to it is clear, else the way it faced
        at its spawn, else a new random way every 2 s; "off-mesh at (x, y, z)" is reported once per 5 m cell."""
        p, _, _ = self.nav.near(me.feet)
        if p is not None and abs(p[1] - me.feet[1]) < 600 and dist2d(p, me.feet) < 400:
            return False                                       # on the mesh: the goals are the trouble, not the place
        cell = (self.stage, int(me.feet[0] // 5000), int(me.feet[1] // 2000), int(me.feet[2] // 5000))
        if cell not in self.offmesh_cells:
            self.offmesh_cells.add(cell)
            self.event('off_mesh', at=[int(v) for v in me.feet], stage=self.stage,
                       note='off-mesh at (%d, %d, %d)' % tuple(int(v) for v in me.feet))
        target, how = None, None
        if p is not None:
            target, how = p, 'nearest mesh point'
        else:
            for r in (1500.0, 3000.0):
                for i in range(8):
                    a = i * math.pi / 4
                    q, _, _ = self.nav.near((me.feet[0] + r * math.sin(a), me.feet[1], me.feet[2] + r * math.cos(a)))
                    if q is not None:
                        target, how = q, 'mesh found %d m away' % (r / 1000)
                        break
                if target:
                    break
        if target is None and self.last_on_mesh is not None and dist(self.last_on_mesh, me.feet) < 30000:
            lm = self.last_on_mesh
            if self.nav.clear_many([((me.feet[0], me.feet[1] + EYE_STAND, me.feet[2]), (lm[0], lm[1] + EYE_STAND, lm[2]))])[0]:
                target, how = lm, 'last place on the mesh'
        d = None
        if target is None and self.spawn_fwd is not None:
            d, how = self.spawn_fwd, "the spawn's forward"
        self.offmesh = dict(t0=self.ticks, target=target, dir=d, how=how or 'random', turn=self.ticks)
        self.path = []
        return True

    def _island_start(self, snap, me, goal):
        """The mesh part under the doll has no path out (map audit: n18kai / n18bkai part 9 at the DM spawn (18000,
        -4226, -16000), n23 part 42 at a TDM spawn): the nearest mesh
        point of another part with a path to the goal, looked for in rings around it (2 to 10 m, level or a drop; never
        a rise over a step), is walked to by sight; none found: straight toward the goal, a new way every 2 s when stuck."""
        p, _, comp = self.nav.near(me.feet)
        f = me.feet
        exit_pt = None
        tried = self.island_tried
        for r in (2000.0, 4000.0, 7000.0, 10000.0):
            for i in range(12):
                a = i * math.pi / 6
                for dy in (0.0, -2500.0):
                    q, _, c2 = self.nav.near((f[0] + r * math.sin(a), f[1] + dy, f[2] + r * math.cos(a)))
                    if q is None or c2 == comp or q[1] - f[1] > 600:
                        continue                         # a drop can be walked off, a rise over a step cannot
                    if q in tried:
                        continue
                    # a clear line at knee height: the exit must not be behind a wall (br_audit_a: n18kai's exit 2 m
                    # north and 0.75 m lower was behind one; the doll got out south after 80 s)
                    if not self.nav.clear_many([((f[0], f[1] + 500, f[2]), (q[0], max(q[1], f[1]) + 500, q[2]))])[0]:
                        continue
                    w, _ = self.nav.path(q, goal) if goal is not None else (None, 0)
                    if w:
                        exit_pt = q
                        break
                if exit_pt:
                    break
            if exit_pt:
                break
        cell = ('island', self.stage, int(f[0] // 5000), int(f[1] // 2000), int(f[2] // 5000))
        if cell not in self.offmesh_cells:
            self.offmesh_cells.add(cell)
            self.event('mesh_island', at=[int(v) for v in f], stage=self.stage, part=comp,
                       exit=[int(v) for v in exit_pt] if exit_pt else None,
                       note='no path from (%d, %d, %d), mesh part %s' % (int(f[0]), int(f[1]), int(f[2]), comp))
        if exit_pt:
            self.island_tried = (self.island_tried + [exit_pt])[-6:]      # not the same one again if it fails
        self.offmesh = dict(t0=self.ticks, target=exit_pt or goal, dir=None, turn=self.ticks, island=True,
                            how='island: to another part' if exit_pt else 'island: by sight to the goal')
        self.path = []

    def _off_mesh_step(self, snap, me):
        o = self.offmesh
        if o.get('island'):
            if (self.ticks - o['t0']) % 20 == 19:
                w, _ = self.nav.path(me.feet, self.goal) if self.goal is not None else (None, 0)
                if not w:
                    g = self.nav.random_goal(snap.rule, self.rng, far_from=me.pos)
                    w, _ = self.nav.path(me.feet, g) if g is not None else (None, 0)
                    if w:
                        self._set_goal(g, 'roam')
                if w:
                    self.event('island_left', at=[int(v) for v in me.feet], ticks=self.ticks - o['t0'])
                    self.offmesh = None
                    self.nopath_n, self.nopath_until = 0, 0
                    return None
            if self.ticks - o['t0'] > 300 or (o['target'] is not None and o['how'] == 'island: to another part'
                                               and dist2d(o['target'], me.pos) < 600 and self.ticks - o['t0'] > 20):
                self.offmesh = None              # given up, or at the exit without a path yet: the next exit next time
                self.nopath_n = 0
                return None
            if len(self.moves) >= 20 and dist2d(self.moves[-20][1], me.pos) < 400 and self.ticks - o['turn'] >= 40:
                a = self.rng.uniform(0, 2 * math.pi)
                o['target'], o['dir'], o['turn'] = None, (math.sin(a), math.cos(a)), self.ticks
            wd = (o['target'][0] - me.pos[0], o['target'][2] - me.pos[2]) if o['target'] is not None else o['dir']
            self.mode = 'offmesh'
            return self._move_dir(snap, me, wd, set())
        if self.ticks - o['t0'] > 200 or (self.ticks - o['t0']) % 20 == 0 and self.ticks > o['t0']:
            p, _, _ = self.nav.near(me.feet)
            if p is not None and abs(p[1] - me.feet[1]) < 600 and dist2d(p, me.feet) < 400:
                self.event('back_on_mesh', at=[int(v) for v in me.feet], ticks=self.ticks - o['t0'], how=o['how'])
                self.offmesh = None
                self.nopath_n, self.nopath_until = 0, 0
                return None
            if self.ticks - o['t0'] > 200:
                self.offmesh = None              # 10 s: the paths are tried again (and this again after 3 fails)
                return None
        if o['target'] is not None:
            wd = (o['target'][0] - me.pos[0], o['target'][2] - me.pos[2])
        else:
            if o['dir'] is None or (self.ticks - o['turn'] >= 40 and len(self.moves) >= 20
                                    and dist2d(self.moves[-20][1], me.pos) < 400):
                a = self.rng.uniform(0, 2 * math.pi)
                o['dir'], o['turn'] = (math.sin(a), math.cos(a)), self.ticks
            wd = o['dir']
        self.mode = 'offmesh'
        return self._move_dir(snap, me, wd, set())

    def _vantage(self, me, w):
        """Test only (--test-rpgsaa): a mesh point 10 to 14 m from the enemy w, on the doll's side first, from which a
        standing eye has a clear line to his head; None if none."""
        if not (self.nav and self.nav.dir):
            return None
        base = math.atan2(me.pos[0] - w.pos[0], me.pos[2] - w.pos[2])
        cands = []
        for r in (12000.0, 10500.0, 14000.0):
            for k in (0, 1, -1, 2, -2, 3, -3, 4):
                a = base + k * math.pi / 4
                q, _, _ = self.nav.near((w.pos[0] + r * math.sin(a), w.feet[1], w.pos[2] + r * math.cos(a)))
                if q is not None and dist2d(q, w.pos) > RPG_MIN_RANGE + 2000:
                    cands.append(q)
        if not cands:
            return None
        ok = self.nav.clear_many([((q[0], q[1] + EYE_STAND, q[2]), w.head) for q in cands[:24]])
        for q, good in zip(cands, ok):
            if good:
                w2, _ = self.nav.path(me.feet, q)
                if w2:
                    return q
        return None

    def _reachable_toward(self, me, goal):
        """A rough place off the mesh (a radar arc, a place behind a wall): the mesh's nearest point to it, else points
        on the straight line toward it, nearer and nearer. (goal, path) or None."""
        cands = []
        p, _, _ = self.nav.near(goal)
        if p:
            cands.append(p)
        f0 = me.feet
        cands += [tuple(f0[i] + (goal[i] - f0[i]) * f for i in range(3)) for f in (0.75, 0.5, 0.3)]
        for c in cands:
            w, _ = self.nav.path(f0, c)
            if w:
                return c, w
        return None

    def _set_goal(self, p, why):
        self.goal, self.goal_why = p, why
        self.path, self.wp, self.path_tick = [], 0, -999

    def _move_dir(self, snap, me, wd, held):
        fwd = snap.cam_forward()
        n = math.hypot(*wd) or 1.0
        if not fwd:
            return held, (0.0, 0.0)
        if abs(self.gaze.v) > 1.5:                # the camera turns: the stick is read by where it stands a tick later
            a = math.radians(self.gaze.v) + yaw_of(*fwd)
            fwd = (math.sin(a), math.cos(a))
        if self._stand_first(me, held):
            return held, (0.0, 0.0)
        stick = self.stick.stick_for((wd[0] / n, wd[1] / n), fwd)
        self._remember_stick(stick)
        return held, stick

    def _open(self, me, p):
        """Nothing that holds a walker between his feet and a point, a hand's breadth over the ground."""
        try:
            return self.nav.clear((me.feet[0], me.feet[1] + 250, me.feet[2]), (p[0], p[1] + 250, p[2]), LINE_WALK)
        except (AttributeError, TypeError):
            return True                          # (a toy navigation without line tests)

    def _path_start(self, me):
        """Where a plan begins: the mesh point nearest to him, unless a wall is between: then the nearest one he can walk to.
        """
        try:
            q, _, _ = self.nav.near(me.feet)
        except (AttributeError, TypeError):
            return me.feet
        if q is None or dist2d(q, me.feet) < 200 or abs(q[1] - me.feet[1]) > 550 or self._open(me, q):
            return me.feet
        best = None
        for r in (300.0, 600.0):
            for k in range(8):
                a = k * math.pi / 4
                c, _, _ = self.nav.near((me.feet[0] + r * math.sin(a), me.feet[1], me.feet[2] + r * math.cos(a)))
                if c is None or abs(c[1] - me.feet[1]) > 550:
                    continue
                d = dist2d(c, me.feet)
                if (best is None or d < best[0]) and self._open(me, c):
                    best = (d, c)
            if best is not None:
                break
        return best[1] if best is not None else me.feet

    def _passed(self, me):
        """The path's present point is behind him: within 450 and the way to the next one free (a point stands at a corner: cut
        short, he walks into the wall behind it), or he was that near and goes away from it again. At a link (climb, ladder,
        drop) 450 is enough: the next point is up or down there."""
        q, nxt = self.path[self.wp], self.path[self.wp + 1]
        d = dist2d(q.p, me.pos)
        key = (self.path_tick, self.wp)
        if self.wp_best[0] != key:
            self.wp_best = (key, d)
        if d >= 450:
            return self.wp_best[1] < 450 and d < 900 and self._open(me, nxt.p)
        if d < 200 or q.link or nxt.link or abs(nxt.p[1] - me.feet[1]) > 600 or self._open(me, nxt.p):
            return True
        best = min(self.wp_best[1], d)
        self.wp_best = (key, best)
        return d > best + 100

    def _way_left(self, me):
        """The length of the path still ahead (0 without one)."""
        pts = [me.pos] + [q.p for q in self.path[self.wp:]]
        return sum(dist2d(a, b) + (abs(a[1] - b[1]) if i else 0.0) for i, (a, b) in enumerate(zip(pts, pts[1:])))

    def _move_to_goal(self, snap, me, sk, why):
        r = self.burrow.step(snap, me)
        if r is not None:
            return r
        held = set()
        if self.goal is not None and dist2d(self.goal, me.pos) < 1200 and self.goal_why.startswith('hunt '):
            # the last known place reached and nobody seen there: forget it (MGO1: not gone to again)
            pid = int(self.goal_why.split()[1])
            if self.perc and pid in self.perc.contacts and not self.perc.contacts[pid].seen:
                del self.perc.contacts[pid]
                self.event('searched', target=pid, pos=[int(v) for v in self.goal])
                self.noise_walks += pid < 0
                if pid < 0:
                    self.nobody_at = (me.pos, self.ticks + 100)
            self.goal = None
        # (a cover is held from 0.8 m on: with 1.2 m he turned away to a new place just before it, every time)
        if self.goal is None or (dist2d(self.goal, me.pos) < (600 if self.goal_why == 'cover' else 1200)
                                 and not (self.goal_why in ('capture', 'other floor') and abs(self.goal[1] - me.feet[1]) > 800)):
            if self.nav and self.nav.dir:
                g = self.nav.random_goal(snap.rule, self.rng, far_from=me.pos)
                self._set_goal(g, 'roam')
            else:
                return held, (0.0, 0.0)
        if self.offmesh is not None:
            r = self._off_mesh_step(snap, me)
            if r is not None:
                return r
        if self.nav and self.nav.dir and (not self.path or self.ticks - self.path_tick > 60) \
                and self.ticks >= self.nopath_until:
            w, length = self.nav.path(self._path_start(me), self.goal)
            self.path_tick = self.ticks
            if not w and self.goal_why.startswith('hunt '):
                alt = self._reachable_toward(me, self.goal)
                if alt:
                    self.goal, w = alt
            own = self.traps.crossed(me, w, self.goal_why) if w else None
            if own is not None:
                # its own claymore, or a trap it has seen, on the way: another place (hunts: not after him for 10 s)
                self.event('trap_avoided', at=[int(v) for v in own], goal=self.goal_why)
                if self.goal_why.startswith('hunt '):
                    self.hunt_block[int(self.goal_why.split()[1])] = self.ticks + 200
                self._set_goal(self.nav.random_goal(snap.rule, self.rng, far_from=me.pos), 'roam (a trap on the way)')
                self.nopath_until = self.ticks + 4
                return held, (0.0, 0.0)
            if w:
                self.path, self.wp = w, 1 if len(w) > 1 else 0
                self.last_on_mesh = me.feet
                self.nopath_n = 0
            else:
                # one event per 2 s at most (the map audit's BT2: 20 a second with no mesh under the doll), the count
                # of the others in it
                self.nopath_n += 1
                if self.ticks - self.nopath_log >= 40:
                    self.event('no_path', goal=[int(v) for v in self.goal], why=self.goal_why, tries=self.nopath_n)
                    self.nopath_log = self.ticks
                if self.goal_why.startswith('hunt '):
                    self.hunt_block[int(self.goal_why.split()[1])] = self.ticks + 100
                elif self.goal_why.startswith('range target '):
                    self.range.last[int(self.goal_why.split()[2])] = self.ticks
                g = self.nav.random_goal(snap.rule, self.rng, far_from=me.pos)
                self._set_goal(g, 'roam (no path)')
                self.nopath_until = self.ticks + 4
                if self.nopath_n >= 3 and self._off_mesh_start(snap, me):
                    return self._off_mesh_step(snap, me) or (held, (0.0, 0.0))
                if self.nopath_n >= 6:
                    # on the mesh but no path to any goal (map audit: n23's TDM spawn, n18kai / n18bkai's DM spawn at
                    # (18000, -4226, -16000): 35 to 123 s standing with no_path): a mesh part
                    # cut off from the rest (a drop or a jump the mesh does not join): it walks by sight toward the
                    # goal, a new way every 2 s when it does not move, until a path is found again
                    self._island_start(snap, me, self.goal)
                    return self._off_mesh_step(snap, me) or (held, (0.0, 0.0))
                return held, (0.0, 0.0)
        if not self.path and self.ticks < self.nopath_until:
            return held, (0.0, 0.0)
        # unstuck
        if self.unstuck_until > self.ticks and self.unstuck_dir:
            return self._move_dir(snap, me, self.unstuck_dir, held)
        r = self._low_stuck(snap, me)
        if r:
            return held, (0.0, 0.0)
        # (stuck = the game reads the stick and the soldier does not move; of 2,300 logged unsticks a third had no stick read:
        # a menu over the soldier, a round's start held by the game, a weapon at the eye. No random run helps there)
        if len(self.moves) >= 40 and me.stance == 'stand' and not self.taps.busy('cross') \
                and self.ticks - self.cross_tick > 20 and not me.fpv and (me.held & STICK_BITS or not self.stick_seen):
            t0, p0 = self.moves[-40]
            if dist2d(p0, me.pos) < 800:
                self.stuck += 1
            else:
                self.stuck = 0
            if self.stuck > 10:
                self.stuck = 0
                self.stuck_n += 1
                self.moves = []
                a = self.rng.uniform(0, 2 * math.pi)
                self.unstuck_dir = (math.sin(a), math.cos(a))
                self.unstuck_until = self.ticks + 10
                self.stalk_off = self.ticks + 100       # (10 of m34's 19 unsticks came while creeping)
                # TRIANGLE only where the mesh has something to climb: at any other wall it presses the soldier to it
                # (271 of 272). Pressed to one (0x60 to 0x62) he faces away from it: off that way
                link = any(q.link and q.area in (AREA_CLIMB, AREA_VAULT, AREA_LADDER) and dist2d(q.p, me.pos) < 1500
                           for q in self.path[max(0, self.wp - 1):self.wp + 1])
                if me.act in self.ACT_ON_WALL:
                    self.unstuck_dir = (math.sin(me.yaw()), math.cos(me.yaw()))
                elif link:
                    self.taps.tap('triangle', 2, 2)
                self.event('unstuck', n=self.stuck_n, pos=[int(v) for v in me.pos], act=me.act, link=link)
                if self.stuck_n % 3 == 0:
                    self._set_goal(self.nav.random_goal(snap.rule, self.rng, far_from=me.pos) if self.nav else None, 'roam (stuck)')
                else:
                    self.path = []
                return held, (0.0, 0.0)
        if self.path:
            while self.wp < len(self.path) - 1 and self._passed(me):
                lt = getattr(self, 'link_try', None)
                if lt is not None and lt['wp'] == self.wp:
                    # the link's far end reached (COVERAGE G2: every link taken is logged for the audit's count). A real
                    # climb or vault takes 4 s at most in 82 of 100 cases; longer is a way round
                    secs = (self.ticks - lt['t0']) / 20.0
                    self.event('link_taken' if secs <= 5.0 else 'link_round', link=lt['kind'],
                               dy=int(me.feet[1] - lt['y0']), secs=round(secs, 1), at=[int(v) for v in lt['frm']])
                    self.link_try = None
                self.wp += 1
            target = self.path[self.wp].p
            prev = self.path[self.wp - 1] if self.wp > 0 else None
            crawl = self.path[self.wp].area == AREA_CRAWL or (prev is not None and prev.area == AREA_CRAWL
                                                              and dist2d(prev.p, me.pos) < 2000)
            self.crawl_set_t = self.ticks
            if crawl != getattr(self, 'crawl_want', False):
                self.crawl_want = crawl
                if crawl and self.ticks - getattr(self, 'crawl_ev_t', -999) > 100:
                    self.crawl_ev_t = self.ticks         # (m28: the flag flapped at a passage's mouth; one line in 5 s)
                    self.event('crawl', at=[int(v) for v in me.pos])
            if prev is not None and prev.link and prev.area == AREA_LADDER and dist2d(prev.p, me.pos) < 1500:
                r = self.ladders.mount(snap, me, prev.p, target)
                if r is not None:
                    return r
            if prev is not None and prev.link and prev.area in (AREA_CLIMB, AREA_VAULT) \
                    and dist2d(prev.p, me.pos) < 1500:
                lt = getattr(self, 'link_try', None)
                if lt is None or lt['wp'] != self.wp:
                    self.link_try = dict(wp=self.wp, kind={AREA_CLIMB: 'climb', AREA_VAULT: 'vault'}[prev.area],
                                         frm=prev.p, t0=self.ticks, y0=me.feet[1])
                if self.ticks % 8 == 0:
                    self.taps.tap('triangle', 2, 2)
            lt = getattr(self, 'link_try', None)
            if lt is not None and self.ticks - lt['t0'] > 300:
                self.event('link_failed', link=lt['kind'], at=[int(v) for v in lt['frm']])
                self.link_try = None
        else:
            target = self.goal
        return self._move_dir(snap, me, (target[0] - me.pos[0], target[2] - me.pos[2]), held)

    # ------------------------------------------------------------------ own state
    def _weapon(self, ctx, me):
        if self.ticks - self.weapon_tick < (4 if self.weapon[0] and self.weapon[1] <= 3 and self.weapon[2] else 20):
            return                               # (often near the end of the magazine: the moment it is filled counts)
        self.weapon_tick = self.ticks
        self._read_barred(ctx)
        # the 4 instances of its holder (holder +0x40 -> 4 x 0x2C: +0 flags, +0x10 id, +0x14 reserve, +0x1C magazine)
        if me.holder < 9:
            try:
                ht = self.layout.t.holder
                h = ctx.read(self.layout.a['holders'] + ht['stride'] * me.holder + ht['instances_ptr'], 4)
                arr = int.from_bytes(h, 'little')
                if G.is_ram(arr):
                    b = ctx.read(arr, 4 * 0x2C)
                    lo = []
                    for i in range(4):
                        r = b[0x2C * i:0x2C * (i + 1)]
                        fl = int.from_bytes(r[0:4], 'little')
                        wid = r[0x10] if fl & 0x2 else 0
                        lo.append((i, 0 if wid in self.barred[0] else wid, fl, int.from_bytes(r[0x1C:0x20], 'little'),
                                   int.from_bytes(r[0x14:0x18], 'little')))
                    self.loadout = lo
                    self.items.read(b, self.barred[1])
            except Exception:  # noqa: BLE001
                pass
        if G.is_ram(me.weapon_ptr):
            try:
                b = ctx.read(me.weapon_ptr, 0x2C)
                wid = b[0x10]
                mag = int.from_bytes(b[0x1C:0x20], 'little')
                res = int.from_bytes(b[0x14:0x18], 'little')
                if (wid, mag, res) != self.weapon and wid != self.weapon[0]:
                    self.event('weapon', id=wid, magazine=mag, reserve=res)
                    self.load_left = 0
                elif wid == self.weapon[0] and mag >= self.weapon[1] + 2 and self.weapon[1] <= 3:
                    self.load_left = LOAD_TICKS.get(wid, LOAD_GUESS)
                self.weapon = (wid, mag, res)
            except Exception:  # noqa: BLE001
                pass
        else:
            self.weapon = (0, 0, 0)

    def _read_barred(self, ctx):
        """The room's prohibited weapons and items, as the game holds them (two lists of ids, the room's WEAPON / ITEM LIMITS,
        which every player is shown). A prohibited gun stays in its slot, loaded, and never comes to hand: the wheel to it
        does nothing (RE 21/12). So its slot counts as empty."""
        t = self.layout.t.barred
        if not t or self.ticks - self.barred_tick < 100:
            return
        self.barred_tick = self.ticks
        self._read_quick(ctx)
        try:
            out = []
            for k, n in (('weapons', 'weapon_count'), ('items', 'item_count')):
                c = int.from_bytes(ctx.read(t[n], 4), 'little')
                if c > 64:
                    return                       # not a list (no stage loaded)
                raw = ctx.read(t[k], 4 * c) if c else b''
                out.append(frozenset(int.from_bytes(raw[4 * i:4 * i + 4], 'little') for i in range(c)))
        except Exception:  # noqa: BLE001 (a read across a stage change)
            return
        if tuple(out) != self.barred:
            self.barred = tuple(out)
            self.event('barred', weapons=sorted(out[0]), items=sorted(out[1]))

    def _counters(self, snap):
        p = snap.psets.get(snap.my_id)
        if not p:
            return
        cur = p.round
        if self.counters_prev is not None and cur != self.counters_prev:
            ch = {i: [self.counters_prev[i], cur[i]] for i in range(40) if cur[i] != self.counters_prev[i]}
            if len(ch) < 12:
                self.event('counters', changed=ch)
        self.counters_prev = cur

    def _auto_level(self, snap):
        if not self.level.auto:
            return
        players = []
        for w in snap.works:
            ps = snap.psets.get(w.id)
            if not ps:
                continue
            real = self._is_real(ps.name)
            players.append((w.id, real, ps.team, ps.kills, ps.deaths))
        sec = self.play_ticks * 0.05
        line = self.level.judge(sec, snap.my_id, snap.team_of(snap.my_id), snap.rule,
                                snap.room is not None and snap.room.secs_left > 0, players)
        if line:
            self.event('auto_level', line=line)

    # ------------------------------------------------------------------ Real Combat
    def _maybe_extract(self, snap, me, sk):
        """About to die under open sky in Real Combat: break off and fulton itself out alive (the game only takes a
        living soldier under open sky). Under a roof it fights on. When: life under a
        quarter of its maximum and hit within the last 2 s; whether it sees the moment depends on its decision quality
        (drawn once per hit), so a weak level sometimes fights on and dies."""
        room = snap.room
        if not room or not room.real_combat or not snap.fulton_allowed or self.test_no_fulton or self.extract:
            return None
        if self.sky is not None:
            # on his way out of a hall: there yet? healed (a new soldier), or it takes too long: back to the fight
            if me.life > 0.35 * max(1, me.life_max) and self.sky['why'] == 'life' or self.ticks > self.sky['until']:
                self.event('sky_given_up', life=me.life, secs=round((self.ticks - self.sky['t']) / 20.0, 1))
                self.sky = None
            elif not self._roof_alive(me):
                why, self.sky = self.sky['why'], None
                return self._extract_start(snap, me, 'refill' if why == 'refill' else None)
        if self.ticks <= self.extract_want:      # a weapon at the eye was put away first
            if self.weapon[0] in SHOULDER or self.equip is not None:
                return None
            self.extract_want = -1
            if not self._roof_alive(me):
                return self._extract_start(snap, me)
        if self._out_of_ammo() and not self.fight and self.ticks >= getattr(self, 'refill_cool', 0) \
                and not (snap.set22 and snap.set22[0] & 0x2):
            # refill: every gun empty, no fight: the fulton under open sky sends this soldier home and the
            # next one comes with full magazines, as a player would do it (no ammunition pick-ups are read)
            self.refill_cool = self.ticks + 400
            roof = self._roof_alive(me)
            if not roof:
                return self._extract_start(snap, me, 'refill')
            self.event('refill_wait', why='roof')
            self._leave_the_roof(me, 'refill')
            return None
        if self.hit_tick < 0 or self.ticks - self.hit_tick > 40 or me.life_max <= 0 or me.life > 0.25 * me.life_max:
            return None
        if self.extract_drawn == self.hit_tick:
            return None
        self.extract_drawn = self.hit_tick
        if self.rng.random() > sk.decide:
            self.event('extract_skipped', life=me.life, why='decision quality')
            return None
        if self._roof_alive(me):                 # (any posture will do, held still: a lying soldier gets up first)
            self.event('extract_skipped', life=me.life, why='roof')
            self._leave_the_roof(me, 'life')
            return None
        return self._extract_start(snap, me)

    # REAL COMBAT under a roof: the sky alone decides both fultons (RE 22/12: 30 deaths, 11 taken, 19 refused, every
    # one as the roof over the body says; n21: 14 deaths in the hall, 14 soldiers lost). So with little LIFE left he leaves it for
    # the nearest open sky within 30 m of way; should he die there, the dying fulton takes him.
    SKY_RINGS = (2000.0, 4000.0, 7000.0, 10000.0, 14000.0, 19000.0)
    SKY_WAY = 30000.0

    def _sky_near(self, me):
        """(place, length of the way) of the nearest open sky he can walk to, else None."""
        need = SKY_ALIVE_CLASSIC if self.layout.t.classic else SKY_ALIVE_PLUS
        got = []
        try:
            for r in self.SKY_RINGS:
                for k in range(12):
                    a = k * math.pi / 6
                    p = (me.feet[0] + r * math.sin(a), me.feet[1] + 200, me.feet[2] + r * math.cos(a))
                    q, _, _ = self.nav.near(p)
                    if q is not None and dist2d(q, p) < 1500 and self.nav.ceiling((q[0], q[1] + 1000, q[2])) > need:
                        got.append((dist2d(q, me.feet) + 2 * abs(q[1] - me.feet[1]), q))
                if len(got) >= 4:
                    break
            best = None
            for _, q in sorted(got)[:6]:
                w, n = self.nav.path(self._path_start(me), q)
                if w and n <= self.SKY_WAY and (best is None or n < best[1]):
                    best = (q, n)
            return best
        except AttributeError:                   # (a toy navigation)
            return None

    def _leave_the_roof(self, me, why):
        got = self._sky_near(me)
        if got is None:
            self.event('no_sky_near', life=me.life)
            return
        # (a run is 195 units a tick; half as much again, and 5 s)
        self.sky = dict(p=got[0], t=self.ticks, until=self.ticks + int(got[1] / 130) + 100, why=why)
        self.event('to_the_sky', way=int(got[1]), at=[int(v) for v in got[0]], life=me.life, why=why)

    def _to_sky(self, snap, me, sk):
        p = self.sky['p']
        if dist2d(p, me.pos) < 1300:
            return self._move_dir(snap, me, (p[0] - me.pos[0], p[2] - me.pos[2]), set())
        if self.goal_why != 'to the sky':
            self._set_goal(p, 'to the sky')
        return self._move_to_goal(snap, me, sk, 'realcombat')

    def _extract_start(self, snap, me, why=None):
        """SELECT and L from here on; with a weapon at the eye the game refuses it (its flag 0xBA; 7 s held with the RPG-7 in
        hand and nothing came): that goes away first."""
        self.fight = None
        if self.weapon[0] in SHOULDER:
            guns = self._walk_guns()
            if self.equip is None:
                self._select(guns[0][0], 'before the fulton') if guns else self._put_away()
            self.extract_want = self.ticks + 80
            self.event('extract_wait', weapon=self.weapon[0], why='a weapon at the eye')
            return None
        self.extract = dict(start=self.ticks, c37=self._c37(snap), **({'why': why} if why else {}))
        self.look.reset()
        self.taps.clear()
        self.event('extract_start', life=me.life, life_max=me.life_max, **({'why': 'every gun empty (refill)'} if why else {}))
        self._shot_now = True
        return self._extract_pad(self.extract)

    EXTRACT_LOWER = 5                            # ticks with everything up but SELECT, for the weapon to come down

    def _extract_pad(self, ex):
        return {'select'} | ({'ltrigger'} if self.ticks - ex['start'] >= self.EXTRACT_LOWER else set()), (0.0, 0.0)

    def _out_of_ammo(self):
        """Every firearm of the loadout empty (magazine and reserve 0), as read every second (MEMORY_MAP 7 holders)."""
        guns = [x for x in self.loadout if x[1] and x[1] not in MELEE and x[1] not in NOT_GUNS]
        return bool(guns) and all(not (x[3] or x[4]) for x in guns)

    def _hand_guns_empty(self):
        """The guns he walks and fights with are empty; a rocket or a sniper rifle with a round does not carry him on (eu_range_1222: 60 s
        at the targets with an empty SAA, one rocket left)."""
        guns = [x for x in self.loadout if x[1] and x[1] not in MELEE and x[1] not in NOT_GUNS and x[1] not in SHOULDER]
        return bool(guns) and not any(x[3] or x[4] for x in guns)

    def _sky(self, me):
        """(roof over the feet, inside one of the game's indoor volumes) from the stage data."""
        if not (self.nav and self.nav.dir):
            return False, False, 1e30
        p = tuple(me.body)                       # work +0x100, where the game's own ray starts (RE 22/12)
        ceil = self.nav.ceiling(p)               # (the way up to the first face, not its height)
        return ceil < 1e29, self.nav.indoor(p), ceil

    def _roof_alive(self, me):
        """The game's sky test for a living soldier: a face within 30 m (MPO classic: 20 m) straight
        up refuses him. It
        lets some faces count for nothing (attribute bits 0x4000, 0x20000); here every face counts, so a place or two is
        refused that the game would take."""
        return self._sky(me)[2] <= (SKY_ALIVE_CLASSIC if self.layout.t.classic else SKY_ALIVE_PLUS)

    def _c37(self, snap):
        p = snap.psets.get(snap.my_id)
        return p.round[37] if p else 0

    def _on_death(self, ctx, snap):
        me = snap.me
        self.fulton = None
        self.extract_want, self.sky = -1, None
        rc = snap.room.real_combat if snap.room else False
        roof, indoor, ceil = self._sky(me)
        lying = me.stance in ('prone', 'crawl')
        d = dict(pos=[int(v) for v in me.pos], stance=me.stance, roof=roof, roof_h=None if not roof else int(ceil),
                 sky=ceil > SKY_DYING,           # what the dying fulton asks; `roof` is any face within 100 m
                 indoor_zone=indoor, real_combat=rc, fulton_allowed=snap.fulton_allowed,
                 white_flag_allowed=snap.white_flag_allowed, last_fight=self.fight.kind if self.fight else None)
        self.deaths.append(d)
        self.death_tick = self.ticks
        self.event('death', **d)
        self.fight = None
        self.extract = None
        self.look.reset()
        self.taps.clear()
        if not rc:
            return
        c37 = self._c37(snap)
        # the loss is decided by the game's own count: no new fulton in counter 37 within 6 s = a soldier lost
        self.loss_check = dict(at=self.ticks + 120, c37=c37)
        if self.sides.rc is not None:
            self.loss_check['at'] = self.ticks + 20             # his own SUICIDE for a change of side: no fulton after one, the white flag
        elif snap.fulton_allowed and not self.test_no_fulton:
            react = self.level.skill(None).react
            self.fulton = dict(start=self.ticks, first=self.ticks + max(2, min(10, react)), presses=0, acts=[me.act],
                               at=[])
            self.event('fulton_try', at='death', roof=roof, indoor=indoor, act=me.act, press_after=self.fulton['first'] - self.ticks)

    # The fulton while dying: the game looks for a NEW
    # press of L with SELECT held on every update of the fall, under open sky for 20 m; a soldier killed lying (0x45) is
    # never taken. A doll killed in a lock-on fight held L down into the fall, so no press was ever seen (5 of 46 counted,
    # 30 of 33 in the other fights): L goes up first, then it is pressed again and again, as a player hammers it, whatever
    # is overhead (a refused press costs nothing).
    DYING_ACTS, LYING_DEATH = (0x44, 0x46, 0x47), 0x45
    FULTON_SECS = 3.5                            # the fall lasts 1.5 to 3 s

    def _fulton_dying(self, snap):
        fu, me = self.fulton, snap.me
        age = self.ticks - fu['start']
        if me.act != fu['acts'][-1]:
            fu['acts'].append(me.act)
        taken = me.act in self.layout.t.act_fulton
        why = None
        if taken:
            why = 'taken'
        elif me.act == self.LYING_DEATH:
            why = 'killed lying'
        elif not me.dead:
            why = 'alive again'
        elif age > self.FULTON_SECS * 20:
            why = 'the fall is over'
        if why:
            self.fulton = None
            self._shot_now = True
            self.event('fulton_end', why=why, presses=fu['presses'], after_ticks=age, acts=fu['acts'][:8],
                       select_down=fu['start'], l_pressed=fu['at'][:24], us=getattr(self, 'us_prev', None))
            if why == 'killed lying' and self.loss_check:
                self.loss_check['at'] = self.ticks       # lost for sure: the white flag's count starts now
            return None
        if age % 10 == 2:
            self._shot_now = True                # pictures of the window: parachute or not
        held = {'select'}
        k = self.ticks - fu['first']
        if k >= 0 and k % 4 < 2:
            held.add('ltrigger')
            if k % 4 == 0:
                fu['presses'] += 1
                fu['at'].append(self.ticks)
        return held, (0.0, 0.0)

    def _real_combat(self, ctx, snap):
        """The fulton's SELECT + L at the death; the white flag from the pause menu when a loss is pending and the
        game is about to end, the doll about to leave, or its last soldier at stake."""
        fulton_pad = self._fulton_dying(snap) if getattr(self, 'fulton', None) else None
        lc = getattr(self, 'loss_check', None)
        # (decided at the latest when the round ends: the counters start again with the next one, and a fulton is only
        # taken while the round runs; the audit of 21/12, L5)
        if lc and (self.ticks >= lc['at'] or (snap.room is not None and snap.room.phase != 2)):
            c37 = self._c37(snap)
            if (c37 >> 8) > (lc['c37'] >> 8):
                self.event('fulton_counted', fultons=c37 >> 8, white_flags=c37 & 0xFF)
            else:
                self.pending_loss += 1
                self.event('loss_pending', n=self.pending_loss, fultons=c37 >> 8,
                           why='test option: no fulton' if self.test_no_fulton else 'no fulton counted')
            self.loss_check = None
        ex = getattr(self, 'extract', None)
        if ex:
            # alive, open sky, about to die: SELECT + L held until the game takes him (action 0xA8 then 0xA9, about
            # 1.5 s); the next soldier spawns about 5 s later. Only a soldier standing, walking or
            # crouched with the weapon DOWN is taken: L, R and SQUARE of the fight go up first
            if snap.me.act in self.layout.t.act_fulton:
                ex['seen'] = True
            if self.ticks - ex['start'] > 70 + self.EXTRACT_LOWER or (ex.get('seen') and snap.me.act not in self.layout.t.act_fulton):
                c37 = self._c37(snap)
                self.event('extract_end', fultons=c37 >> 8, before=ex['c37'] >> 8, act_seen=bool(ex.get('seen')))
                self.extract = None
                self._shot_now = True
                # the next soldier comes about 5 s later and the doll never reads a death: as at a respawn,
                # the hand is chosen again once he is there (m7: wheel tries during the wait failed and used up the
                # tries; the host then fought empty-handed, CQC only)
                self.equip, self.equip_tries = None, 0
                self.weapon_tick = -999
                self.fight, self.path = None, []
                self.look.reset()
                self.after_extract = self.ticks + 130
            else:
                if (self.ticks - ex['start']) % 10 == 2:
                    self._shot_now = True
                return self._extract_pad(ex)
        if fulton_pad is not None:
            return fulton_pad
        fv = getattr(self, 'flag_verify', None)
        if fv and self.ticks >= fv['at']:
            c37 = self._c37(snap)
            ok = (c37 & 0xFF) > (fv['c37'] & 0xFF)
            self.event('white_flag_counted' if ok else 'white_flag_not_counted', white_flags=c37 & 0xFF)
            if ok:
                self.pending_loss = max(0, self.pending_loss - 1)   # a flag returns a lost soldier
            self.flag_verify = None
        room = snap.room
        if not room or not room.real_combat:
            return None
        if self.flag is None and self.pending_loss > 0 and snap.white_flag_allowed and self.ticks >= self.flag_cool \
                and not self.test_no_flag \
                and room.phase == 2 and self._clock_live(room):
            # (the row is greyed outside a running round); the unit's soldiers: the round ended when
            # the doll had lost its third (m4b): the flag before the next death can lose the last one
            why = self.sides.flag_due(snap)
            if why or self.sides.waits():
                pass
            elif 0 < room.secs_left <= 30:
                why = 'round clock %d s' % room.secs_left
            elif self.leave_req:
                why = 'leaving the room'
            else:
                left = self._soldiers_left(ctx)
                if left <= 1 if left is not None else self.pending_loss >= self.unit_size - 1:
                    why = 'next death would lose the last soldier (%d lost, %s left)' % (
                        self.pending_loss, left if left is not None else self.unit_size - self.pending_loss)
            if why:
                self.flag = dict(start=self.ticks, why=why, step=0, next=self.ticks, c37=self._c37(snap))
                self.event('white_flag_start', why=why, pending=self.pending_loss)
        if self.flag:
            return self._white_flag(ctx, snap)
        return None

    def _probe_items(self, ctx, snap):
        """RE: the Kerotan's place (R7). Scan 5 s into the match and every 60 s; the hits' places once a second."""
        from brain.itemprobe import ItemProbe
        if self.iprobe is None:
            pts = [(p[3], (p[4], p[5], p[6])) for p in self.nav.points if p[1] == 'objective' and p[3] == 'KEROTAN'
                   and p[0] == (snap.rule if snap.rule in (0, 1, 2, 3, 4) else 5)]
            self.iprobe = ItemProbe(pts or [('KEROTAN', (0.0, 0.0, 0.0))])
            self.iprobe_t = self.ticks + 100
        if self.ticks == self.iprobe_t or (self.ticks > self.iprobe_t and (self.ticks - self.iprobe_t) % 1200 == 0):
            hits = self.iprobe.scan(ctx)
            self.event('item_scan', n=len(hits), hits=hits[:40], me=[int(v) for v in snap.me.pos] if snap.me else None)
        elif self.ticks > self.iprobe_t and self.ticks % 20 == 0 and self.iprobe.cands:
            self.event('item_watch', me=[int(v) for v in snap.me.pos] if snap.me else None,
                       rows=self.iprobe.watch(ctx))
        # go to the Kerotan's script place once and try TRIANGLE there (how it is taken is not known yet)
        k = self.iprobe.points[0][1]
        if not getattr(self, 'iprobe_done', False) and snap.me and self.nav:
            if dist2d(snap.me.pos, k) < 1500:
                self.iprobe_presses = getattr(self, 'iprobe_presses', 0)
                if self.ticks % 20 == 0:
                    self.taps.tap('triangle', 2, 2)
                    self.iprobe_presses += 1
                    self._shot_now = True
                if self.iprobe_presses >= 6:
                    self.iprobe_done = True
                    self.event('item_probe_visited', at=[int(v) for v in k], me=[int(v) for v in snap.me.pos])
            elif self.mode == 'roam' and self.goal_why != 'kerotan (probe)':
                self._set_goal(k, 'kerotan (probe)')

    # ------------------------------------------------------------------ the proxy's seat signal
    def _is_real(self, name):
        """A real player is anybody whose name is none of the dolls' (hostnet.names.Names.is_doll: the names file, the
        default names in any case, and the names dolls had before a live rename: such a doll is still in the room under
        its old name for some seconds); without the file, the name prefixes of --doll-names, in any case."""
        if self.names_file:
            if self.names is None or self.names.path != self.names_file:
                self.names = Names(self.names_file)
            return not self.names.is_doll(name)
        low = name.lower()
        return not any(low.startswith(n.lower()) for n in (self.doll_names or [DEFAULT_PREFIX.rstrip('_')]))

    def _seat_signal(self, ctx, snap):
        """Read the seat file on a change (twice a second): a leave order (the newest doll's when a real player takes
        the last seat, or a rename), the room's end, and whether a real player is in the room (`play`)."""
        try:
            m = os.stat(self.seat_file).st_mtime
        except OSError:
            return
        if m != self.seat_mtime:
            try:
                self.seat = json.load(open(self.seat_file))
                self.seat_mtime = m
            except (OSError, ValueError):
                return
        st = self.seat
        if st.get('room') is False or st.get('leave_reason') == 'room_ended':
            if self.exit_req is None:
                self.event('seat', order='room ended')
                self.exit_req, self.exit_at = 'room ended (seat signal)', self.ticks + 20
            return
        seq = st.get('seq', 0)
        if st.get('leave') and seq != self.seat_done:
            self.seat_done = seq
            why = self._decline_why(snap)
            if why:
                self._seat_reply(seq, why)
                self.event('seat', order='leave', reason=st.get('leave_reason'), declined=why, seq=seq)
                return
            self.event('seat', order='leave', reason=st.get('leave_reason'), seq=seq, in_room=st.get('in_room'))
            self._order_leave(snap, 'seat', in_room=st.get('in_room'))

    LOBBY_STAGES = ('ntmenu2', '', None, 'title', 'ntconnect', 'briefing')

    @staticmethod
    def _on_map(snap):
        return bool(snap is not None and snap.ok and snap.mode == 2 and snap.stage not in MpoBrain.LOBBY_STAGES)

    def _order_leave(self, snap, src, in_room=None):
        """Any leave the host side orders (seat signal or command file; seat, rename, restart): in the room (the seat
        file's word, or a map stage), or still joining (the menu script running: HOSTOPS H16, a rename 10 s after the
        join was ignored a minute), it leaves through END BATTLE (fast RAM-gated presses; a white flag first when a loss
        is pending) as soon as it stands on the room's stage, the join script cut short, and exits only once back in
        the lobby; without END BATTLE only when that has not happened within 30 s, the manager's grace (a
        rename exit within 1 s left a dead member the host dropped 31 s later, and the real player with it).
         Out of any room and not joining: it exits at once. A map still loading (the room's stage, or the last one
        while none is named) is the room: a host told so on the loading screen quit on the spot."""
        joining = self.script is not None and not self._script_done()
        stage = (snap.stage if snap is not None and snap.ok else '') or self.stage
        if in_room or self._on_map(snap) or joining or stage not in self.LOBBY_STAGES:
            self.leave_req = True
            self.seat_leave_t = self.ticks
            self.seat_deadline = self.ticks + 600
            self.leave_src = src
        else:
            self.exit_req, self.exit_at = '%s: leave before the room' % src, self.ticks + 1

    def _decline_why(self, snap):
        if self.cap_state == 'carry':
            return 'carries the Kerotan'
        if snap.rule in snap.team_rules and snap.room and snap.room.phase == 2 \
                and self._clock_live(snap.room):
            mine = snap.team_of(snap.my_id)
            same = [p for p in self._playing(snap) if p.team == mine]
            if len(same) <= 1:
                return "its team's last player while the round runs"
        return None

    def _seat_reply(self, seq, why):
        p = os.path.join(os.path.dirname(self.seat_file),
                         os.path.basename(self.seat_file).replace('.json', '.reply.json'))
        tmp = p + '.tmp'
        try:
            with open(tmp, 'w') as f:
                json.dump({'seq': seq, 'decline': why}, f)
            os.replace(tmp, p)
        except OSError as e:
            self.event('seat_reply_failed', error=str(e))

    def seat_play(self):
        """False when the proxy says no real player is in the room (the bots do not play a round alone)."""
        return self.waiting.play()

    # ------------------------------------------------------------------ member change (MPO+)
    # Hold SELECT (the command bar is open while it is held), TRIANGLE while holding (the member list opens and stays),
    # UP / DOWN to the member (the squad in order without the soldier in play), CIRCLE: within 0.25 s the action state
    # is 0x3, about 2 s later the player set's soldier changes in the same work (+0xF98 0 -> 1). Allowed when set 22
    # byte 0 bit 0x2 is on, the round runs (match manager +0x660 = 1) and another member is available (squad list at
    # GV + 0x7E4, entries 0x20, flags +8: 0x100 available, 0x200 lost in Real Combat). MPO classic: none.
    def _squad(self, ctx):
        """[(flags)] of the squad list's four entries, or None when it cannot be read."""
        t = self.layout.t
        if not t.squad_gv or 'gv' not in self.layout.a:
            return None
        try:
            base = struct.unpack('<I', ctx.read(self.layout.a['gv'], 4))[0]
            if not G.is_ram(base):
                return None
            b = ctx.read(base + t.squad_gv, t.squad_stride * 4)
        except Exception:
            return None
        return [struct.unpack_from('<I', b, t.squad_stride * i + t.squad_flags_off)[0] for i in range(4)]

    def _soldiers_left(self, ctx):
        """The squad's members not lost, as the game counts them (MPO+: flags 0x100 without 0x200; MPO classic: 0x1
        without 0x2); None where the list is empty or cannot be read."""
        sq, t = self._squad(ctx), self.layout.t
        if not sq or not any(f & t.squad_member for f in sq):
            return None
        return sum(1 for f in sq if f & t.squad_member and not f & t.squad_lost)

    def _member_change_ok(self, ctx, snap, dead=False):
        t = self.layout.t
        if not t.member_change or not snap.set22 or not (snap.set22[0] & 0x2) or not snap.mm_round_ok:
            return False
        if self.extract or self.flag or self.room_proc or self.ticks < self.mc_cool or self.cap_state == 'carry':
            return False
        if snap.me is None or (snap.me.dead and not dead):
            return False
        sq = self._squad(ctx)
        avail = [f for f in sq if f & 0x100 and not f & 0x200] if sq else []
        return len(avail) >= 2      # the soldier in play and at least one other

    def _start_member_change(self, ctx, snap, me, why, row=0, entry=None):
        ps = snap.psets.get(snap.my_id)
        self.mchange = dict(t0=self.ticks, why=why, act3=False, sq=self._squad(ctx), row=row, entry=entry,
                            left=self.squad_cur, left_life=me.life / max(1, me.life_max),
                            dead_ok=me.dead,
                            before=dict(soldier=getattr(ps, 'soldier', ''), life=list(getattr(ps, 'soldier_life', ())),
                                        work_life=[me.life, me.life_max], member=getattr(me, 'member', None),
                                        loadout=[list(x) for x in self.loadout], c37=self._c37(snap)))
        self.fight = None
        self.look.reset()
        self.taps.clear()
        self.event('member_change_start', why=why, squad=[hex(f) for f in (self.mchange['sq'] or [])], row=row,
                   entry=entry, squad_life={str(k): round(v, 2) for k, v in self.squad_life.items()},
                   before=self.mchange['before'])
        self._shot_now = True
        return set(), (0.0, 0.0)                   # stand still first (the chord follows)

    def _member_change_step(self, ctx, snap, me):
        """The input step by step from the command bar's state (squadbar.py), its verdict read from the entry in play."""
        mc = self.mchange
        self.mode = 'member'
        was = mc.get('phase')
        pad, verdict = self.squadbar.step(ctx, me, mc)
        if mc.get('phase') != was and mc['phase'] in ('pick', 'swap'):
            self._shot_now = True
        if verdict is None:
            return pad
        ps = snap.psets.get(snap.my_id)
        done = verdict == 'done'
        if done and mc.get('entry') is not None:
            self.squad_life[mc['left']] = mc['left_life']      # his LIFE and stamina are kept
            self.squad_cur = mc['entry']
        self.event('member_change_done' if done else 'member_change_failed', why=mc['why'], verdict=verdict,
                   act3=bool(mc.get('act3')), bar_read=mc.get('bar_read'), asked=mc.get('entry'), row=mc.get('row'),
                   members=mc.get('members'), requested=mc.get('requested'), ticks=self.ticks - mc['t0'], before=mc['before'],
                   after=dict(soldier=getattr(ps, 'soldier', ''), life=list(getattr(ps, 'soldier_life', ())),
                              work_life=[me.life, me.life_max], member=getattr(me, 'member', None), c37=self._c37(snap)))
        self._shot_now = True
        self.mchange = None
        self.mc_cool = self.ticks + (60 if self.test_member_change and not self.mc_tests['double'] else 600)
        if self.test_member_change and not self.mc_tests['double']:
            self.mc_tests['double'] = True       # the next one 3 s later: a cooldown?
        self.equip, self.equip_tries = None, 0      # the new soldier: the gun again
        self.weapon_tick = -999
        return set(), (0.0, 0.0)

    def _member_rows(self, ctx):
        """The member list's rows: [(squad entry, remembered life fraction)] in squad order without the one in play;
         the life of a member never seen in play counts as full."""
        sq = self._squad(ctx) or []
        return [(i, self.squad_life.get(i, 1.0)) for i, f in enumerate(sq)
                if f & 0x100 and not f & 0x200 and i != self.squad_cur]

    def _safe(self, snap, me):
        """Somewhere safe: no enemy seen or heard for 8 s, no hit for 5 s, not carrying the
        objective, not in a fight."""
        if self.fight is not None or self.cap_state == 'carry' or self.ticks - self.hit_tick < 100:
            return False
        recent = [c for c in self.perc.contacts.values() if self.ticks - c.tick < 160]
        return not recent

    def _maybe_member_change(self, ctx, snap, me, sk):
        """When a player swaps soldiers (REQUIREMENTS A15, MPO+): the soldier in play badly hurt (under 35 %) and the
        doll somewhere safe: the least-hurt member comes in; every gun empty: a refill; the test option swaps every 45
        s outside a fight. Real Combat about to die is the alive extraction's (it saves the soldier)."""
        if self.ticks % 10 or self.fight is not None:
            return None
        why = None
        if self._out_of_ammo() or self._hand_guns_empty():
            why = 'every gun empty (refill)'
        elif me.life_max > 0 and me.life < 0.35 * me.life_max and self._safe(snap, me):
            why = 'badly hurt (%d / %d), somewhere safe' % (me.life, me.life_max)
        elif self.test_member_change and self.ticks - getattr(self, 'mc_last', -10 ** 6) > 900:
            why = 'test: every 45 s'
        if not why or not self._member_change_ok(ctx, snap):
            return None
        rows = self._member_rows(ctx)
        if not rows:
            return None
        if why.startswith('badly hurt'):
            best = max(range(len(rows)), key=lambda k: (rows[k][1], -k))
            if rows[best][1] <= me.life / max(1, me.life_max) + 0.1:
                return None                         # nobody in a better state
        else:
            best = 0
        self.mc_last = self.ticks
        return self._start_member_change(ctx, snap, me, why, row=best, entry=rows[best][0])

    # ------------------------------------------------------------------ room rules (the project's decision on B14)
    # (2) a doll out of soldiers (the game puts it out of the battle: own team 0xFE at the next round)
    #     leaves the room as a player would: pause menu, END BATTLE (a guest's row 7), YES;
    #     then its instance ends (exit code 3) and the owner brings it back with its unit restored from its template.
    # (3) the host bot ends a stalled battle: after a round's end, the next round's clock has not started 30 s after
    #     the rule card while a side (team rules) or the room (DEATHMATCH) has no playing member: HOST-ONLY MENU, END
    #     BATTLE, YES, as a human host would. It never ejects anybody.
    STALL_TICKS = 900            # 45 s: a normal next round starts about 35 s after the rule card, its members
    #                              spawned after about 28 s; the project's 30 s plus that margin
    # the END BATTLE rows and the pause actor come from the disc's table: MPO+ US guest 7 / host 8,
    #  MPO classic guest 6 / host 7; the pause menu's list actor at its fixed heap place, cursor
    # +0xA0 (MPO+ US 0x09A57640)
    @property
    def GUEST_END_ROW(self):
        return self._end_rows.get('guest', self.layout.t.guest_end_row)

    @property
    def HOST_END_ROW(self):
        return self._end_rows.get('host', self.layout.t.host_end_row)

    @HOST_END_ROW.setter
    def HOST_END_ROW(self, v):                   # (tests)
        self._end_rows['host'] = v

    def _pause_cursor(self, ctx):
        """The open pause menu's row from its actor at the fixed heap place, or None when that place does not hold a
        list actor (another heap): then the presses are counted."""
        t = self.layout.t
        if not t.pause_actor:
            return None
        try:
            b = ctx.read(t.pause_actor, 0xA4)
        except Exception:
            return None
        if len(b) < 0xA4 or not t.is_list_actor(b):
            return None
        return struct.unpack_from('<I', b, t.list_actor['cursor'])[0] & 0xFFFF

    def _playing(self, snap):
        """Players who play: a character in the char list (a member who left keeps his player set's name and team:
        m8, the stall not seen) whose player set has a team 0 / 1 (not 0xFE out of the battle, 0xFF none)."""
        ids = {w.id for w in snap.works if w.id != 0xFF}
        return [p for p in snap.psets.values() if p.id in ids and p.name and p.team in (0, 1)]

    def _stalled_side(self, snap):
        pl = self._playing(snap)
        if snap.rule in snap.team_rules:
            return not any(p.team == 0 for p in pl) or not any(p.team == 1 for p in pl)
        return len(pl) < 2

    def _room_rules(self, ctx, snap):
        """True while a room-rule menu procedure owns the pad."""
        if self.exit_req is not None:
            return True
        if self.seat_deadline is not None and self.ticks > self.seat_deadline:
            self.event('seat_leave_timeout', stage=snap.stage, proc=self.room_proc['how'] if self.room_proc else None)
            self.exit_req, self.exit_at = 'seat: END BATTLE not reached in 30 s; instance ends', self.ticks + 1
            self.seat_deadline = None
            return True
        if snap.ok and snap.stage == 'ntmenu2' and getattr(self, 'on_map', False) and not self.room_proc \
                and self.exit_req is None:
            # back in the lobby without leaving: ejected (idle, team kill, vote) or the room ended
            self.event('left_room_unexpected', idle_s=round((self.ticks - getattr(self, 'idle_since', self.ticks)) / 20.0),
                       last_mode=self.mode)
            self._shot_now = True
        if snap.ok and snap.stage:
            self.on_map = snap.stage not in ('ntmenu2', 'ntconnect', 'title', 'briefing') and snap.mode == 2
        if not (snap.ok and snap.room) or snap.stage in ('ntmenu2', '') or snap.mode != 2:
            rp = self.room_proc
            if rp and rp['kind'] not in ('leave', 'end_battle'):
                # a notice, a restart, a warning ... while the map reloads: its presses are for a menu that is gone; and
                # it is no end of a battle (a restart's own check would have ended the host's game here)
                self.event('room_proc_dropped', kind=rp['kind'], steps_left=len(rp.get('steps') or []), stage=snap.stage)
                self.room_proc = None
            elif rp and not rp.get('verify') and not rp.get('pm_yes'):
                # a leave whose YES was not pressed yet: dropped, a seat's leave starts again on the next map
                self.event('room_proc_dropped', kind=rp['kind'], steps_left=len(rp.get('steps') or []), stage=snap.stage)
                self.room_proc = None
                if rp.get('why') == 'seat':
                    self.seat_leave_t = self.ticks
            elif rp:
                # the stage left the map: the doll is out of the room (or the host's battle ended)
                self.event('room_left' if rp['kind'] == 'leave' else 'battle_ended', how=rp['how'], stage=snap.stage)
                self._shot_now = True
                # either way the instance ends (exit code 3): the owner brings the doll back with its unit restored,
                # or starts the host bot's next room (END BATTLE took the host to the lobby: "Connecting to the
                # server...")
                self.exit_req = ('seat: left the room' if rp.get('why') == 'seat' else 'out of soldiers: left the room') \
                    if rp['kind'] == 'leave' else 'stalled battle ended'
                self.seat_deadline = None
                self.exit_at = self.ticks + 60
                self.room_proc = None
            return self.exit_req is not None
        room = snap.room
        clk = self._clock(room)
        frozen = room.phase in (1, 2) and clk == 'frozen'
        if room.phase == 4:
            self.round_end_seen = True
        elif room.phase == 2 and not frozen:
            self.round_end_seen = False
        rp = self.room_proc
        if rp:
            if rp['kind'] == 'kick':
                self.kick.watch(ctx, snap, rp)
            if self.taps.q:
                return True
            if rp['steps']:
                # one press at a time (the taps queue holds one of each button)
                step = rp['steps'][0]
                if step[0] == 'gate':
                    # wait (at most step[2] ticks) for a RAM state: the pause actor readable, or its cursor on a row
                    cur = self._pause_cursor(ctx)
                    ok = cur is not None if step[1] == 'menu' else cur == step[1]
                    rp.setdefault('gate_t', self.ticks)
                    if ok or self.ticks - rp['gate_t'] >= step[2]:
                        rp['steps'].pop(0)
                        rp.pop('gate_t', None)
                        if not ok:
                            rp['gate_misses'] = rp.get('gate_misses', 0) + 1
                            if step[1] == 'menu':
                                # no readable pause actor (a rule card or another disc's heap): counted presses
                                rp['steps'] = rp['steps_counted']
                    return True
                rp['steps'].pop(0)
                if step[0] == 'call':
                    step[1](ctx, snap, rp)           # a step that reads the game and may add or drop steps
                    return True
                if step[0] == 'check':
                    cur = self._pause_cursor(ctx)
                    rp['checked'] = cur
                    if cur is not None and cur != step[1]:
                        # the bar is not on the row counted for: close the menu, do not press CIRCLE
                        self.event('room_rule_abort', kind=rp['kind'], cursor=cur, want=step[1])
                        self.taps.tap('start', 2, 24)
                        self.room_proc = None
                        if rp['kind'] == 'leave' and rp.get('why') == 'seat':
                            self.seat_leave_t = self.ticks    # the seat's leave again at once (its 30 s still run)
                        elif rp['kind'] == 'leave':
                            self.out_t0 = self.ticks          # again in 3 s
                        else:
                            self.stall_cool = self.ticks + 400
                    return True
                self.taps.tap(*step)
                if len(rp['steps']) % 4 == 0:
                    self._shot_now = True
                return True
            if not rp.get('verify'):
                rp['verify'] = self.ticks
                return True
            if rp['kind'] in ROOMTOOL_KINDS:
                return self.roomtools.verify(ctx, snap, rp)
            if rp['kind'] == 'suicide':
                if self.ticks % 10 == 0 and (self.teammenu.read(ctx) or {}).get('state') == TEAM_MENU_OPEN:
                    rp['team_menu'] = True         # team rules: TEAM SELECT opened instead; teammenu.in_play answers it
                if snap.me is not None and snap.me.dead or rp.get('team_menu'):
                    self.event('suicide_done', secs=round((self.ticks - rp['t']) / 20.0, 1), team_menu=bool(rp.get('team_menu')))
                    self.room_proc = None
                elif self.ticks - rp['verify'] >= 200:
                    self.event('suicide_failed', how=rp['how'], aborted=rp.get('aborted'), yes=bool(rp.get('pm_yes')),
                               menu=self.pausemenu.brief(self.pausemenu.read(ctx)), team_menu=self.teammenu.read(ctx))
                    self.taps.tap('triangle', 2, 10)        # back out of whatever stayed open
                    self.room_proc = {'kind': 'menu_close', 'steps': self.pausemenu.close(), 't': self.ticks}
                return True
            if rp['kind'] == 'kick':
                return self.kick.verify(ctx, snap, rp)
            if rp['kind'] == 'menu_close':
                self.room_proc = None
                return True
            if snap.mm_a4 == 6 and not rp.get('accepted'):
                # the game took the YES (match manager state 6); it leaves by itself
                rp['accepted'] = self.ticks
                self.event('room_rule_accepted', kind=rp['kind'], secs=round((self.ticks - rp['t']) / 20.0, 1),
                           attempt=rp['try'])
            wait = 400 if rp.get('accepted') else 240 if not rp.get('menu') else 0 if rp.get('aborted') else 60
            if self.ticks - rp['verify'] < wait:
                return True
            # still on the map: once more, then give up
            self.event('room_rule_retry' if rp['try'] == 1 else 'room_rule_failed', kind=rp['kind'], how=rp['how'],
                       aborted=rp.get('aborted'), accepted=bool(rp.get('accepted')))
            self._shot_now = True
            if rp['try'] == 1:
                self._start_room_proc(rp['kind'], 2)
                self.room_proc['why'] = rp.get('why')
                if not self.room_proc.get('menu'):
                    # back out of whatever is open first (TRIANGLE: back / cancel)
                    self.room_proc['steps'][:0] = [('triangle', 2, 10)] * 3
                return True
            # the menu is put away: left open it would hold the character still
            self.room_proc = {'kind': 'menu_close', 'steps': self.pausemenu.close(), 't': self.ticks} \
                if rp.get('menu') else None
            if rp['kind'] == 'leave' and rp.get('why') == 'seat' and self.seat_deadline is not None:
                self.seat_leave_t = self.ticks        # the seat's leave: again until its 30 s are out
                return True
            if rp['kind'] == 'leave':
                # (not "out of soldiers, it left the room": it did not leave, the audit's M10)
                self.exit_req, self.exit_at = 'END BATTLE did not leave the room; instance ends', self.ticks + 20
                self.exit_code = self.EXIT_NO_ROOM
            else:
                self.stall_t0 = None
                self.stall_cool = self.ticks + 2400
            return True
        if getattr(self, 'seat_leave_t', None) is not None and self.flag is None and not self.extract \
                and (self.pending_loss == 0 or not snap.white_flag_allowed or not room.real_combat
                     or self.ticks - self.seat_leave_t > 160):
            self.seat_leave_t = None
            self._start_room_proc('leave', 1, fast=True)
            self.room_proc['why'] = 'seat'
            return True
        if self.host is not False and not self.room_proc:
            k = self._kick_next(snap)
            if k is not None:
                self._start_kick(ctx, snap, k)
                return True
            rt = self.roomtools.next(ctx, snap)
            if rt is not None:
                self.room_proc = rt
                return True
        me_team = snap.team_of(snap.my_id)
        if not self.host and me_team == 0xFE and snap.rule != 0xFF:
            if self.out_t0 is None:
                self.out_t0 = self.ticks
                self.event('out_of_soldiers', phase=room.phase, pending=self.pending_loss)
            if self.ticks - self.out_t0 >= 60 and frozen:
                # at the round's end (the next round waits), not in the middle of a running round
                self._start_room_proc('leave', 1)
                return True
        else:
            self.out_t0 = None
        if self.host and self.round_end_seen and frozen and self.ticks % 100 == 0:
            self.event('room_members', psets=[(p.id, p.team, p.name) for p in snap.psets.values() if p.name],
                       works=sorted(w.id for w in snap.works))
        if self.host and self.round_end_seen and frozen and room.phase == 2 and self._stalled_side(snap) \
                and self.ticks >= self.stall_cool and self.seat_play():      # (nobody real: the dolls wait at the card)
            if self.stall_t0 is None:
                self.stall_t0 = self.ticks
                self.event('stall_watch', playing=[(p.id, p.team) for p in self._playing(snap)])
            if self.ticks - self.stall_t0 >= self.STALL_TICKS:
                self._start_room_proc('end_battle', 1, fast=True)     # gated on RAM, a rule card first OK'd
                return True
        else:
            self.stall_t0 = None
        return False

    # The host bot's EJECT PLAYER: `kick NAME` or a list rule (--lists-file: {"mode": "off" | "black" | "white", "black":
    # [names], "white": [names]}: a blacklisted name, or in white mode any name not listed; dolls never). OFF until a
    # run proves the row check (brain/kick.py: m26 ejected the wrong player); the procedure and its verdict are there.
    def _lists(self):
        if not self.lists_file:
            return None
        try:
            m = os.stat(self.lists_file).st_mtime
            if m != self.lists_mtime:
                self.lists_mtime = m
                d = json.load(open(self.lists_file))
                self.lists = dict(mode=d.get('mode', 'off'), black={n.strip().lower() for n in d.get('black', [])},
                                  white={n.strip().lower() for n in d.get('white', [])})
                self.event('lists_loaded', mode=self.lists['mode'], black=len(self.lists['black']),
                           white=len(self.lists['white']))
        except (OSError, ValueError) as e:
            if self.lists is None:
                self.event('lists_error', error=str(e)[:120])
                self.lists = dict(mode='off', black=set(), white=set())
        return self.lists

    def _kick_next(self, snap):
        if self.ticks < self.kick_cool:
            return None
        me = snap.psets.get(snap.my_id)
        names = {p.name.strip().lower(): p for p in snap.psets.values() if p.name and p.id != snap.my_id}
        while self.kick_q:
            n = self.kick_q[0].strip().lower()
            if n in names and self.kick_fail.get(n, 0) < KICK_TRIES:
                if snap.room is not None and snap.room.phase != 2:
                    # between two rounds the pause menu does not open: three of the four tries went there and the last one ejected
                    # him (clusrc1_1222, MPO US): the order waits for the next round
                    return None
                return names[n] if self._kick_ready(snap, n) else None
            self.event('kick_skipped', name=self.kick_q.pop(0), why='not in the room' if n not in names else 'failed %d times' % KICK_TRIES)
        lists = self._lists()
        if lists and lists['mode'] in ('black', 'white') and self.ticks % 20 == 0 and me is not None:
            here = {w.id for w in snap.works}
            present = self._room_real()
            for n, p in names.items():
                if present is not None:
                    # the lobby proxy's word on who is in the room: also before he has a character, or as a
                    # spectator; `since` tells one stay from the next. No doll is in it
                    stay = (p.uid, present.get(p.uid))
                    if stay[1] is None:
                        continue
                    if self.list_stay.get(n) != stay:
                        self.list_stay[n] = stay
                        self.kick_done_names.discard(n)
                        self.kick_fail.pop(n, None)
                # only who has a character on the map: one who left keeps his name in the player sets (m8). Gone for 3 s,
                # the next time he comes he is a new joiner
                elif p.id not in here:
                    self.list_gone[n] = self.list_gone.get(n, 0) + 20
                    if self.list_gone[n] >= 60:
                        self.kick_done_names.discard(n)
                        self.kick_fail.pop(n, None)
                    continue
                self.list_gone.pop(n, None)
                if present is None and not self._is_real(p.name) or n in self.kick_done_names or self.kick_fail.get(n, 0) >= KICK_TRIES:
                    continue
                if (lists['mode'] == 'black' and n in lists['black']) or \
                        (lists['mode'] == 'white' and n not in lists['white']):
                    self.kick_done_names.add(n)
                    if not self.kick.order(p.name, '%s list' % lists['mode']):
                        continue
                    self.kick_q.append(p.name)            # its turn comes on the next tick
        return None

    def _room_real(self):
        """{lobby user id: since} of the real players in the room by the proxy's file (--room-file), read again on a change;
        None: no file, no room."""
        if not self.room_file:
            return None
        try:
            m = os.stat(self.room_file).st_mtime_ns
            if m != self.room_mtime:
                d = json.load(open(self.room_file))
                self.room_real = {int(r['id']): r.get('since') for r in d.get('real', [])} if d.get('room') else None
                self.room_play = bool(d.get('play'))
                self.room_mtime = m
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None
        return self.room_real

    def _score_table(self, snap):
        """status.json brain.score: {lobby user id: [kills, deaths, points]} of this round for who is really here (the program's
        PLAYERS page). A player's row stays in the game after he is gone, so: a soldier on the map in the last 10 s,
        or in the proxy's list of the room."""
        if snap is None or not snap.ok or snap.room is None or snap.stage in ('ntmenu2', '', None):
            self.here, self.score = {}, {}
            return
        for w in snap.works:
            if w.id != 0xFF:
                self.here[w.id] = self.ticks
        real, out = self._room_real() or {}, {}
        k = 14 if snap.rule == G.SR else 5                    # SHOOTING RANGE counts its points in 14
        for p in snap.psets.values():
            if p.name and getattr(p, 'uid', 0) and (p.id == snap.my_id or p.uid in real or self.ticks - self.here.get(p.id, -999) <= 200):
                out[str(p.uid)] = [p.round[0], p.round[1], p.round[k]]
        self.score = out

    def _tell_names(self, snap):
        """The real players' names for the proxy, which the lobby never tells it: players.json beside the room
        file, only for ids the proxy itself has in the room, written when one is new or changed; and who is on which side (team rules, dolls too):
        the doll that gives up its seat comes from the bigger side (hostnet/seats.py)."""
        if self.ticks % 20 or not self.room_file:
            return
        present = self._room_real() or {}
        new = {str(p.uid): p.name for p in snap.psets.values() if p.name and p.uid in present}
        teams = {str(p.uid): snap.team_of(p.id) for p in snap.psets.values() if p.name and getattr(p, 'uid', 0)} if snap.rule in snap.team_rules else {}
        if all(self.told_names.get(k) == v for k, v in new.items()) and teams == self.told_teams:
            return
        self.told_names.update(new)
        self.told_teams = teams
        path = os.path.join(os.path.dirname(self.room_file), 'players.json')
        try:
            with open(path + '.tmp', 'w') as f:
                json.dump(dict({'v': 1, 'names': self.told_names}, **({'teams': teams} if teams else {})), f)
            os.replace(path + '.tmp', path)
        except OSError as e:
            self.told_names = {}                       # tried again with the next look
            if not self.told_failed:
                self.told_failed = True
                self.event('players_file_failed', error=str(e)[:120])

    KICK_COVER_TICKS = 240

    def _kick_ready(self, snap, name):
        """The menu keeps the host standing still for 10 s or more, and a death closes it (m30: both kicks needed a second
        try): a host that plays goes to cover first, for 12 s at most. `kick-now NAME` does not wait."""
        me = snap.me
        if not self.play or name in self.kick_now or me is None or snap.room is None or snap.room.phase != 2 \
                or not self.perc or self._clock(snap.room) == 'frozen':
            return True
        kc = self.kick_cover
        if kc is None:
            kc = self.kick_cover = dict(t=self.ticks, was=self.cmd_order)
            self.cmd_order = dict(kind='hide', arg='', t=self.ticks)
            self.event('kick_cover', name=name)
        at = (self.cmd_order or {}).get('at')
        safe = not me.dead and at is not None and dist2d(me.pos, at) < 1200 and not self.perc.visible() \
            and self.ticks - self.hit_tick > 40
        return safe or self.ticks - kc['t'] >= self.KICK_COVER_TICKS and not me.dead \
            or self.ticks - kc['t'] >= 2 * self.KICK_COVER_TICKS

    def _start_kick(self, ctx, snap, target):
        if self.kick_cover is not None:
            self.event('kick_covered', secs=round((self.ticks - self.kick_cover['t']) / 20.0, 1))
            self.cmd_order, self.kick_cover = self.kick_cover['was'], None
        self.kick_q = [n for n in self.kick_q if n.strip().lower() != target.name.strip().lower()]
        self.kick_cool = self.ticks + 200
        self.room_proc = self.kick.start(ctx, snap, target)

    def _start_room_proc(self, kind, attempt, fast=False):
        """END BATTLE by brain/pausemenu.py on every disc: the row by its id, the dialog's bar read before the YES,
        nothing counted (a menu that cannot be read is left alone: `pause_menu_abort`)."""
        pm = self.pausemenu
        pre = [] if (self.snap is not None and self.snap.in_match) else [('circle', 2, 6)]   # the rule card's OK
        how = 'pause menu END BATTLE by its id, YES read'
        self.room_proc = {'kind': kind, 'try': attempt, 'how': how, 't': self.ticks, 'menu': True,
                          'steps': pre + pm.open() + pm.goto('END BATTLE') + pm.choose() + pm.yes()}
        self.event('room_rule', kind=kind, how=how, attempt=attempt)
        self._shot_now = True

    def _menu_actors(self, ctx):
        """Every list-menu actor in the heap range of the disc's table (MEMORY_MAP 8 signature) -> its cursor; on
        MPO classic by the rings (MenuAnchor)."""
        if self.anchor.ok:
            try:
                return dict(self.anchor.actors(ctx))
            except Exception:  # noqa: BLE001
                pass
        t = self.layout.t
        lo, hi = t.list_actor['scan']
        buf = ctx.read_big(lo, hi - lo)
        mc = struct.pack('<I', t.list_actor['m0c'])
        cur = t.list_actor['cursor']
        out = {}
        i = buf.find(mc)
        while i >= 0:
            a = i - 0x0C
            if a >= 0 and a % 4 == 0 and a + cur + 4 <= len(buf) and t.is_list_actor(buf, a):
                out[lo + a] = struct.unpack_from('<I', buf, a + cur)[0]
            i = buf.find(mc, i + 1)
        return out

    def _flag_by_id(self, ctx, snap, fl):
        """WHITE FLAG by its id (pausemenu.py), "Really surrender?" (opens on YES) answered as read."""
        pm = self.pausemenu
        if fl.get('rp') is None:
            fl['rp'] = dict(kind='white flag', steps=pm.open() + pm.goto('WHITE FLAG') + pm.choose() +
                            pm.yes(blind=True) + pm.close())
        rp = fl['rp']
        if pm.run(ctx, snap, rp):
            return set(), (0.0, 0.0)
        if rp.get('aborted'):
            fl['failed'] = rp.pop('aborted')
            rp['steps'][:] = pm.close()                       # the menu closed before anything else is pressed
            return set(), (0.0, 0.0)
        if fl.get('failed'):
            self.event('white_flag_abort', why=fl['failed'], after_yes=bool(rp.get('pm_yes')))
            self.flag, self.flag_cool = None, self.ticks + 200
            return set(), (0.0, 0.0)
        return self._flag_done(fl, 'WHITE FLAG by its id, YES %s' % ('unread' if rp.get('pm_blind') else 'read'), True)

    def _flag_done(self, fl, menu, verified):
        self.flags_raised.append(dict(tick=self.ticks, why=fl['why'], pending=self.pending_loss, verified=verified))
        self.flag_cool = self.ticks + 200
        self.event('white_flag_done', why=fl['why'], pending=self.pending_loss, menu=menu)
        # counted or not: counter 37's low byte (white flags)
        self.flag_verify = dict(at=self.ticks + 40, c37=fl.get('c37', 0))
        self.flag = None
        self._shot_now = True
        return set(), (0.0, 0.0)

    def _white_flag(self, ctx, snap):
        return self._flag_by_id(ctx, snap, self.flag)

    # ------------------------------------------------------------------ proof: pictures and the decision log
    def _shots(self, ctx, snap):
        if not self.shot_dir or self.shots_taken >= self.max_shots:
            return
        t = ctx.us / 1e6
        every = self.shot_every if self.mode in ('fight', 'realcombat', 'dead', 'grenade') else self.shot_every * 4
        if getattr(self, '_shot_now', False) or t - self.last_shot_t >= every:
            self._shot_now = False
            self.last_shot_t = t
            try:
                ctx.screenshot(os.path.join(self.shot_dir, 's%07.2f_%s.png' % (t, self.mode)))
                self.shots_taken += 1
            except Exception:  # noqa: BLE001 (null graphics: no picture)
                self.shot_dir = None

    @staticmethod
    def _pad_out(ctx):
        """(buttons, left stick) as they go to the game: also what the menus' own code presses."""
        st = getattr(ctx.pad, 'sticks', None)
        return set(ctx.pad.held), tuple(st['left']) if st else tuple(getattr(ctx.pad, 'st', (0.0, 0.0)))

    def _pad_seen(self, ctx, snap):
        """Between two records of the log: every button bit that the game read for the own soldier, and all that was sent
        to it. One tick a second says nothing about a pressed-and-released button (m27, m11d, m12b: `held` 0 for minutes
        on a doll that walked in short pushes)."""
        held, stick = self._pad_out(ctx)                    # still the tick before's: the game has just played it
        self.pad_sent |= held | ({'stick'} if max(abs(stick[0]), abs(stick[1])) >= 0.3 else set())
        if snap.me is not None:
            self.pad_read |= snap.me.held

    def _peers(self, ctx, t):
        """Once a second the game's own connection table (hostnet/peerwatch.py): a player it is about to drop, and why."""
        try:
            if getattr(self, 'peers', None) is None:
                from hostnet.peerwatch import PeerWatch
                self.peers = PeerWatch(ctx.read, self.disc)
            for e in self.peers.sample(t):
                self.event(e.pop('kind'), **e)
        except Exception as e:  # noqa: BLE001 (a record only: it never stops the play)
            if not getattr(self, 'peers_failed', False):
                self.peers_failed = True
                self.event('p2p_unread', error='%s: %s' % (type(e).__name__, e))

    def _log(self, ctx, snap):
        t = ctx.us / 1e6
        if int(t) == self.last_log_s and not getattr(self, 'pending_events', None):
            return
        sec_change = int(t) != self.last_log_s
        self.last_log_s = int(t)
        if sec_change:
            self._peers(ctx, t)
        evs = getattr(self, 'pending_events', [])
        self.pending_events = []
        if not sec_change and not evs:
            return
        me = snap.me if snap else None
        rec = dict(t=round(t, 2), tick=self.ticks, mode=self.mode, stage=snap.stage if snap else '',
                   rule=snap.rule if snap else -1)
        if snap and snap.room:
            rec['mm'] = [snap.mm_a4, snap.mm_phase]
            rec['room'] = dict(phase=snap.room.phase, secs_left=snap.room.secs_left, rc=snap.room.real_combat,
                               fulton=snap.fulton_allowed, flag=snap.white_flag_allowed, tickets=snap.room.tickets,
                               kick='vote' if len(snap.set22 or b'') > 5 and snap.set22[5] == 1 else
                               'immediate' if len(snap.set22 or b'') > 5 else None)
        if self.log_others:
            # test only (--log-others): what this game's copies of the others hold, to compare with their own logs
            rec['scores'] = Kick._scores(snap)
            rec['noises'], self.noise_log = self.noise_log, []
            rec['names'] = {p.id: p.name for p in snap.psets.values() if p.name}
            rec['uids'] = {p.id: hex(p.uid) for p in snap.psets.values() if p.name}
            rec['others'] = [dict(id=w.id, act=w.act, item=w.item, stealth=w.stealth, life=w.life, stance=w.stance,
                                  pos=[int(v) for v in w.pos]) for w in snap.works if w.id not in (snap.my_id, 0xFF)]
        if me:
            rec['me'] = dict(id=snap.my_id, team=snap.team_of(snap.my_id), pos=[int(v) for v in me.pos],
                             life=me.life, life_max=me.life_max, act=me.act, stance=me.stance, fpv=me.fpv,
                             held=hex(me.held), yaw=round(math.degrees(me.yaw()), 1), weapon=list(self.weapon),
                             feet_y=int(me.feet[1]), head_pt=[int(v) for v in me.head_pt] if me.head_pt else None, facing=[round(v, 3) for v in me.facing])
            rec['me']['held_any'], self.pad_read = hex(self.pad_read), 0       # since the record before
            rec['level'] = dict(base=self.level.base, auto=self.level.auto, now=round(self.level.now(), 2),
                                name=NAMES.get(int(round(self.level.now())), ''))
        if self.perc:
            rec['contacts'] = [dict(id=c.id, seen=c.seen, src=c.source, age=self.ticks - c.tick,
                                    d=int(dist(me.pos, c.pos)) if me and c.pos else None, down=c.down)
                               for c in self.perc.contacts.values()]
        if self.fight:
            rec['fight'] = dict(kind=self.fight.kind, target=self.fight.target.id, phase=self.fight.phase,
                                shots=self.fight.shots, cycles=self.fight.cycles,
                                locked=[self.fight.locked, bool(me and me.locked)])      # the brain's rule, the game's bit
        if self.goal:
            rec['goal'] = dict(why=self.goal_why, p=[int(v) for v in self.goal], wp=self.wp, n=len(self.path))
        held, stick = self._pad_out(ctx)
        rec['pad'] = dict(held=sorted(held), stick=[round(v, 2) for v in stick], any=sorted(self.pad_sent))
        self.pad_sent = set()
        rec['stickmap'] = dict(hand=self.stick.hand, offset_deg=round(math.degrees(self.stick.offset), 1),
                               n=self.stick.samples[1.0][2])
        if snap and snap.cam_forward():
            rec['cam'] = [round(v, 3) for v in snap.cam_forward()]
        rec['look'] = dict(sign_yaw=self.look.sign_yaw, vec_pitch=self.look.vec_pitch)
        if self.t_brain:
            s = sorted(self.t_brain)
            rec['brain_ms'] = round(s[len(s) // 2] * 1000, 2)
        if self.pending_loss:
            rec['pending_loss'] = self.pending_loss
        if evs:
            rec['events'] = evs
        if self.script and self.mode == 'menu':
            st = self.script.gate_state or {}
            rec['menu'] = dict(gated=st.get('i', 0), of=len(self.script.gated))
            if getattr(self.script, 'way', None) is not None:
                rec['start'] = self.script.way.status()
        if self.log_f:
            out = rec if self.log_level == 'full' else self._lean(rec, evs)
            if out:
                self.log_f.write(json.dumps(out, separators=(',', ':'), default=str))
        self.status_line = rec

    def _lean(self, rec, evs):
        """The production log (run.py --log lean): every event, without an aim's trace, and one short record every
        LEAN_BEAT_S seconds: about a tenth of the full log."""
        beat = rec['t'] - self.log_beat >= LEAN_BEAT_S or rec['t'] < self.log_beat
        if not beat and not evs:
            return None
        out = {k: rec[k] for k in ('t', 'tick', 'mode', 'stage', 'rule')}
        me = rec.get('me')
        if me:
            out['me'] = {k: me[k] for k in ('id', 'team', 'pos', 'life', 'act', 'weapon')}
        if beat:
            self.log_beat = rec['t']
            for k in ('mm', 'room', 'level', 'goal', 'brain_ms', 'pending_loss', 'menu'):
                if k in rec:
                    out[k] = rec[k]
        if evs:
            out['events'] = [{k: v for k, v in e.items() if k != 'trace'} for e in evs]
        return out

    def done(self, ctx):
        # the runtime ends the instance (exit code 3) and the owner brings the doll back with its unit restored
        return self.exit_req is not None and self.ticks >= self.exit_at

    def status(self):
        s = dict(self.status_line)
        s.update(errors=self.errors, deaths=len(self.deaths), fultons=len(self.fultons), flags=len(self.flags_raised),
                 pending_loss=self.pending_loss, nav_queries=self.nav.queries if self.nav else 0,
                 firsts=len(self.perc.firsts) if self.perc else 0, shots=self.shots_taken,
                 score=self.score, said=self.said,
                 exit_why=self.exit_req)                   # status.json brain.exit_why: the program shows it
        return s
