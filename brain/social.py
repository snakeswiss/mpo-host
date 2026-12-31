# SPDX-License-Identifier: GPL-2.0-or-later
"""Messages, radio and social acts.

What the doll reads is what a player's screen shows: the message system actor's 8 slots (12-byte records: type,
sender, target, life, poster, list, code), the presets everyone sees, the radio calls of its own team (the game keeps
only those), the kill feed. What it sends goes through a player's inputs only: the pause menu's SHORT MESSAGES, the
command bar (hold SELECT) for the radio's d-pad, SQUARE for a motion, R for the salute, CROSS taps for the T-bag. The
game's own record of the doll's line, read back, tells whether it went out. No text is matched: codes only (the
phrases are game text and stay out of the repo).

Units: game units are millimetres (the sight table: 16,000 = 16 m)."""
import math
import struct

from . import game as G
from .barlists import BarLists
from .chatter import Chatter, table_section
from .geometry import dist2d
from .gestures import SALUTE_DOWN, SALUTE_HELD, SALUTE_UP, Gestures  # noqa: F401
from .lietest import LieTest

# radio codes: code = 4 x category + phrase; category UP 1, RIGHT 2, DOWN 3, LEFT 4; phrase UP 0,
# RIGHT 1, DOWN 2, LEFT 3
DPAD = ('up', 'right', 'down', 'left')
R_GO, R_ENEMY, R_COVER, R_HOLD = 4, 5, 6, 7
R_ROGER, R_FOLLOW, R_NEGATIVE, R_CLEAR = 8, 9, 10, 11
R_DEFEND, R_TOGETHER, R_FALLBACK, R_HIDE = 12, 13, 14, 15
R_OOPS, R_NOTBAD, R_LUCK, R_COUNTING = 16, 17, 18, 19
ORDERS = {R_GO: 'go', R_FOLLOW: 'follow', R_HOLD: 'hold', R_DEFEND: 'defend', R_TOGETHER: 'together',
          R_FALLBACK: 'fall back'}

# presets: GREETINGS codes 0x0E HELLO, 0x0F NICE TO MEET YOU, 0x10 LONG TIME NO SEE, 0x11
# GREETINGS!, 0x14 GOOD GAME, 0x15 SEEYA: a greeting heard -> the same kind back
GREET_ANSWER = {0x0E: 0x0E, 0x0F: 0x0F, 0x10: 0x0E, 0x11: 0x11, 0x14: 0x14, 0x15: 0x15}
HELLO = 0x0E

# kill feed (list 2, code = type)
K_JOINED, K_LEFT, K_KILLED, K_KILLED_HS = 0x01, 0x02, 0x03, 0x04

# motions, table order
M_BOW, M_WAVE, M_PROVOKE, M_VICTORY, M_DEFEAT, M_RIGHTON = 0, 1, 2, 3, 4, 5
MOTION_ACT0 = 0xC5         # work +0x60 while motion i plays: 0xC5 + i (BOW 0xC5 .. PROVOKE 0xC7 .. HERO5 0xD4), about
                           # 5 s, not held; PROVOKE 0xC7 seen in m14
TAUNTS = (M_PROVOKE, M_VICTORY, M_BOW)
# the victim's death camera: his own falling body 3 to 5 s of game time, then the killer from behind until
# his respawn (the game's own delay: 196 to 204 ticks after the death in m14 / m15, about 10 s; MPO EU about 9 s): a
# taunt or a T-bag is on his screen from 4 s after the kill line (ticks follow the game's clock) until his work lives
# again, which is watched, never timed
CAM_FROM, CAM_MAX = 80, 600
CROUCHED = 0x3             # crouched, or on the way between crouched and standing (0.3 s): the hips alone read it as standing
BODY_NEAR = 5000           # a body this near is on the doll's screen (it stands over it: the T-bag)

U32 = struct.Struct('<I')


def _lerp(lv, a, b, lo=1.0, hi=10.0):
    t = max(0.0, min(1.0, (lv - lo) / (hi - lo)))
    return a + (b - a) * t


class Board:
    """The message system actor's slots: actor = (u32 at the handle) << 4, valid when its +0x18
    holds that u32; 8 slots of 0x12F0 bytes, the record at +0. A slot is new when its record changed or its life
    (100 at posting, -1 per update) went up."""

    def __init__(self, msg):
        self.m = msg
        self.prev = {}
        self.primed = False
        self.ok = None

    def actor(self, ctx):
        h = U32.unpack(ctx.read(self.m['handle'], 4))[0]
        if not h:
            return None
        a = (h << 4) & 0xFFFFFFFF
        if not G.is_ram(a):
            return None
        chk = U32.unpack(ctx.read(a + 0x18, 4))[0]
        return a if chk in (h, self.m['handle']) else None

    def read(self, ctx):
        """[(slot, record dict)] of the used slots, or None when the actor is not there."""
        try:
            a = self.actor(ctx)
            if a is None:
                self.ok = False
                return None
            out = []
            for i in range(self.m['count']):
                b = ctx.read(a + self.m['slots'] + i * self.m['stride'], 12)
                if len(b) < 12 or b[0] == 0:
                    continue
                out.append((i, dict(type=b[0], sender=b[1], target=b[2], life=b[3], poster=b[4], list=b[6],
                                    code=b[7])))
            self.ok = True
            return out
        except Exception:  # noqa: BLE001 (a read across a stage change)
            self.ok = False
            return None

    def new(self, ctx):
        """The records posted since the last call (the first call only learns what is there)."""
        recs = self.read(ctx)
        if recs is None:
            return []
        fresh = []
        cur = {}
        for i, r in recs:
            key = (r['type'], r['sender'], r['target'], r['list'], r['code'], r['poster'])
            cur[i] = (key, r['life'])
            p = self.prev.get(i)
            if p is None or p[0] != key or r['life'] > p[1]:
                fresh.append(r)
        self.prev = cur
        if not self.primed:
            self.primed = True
            return []
        return fresh


class Social:
    """The doll's messages and social acts. The brain calls tick() every play tick (alive or dead), want() when it
    is free to act (no fight, no menu procedure, the round running), step() while a procedure owns the pad, and
    order_goal() before it roams or hunts."""

    def __init__(self, brain):
        self.b = brain
        self.board = None
        self.bar = BarLists(brain)       # the command bar's MOTION list and radio calls, by state (MPO+)
        self.proc = None
        self.queue = []                  # pending acts: dict(kind, due, until, why, ...)
        self.deaths_row = {}             # enemy id -> deaths to him in a row (not avenged since)
        self.death_kinds = {}            # enemy id -> the causes of those deaths
        self.body_row = (None, 0)        # (who, how often): the same player killed it, never by a headshot, in a row
        self.last_killer = None
        self.zero_at = {}                # enemy id -> tick of the last "0" for him
        self.zero_n = 0
        self.greeted = set()             # player ids answered (once a match)
        self.said = {}                   # radio / preset code -> tick its side (or anybody, presets) last said it
        self.own_call_t = -10 ** 6
        self.tbag_at = {}
        self.tbag_n = 0
        self.taunt_t = -10 ** 6
        self.victims = {}                # enemy id -> (tick of the doll's kill line, where he fell), until he is back
        self.downed_t = -10 ** 6         # last tick it lay knocked down (a rocket's blast: the RPG-7 then SAA combo)
        self.downed_by = ()              # who stood within 2 m of it when it went down: that was a throw, a blow or a knife, no rocket
        self.waved = set()               # players waved at (CHAT ROOM)
        self.order = None                # dict(kind, who, until)
        self.fights = {}                 # enemy id -> (first tick of the fight, shots)
        self.disabled = False
        self.test = False                # --test-social: each way of sending once, when safe
        self.test_planned = False
        # BRAIN (COVERAGE 4.2 item 11): more presets, typed chat, the motions each save offers, the pause menu now
        # and then, all by the doll's taste (brain/chatter.py, brain/taste.py)
        self.chat = Chatter(self)
        self._acts = None
        self.gest = Gestures(self)       # the salute, the pose at a round's end
        self.lie = LieTest(brain)        # test only

    # ---- helpers ----------------------------------------------------------------------------------------------
    def lv(self):
        return self.b.level.now()

    def ev(self, kind, **kw):
        self.b.event(kind, **kw)

    def _team_rule(self, snap):
        return snap.rule in snap.team_rules

    def _allies(self, snap):
        """Teammates in play (a player sees them on the radar and by their name tags in team rules)."""
        if not self._team_rule(snap):
            return []
        return [w for w in snap.works if w.id not in (snap.my_id, 0xFF) and not snap.is_enemy(w.id)
                and snap.psets.get(w.id) is not None]

    def _name(self, snap, pid):
        p = snap.psets.get(pid)
        return p.name if p else ''

    def _real(self, snap, pid):
        n = self._name(snap, pid)
        return bool(n) and self.b._is_real(n)

    def _lowest_doll(self, snap, but=None):
        """The doll with the lowest player id answers for all (no chorus, no coordination: every doll reads the
        same player sets); `but`: the one who spoke, a playing host bot too, does not answer himself."""
        dolls = [p.id for p in snap.psets.values() if p.name and not self.b._is_real(p.name) and p.team != 0xFF
                 and p.id != but]
        return not dolls or min(dolls) == snap.my_id

    def _near_rank(self, snap, pos):
        """0 for the doll nearest to pos among the dolls of its side, 1 for the next..."""
        me = snap.me
        d0 = math.dist(me.pos, pos)
        n = 0
        for w in self._allies(snap):
            if not self._real(snap, w.id) and math.dist(w.pos, pos) < d0:
                n += 1
        return n

    def _schedule(self, kind, delay, life=1200, **kw):
        t = self.b.ticks
        self.queue.append(dict(kind=kind, due=t + int(delay), until=t + int(delay) + life, **kw))

    def _delay(self, lo1, hi1, lo10, hi10):
        lv = self.lv()
        lo, hi = _lerp(lv, lo1, lo10), _lerp(lv, hi1, hi10)
        return int(20 * self.b.rng.uniform(lo, hi))

    # ---- reading -------------------------------------------------------------------------------------------------
    def tick(self, ctx, snap):
        if self.disabled:
            return
        t = self.b.layout.t
        if self.board is None and t.msg:
            self.board = Board(t.msg)
        self.chat.tick(ctx, snap)
        if self.b.fight is not None:
            f = self.b.fight
            self.fights[f.target.id] = (self.fights.get(f.target.id, (f.t0, 0))[0], f.shots)
        for vid, (kt, body) in list(self.victims.items()):
            # back as the doll can tell (A1, H11): it sees him alive, or his body is gone from where it stands
            c = self.b.perc.contacts.get(vid) if self.b.perc else None
            w = next((x for x in snap.works if x.id == vid), None)
            seen = c is not None and c.seen and not c.dead
            gone = body is not None and snap.me is not None and math.dist(snap.me.pos, body) < BODY_NEAR and \
                (w is None or math.dist(w.pos, body) > 2000)
            back = self.b.ticks - kt > 10 and (seen or gone)
            if back or self.b.ticks - kt > CAM_MAX:
                # his death camera is over: what waited for it is dropped, what runs on him stops
                del self.victims[vid]
                self.ev('victim_respawn', victim=vid, ticks=self.b.ticks - kt, seen=back)
                self.queue = [q for q in self.queue if q.get('victim') != vid]
                if self.proc is not None and self.proc.get('q', {}).get('victim') == vid \
                        and self.proc['kind'] == 'tbag':
                    self.abort('victim %d respawned' % vid)
        me = snap.me
        if me is not None and snap.in_match and self._team_rule(snap):
            self.gest.tick(snap, me)                 # teammates who salute, looked at every tick
        if me is not None and snap.in_match:
            if me.down:
                if self.b.ticks - self.downed_t > 5:
                    self.downed_by = {w.id for w in snap.works if w.id != snap.my_id and dist2d(w.pos, me.pos) < 2000}
                self.downed_t = self.b.ticks
        if self.board is None or self.b.ticks % 5:
            return
        for r in self.board.new(ctx):
            self._heard(snap, r)

    def _heard(self, snap, r):
        me_id = snap.my_id
        lst, code, frm, to = r['list'], r['code'], r['sender'], r['target']
        kind = {0: 'radio', 1: 'preset', 2: 'system'}.get(lst, 'list %d' % lst)
        if lst in (0, 1) and frm == me_id:
            if self.proc and self.proc.get('verify') == (lst, code):
                self.proc['verified'] = True
            return
        self.ev('message_heard', list=kind, code=code, sender=frm, target=to, sender_real=self._real(snap, frm))
        self.chat.heard(snap, r)
        lv = self.lv()
        if lst == 2 and code in (K_KILLED, K_KILLED_HS):
            self._kill_line(snap, frm, to, code == K_KILLED_HS)
        elif lst == 2 and code == K_JOINED and frm != me_id and self._real(snap, frm) and self._lowest_doll(snap):
            if frm not in self.greeted and self.b.rng.random() < 0.5:
                self.greeted.add(frm)
                self._schedule('preset', self._delay(3, 6, 2, 4), code=HELLO, why='greet %d (joined)' % frm)
        elif lst == 1:
            self.said[('preset', code)] = self.b.ticks
            if code in GREET_ANSWER and frm not in self.greeted and self._real(snap, frm) and self._lowest_doll(snap):
                self.greeted.add(frm)
                self._schedule('preset', self._delay(2, 5, 2, 5), code=GREET_ANSWER[code],
                               why='answer %d\'s greeting 0x%X' % (frm, code))
        elif lst == 0:
            self.said[('radio', code)] = self.b.ticks
            if code in ORDERS and self._team_rule(snap) and not snap.is_enemy(frm):
                caller = next((w for w in snap.works if w.id == frm), None)
                if caller is None or snap.me is None:
                    return
                rank = self._near_rank(snap, caller.pos)
                if rank >= 2:
                    return                                   # only the two dolls nearest the caller answer
                d = math.dist(snap.me.pos, caller.pos)
                busy = self.b.fight is not None or getattr(self.b, 'cap_state', None) == 'carry'
                obey = not busy and d < 60000 and self.b.rng.random() < _lerp(lv, 0.55, 1.0)
                if self.b.rng.random() < _lerp(lv, 0.35, 0.97):
                    self._schedule('radio', self._delay(1.3, 2.7, 0.3, 0.7) + 20 * rank, life=200,
                                   code=R_ROGER if obey else R_NEGATIVE,
                                   why='answer %d: %s%s' % (frm, ORDERS[code], '' if obey else
                                                            (' (busy)' if busy else ' (far)' if d >= 60000 else '')))
                if obey:
                    self._obey(ORDERS[code], frm)

    def _kill_line(self, snap, killer, victim, headshot):
        me_id = snap.my_id
        lv = self.lv()
        self.chat.kill_line(snap, killer, victim, headshot)
        cocky = self.chat.taste.cocky if self.chat.taste else 1.0
        if victim == me_id and killer != me_id:
            # how it died, from its own screen: the kill feed's headshot, or a knock-down these 6 s (the RPG-7 then SAA
            # combo), else a body kill
            down = self.b.ticks - self.downed_t < 120
            cause = 'headshot' if headshot else 'other' if not down else 'close combat' if killer in self.downed_by else 'rpg combo'
            # the auto-lock sign (Snake, A24): the same player again and again, never by a headshot; another killer or
            # his headshot starts the count again
            who, n = self.body_row
            self.body_row = (None, 0) if headshot else (killer, n + 1 if who == killer else 1)
            self.ev('killed_by', enemy=killer, cause=cause, body_row=self.body_row[1])
            self.last_killer = killer
            # the "0" (A15.3, A24): that sign, or too many deaths in a row by the combo or headshots, counted until the
            # doll kills him; never at levels 1 to 3. How many is our choice: in 955 deaths of 116 logs (bots, 21/12)
            # the same killer took it twice in a row without a headshot 23 times, 3 times 5 times, 4 times never
            combo = cause in ('headshot', 'rpg combo')
            if combo:
                self.deaths_row[killer] = self.deaths_row.get(killer, 0) + 1
                self.death_kinds.setdefault(killer, []).append(cause)
            need = None if lv < 3.5 else (4 if lv < 6.5 else 3)
            body = self.body_row[1]
            n = max(self.deaths_row.get(killer, 0) if combo else 0, body)
            if need and n >= need and self.zero_n < 2 and self.b.ticks - self.zero_at.get(killer, -10 ** 6) > 6000 \
                    and self.b.layout.t.zero_code is not None and snap.is_enemy(killer):
                self.zero_at[killer] = self.b.ticks
                self.zero_n += 1
                kinds = self.death_kinds.get(killer, [])[-n:]
                why = '%d without a headshot' % body if body >= need else \
                    ', '.join('%d %s' % (kinds.count(k), k) for k in sorted(set(kinds)))
                self._schedule('preset', 0, life=1800, code=self.b.layout.t.zero_code, why='zero for %d' % killer,
                               zero=dict(enemy=killer, count=n, cause=why))
        elif killer == me_id and victim != me_id:
            c = self.b.perc.contacts.get(victim) if self.b.perc else None
            self.victims[victim] = (self.b.ticks, tuple(c.pos) if c is not None and c.pos is not None else None)
            avenged = victim == self.last_killer
            self.deaths_row[victim] = 0
            self.death_kinds[victim] = []
            if avenged:
                self.last_killer = None
            t0, shots = self.fights.pop(victim, (self.b.ticks, 0))
            long_fight = self.b.ticks - t0 > 200 or shots >= 15
            c = self.b.perc.contacts.get(victim) if self.b.perc else None
            body = c.pos if c is not None and c.pos is not None else None
            test = self.test
            if lv >= 2.5 and body is not None and self.tbag_n < (3 if not test else 6) \
                    and self.b.ticks - self.tbag_at.get(victim, -10 ** 6) > (3600 if not test else 600) \
                    and (avenged or long_fight or test) \
                    and (test or self.b.rng.random() < cocky * (_lerp(lv, 0.5, 0.9, 3, 10) if avenged else 0.3)):
                # walked to at once, the taps once his camera is on the doll (CAM_FROM after the kill) until he respawns
                self._schedule('tbag', 0, life=CAM_MAX, victim=victim, body=tuple(body), kill_t=self.b.ticks,
                               why='avenged' if avenged else 'long fight' if long_fight else 'test')
            elif lv >= 2.5 and self.b.ticks - self.taunt_t > (1200 if not test else 300) and self.b.layout.t.motions \
                    and (test or self.b.rng.random() < cocky * _lerp(lv, 0.3, 0.5, 3, 10)):
                self._schedule('motion', CAM_FROM, life=CAM_MAX, motion=self.chat.pool('taunt'), victim=victim,
                               why='taunt %d' % victim)
        elif self._team_rule(snap) and killer != me_id and not snap.is_enemy(killer) and snap.is_enemy(victim):
            # an ally's kill: "Not bad!" now and then
            if self.b.ticks - self.own_call_t > 160 and self.b.rng.random() < _lerp(lv, 0.15, 0.5) \
                    and self.b.layout.t.radio and self.b.ticks - self.said.get(('radio', R_NOTBAD), -10 ** 6) > 200:
                self._schedule('radio', self._delay(1.0, 2.0, 0.4, 1.0), life=200, code=R_NOTBAD,
                               why='ally %d killed %d' % (killer, victim))

    def end_of_round(self):
        """A16.2 at the round's end: a pose 1 s after it (the round-win counters come at the end), 60 to 90 % of the time by level; the
        round is over, so no safety test. The game draws it (gestures.py)."""
        self.chat.round_end()
        if not self.b.layout.t.motions:
            return
        if self.test or self.b.rng.random() < _lerp(self.lv(), 0.6, 0.9):
            self._schedule('pose', 20, life=120, why='round end', any_place=True)

    def first_sight(self, snap, pid):
        """The brain saw an enemy for the first time: "Enemy sighted!" to the team now and then."""
        if not self._team_rule(snap) or not self.b.layout.t.radio or snap.me is None:
            return
        allies = [w for w in self._allies(snap) if math.dist(w.pos, snap.me.pos) < 60000]
        if not allies or self.b.ticks - self.own_call_t < 160 \
                or self.b.ticks - self.said.get(('radio', R_ENEMY), -10 ** 6) < 200:
            return
        if self.b.rng.random() < _lerp(self.lv(), 0.1, 0.5):
            # said at once, in the fight's first ticks? no: the fight owns the pad; queued for its first free moment
            self._schedule('radio', 0, life=100, code=R_ENEMY, why='enemy %d sighted' % pid)

    # ---- orders (team radio) -----------------------------------------------------------------------------------
    def _obey(self, kind, who):
        t = self.b.ticks
        if kind == 'go':
            self.order = None
            self.ev('order', order=kind, caller=who, action='spread out')
            return
        dur = {'follow': 1500, 'together': 800, 'hold': 500, 'defend': 1800, 'fall back': 600}[kind]
        self.order = dict(kind=kind, who=who, until=t + dur, at=None)
        self.ev('order', order=kind, caller=who, until=t + dur)

    def order_goal(self, snap, me):
        """None, 'hold', or a place to go (the caller's, 3 m short of him)."""
        o = self.order
        if o is None:
            return None
        if self.b.ticks > o['until']:
            self.ev('order_end', order=o['kind'], why='time')
            self.order = None
            return None
        caller = next((w for w in snap.works if w.id == o['who']), None)
        if caller is None or caller.life <= 0:
            self.order = None
            return None
        if o['kind'] == 'hold' or (o['kind'] == 'defend' and snap.rule not in (2, 3)):
            if o['at'] is None and o['kind'] == 'defend':
                o['at'] = tuple(caller.pos)
            if o['kind'] == 'defend' and math.dist(me.pos, o['at']) > 4000:
                return o['at']
            return 'hold'
        if o['kind'] == 'defend':
            return None                                   # capture rules: the objective is played (the brain's own)
        d = math.dist(me.pos, caller.pos)
        if d < 3000:
            return 'hold'
        k = 1.0 - 3000.0 / d
        return tuple(me.pos[i] + (caller.pos[i] - me.pos[i]) * k for i in range(3))

    # ---- deciding --------------------------------------------------------------------------------------------------
    def _free(self, snap, me, victim=None, life_min=0.5, quiet=60):
        """Safe enough for a social act: alive, no live enemy seen or heard within 15 m these 3 s (the victim
        aside), not hit these 5 s (a taunt: life over half instead), not carrying the objective, not in first person."""
        b = self.b
        if me is None or me.dead or b.fight is not None or getattr(b, 'cap_state', None) == 'carry' or me.fpv:
            return False
        if victim is None and b.ticks - b.hit_tick < 100:
            return False
        if me.life_max and me.life < life_min * me.life_max:
            return False
        for c in (b.perc.contacts.values() if b.perc else ()):
            if c.id == victim or c.dead or c.pos is None:
                continue
            if b.ticks - c.tick < quiet and math.dist(c.pos, me.pos) < 15000:
                return False
        return True

    def want(self, ctx, snap, me):
        """Start a pending act when its moment has come and the place is safe; (held, stick) or None."""
        if self.disabled or self.proc is not None:
            return None
        if not self.lie.done and snap.room is not None and snap.room.phase == 2:
            r = self.lie.step(snap, me)
            if r is not None:
                return r
        if self.gest.mate and self._team_rule(snap) and not me.dead and snap.room is not None and snap.room.phase == 2:
            return self.gest.mate_step(snap, me)
        t = self.b.ticks
        if self.test and not self.test_planned and self.b.play_ticks > 60:
            # the proof run's plan: a preset (HELLO), a motion (WAVE), a salute, the radio (team rules), the "0"
            self.test_planned = True
            tc = self.b.layout.t
            if tc.radio and self._team_rule(snap):
                # first: a salute to the nearest teammate (they spawn together), which he answers and holds; only the
                # lowest doll starts one, so that the other answers it (m19: both saluted at once)
                if self._lowest_doll(snap):
                    self._schedule('salute', 0, life=6000, who=None, why='test: salute')
                self._schedule('radio', 300, life=6000, code=R_GO, why='test: radio')
            self._schedule('preset', 100, life=6000, code=HELLO, why='test: preset')
            if tc.motions:
                self._schedule('motion', 500, life=6000, motion=M_WAVE, why='test: motion')
            if tc.zero_code is not None:
                self._schedule('preset', 900, life=6000, code=tc.zero_code, why='test: the "0"')
            # BRAIN (chatter.py): a typed line, a preset beyond the greetings, a motion in the doll's own order; the
            # pause look comes at its first death (chatter.dead)
            if self.chat.chat_ok:
                self._schedule('chat', 700, life=6000, word=self.chat.taste.typed('gg') if self.chat.taste else 'gg',
                               team=False, why='test: typed gg')
            if self.chat.code('thanks') is not None:
                self._schedule('preset', 1100, life=6000, code=self.chat.code('thanks'), why='test: THANKS')
            if tc.motions:
                self._schedule('motion', 1300, life=6000, motion=self.chat.pool('win'), why='test: a win motion')
        self.queue = [q for q in self.queue if q['until'] >= t]
        for q in list(self.queue):
            if q['due'] > t:
                continue
            k = q['kind']
            if k == 'motion' and snap.room is not None and snap.room.phase in (3, 4):
                self.queue.remove(q)                       # the MOTION list stays shut after the round's end (gestures.py)
                continue
            if q.get('mirror'):
                # an answer to a teammate's salute: now or not at all (m19d: held back, it came 3 s after his had ended)
                ok = self.gest.danger(snap, me) is None
            else:
                ok = (q.get('any_place') and not me.dead) or \
                    self._free(snap, me, victim=q.get('victim'), life_min=0.5 if q.get('victim') is not None else 0.3)
            if not ok:
                continue
            if k in ('motion', 'salute', 'pose', 'tbag') and self.b.burrow.under(me):
                self.queue.remove(q)                       # mb_R7, HELIPORT: 7 s of taps lying in a low space, nothing to see
                self.ev('social_not_now', act=k, why='no room to stand up')
                continue
            if k in ('motion', 'salute', 'pose') and (me.stance != 'stand' or me.act == CROUCHED) and not getattr(self.b.own, 'ladder', False):
                # a motion or salute from lying gives nothing (m15: requested -1 with the doll prone): stand up
                # first, CROSS with the stick at rest (prone -> crouch -> stand), 2 s at most
                st0 = q.setdefault('standup', t)
                if t - st0 > 40:
                    self.queue.remove(q)
                    self.ev('social_not_now', act=k, why='could not stand up (%s)' % me.stance)
                    continue
                return ({'cross'} if (t - st0) % 10 < 2 else set()), (0.0, 0.0)
            self.queue.remove(q)
            if k == 'chat':
                return self.chat.start_chat(q)
            if k == 'preset' and q.get('zero') and self.chat.chat_ok and self.chat.taste is not None \
                    and self.b.rng.random() < self.chat.taste.typer:
                return self.chat.start_chat(dict(q, word=self.chat.taste.typed('zero')))   # the "0" typed
            if k == 'preset':
                return self._start_preset(ctx, snap, q)
            if k == 'radio' and self.b.layout.t.radio:
                return self._start_radio(q)
            if k == 'motion' and self.b.layout.t.motions:
                return self._start_motion(ctx, q)
            if k == 'tbag':
                return self._start_tbag(snap, me, q)
            if k == 'salute':
                if q.get('who') is None:
                    near = [w for w in self._allies(snap) if math.dist(w.pos, me.pos) < 20000]
                    if not near:
                        self.queue.append(q)               # the test's salute waits for a teammate near it
                        continue
                    q['who'] = min(near, key=lambda w: math.dist(w.pos, me.pos)).id
                return self.gest.start_salute(q)
            if k == 'pose':
                return self.gest.start_pose(q)
        self._maybe_wave(snap, me)
        self.gest.maybe(snap, me)
        return None

    def _maybe_wave(self, snap, me):
        """CHAT ROOM: a real player who comes within 8 m gets a WAVE (60 %), once a match."""
        if self.b.ticks % 5 or snap.rule not in snap.chat_rules or not self.b.layout.t.motions \
                or not (self.b.fight is None and not me.dead and self._free(snap, me, victim=-1, quiet=10)):
            return
        for w in snap.works:
            if w.id in (snap.my_id, 0xFF) or w.id in self.waved or not self._real(snap, w.id):
                continue
            if math.dist(w.pos, me.pos) < 8000:
                self.waved.add(w.id)
                if self.b.rng.random() < 0.6:
                    self._schedule('motion', self._delay(1.0, 2.5, 0.5, 1.2), life=200, motion=M_WAVE, why='wave at %d (chat room)' % w.id)
                return

    # ---- procedures ------------------------------------------------------------------------------------------------
    def _start_preset(self, ctx, snap, q):
        """Pause menu (row 0 SHORT MESSAGES), CIRCLE, DOWN to the category, CIRCLE, DOWN to the phrase, CIRCLE;
         the lists open on their first row."""
        t = self.b.layout.t
        code = q['code']
        cat = next(((r, n, c0) for r, n, c0 in t.presets if c0 <= code < c0 + n), None)
        if cat is None or cat[0] == 6:
            self.ev('message_not_sent', code=code, why='no row for this code')
            return None
        row, phrase = cat[0], code - cat[2]
        if self.b.pausemenu.known():
            # the category's row and the phrase's code read before each CIRCLE (pausemenu.py)
            self.proc = dict(kind='preset', steps=(), k=0, t0=self.b.ticks, why=q['why'], code=code,
                             verify=(1, code) if self.board is not None else None, verified=False, q=q,
                             rp=dict(kind='preset', steps=self.b.pausemenu.preset(row, code)))
            self.ev('message_send', via='SHORT MESSAGES', category=row, row=phrase, code=code, why=q['why'], read=True)
            self.b._shot_now = True
            return set(), (0.0, 0.0)
        st = [('start', 2, 10), ('gate', 'menu', 16), ('circle', 2, 12)]
        st += [('down', 2, 6)] * row + [('circle', 2, 12)] + [('down', 2, 6)] * phrase + [('circle', 2, 6)]
        self.proc = dict(kind='preset', steps=st, k=0, t0=self.b.ticks, why=q['why'], code=code,
                         verify=(1, code) if self.board is not None else None, verified=False, q=q,
                         wait=0, press=None)
        self.ev('message_send', via='SHORT MESSAGES', category=row, row=phrase, code=code, why=q['why'])
        self.b._shot_now = True
        return set(), (0.0, 0.0)

    def _start_radio(self, q):
        code = q['code']
        cat, ph = code // 4, code % 4
        if not 1 <= cat <= 4:
            return None
        self.proc = dict(kind='radio', k=0, t0=self.b.ticks, why=q['why'], code=code, cat=DPAD[cat - 1],
                         ph=DPAD[ph], verify=(0, code) if self.board is not None else None, verified=False, q=q)
        self.own_call_t = self.b.ticks
        self.ev('message_send', via='radio', code=code, why=q['why'])
        return {'select'}, (0.0, 0.0)

    def _motion_offered(self, ctx, idx):
        """This save offers motion idx (its bit in GV+0x2AF4), known before the list is opened."""
        t = self.b.layout.t
        try:
            gv = U32.unpack(ctx.read(self.b.layout.a['gv'], 4))[0]
            bits = U32.unpack(ctx.read(gv + t.motions['available_gv'], 4))[0]
        except Exception:  # noqa: BLE001
            return False
        return bool(bits >> idx & 1)

    def _motion_act(self, idx):
        """The work's action while motion idx plays: the disc table's list (HERO1..HERO? are not in table order:
        0xD0, 0xD1, 0xD3, 0xD2, 0xD4, 0xCF), else 0xC5 + idx."""
        if self._acts is None:
            self._acts = [int(a, 16) for a in (table_section(self.b.disc, 'motions.acts') or [])]
        return self._acts[idx] if idx < len(self._acts) else MOTION_ACT0 + idx

    def _motion_of(self, act):
        """The motion that plays under this action number, or None."""
        if act is None or not self.b.layout.t.motions:
            return None
        return next((i for i in range(16) if self._motion_act(i) == act), None)

    def dead(self, ctx, snap, me):
        """Every dead tick with no procedure running (MpoBrain._play): a look at the pause menu now and then."""
        if self.disabled or self.proc is not None:
            return None
        return self.chat.dead(ctx, snap, me)

    def _start_motion(self, ctx, q):
        """The first of the wanted motions the doll's save offers (its bit in GV+0x2AF4)."""
        want = q['motion'] if isinstance(q['motion'], tuple) else (q['motion'],)
        offered = tuple(i for i in want if self._motion_offered(ctx, i))
        if not offered:
            self.ev('social_not_now', act='motion', motion=list(want), why='not in the MOTION list')
            return None
        # opened, chosen and closed by what the list holds (barlists.py)
        self.proc = dict(kind='motion', k=0, t0=self.b.ticks, why=q['why'], want=offered, motion=offered[0], acts=[], q=q)
        self.taunt_t = self.b.ticks
        self.ev('social_emote', motion=offered[0], why=q['why'])
        self.b._shot_now = True
        return {'select'}, (0.0, 0.0)

    def _start_tbag(self, snap, me, q):
        body = q['body']
        if math.dist(me.pos, body) > 10000:
            self.ev('social_not_now', act='tbag', why='body %d m away' % (math.dist(me.pos, body) / 1000))
            return None
        n = self.b.rng.randint(3, 6)
        self.proc = dict(kind='tbag', k=0, t0=self.b.ticks, why=q['why'], victim=q['victim'], body=body, n=n,
                         taps=0, next=0, q=q, kill_t=q.get('kill_t', self.b.ticks))
        self.tbag_at[q['victim']] = self.b.ticks
        self.tbag_n += 1
        self.ev('social_tbag', victim=q['victim'], why=q['why'], taps=n, dist=int(math.dist(me.pos, body)),
                since_kill=self.b.ticks - q.get('kill_t', self.b.ticks))
        self.b._shot_now = True
        return set(), (0.0, 0.0)

    def abort(self, why):
        p = self.proc
        if p is None:
            return
        self.ev('social_abort', act=p['kind'], why=why, k=p['k'])
        self.proc = None

    def step(self, ctx, snap, me):
        """(held, stick) while a procedure runs; None once it is over."""
        p = self.proc
        if p is None:
            return None
        b = self.b
        p['k'] += 1
        k = p['k']
        if p.get('dead_ok'):
            return self.chat.step(ctx, snap, me, p)          # the pause look while dead: it ends by itself
        if p['kind'] == 'shut':
            # the MOTION list or the chat window still up: CROSS until the game says it is closed, dead or alive
            held, why = self.bar.shut(ctx, p, self.bar.motions_open if p['why'] == 'motion list' else self.chat.window_open)
            if why is not None:
                self.ev('menu_closed' if why == 'closed' else 'menu_stuck', after=p['why'], read=True, state=why)
                self.proc = None
            return held, (0.0, 0.0)
        if me.dead or (b.ticks - b.hit_tick < 3 and b.hit_tick > p['t0']):
            # hit (or killed) during it: drop it; an open pause menu is closed by START, the chat window by CROSS
            menu_open = p['kind'] == 'preset' and p.get('opened')
            chat_open = p['kind'] == 'chat' and self.chat.window_open(ctx)
            rp = p.get('rp')
            self.abort('hit' if not me.dead else 'dead')
            if p['kind'] == 'motion' and self.bar.motions_open(ctx):
                self._start_shut('motion list')
                return set(), (0.0, 0.0)
            if rp is not None:
                # the menu as it is: open, START closes it now; opening, START would be lost: closed once it is open
                b.taps.clear()
                m = b.pausemenu.read(ctx)
                if m and m['state'] and not me.dead:
                    self._start_close('pause menu')
                    return self._step_close(ctx, me, self.proc)
                return set(), (0.0, 0.0)
            if chat_open:
                self._start_shut('chat window')
                return set(), (0.0, 0.0)
            return ({'start'} if menu_open and not me.dead else set()), (0.0, 0.0)
        if p['kind'] == 'chat':
            return self.chat.step(ctx, snap, me, p)
        if p['kind'] == 'preset':
            return self._step_preset(ctx, p)
        if p['kind'] == 'close':
            return self._step_close(ctx, me, p)
        if p['kind'] == 'radio':
            if p.get('sent_k') is None:
                held, why = self.bar.radio(ctx, p)
                if why == 'sent':
                    p['sent_k'] = k
                elif why is not None:
                    self.ev('message_failed', via='radio', code=p['code'], why=p['why'], aborted=why)
                    self.proc = None
                return held, (0.0, 0.0)
            return self._verify(p, k - p['sent_k'])
        if p['kind'] == 'motion':
            p['acts'].append(me.act)
            if p.get('verdict') is None:
                held, p['verdict'] = self.bar.motion(ctx, p)
                p['end_k'] = k
                if p['verdict'] not in (None, 'sent'):
                    self.ev('social_emote_failed', motion=p['motion'], why=p['verdict'], requested=p.get('requested'))
                    b._shot_now = True
                    self.proc = None
                    if self.bar.motions_open(ctx):
                        self._start_shut('motion list')
                return held, (0.0, 0.0)
            kc = p['end_k']
            # the work's action word shows 0xC7 while a motion plays (m14: only then, 2 to 3 s after CIRCLE);
            # RE's 0x16E is the player action's own number
            played = self._motion_act(p['motion']) in p['acts'] or b.layout.t.motion_act in p['acts']
            if not played and k < kc + 60:
                return set(), (0.0, 0.0)
            if played and MOTION_ACT0 <= me.act <= MOTION_ACT0 + 15 and k < kc + 140:
                return set(), (0.0, 0.0)          # still playing (about 5 s): no other input lands until it ends (m19:
                #                                   a salute begun right after a WAVE never rose)
            self.ev('social_emote_done' if played else 'social_emote_failed', motion=p['motion'],
                    requested=p.get('requested'), acts=sorted(set(p['acts']))[:12])
            b._shot_now = True
            self.proc = None
            return set(), (0.0, 0.0)
        if p['kind'] == 'salute':
            return self.gest.step_salute(ctx, snap, me, p)
        if p['kind'] == 'pose':
            return self.gest.step_pose(snap, me, p)
        if p['kind'] == 'tbag':
            body = p['body']
            d = math.hypot(body[0] - me.pos[0], body[2] - me.pos[2])
            p.setdefault('seq', [])
            if not p['seq'] or p['seq'][-1][1:] != (me.act, me.stance):
                p['seq'].append((k, me.act, me.stance))          # what the CROSS taps did (crouch / stand)
            if p['taps'] == 0 and d > 1200 and k < 60:
                return b._move_dir(snap, me, (body[0] - me.pos[0], body[2] - me.pos[2]), set())
            if p['taps'] == 0 and b.ticks < p['kill_t'] + CAM_FROM:
                return set(), (0.0, 0.0)          # on the body; his camera turns to the doll about 5 s after the kill
            for c in (b.perc.visible() if b.perc else ()):
                if c.id != p['victim'] and math.dist(c.pos, me.pos) < 15000:
                    self.abort('enemy %d in sight' % c.id)
                    return set(), (0.0, 0.0)
            if k < p.get('hold_until', 0):
                return {'cross'}, (0.0, 0.0)
            if p['taps'] >= p['n']:
                if me.stance != 'stand' and k < p['next'] + 20:
                    if k == p['next']:
                        p['hold_until'] = k + 2
                        return {'cross'}, (0.0, 0.0)
                    return set(), (0.0, 0.0)
                self.ev('social_tbag_done', victim=p['victim'], taps=p['taps'], stance=me.stance, seq=p['seq'][-24:])
                self.proc = None
                return set(), (0.0, 0.0)
            if k >= p['next']:
                p['taps'] += 1
                p['next'] = k + b.rng.randint(10, 13)       # 0.5 to 0.65 s apart: every press registers
                p['hold_until'] = k + 2
                if p['taps'] == 2:
                    b._shot_now = True
                return {'cross'}, (0.0, 0.0)          # stick at rest: CROSS crouches / stands (with it: a roll)
            return set(), (0.0, 0.0)
        self.proc = None
        return None

    def _step_preset(self, ctx, p):
        b = self.b
        rp = p.get('rp')
        if rp is not None:
            if b.pausemenu.run(ctx, b.snap, rp):
                return set(), (0.0, 0.0)
            if rp.get('aborted'):
                self.ev('message_failed', via='preset', code=p['code'], why=p['why'], aborted=rp['aborted'])
                self._start_close('pause menu')
                return set(), (0.0, 0.0)
            p['opened'] = True
            return self._verify(p, p['k'] - p.setdefault('end_k', p['k']))
        if p['press'] is not None:
            btn, left = p['press']
            if left > 0:
                p['press'] = (btn, left - 1)
                return {btn}, (0.0, 0.0)
            p['press'] = None
        if p['wait'] > 0:
            p['wait'] -= 1
            return set(), (0.0, 0.0)
        if not p['steps']:
            return self._verify(p, p['k'] - p.setdefault('end_k', p['k']))
        s = p['steps'][0]
        if s[0] == 'gate':
            # the pause menu's actor readable (the fixed heap place): open; none there: counted
            if b._pause_cursor(ctx) is not None or p.setdefault('gate_k', p['k']) + s[2] <= p['k'] \
                    or not b.layout.t.pause_actor:
                p['steps'].pop(0)
                p['opened'] = True
            return set(), (0.0, 0.0)
        p['steps'].pop(0)
        btn, hold, wait = s
        if btn == 'start':
            p['opened'] = True
        p['press'], p['wait'] = (btn, hold - 1), wait          # held `hold` ticks, then `wait` ticks released
        return {btn}, (0.0, 0.0)

    def _verify(self, p, k):
        """The game's record of the doll's own line (list, code, sender = own id) in the slots: sent."""
        if p.get('verify') is None:
            self.ev('message_sent', via=p['kind'], code=p['code'], why=p['why'], verified=None)
            self._sent(p)
        elif p['verified']:
            self.ev('message_sent', via=p['kind'], code=p['code'], why=p['why'], verified=True,
                    ticks=self.b.ticks - p['t0'])
            self._sent(p)
            self.b._shot_now = True
        elif k < 40:
            return set(), (0.0, 0.0)
        else:
            self.ev('message_failed', via=p['kind'], code=p['code'], why=p['why'])
            self.b._shot_now = True
            self.proc = None
        if p['kind'] == 'preset' and p.get('opened'):
            self._start_close('pause menu')
            if p.get('verified') or p.get('verify') is None:
                self.proc['patience'] = 16                     # sent: the game closes it by itself 11 ticks later
        return set(), (0.0, 0.0)

    def _start_shut(self, why):
        self.proc = dict(kind='shut', k=0, t0=self.b.ticks, why=why)

    def _start_close(self, why):
        """Whether a menu stayed open after a send: a short push of the stick forward then back; the doll that does
        not move is in a menu: TRIANGLE (backs out of a list), TRIANGLE, then START (closes the
        pause menu), each followed by the same test."""
        self.proc = dict(kind='close', k=0, t0=self.b.ticks, why=why, c=0, tries=0, press_k=0, btn=None,
                         pause=None)

    def _step_close(self, ctx, me, p):
        if p['press_k'] > 0:
            p['press_k'] -= 1
            return ({p['btn']} if p['press_k'] >= 12 else set()), (0.0, 0.0)
        m = self.b.pausemenu.read(ctx) if p['why'] == 'pause menu' else None
        if m is not None:
            # MPO+: the menu's own state, no guess from the feet (at a round's end nobody can move: START was pressed on
            # nothing 7 times [code audit L7])
            if m['state'] == 0 or p['tries'] >= 3:
                self.ev('menu_closed' if m['state'] == 0 else 'menu_stuck', after=p['why'], presses=p['tries'], read=True)
                self.proc = None
                return set(), (0.0, 0.0)
            if p.get('patience', 0) > 0:
                p['patience'] -= 1
                return set(), (0.0, 0.0)
            if m['state'] != 3 and p.setdefault('open_k', 0) < 40:
                p['open_k'] += 1                               # still opening: START would be lost
                return set(), (0.0, 0.0)
            p['btn'], p['press_k'] = 'start', 13               # TRIANGLE closes nothing there
            p['tries'] += 1
            return {'start'}, (0.0, 0.0)
        snap = self.b.snap
        if snap is not None and snap.room is not None and snap.room.phase in (4, 5):
            self.ev('menu_closed', after=p['why'], presses=p['tries'], read=False, why='round end: nobody can move')
            self.proc = None
            return set(), (0.0, 0.0)
        c = p['c']
        p['c'] += 1
        if c == 0:
            p['pos0'], p['maxd'] = me.pos, 0.0
            if p['pause'] is None:
                p['pause'] = self.b._pause_cursor(ctx)        # what the fixed pause actor place reads (RE's open point)
        p['maxd'] = max(p['maxd'], math.hypot(me.pos[0] - p['pos0'][0], me.pos[2] - p['pos0'][2]))
        if c < 12:
            return set(), ((0.0, 1.0) if c < 6 else (0.0, -1.0))
        if p['maxd'] > 120:
            self.ev('menu_closed', after=p['why'], presses=p['tries'], pause_cursor_seen=p['pause'],
                    pause_cursor_now=self.b._pause_cursor(ctx))
            self.proc = None
            return set(), (0.0, 0.0)
        if p['tries'] >= 3:
            self.ev('menu_stuck', after=p['why'], presses=p['tries'])
            self.b._shot_now = True
            self.proc = None
            return set(), (0.0, 0.0)
        p['btn'] = ('triangle', 'triangle', 'start')[p['tries']]
        p['tries'] += 1
        p['press_k'], p['c'] = 13, 0
        return {p['btn']}, (0.0, 0.0)

    def _sent(self, p):
        q = p.get('q') or {}
        if q.get('zero'):
            z = q['zero']
            self.ev('zero_posted', enemy=z['enemy'], count=z['count'], cause=z['cause'], verified=p.get('verified'))
        self.said[('preset' if p['kind'] == 'preset' else 'radio', p['code'])] = self.b.ticks
        self.proc = None
