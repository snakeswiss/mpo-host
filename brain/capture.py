# SPDX-License-Identifier: GPL-2.0-or-later
"""The capture rules: CAPTURE MISSION+ (rule 2, MPO+), CAPTURE MISSION (rule 2, MPO classic) and TEAM CAPTURE MISSION
(rule 3). Where the Kerotan is and who has it (KerotanTracker), and what the doll does about it (CapturePlay).

The game's rules, MPO+ US:
- taking it: 8 ticks within 1,500 of it with a clear line, no button; blocked 3 s after a drop (6 s in one case); back
  home 90 s after it was last carried;
- the clock at 0:00 ends nothing: the round goes on until a hold time is out (CAPTURE MISSION+: twice as fast then);
- CAPTURE MISSION+: every goal area counts (12, a square of half side 875 round its place); the hold time runs while the
  Kerotan is carried inside one and adds up per player over drops and deaths; at the room's keep time the round is won;
- CAPTURE MISSION, MPO classic: no area, the time runs wherever the Kerotan is carried, and every
  take starts it again (at 0:00: goes on from the last drop): take it, then stay alive and away;
- TEAM CAPTURE MISSION: within 2,300 of the X of his own colour (GOAL_A = team 0) the Kerotan leaves the carrier's
  hands and stays there; the countdown then runs by itself. The team that placed it cannot take it back; an enemy who
  takes it stops the countdown, and the next placement starts it again (at 0:00: from the team's own time left). Where
  the stage has a "Drop_Item" volume, a Kerotan that falls into it loses the round for the team that took it last.

What a player knows is brain/keroview.py's: the plans here use its place, never the one read from the
game. The X marks and areas are on the map, teammates on the team radar, the clock, the countdowns and the score table on
the screen. Enemies' places come from the doll's own perception only."""
import math
import struct

from . import game as G
from . import nav as N
from .keroview import KeroView

LO = G.RAM_LO
HOLD_R = 550.0              # CM+: stands this close to an area's place (the area: a square of half side 875)
LEASH_R = 800.0             # CM+: a fight while holding does not leave this circle
DEFEND_R = 7000.0           # TCM: a defender's fight does not lead him farther than this from the X
TAKE_R = 1500.0             # taken within this for 8 ticks
PLACED_Y = 2150.0           # TCM: its height over the X once placed
RUN = 3900.0                # units a second at a run, with or without it
KEEP_DEFAULT = {2: 40, 3: 20}       # seconds (the server's defaults, GAMEPLAY 2 row 12) when the room does not say
BLOCKED = 60                # ticks after a drop
OTHERS_R = 16000.0          # CM+: on the way to it, a fight with others only this near (the lock's reach), or with who shoots at him
TAKE_WAIT = 60              # ticks near it, free to take, without getting it: another spot

# the capture actor of the map's stage code:
# offsets from the actor. The brain finds it by its place copies (0x7B0 apart in every run) and trusts it only when its
# keep time is the room's, on every disc.
ACTOR = dict(place=0x130, state=0x170, carrier=0x174, blocked=0x178, on_goal=0x194, team=0x198, placer=0x199,
             keep=0x40C, left=0x410, saved=0x8B8, home=0x8E0)
ACTOR_SPAN = (0x120, 0x8F0)
CLASSIC_SHIFT = 0x10                # MPO classic: every one of them 0x10 further on
CMD_ID = struct.pack('<I', 0x00BF76C9)      # the script command that makes the actor, in the stage's command table
LYING, CARRIED, FALLING, WON = 0, 1, 2, 3


def d2(a, b):
    return math.hypot(a[0] - b[0], a[2] - b[2])


def find_pointer(buf):
    """The address of the capture actor's pointer in the loaded map's stage code (RE: one result in each of the 39
    stage modules, both games): the script command's id, the function after it, and the lui / lw pair at + 0xC4 of that
    function. None when the pair is not there (code patched at that place by an emulator)."""
    i = buf.find(CMD_ID)
    while i >= 0:
        if i % 4 == 0 and i + 8 <= len(buf):
            f = struct.unpack_from('<I', buf, i + 4)[0] - LO + 0xC4
            if 0 <= f and f + 8 <= len(buf) and f % 4 == 0:
                a, b = struct.unpack_from('<II', buf, f)
                if a >> 16 == 0x3C02 and b >> 26 == 0x23 and (b >> 21) & 31 == 2:
                    lo = b & 0xFFFF
                    return ((a & 0xFFFF) << 16) + (lo - 0x10000 if lo & 0x8000 else lo)
        i = buf.find(CMD_ID, i + 1)
    return None


def find_places(buf, home, lo, hi, most=8, tol=1.0):
    """Addresses of the float32 triples (x, y, z) in a heap dump that stand over `home`: x and z within `tol`, y between
    home's + lo and + hi. Standard library only (a server has nothing else): the upper two bytes of the larger of x and z
    are searched as they are, only those hits are decoded."""
    x, y, z = home
    axis, v = max(((0, x), (2, z)), key=lambda q: abs(q[1]))
    if abs(v) < 8.0:
        return []                           # a place at the origin: zeros everywhere, nothing to search for
    u = sorted(struct.unpack('<I', struct.pack('<f', w))[0] >> 16 for w in (v - tol, v + tol))
    out = []
    for top in range(u[0], u[1] + 1):
        pat = struct.pack('<H', top)
        i = buf.find(pat)
        while i >= 0:
            at = i - 2 - 4 * axis
            if (i - 2) % 4 == 0 and at >= 0 and at + 12 <= len(buf):
                p = struct.unpack_from('<3f', buf, at)
                if abs(p[0] - x) < tol and abs(p[2] - z) < tol and y + lo < p[1] < y + hi:
                    out.append(LO + at)
            i = buf.find(pat, i + 1)
    return sorted(out)[:most]


class KerotanTracker:
    """state: 'home' (at its script place), 'carried' (carrier: a player id), 'ground', 'placed' (TCM: placed_on 0 / 1 =
    the team whose X it is), 'won', 'unknown' (not found in RAM: its script place is all the doll knows).
    By the actor's own fields where they are found and checked, else by where the place copies are."""

    def __init__(self, nav, rule, team=None, classic=False):
        self.nav = nav
        self.rule = rule
        self.classic = classic
        pts = [p for p in nav.points if p[0] == rule and p[1] == 'objective']
        k = [p for p in pts if p[3] == 'KEROTAN']
        self.home = (k[0][4], k[0][5], k[0][6]) if k else None
        self.goals_cm = [(p[4], p[5], p[6]) for p in pts if p[3] == 'CM_GOAL']
        self.goal_a = next(((p[4], p[5], p[6]) for p in pts if p[3] == 'GOAL_A'), None)
        self.goal_b = next(((p[4], p[5], p[6]) for p in pts if p[3] == 'GOAL_B'), None)
        xs, zs = [p[4] for p in nav.points] or [0.0], [p[6] for p in nav.points] or [0.0]
        self.box = (min(xs) - 60000, max(xs) + 60000, min(zs) - 60000, max(zs) + 60000)
        self.cands = []
        self.actor, self.how = None, None
        self.ptr, self.ptr_tried = None, False      # the actor pointer's address, searched once per stage
        self.scanned = False
        self.reset()

    def reset(self):
        """A new round: at home again."""
        self.state, self.carrier_id, self.placed_on = 'home' if self.cands else 'unknown', None, None
        self.pos, self.raw, self.still, self.floor, self.fall = self.home, None, 0, None, None
        self.moved, self.stale, self.lost = False, 0, 0
        self.blocked = 0                    # ticks before it can be taken again
        self.left = None                    # ticks of the countdown on the screen (TCM placed, CM+ own time left)
        self.saved = None                   # CM+: each player's time left (who stands in an area: his countdown runs)

    # ---------------------------------------------------------------- finding it
    def scan(self, ctx):
        """The Kerotan's copies at its script place (y + 1,000 and y + 1,250 on MPO+; classic: any height of 500 to 1,700
        over it, not read in a run yet). Once: the round's allocation lands on the same place every round."""
        self.scanned, self.actor = True, None
        if not self.home:
            return []
        lo, hi = (500.0, 1700.0) if self.classic else (800.0, 1400.0)
        self.cands = find_places(G.read_heap(ctx), self.home, lo, hi)
        if self.cands and self.state == 'unknown':
            self.state = 'home'
        return self.cands

    def find_actor(self, ctx, keep_s):
        """The actor: by the pointer in the stage's code, else by its two place copies 0x7B0 apart. Taken only when its keep
        time is the room's and its state makes sense."""
        self.actor, self.how = None, None
        if self.ptr is None and not self.ptr_tried:
            self.ptr_tried = True
            self.ptr = find_pointer(G.read_heap(ctx))
        tries = []
        if self.ptr is not None:
            try:
                a = struct.unpack('<I', ctx.read(self.ptr, 4))[0]
            except Exception:  # noqa: BLE001
                a = 0
            if G.is_ram(a):
                tries.append((a + (CLASSIC_SHIFT if self.classic else 0), 'pointer'))
        for c in self.cands:
            if c + ACTOR['home'] - ACTOR['place'] in self.cands:
                tries.append((c - ACTOR['place'], 'copies'))
        for a, how in tries:
            f = self._fields(ctx, a)
            if f and f['state'] in (LYING, CARRIED, FALLING) and f['keep'] == keep_s * 20:
                self.actor, self.how = a, how
                return a
        return None

    def _fields(self, ctx, a):
        lo, hi = ACTOR_SPAN
        try:
            b = ctx.read(a + lo, hi - lo)
        except Exception:  # noqa: BLE001
            return None
        if len(b) < hi - lo:
            return None
        u = lambda k: struct.unpack_from('<I', b, ACTOR[k] - lo)[0]
        p = struct.unpack_from('<3f', b, ACTOR['place'] - lo)
        if not all(math.isfinite(v) for v in p):
            return None
        return dict(place=p, state=u('state'), carrier=u('carrier'), blocked=u('blocked'), on_goal=u('on_goal') != 0,
                    team=b[ACTOR['team'] - lo], placer=b[ACTOR['placer'] - lo], keep=u('keep'), left=u('left'),
                    saved=struct.unpack_from('<10I', b, ACTOR['saved'] - lo))

    def copies(self, ctx):
        """[(address, (x, y, z))] of the copies that hold a place on this stage; one read when they lie together."""
        if not self.cands:
            return []
        a0, a1 = min(self.cands), max(self.cands) + 12
        blob = None
        if a1 - a0 <= 0x2000:
            try:
                blob = ctx.read(a0, a1 - a0)
            except Exception:  # noqa: BLE001
                return []
        out = []
        for a in self.cands:
            try:
                p = struct.unpack('<3f', blob[a - a0:a - a0 + 12] if blob is not None else ctx.read(a, 12))
            except Exception:  # noqa: BLE001
                continue
            if all(math.isfinite(v) for v in p) and abs(p[1]) < 60000 and (abs(p[0]) > 1.0 or abs(p[2]) > 1.0) \
                    and self.box[0] < p[0] < self.box[1] and self.box[2] < p[2] < self.box[3]:
                out.append((a, p))
        return out

    def at_home(self, ctx):
        """Every copy at the script place (a round's start: the addresses are still good)."""
        c = self.copies(ctx)
        return bool(c) and len(c) == len(self.cands) and all(
            abs(p[0] - self.home[0]) < 60 and abs(p[2] - self.home[2]) < 60 for _, p in c)

    # ---------------------------------------------------------------- once a tick
    def update(self, ctx, snap=None):
        if not self.home:
            return self.pos
        if self.actor and self._by_actor(ctx, snap):
            return self.pos
        return self._by_copies(ctx, snap)

    def _ground(self, p):
        try:
            y = float(self.nav.ask('ground %d %d %d' % (p[0], p[1] + 200, p[2])))
        except (AttributeError, ValueError):
            return None
        return y if y > -1e29 else None

    def _under(self, p):
        """Where it lies, or while it still falls (dropped 1,600 over the floor) where it will lie, as a
        player sees at once: before, the place in the air was a doll's goal, and no way leads there."""
        if self.floor is not None:
            return self.floor
        if self.fall is None or d2(self.fall, p) > 200 or p[1] < self.fall[1] - 100:
            y = self._ground(p)
            self.fall = (p[0], y if y is not None else p[1], p[2])
        return self.fall[1]

    def _lie(self, p):
        """Its floor point once it lies still at p."""
        if self.raw is not None and d2(p, self.raw) < 25 and abs(p[1] - self.raw[1]) < 25:
            self.still += 1
        else:
            self.still, self.floor = 0, None
        self.raw = p
        if self.still >= 3 and self.floor is None:
            self.floor = self._ground(p)

    def _by_actor(self, ctx, snap):
        f = self._fields(ctx, self.actor)
        if f is None or f['state'] > WON or not (self.box[0] < f['place'][0] < self.box[1]
                                                 and self.box[2] < f['place'][2] < self.box[3]):
            self.stale += 1
            if self.stale >= 3:
                self.actor = None               # freed or not what it was: the copies, then a new search
            return False
        self.stale = 0
        p = f['place']
        self._lie(p)
        self.moved = d2(p, self.home) > 300.0
        self.blocked = f['blocked'] if f['blocked'] < 1000 else 0
        self.carrier_id, self.placed_on = None, None
        my = snap.my_id if snap is not None else 0xFF
        # MPO+ CAPTURE MISSION+: each player's own time left; the classic one: the carrier's
        self.saved = f['saved']
        self.left = f['left'] if self.rule == 3 or self.classic else (f['saved'][my] if my < 10 else None)
        if f['state'] == CARRIED:
            w = next((w for w in snap.works if w.addr == f['carrier']), None) if snap is not None else None
            self.state, self.fall = 'carried', None
            self.carrier_id = w.id if w is not None else None
            self.pos = w.feet if w is not None else (p[0], p[1] - 1500.0, p[2])
        elif f['state'] == WON:
            self.state = 'won'
        elif self.rule == 3 and f['on_goal']:
            t = min((0, 1), key=lambda i: d2(p, (self.goal_a, self.goal_b)[i]))
            self.state, self.placed_on, self.pos = 'placed', t, (self.goal_a, self.goal_b)[t]
        elif not self.moved:
            self.state, self.pos = 'home', self.home
        else:
            self.state = 'ground'
            self.pos = (p[0], self._under(p), p[2])
        return True

    def _by_copies(self, ctx, snap):
        """The copy farthest from the script place is where it is (all equal while it lies at home). It lies when the copy
        is still and low over the floor, stands on an X at the X's own height, else the player under it carries it."""
        if not self.cands:
            return self.pos
        cs = self.copies(ctx)
        if not cs:
            self.stale += 1
            if self.stale >= 3:             # the copies were freed: found again at the next round's start
                self.scanned, self.cands, self.actor = False, [], None
                self.reset()
            return self.pos
        self.stale = 0
        p = max((q for _, q in cs), key=lambda q: d2(q, self.home))
        self._lie(p)
        self.moved = d2(p, self.home) > 300.0
        self.placed_on = None
        if self.rule == 3:
            for t, g in ((0, self.goal_a), (1, self.goal_b)):
                if g is not None and d2(p, g) < 60 and abs(p[1] - g[1] - PLACED_Y) < 400:
                    self.state, self.carrier_id, self.placed_on, self.pos = 'placed', None, t, g
                    return self.pos
        who = self._nearest(snap, p)
        if self.still >= 3:
            low = self.floor is not None and p[1] - self.floor < 700
            if low and (who is None or p[1] - self.floor < 350):
                self.state, self.carrier_id, self.pos = 'ground', None, (p[0], self.floor, p[2])
                return self.pos
            if not self.moved:
                self.state, self.carrier_id, self.pos = 'home', None, self.home
                return self.pos
        elif not self.moved and self.state in ('home', 'unknown'):
            self.state, self.pos = 'home', self.home
            return self.pos
        if who is not None:
            self.state, self.carrier_id, self.lost, self.pos = 'carried', who[0], 0, who[1]
        else:
            # in the air after a death, or the carrier's copy a few ticks behind: kept for half a second
            self.lost += 1
            if self.state != 'carried' or self.lost > 10:
                self.state, self.carrier_id = 'ground', None
                self.pos = (p[0], self.floor if self.floor is not None else p[1] - 1000.0, p[2])
        return self.pos

    def _nearest(self, snap, p):
        """(id, feet) of the living player whose back it is on: within 700 across (1,200 for the one who had it), the
        copy between 300 and 2,600 over his feet."""
        if snap is None:
            return None
        best, bd = None, 700.0
        for w in snap.works:
            if w.dead or w.id == 0xFF:
                continue
            d = d2(w.pos, p) - (500.0 if w.id == self.carrier_id else 0.0)
            if d < bd and 300 < p[1] - w.feet[1] < 2600:
                best, bd = (w.id, w.feet), d
        return best

    def carrier(self, snap=None):
        return self.carrier_id if self.state == 'carried' else None

    def goal_for(self, team, me_pos, tried=()):
        """TCM: the X of the team's own colour (team 0 red = GOAL_A); CM+: the nearest area not in
        `tried`."""
        if self.rule == 3:
            return self.goal_a if team == 0 else self.goal_b
        g = [p for p in self.goals_cm if p not in tried] or self.goals_cm
        return min(g, key=lambda p: d2(p, me_pos)) if g else None


class Plan:
    """What the doll does about the Kerotan now. goal: where; stop: how near is there; onto: to the very spot;
    leash: (centre, radius) a fight keeps to; reach: how far an enemy may be to be fought first (None: any)."""
    __slots__ = ('role', 'goal', 'stop', 'onto', 'leash', 'reach', 'hold', 'look')

    def __init__(self, role, goal, stop=1500.0, onto=False, leash=None, reach=None, hold=False, look=None):
        self.role, self.goal, self.stop, self.onto = role, goal, stop, onto
        self.leash, self.reach, self.hold, self.look = leash, reach, hold, look


class CapturePlay:
    """The doll's part in a capture rule. b: the brain (its nav, perc, rng, event(), ticks); it reads and writes the
    brain's cap_state ('free', 'carry', 'ally', 'enemy', 'ours', 'theirs'), cap_goal, cap_role, cap_carrier."""

    def __init__(self, b):
        self.b = b
        self.kt = None
        self.view = KeroView(b)
        self.at = None                      # where the doll takes it to be (brain/keroview.py)
        self.nogo = None                    # (a goal no way leads to, until when it is left alone)
        self.plan = None
        self.stage = None
        self.new_round()

    def new_round(self):
        self.fresh = True                   # the copies still have to be checked for this round
        self.scan_t = -999
        self.placed_t = None                # tick of the last placement on an X
        self.area = None                    # CM+: the area it holds in
        self.no_count = set()               # CM+: areas where a stay did not count
        self.in_area_t = None
        self.count_t = -999                 # the last tick its hold counter went up
        self.c14 = None
        self.post = None                    # TCM: the defender's place
        self.icept = (-999, None)
        self.along = {}                     # places on somebody's way (_along)
        self.near_t = None
        self.away, self.missed = None, None         # _onto: where it was not taken from a place beside it
        self.keep_spot = None
        self.ran = False
        self.view.reset(self.kt.home if self.kt else None)

    # ---------------------------------------------------------------- every tick, dead or alive
    def track(self, ctx, snap):
        b = self.b
        if snap.rule not in (G.CM, G.TCM):
            if self.plan is not None or b.cap_state is not None:
                # the next map is another rule: who still counted as its carrier did not reload in a whole SHOOTING RANGE round (nw1)
                self.plan = b.cap_state = b.cap_goal = b.cap_role = b.cap_carrier = None
            return
        if not b.nav or not b.nav.dir:
            return
        kt = self.kt
        if kt is None or kt.rule != snap.rule or self.stage != snap.stage:
            kt = self.kt = b.ktrack = KerotanTracker(b.nav, snap.rule, classic=bool(snap.t and snap.t.classic))
            self.stage = snap.stage
            self.new_round()
        if not snap.room or snap.room.phase != 2:
            if self.ran:
                self.new_round()
                kt.reset()
            return
        if not b._clock_live(snap.room):
            return
        if not self.ran:
            self.ran, self.ran_t = True, b.ticks
        if self.fresh and b.ticks - self.ran_t >= 10 and b.ticks - self.scan_t >= 100:
            self._find(ctx, snap)
        was = (kt.state, kt.carrier_id, kt.placed_on)
        kt.update(ctx, snap)
        self.view.news(kt, b.ticks)
        if kt.actor is None and not kt.cands:
            self.fresh = True                   # lost: looked for again (at most every 5 s)
        if kt.state == 'placed' and (was[0] != 'placed' or was[2] != kt.placed_on):
            self.placed_t = b.ticks
        elif kt.state != 'placed':
            self.placed_t = None
        if (kt.state, kt.carrier_id, kt.placed_on) != was:
            b.event('kerotan', state=kt.state, carrier=kt.carrier_id, placed_on=kt.placed_on, was=was[0],
                    at=[int(v) for v in kt.pos] if kt.pos else None, raw=[int(v) for v in kt.raw] if kt.raw else None,
                    left=kt.left, blocked=kt.blocked, by='actor' if kt.actor else 'copies')
            b._shot_now = True
        ps = snap.psets.get(snap.my_id)
        if ps is not None:
            c = ps.round[14]
            if self.c14 is not None and c > self.c14:
                self.count_t = b.ticks
                if self.c14 == 0:
                    b.event('hold_counts', at=[int(v) for v in snap.me.pos] if snap.me else None, area=self.area)
            self.c14 = c

    def _find(self, ctx, snap):
        """At a round's start: the actor by its pointer; without it the last round's copies if they hold the Kerotan
        again, else a search of the heap for them."""
        b, kt = self.b, self.kt
        self.scan_t = b.ticks
        ok = kt.find_actor(ctx, self.keep(snap)) is not None
        if not ok:
            ok = bool(kt.cands) and kt.at_home(ctx)
            if not ok and kt.cands and b.ticks - self.ran_t < 400:
                ok = any(d2(p, kt.home) > 300 for _, p in kt.copies(ctx))     # somebody has it already
            if not ok:
                c = kt.scan(ctx)
                ok = bool(c)
                b.event('kerotan_scan', cands=[hex(a) for a in c],
                        home=[int(v) for v in kt.home] if kt.home else None)
            if ok:
                kt.find_actor(ctx, self.keep(snap))
        self.fresh = not ok
        if ok or b.ticks - self.ran_t < 100:
            b.event('capture_round', rule=snap.rule, keep=self.keep(snap), wins=self.wins_needed(snap), found=ok,
                    actor=hex(kt.actor) if kt.actor else None, how=kt.how, ptr=hex(kt.ptr) if kt.ptr else None)

    @staticmethod
    def keep(snap):
        """The keep time in seconds, a rule row on the host's screen (room +0x6F + rule)."""
        r = snap.room.rule_row(snap.rule) if snap.room is not None and hasattr(snap.room, 'rule_row') else None
        return r[2] if r is not None else KEEP_DEFAULT.get(snap.rule, 20)

    @staticmethod
    def wins_needed(snap):
        r = snap.room.rule_row(snap.rule) if snap.room is not None and hasattr(snap.room, 'rule_row') else None
        return r[1] if r is not None else None

    def keep_left(self, snap):
        """TCM: seconds until the placed Kerotan wins the round (the countdown on the screen), or None."""
        if self.placed_t is None:
            return None
        if self.kt.actor and self.kt.left is not None and self.kt.left <= 20 * max(1, self.keep(snap)):
            return self.kt.left / 20.0
        return max(0.0, self.keep(snap) - (self.b.ticks - self.placed_t) / 20.0)

    # ---------------------------------------------------------------- the decision
    def decide(self, snap, me):
        """Sets the plan and the brain's cap_* fields. The roles of a team come from what every member sees alike (the
        Kerotan and the teammates on the radar), so the dolls split the work without a word."""
        b, kt = self.b, self.kt
        if kt is None or kt.home is None or kt.state == 'won':
            self.plan = None
            b.cap_state = b.cap_goal = b.cap_role = b.cap_carrier = None
            return None
        self.at = self.view.update(snap, me, kt, b.level.skill(None))
        if self.at is None:
            self.at = kt.home
        if b.ticks % 40 == 0 and kt.pos is not None:
            # for the audit only: what the doll takes for its place beside where it is (A1: a probe)
            b.event('kero_known', at=[int(v) for v in self.at], how=self.view.how, err=int(self.view.err),
                    true=[int(v) for v in kt.pos], off=int(d2(self.at, kt.pos)), state=kt.state)
        team = snap.team_of(snap.my_id)
        car = kt.carrier(snap)
        if kt.state == 'placed':
            state = 'ours' if kt.placed_on == team else 'theirs'
        elif car is None:
            state = 'free' if kt.state != 'carried' else 'enemy'
        elif car == snap.my_id:
            state = 'carry'
        else:
            state = 'enemy' if snap.is_enemy(car) else 'ally'
        if state != 'ours':
            self.post = None
        if state != 'carry':
            self.in_area_t = self.keep_spot = None
        p = self._team(snap, me, state, team, car) if snap.rule in snap.team_rules else self._solo(snap, me, state)
        if (state, p.role) != (b.cap_state, b.cap_role):
            b.event('capture', state=state, role=p.role, goal=[int(v) for v in p.goal], carrier=car,
                    left=self.keep_left(snap), held=self.c14, known=self.view.how, err=int(self.view.err))
        b.cap_state, b.cap_goal, b.cap_role = state, p.goal, p.role
        b.cap_carrier = car if state == 'enemy' else None
        self.plan = p
        return p

    def _solo(self, snap, me, state):
        """CAPTURE MISSION+ and the classic CAPTURE MISSION: every one for himself."""
        kt, at = self.kt, self.at
        if state == 'carry':
            if not kt.goals_cm:
                spot = self._keep_place(snap, me)
                return Plan('keep', spot, stop=700.0, leash=(spot, 2500.0), hold=True)
            g = self._area(snap, me)
            if d2(me.pos, g) < (HOLD_R if self.b.cap_role != 'hold' else LEASH_R - 50):
                return Plan('hold', g, stop=LEASH_R, hold=True, leash=(g, LEASH_R))
            return Plan('bring', g, onto=True, reach=10000.0 if d2(me.pos, g) > LEASH_R else None, leash=(g, LEASH_R))
        if state == 'enemy':
            if not self.view.sure and not self.view.ring(snap):
                return Plan('search', at)           # no mark to follow and lost from sight: it hunts and roams
            return Plan('chase', at, stop=900.0, reach=OTHERS_R)
        if self.view.waits:
            return Plan('wait', at, stop=2500.0, look=at)
        return Plan('take', at, onto=True, reach=self._grab_reach(me) or OTHERS_R)

    def blocked(self):
        """Dropped less than 3 s ago: nobody can take it yet."""
        v = self.view
        return v.state == 'free' and v.last_carried is not None and self.b.ticks - v.last_carried < BLOCKED

    def _grab_reach(self, me):
        """A free Kerotan within 6 m: taken first, only an enemy nearer than 4 m is fought before; not while it is still
        blocked after a drop."""
        return 4000.0 if d2(me.pos, self.at) < 6000 and not self.blocked() else None

    def _area(self, snap, me):
        """CM+: the area with the shortest way, away from the enemies it knows of; kept while it counts. One that does not
        count in 5 s on its very place is left for the next."""
        b, kt = self.b, self.kt
        if self.area is not None and d2(me.pos, self.area) < HOLD_R:
            self.in_area_t = b.ticks if self.in_area_t is None else self.in_area_t
            if b.ticks - max(self.in_area_t, self.count_t) > 100:
                b.event('area_not_counting', at=[int(v) for v in self.area], me=[int(v) for v in me.pos])
                self.no_count.add(self.area)
                self.area, self.in_area_t = None, None
        else:
            self.in_area_t = None
        if self.area is None:
            left = [g for g in kt.goals_cm if g not in self.no_count] or kt.goals_cm
            foes = [c.pos for c in b.perc.known(b.ticks) if not c.dead and b.ticks - c.tick < 100] if b.perc else []
            best = None
            for g in sorted(left, key=lambda q: d2(q, me.pos))[:6]:
                w, length = b.nav.path(me.feet, g)
                if not w:
                    continue
                cost = length + sum(6000.0 for f in foes if d2(f, g) < 8000)
                if best is None or cost < best[0]:
                    best = (cost, g)
            self.area = best[1] if best else min(left, key=lambda q: d2(q, me.pos))
            b.event('capture_area', at=[int(v) for v in self.area], way=int(best[0]) if best else None,
                    tried=len(self.no_count))
        return self.area

    def _keep_place(self, snap, me):
        """Classic CAPTURE MISSION (the script has no goal area): it keeps the Kerotan at a cover place 6 to 30 m away, far
        from the enemies it knows of; another one when it was hit there or an enemy known comes within 8 m."""
        b = self.b
        foes = [c.pos for c in b.perc.known(b.ticks) if not c.dead and b.ticks - c.tick < 200] if b.perc else []
        k = self.keep_spot
        there = k is not None and d2(me.pos, k) < 900
        if k is not None and not (there and b.ticks - b.hit_tick < 3) \
                and not (there and b.fight is None and any(d2(f, k) < 8000 for f in foes)):
            return k
        cov = [tuple(c[:3]) for c in (getattr(b.nav, 'cover', None) or [])]
        cov = [c for c in cov if 6000 < d2(c, me.pos) < 30000 and (k is None or d2(c, k) > 5000)]
        b.rng.shuffle(cov)
        best = None
        for c in cov[:8]:
            w, length = b.nav.path(me.feet, c)
            if not w:
                continue
            s = min([d2(f, c) for f in foes] or [20000.0]) - 0.4 * length
            if best is None or s > best[0]:
                best = (s, c)
        self.keep_spot = best[1] if best else tuple(me.feet)
        b.event('keep_place', at=[int(v) for v in self.keep_spot], foes=len(foes))
        return self.keep_spot

    def _rank(self, snap, me, at, skip=None):
        """This doll's place in its team by the distance to `at` (0 = the nearest; ids break ties), and the team's size.
        Teammates' places are the team radar's."""
        mine = dict(self.b.perc.allies) if self.b.perc else {}
        mine[snap.my_id] = me.pos
        mine.pop(skip, None)
        o = sorted(mine, key=lambda i: (round(d2(mine[i], at) / 500.0), i))
        return (o.index(snap.my_id) if snap.my_id in o else 0), len(o)

    def _turn(self, snap):
        """This doll's number in its team by the players' ids: the same wherever they run. bc2: by the distance, two
        defenders 3 to 6 m off the X changed numbers, so posts, as they went, and ran to and fro."""
        ids = set(self.b.perc.allies) if self.b.perc else set()
        return sorted(ids | {snap.my_id}).index(snap.my_id)

    def _ahead(self, snap, team):
        """Rounds won against the other team's best member (the score table)."""
        w = {0: 0, 1: 0}
        for p in snap.psets.values():
            if p.name and p.team in w:
                w[p.team] = max(w[p.team], p.total[21])
        return w[team] - w[1 - team] if team in (0, 1) else 0

    def _team(self, snap, me, state, team, car):
        b, kt, at = self.b, self.kt, self.at
        own, his = (kt.goal_a, kt.goal_b) if team == 0 else (kt.goal_b, kt.goal_a)
        if own is None or his is None:
            return self._solo(snap, me, state)
        if state == 'carry':
            # its own X, whatever happens; it leaves the hands by itself within 2.3 m of it
            return Plan('bring', own, onto=True, reach=10000.0 if d2(me.pos, own) > 6000 else 4000.0)
        if state == 'ours':
            return Plan('defend', self._post(own, self._turn(snap)), stop=700.0, hold=True, leash=(own, DEFEND_R), look=own)
        if state == 'theirs':
            left, eta = self.keep_left(snap) or 0.0, d2(me.pos, his) / RUN
            return Plan('retake', his, onto=True, reach=6000.0 if left - eta < 5 else 15000.0)
        if state == 'ally':
            rank, _ = self._rank(snap, me, at, skip=car)
            if rank == 1 and d2(at, own) > 8000:
                return Plan('clear goal', self._post(own, 0), stop=1500.0, look=own)       # ahead to the X
            return Plan('escort', self._along('escort', at, own, 4000.0), stop=1500.0)
        if state == 'enemy':
            rank, n = self._rank(snap, me, at)
            if n > 1 and rank == n - 1 and d2(me.pos, his) < d2(at, his) + 8000:
                return Plan('guard', self._post(his, 0), stop=900.0, look=his)
            return Plan('chase', self._intercept(me, his), stop=600.0)
        # free: the nearest takes it, the next covers him a few steps off, the others stand between it and the enemy's X;
        # ahead on rounds with the clock nearly out only one goes for it; at 0:00 everybody does
        if self.view.waits:
            return Plan('wait', at, stop=2500.0, look=at)
        rank, n = self._rank(snap, me, at)
        late = snap.room is not None and 0 < snap.room.secs_left < 40
        if b.overtime_t is not None or n <= 1 or rank == 0 or (rank == 1 and not (late and self._ahead(snap, team) > 0)):
            if rank > 0 and b.overtime_t is None and d2(me.pos, at) < 5000 \
                    and any(d2(p, at) < 2500 for p in b.perc.allies.values()):
                return Plan('cover', at, stop=3500.0)
            return Plan('take', at, onto=True, reach=self._grab_reach(me))
        return Plan('between', self._along('between', at, his, 0.35), stop=1500.0, look=at)

    def _along(self, what, a, z, far):
        """The place `far` units (under 1: that share) along the way from a to z; worked out again every second."""
        t, key, p = self.along.get(what, (-999, None, None))
        if p is not None and self.b.ticks - t < 20 and key == z:
            return p
        w, length = self.b.nav.path(a, z)
        left = far * length if far < 1 else far
        p = a if w else self.view._spot(a) or self.view._floor(a)           # (he stands on a crate: beside it)
        for q, r in zip(w or [], (w or [])[1:]):
            d = d2(q.p, r.p)
            if d >= left:
                f = left / d if d > 1 else 0.0
                p = tuple(q.p[i] + (r.p[i] - q.p[i]) * f for i in range(3))
                break
            left -= d
            p = tuple(r.p)
        self.along[what] = (self.b.ticks, z, p)
        return p

    def _on_mesh(self, p):
        try:
            q = self.b.nav.near(p)[0]
        except Exception:  # noqa: BLE001
            return None
        return q if q is not None and d2(q, p) < 2500 else None

    def _intercept(self, me, his):
        """After the enemy carrier: the first point of his way to his X that the doll reaches before him, else his X (it
        will be placed there); looked at once a second."""
        b, at = self.b, self.at
        if d2(me.pos, at) < 7000:
            return at
        t, g = self.icept
        if b.ticks - t < 20 and g is not None:
            return g
        w, _ = b.nav.path(at, his)
        g = his if w else at
        if w:
            run, last = 0.0, w[0].p
            for q in w[1:]:
                run += d2(q.p, last)
                last = q.p
                mine, ml = b.nav.path(me.feet, q.p)
                if mine and ml < run - 1000:
                    g = q.p
                    break
        self.icept = (b.ticks, g)
        return g

    def _post(self, x, rank):
        """A place to guard the X from: on the mesh 3 to 6 m off it with a clear line to it, one for each defender."""
        if self.post is not None and self.post[0] == (x, rank):
            return self.post[1]
        b = self.b
        spots = []
        for r in (4500.0, 3000.0, 6000.0):
            for k in range(8):
                a = 2 * math.pi * k / 8
                q = self._on_mesh((x[0] + r * math.sin(a), x[1], x[2] + r * math.cos(a)))
                if q is None or abs(q[1] - x[1]) > 1500 or not 2000 < d2(q, x) < 7500 \
                        or any(d2(q, s) < 1500 for s in spots) or not b.nav.path(x, q)[0]:
                    continue                # (the last: c2c had a post on a strip behind n17's X, no way to it)
                if b.nav.clear((q[0], q[1] + 1300, q[2]), (x[0], x[1] + 1300, x[2]), N.LINE_FIRE):
                    spots.append(q)
            if len(spots) >= 4:
                break
        spot = spots[(rank * 3) % len(spots)] if spots else x
        self.post = ((x, rank), spot)
        return spot

    # ---------------------------------------------------------------- fights and steps
    def targets(self, me, vis):
        """The seen enemies worth fighting now: carrying or fetching it, only those in reach, who has it and who shoots at him; else all of them."""
        p = self.plan
        if p is None or p.reach is None:
            return vis
        b = self.b
        shot_at = p.role in ('chase', 'take') and b.hit_tick >= 0 and b.ticks - b.hit_tick < 60 and p.reach >= OTHERS_R
        return [c for c in vis if shot_at or math.dist(me.pos, c.pos) < p.reach or p.role == 'chase' and c.id == b.cap_carrier]

    def leashed(self, snap, me, r):
        """A fight (r = its buttons and stick) that must not leave the area it holds or the X it defends: outside the
        circle the stick leads back to the middle, the buttons stay (it shoots on the way). Not in first person."""
        p = self.plan
        if p is None or p.leash is None or me.fpv or me.stance != 'stand' or 'rtrigger' in r[0] or 'cross' in r[0]:
            return r
        c, rad = p.leash
        fwd = snap.cam_forward()
        d = d2(me.pos, c)
        if d <= rad or not fwd or d > rad + 12000:
            return r
        st = self.b.stick.stick_for(((c[0] - me.pos[0]) / d, (c[2] - me.pos[2]) / d), fwd)
        self.b._remember_stick(st)
        return r[0], st

    def _no_way(self, snap, me, goal):
        """Three times no way to this goal, but ways to others: the goal is wrong, not his place (c2c: from the X towards a guard
        post nobody can reach and back for 50 s, taken for a man on an island of the mesh). Left alone for 10 s."""
        b = self.b
        if self.nogo is not None and b.ticks < self.nogo[1] and d2(self.nogo[0], goal) < 1000:
            return True
        if b.nopath_n < 3:
            return False
        for _ in range(4):
            g = b.nav.random_goal(snap.rule, b.rng, far_from=me.pos)
            if g is not None and b.nav.path(me.feet, g)[0]:
                b.event('capture_no_way', goal=[int(v) for v in goal], role=self.plan.role)
                self.nogo, b.nopath_n = (goal, b.ticks + 200), 0
                b._set_goal(g, 'roam (no path)')
                return True
        return False                            # an island: the brain's own rule walks him off it

    def step(self, snap, me, sk):
        """The move for the plan, or None (nothing to do here: the brain goes on with its other business)."""
        b, p = self.b, self.plan
        if p is None or p.goal is None:
            return None
        b.mode = 'capture'
        d = d2(me.pos, p.goal)
        level = abs(me.feet[1] - p.goal[1]) < 800
        if p.role == 'search':
            return None
        if p.role in ('take', 'chase') and d < 1400 and not self.view.sure and self.view.obs:
            # where it took it to be, and not there: on along the mark's direction (its next guess follows)
            a = self.view.obs[-1][1]
            return b._move_dir(snap, me, (math.sin(a), math.cos(a)), set())
        if p.onto and level and d < 1400:
            return self._onto(snap, me, p, d)
        self.near_t = None
        if level and d < p.stop and not p.onto:       # (onto it: between 1,400 and 1,500 he stood for 2.5 s before one that lay free)
            return self._watch(snap, me, p)
        if level and d < 1400:
            # the path follower takes 1,200 for there: the last steps straight
            return b._move_dir(snap, me, (p.goal[0] - me.pos[0], p.goal[2] - me.pos[2]), set())
        if self._no_way(snap, me, p.goal):
            return None                         # its other business for 10 s, then again
        if b.goal_why != 'capture' or d2(b.goal or p.goal, p.goal) > 1500:
            b._set_goal(p.goal, 'capture')
        return b._move_to_goal(snap, me, sk, 'capture')

    def _onto(self, snap, me, p, d):
        """To the very spot. It is taken (or placed) by itself; near it 3 s, free to take, and nothing (a wall between?):
        one line in the log and a step to another side."""
        b, kt = self.b, self.kt
        if self.away is not None and b.ticks < self.away[1]:
            return b._move_dir(snap, me, self.away[0], set())
        if self.blocked() and p.role == 'take':
            self.near_t = None
            return self._watch(snap, me, p) if d < 1000 else \
                b._move_dir(snap, me, (p.goal[0] - me.pos[0], p.goal[2] - me.pos[2]), set())
        self.near_t = b.ticks if self.near_t is None else self.near_t
        if b.ticks - self.near_t > TAKE_WAIT:
            self.near_t = b.ticks
            b.event('not_taken' if p.role in ('take', 'retake') else 'not_placed', at=[int(v) for v in p.goal],
                    me=[int(v) for v in me.pos], raw=[int(v) for v in kt.raw] if kt.raw else None)
            self.missed = p.goal
            a = b.rng.uniform(0, 2 * math.pi)
            self.away = ((math.sin(a), math.cos(a)), b.ticks + 6)
        # (he answers the stick 5 ticks late and covers 195 a tick: 800 to 1,000 more after it is let go. Pushed to 250 he went
        # over the edge 1.2 m behind the Kerotan's home there, 22 of 32 deaths in one round ended in the void. It is taken within 1,500 in space, 1,270 on
        # the ground; nearer only where that was not enough)
        near = 450.0 if self.missed is not None and d2(self.missed, p.goal) < 1000 else 1150.0 if p.role in ('take', 'retake') else 900.0
        if d > near:
            return b._move_dir(snap, me, (p.goal[0] - me.pos[0], p.goal[2] - me.pos[2]), set())
        return set(), (0.0, 0.0)

    def _watch(self, snap, me, p):
        """There: still, turning now and then (a two-tick push turns the body and the camera) to where they come from: away
        from what it guards, one side after the other."""
        b = self.b
        if b.ticks % 50 < 2:
            c = p.look or p.goal
            n = (b.ticks // 50) % 4
            if p.role == 'hold' and d2(me.pos, c) > 250:
                a = math.atan2(c[0] - me.pos[0], c[2] - me.pos[2])      # in an area: the turns go over its middle
            elif d2(me.pos, c) > 1500:
                a = math.atan2(me.pos[0] - c[0], me.pos[2] - c[2]) + (0.0, 1.2, -1.2, 3.1)[n]
            else:
                a = math.pi / 2 * n
            return b._move_dir(snap, me, (math.sin(a), math.cos(a)), set())
        return set(), (0.0, 0.0)
