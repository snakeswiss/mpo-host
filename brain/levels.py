# SPDX-License-Identifier: GPL-2.0-or-later
"""Difficulty: levels 1 (TRAINING) .. 10 (TERMINATOR) and AUTO (the live level that balances the teams).

A level changes reaction time, aim error, turn rate, decision quality, the techniques used and aggression, never the
game's rules and never what the doll may know: sight distance stays a player's (the
view's whole range at 10), there is no level with wall knowledge.

Table: levels 1, 4, 7, 10 from DESIGN.md 3.6 (1 and 4 from MGO1's measured rows), the others between, and MGO1's
virtual doll row shape (kVdollLevel: react, err, sees, field, head, turn, burst, pause). Ticks are MPO's 50 ms logic
ticks. until rooms at full speed have judged them.

AUTO: MGO1 Host's live level (MGO1Loader/vdoll_adapt.h, Snake's own source) ported line for line: each player's
strength from kills and deaths over 3 minutes and the last minute, enemies against allies (real players 1, dolls 0.4,
itself 0.5), the match's stance (tickets, rounds, kills), a quarter level every 5 s within the bounds, a drift while one
side stays stronger; in DEATHMATCH the part against the foe it fights.
"""
import math
from dataclasses import dataclass, field

NAMES = {1: 'TRAINING', 2: 'ROOKIE', 3: 'REGULAR', 4: 'SKILLED', 5: 'EXPERT', 6: 'ELITE', 7: 'VETERAN', 8: 'MASTER',
         9: 'EXTREME', 10: 'TERMINATOR'}


@dataclass
class Skill:
    react: int          # ticks from first sight to the first action on him
    err: float          # aim error, degrees (drawn per aim, settles)
    turn: float         # body / view turn cap, degrees per tick
    sees: float         # sight distance, game units (mm); the view's whole range at 10
    field: float        # half field of attention around the camera's forward, degrees (the screen is 55.5 wide)
    head: float         # share of shots it tries as headshots (first person on the head) when one can be had
    strafe: bool        # STRAFF unlocked
    qhs: bool           # QHS unlocked
    rpg_saa: bool       # RPG-7 then SAA unlocked (and only once proven, the project's notes)
    crouch: bool        # crouch / stand while firing
    burst: int          # ticks of fire before a pause (lock-fire)
    pause: int          # ticks between bursts
    decide: float       # decision quality 0..1: best target, retreat when hurt, repath, keep moving
    aggr: float         # aggression 0..1: chase, push, stay in the fight
    lead: float         # share of the target's motion it leads (moving targets)
    steady: int = 0     # ticks he holds the aim on a head before he presses
    still: int = 0      # ticks he stands before an enemy at most until he presses, then he moves again (0: he stands as long as it takes)


# react: nobody answers what he sees faster than about 0.2 to 0.25 s (5 ticks), a TERMINATOR neither (the project, 22/12: he wins by aim and
# decisions, not by a reaction nobody has). That is general knowledge about people; the project has no record of a real player to
# measure it by. Until then 10 and 9 had 1 tick, and level 4 the 5 ticks of MGO1's row.
# 22/12, second pass: over the night's rooms the steps could not be told apart (6 against 2 17:18, 10 against 6 13:10). An aim settles at 0.3 of
# `err`, and a head is 0.7 degrees wide to each side at 8 m, so with 0.6 and less the levels 6 to 10 all hit alike. Now a first
# round on a man who stands 8 m off finds the head in about 45 % at 5, 60 at 6, 70 at 7, 80 at 8, more at 9 and 10 (computed). 1 to 3 are
# beginners: slow to answer, long sprays with long pauses. [BENCH, no room yet: two brains in the toy world with the measured shooting facts,
# distances of 320 real encounters; two levels apart won 62 to 95 % of 40 to 50 duels each; TEST_MATRIX T4 judges]
# Third pass, the last column: in the rooms m50 to m52 (equal soldiers) 10 beat 8 and 6 by 17:7, but 8 against 6 stood 11:13 and 6 against 4 8:6. A fight
# from 1.5 m on is over 0.5 to 0.7 s after the first press on a head, so what tells a good player is how soon he presses once he has him: the
# lower levels hold the aim 0.05 to 0.6 s longer.
# Fourth pass, `still` (23/12, the first room with a real player, Snake, on SaveMGO: three dolls of level 9 to 10 against him, 17 deaths, no kill): a doll died
# 1.6 s after its fight's start (median) and had moved 0.2 to 0.4 m in that time, 1.2 at most, while he stepped sideways at 1.2 to 2.6 m a second in 15 of the
# 19 presses on him. A man who stands is a head that waits for its round. So from level 4 up he moves between two aims, and an aim that takes longer is broken off.
#            react err  turn sees   field head  strafe qhs   rpg   crouch burst pause decide aggr lead steady still
_ROWS = {
    1: Skill(19, 8.0, 9, 16000, 30, 0.00, False, False, False, False, 10, 30, 0.15, 0.30, 0.0, 12),
    2: Skill(16, 5.6, 11, 24000, 32, 0.00, False, False, False, False, 10, 26, 0.25, 0.40, 0.15, 11),
    3: Skill(14, 4.6, 14, 32000, 34, 0.20, False, False, False, False, 10, 22, 0.33, 0.50, 0.3, 10),
    4: Skill(12, 3.8, 18, 40000, 36, 0.40, True, False, False, True, 10, 20, 0.41, 0.55, 0.45, 8, 34),
    5: Skill(11, 3.0, 21, 46000, 38, 0.55, True, False, False, True, 10, 15, 0.54, 0.60, 0.6, 7, 30),
    6: Skill(10, 2.3, 25, 52000, 40, 0.65, True, True, False, True, 10, 12, 0.66, 0.70, 0.7, 5, 26),
    7: Skill(8, 1.7, 30, 60000, 42, 0.80, True, True, True, True, 12, 9, 0.78, 0.80, 0.8, 4, 23),
    8: Skill(7, 1.1, 40, 70000, 44, 0.90, True, True, True, True, 14, 6, 0.88, 0.85, 0.9, 2, 21),
    9: Skill(6, 0.5, 55, 85000, 46, 0.96, True, True, True, True, 16, 4, 0.95, 0.92, 1.0, 1, 19),
    10: Skill(5, 0.0, 78, 1e9, 48, 1.00, True, True, True, True, 20, 2, 1.00, 1.00, 1.0, 0, 18),
}


def skill_at(lv):
    """The table's rows taken in proportion (MGO1 SkillAt: 6.7 = 70 % of 7, 30 % of 6); switches (techniques) by the
    nearest whole level."""
    lv = max(1.0, min(10.0, float(lv)))
    a = int(math.floor(lv))
    b = min(10, a + 1)
    t = lv - a
    x, y = _ROWS[a], _ROWS[b]
    near = _ROWS[max(1, min(10, int(round(lv))))]
    li = lambda p, q: int(round(p + (q - p) * t))
    lf = lambda p, q: p + (q - p) * t
    return Skill(li(x.react, y.react), lf(x.err, y.err), lf(x.turn, y.turn), lf(x.sees, y.sees), lf(x.field, y.field),
                 lf(x.head, y.head), near.strafe, near.qhs, near.rpg_saa, near.crouch, li(x.burst, y.burst),
                 li(x.pause, y.pause), lf(x.decide, y.decide), lf(x.aggr, y.aggr), lf(x.lead, y.lead), li(x.steady, y.steady), near.still)


# ---------------------------------------------------------------------------------------------------------------
# AUTO: port of MGO1Loader/vdoll_adapt.h (build 1.02)

@dataclass
class Ring:
    uid: int = -1
    k_off: int = 0
    d_off: int = 0
    k_last: int = 0
    d_last: int = 0
    s: list = field(default_factory=list)      # (second, kills, deaths), 3 minutes every 5 s


def sample(r, uid, sec, kills, deaths):
    if r.uid != uid:
        r.__init__()
        r.uid = uid
    elif r.s and (kills < r.k_last or deaths < r.d_last):     # a new round
        r.k_off += r.k_last
        r.d_off += r.d_last
    r.k_last, r.d_last = kills, deaths
    r.s.append((sec, kills + r.k_off, deaths + r.d_off))
    if len(r.s) > 37:
        del r.s[0]


def strength(r, rating=-1):
    """(skill 1..10, confidence 0..1) or None."""
    s = r.s
    if len(s) < 2:
        return None
    perf = lambda k, d: math.log2((k + 1.0) / (d + 1.0))
    last, m0 = s[-1], s[0]
    s0 = s[len(s) - 12 if len(s) > 12 else 0]
    km, dm, ks, ds = last[1] - m0[1], last[2] - m0[2], last[1] - s0[1], last[2] - s0[2]
    span = (last[0] - m0[0]) / 60.0
    sk = 5.5 + 2.0 * (0.6 * perf(km, dm) + 0.4 * perf(ks, ds))
    c = min(1.0, (km + dm) / 10.0) * min(1.0, span / 2.0)
    if rating > 0 and rating != 1000:
        sk += max(-1.5, min(1.5, (rating - 1000) / 400.0))
        c = min(1.0, c + 0.25)
    return max(1.0, min(10.0, sk)), c


def foe_adjust(kills, deaths, rating=-1):
    a = 0.0 if kills + deaths < 3 else 0.35 * math.log2((kills + 1.0) / (deaths + 1.0))
    if rating > 0:
        a += max(-0.25, min(0.25, (rating - 1000) / 2000.0))
    return max(-0.5, min(0.5, a))


def offset(number):
    return ((number * 7) % 5 - 2) * 0.12 if number > 0 else 0.0


@dataclass
class Player:
    id: int
    real: bool
    team: int
    kills: int = 0
    deaths: int = 0
    rating: int = -1
    known: bool = False
    skill: float = 5.5
    conf: float = 0.0


@dataclass
class Match:
    rule: int = -1
    playing: bool = False
    wins: tuple = (0, 0)
    tickets: tuple = (0, 0)
    players: list = field(default_factory=list)


@dataclass
class AdaptState:
    level: float = -1.0
    target: float = -1.0
    enemy: float = 5.5
    ally: float = 5.5
    balance: float = 0.0
    conf: float = 0.0
    conf_e: float = 0.0
    conf_a: float = 0.0
    base: int = -1
    drift: float = 0.0
    reason: str = 'even'
    why: str = 'even'
    stance: str = ''
    foe: dict = field(default_factory=dict)


def judged(rule):
    """MPO rules as the live level judges them: DM individual; TDM and SHOOTING RANGE by teams; CM, TCM objective."""
    return {0: 0, 1: 1, 2: 2, 3: 3, 4: 1}.get(rule, -1)


def stance(m, me, team):
    """(balance -1 ahead .. +1 behind, vs, moved, why) or None (vdoll_adapt Stance, without VS RATING: a doll does not
    see the players' ratings in a match)."""
    clamp1 = lambda x: max(-1.0, min(1.0, x))
    rule = judged(m.rule)
    mine = theirs = 0
    best, s, n, my_k = -1, 0, 0, -1
    for p in m.players:
        if p.team in (0xFE,):
            continue
        if p.id == me:
            my_k = p.kills
            continue
        if rule == 0:
            if not p.real:
                continue
            best = max(best, p.kills)
            s += p.kills
            n += 1
        elif p.team == team:
            mine += p.kills
        else:
            theirs += p.kills
    if rule == 0:
        if n == 0 or my_k < 0:
            return None
        avg = s / n
        b = 0.0
        if my_k >= best + 3:
            b = -min(1.0, (my_k - best) / 6.0)
        elif my_k + 2 <= avg:
            b = min(1.0, (avg - my_k) / 6.0)
        return b, 0.0, min(1.0, (my_k + s) / 6.0), 'its kills %d, the real players best %d avg %.1f' % (my_k, best, avg)
    if team not in (0, 1):
        return None
    mine += max(0, my_k)
    my, th = team, 1 - team
    sk = clamp1((0.5 - (mine + 2.0) / (mine + theirs + 4.0)) * 2.5)
    sr = clamp1((m.wins[th] - m.wins[my]) / 2.0)
    events = float(mine + theirs + 3 * (m.wins[0] + m.wins[1]))
    so = 0.0
    if rule == 1:
        tm, tt = m.tickets[my], m.tickets[th]
        if tm + tt > 0:
            so = clamp1((tt - tm) / max(4.0, 0.25 * (tm + tt)))
        events += abs(tm - tt) / 2.0
    b = clamp1(0.5 * so + 0.25 * sr + 0.25 * sk if rule == 1 else 0.4 * so + 0.3 * sr + 0.3 * sk)
    return b, 0.0, min(1.0, events / 8.0), 'team kills %d against %d, rounds %d-%d' % (mine, theirs, m.wins[my], m.wins[th])


def step(st, base, lo, hi, me, team, m):
    """One judgement every 5 s (vdoll_adapt Step). Returns (said, old level)."""
    if st.base != base or st.level < 0:
        st.__init__()
        st.base = base
        st.level = float(max(lo, min(hi, base)))
    st.level = max(float(lo), min(float(hi), st.level))
    old = st.level
    if not m.playing or not any(p.real and p.team != 0xFE for p in m.players):
        return False, old
    rule = judged(m.rule)
    e_sum = e_w = a_sum = a_w = 0.0
    for p in m.players:
        if p.team == 0xFE or not p.known:
            continue
        mine = p.id == me
        enemy = not mine and (rule == 0 or p.team != team)
        w = (0.5 if mine else 1.0 if p.real else 0.4) * p.conf
        if enemy:
            e_sum += w * p.skill
            e_w += w
        else:
            a_sum += w * p.skill
            a_w += w
    st.enemy = e_sum / e_w if e_w > 0 else 5.5
    st.conf_e = min(1.0, e_w / 1.5)
    st.ally = a_sum / a_w if a_w > 0 else 5.5
    st.conf_a = min(1.0, a_w / 1.5)
    sres = stance(m, me, team)
    b, vs, moved, why = sres if sres else (0.0, 0.0, 0.0, 'the stance not known yet')
    st.stance = why
    st.balance = b + vs
    objective = rule >= 2
    k_skill, k_bal = (0.5, 2.4) if objective else (0.7, 2.0)
    st.conf = max(0.0, min(1.0, 0.6 * st.conf_e + 0.4 * st.conf_a))
    gap = st.enemy - st.ally if st.conf_e > 0.05 else 0.0
    e = gap * st.conf
    if st.conf >= 0.25:
        if abs(gap) > 0.5:
            st.drift += 0.03 * max(-3.0, min(3.0, gap))
        else:
            st.drift *= 0.99
    st.drift = max(float(lo - base), min(float(hi - base), st.drift))
    target = base + k_skill * e + st.drift + k_bal * (b * moved + vs)
    target = max(float(lo), min(float(hi), target))
    st.target = target
    was, d = st.level, target - st.level
    if abs(d) >= 0.3:
        up = 0.5 if d > 2 and st.conf > 0.6 else 0.25
        down = 0.35 if d < -2 and st.conf > 0.6 else 0.2
        st.level = max(float(lo), min(float(hi), st.level + max(-down, min(up, d))))
    st.reason = ('on_target' if abs(d) < 0.3 else 'low_confidence' if st.conf < 0.2 and abs(b) < 0.15 else
                 'enemy_team_outperforming' if gap > 1 and d > 0 else 'ally_team_dominating' if gap < -1 and d < 0 else
                 'its_side_behind' if b > 0.15 else 'its_side_ahead' if b < -0.15 else
                 'enemy_stronger' if d > 0 else 'enemy_weaker')
    st.foe = {}
    for p in m.players:
        if p.id == me or p.team == 0xFE:
            continue
        if rule != 0 and p.team == team:
            continue
        if rule == 0 and p.real:
            st.foe[p.id] = max(-3.0, min(3.0, 0.7 * (p.skill - st.enemy) * p.conf)) if p.known else 0.0
        else:
            st.foe[p.id] = 0.6 * foe_adjust(p.kills, p.deaths, p.rating if p.real else -1)
    code = ('behind' if st.balance > 0.15 or st.level > base + 0.25 else
            'ahead' if st.balance < -0.15 or st.level < base - 0.25 else 'even')
    said = abs(st.level - was) >= 0.05 or code != st.why
    st.why = code
    return said, old


class Level:
    """The level a doll plays at: fixed (1..10) or AUTO around an anchor within bounds."""

    def __init__(self, level=7, auto=False, lo=1, hi=10, number=0):
        self.base = max(1, min(10, int(level)))
        self.auto = auto
        self.lo, self.hi = min(lo, hi), max(lo, hi)
        self.number = number
        self.st = AdaptState()
        self.rings = {}
        self.foe_now = -1
        self.last_judge = -1e9
        self.log = []

    def effective(self):
        if not self.auto:
            return float(self.base)
        lv = self.st.level if self.st.level >= 0 else float(max(self.lo, min(self.hi, self.base)))
        return max(float(self.lo), min(float(self.hi), lv + offset(self.number)))

    def now(self, foe=None):
        lv = self.effective()
        if self.auto and foe is not None and foe in self.st.foe:
            lv = max(float(self.lo), min(float(self.hi), lv + self.st.foe[foe]))
        return max(1.0, min(10.0, lv))

    def skill(self, foe=None):
        return skill_at(self.now(foe))

    def judge(self, sec, me, team, rule, playing, players, wins=(0, 0), tickets=(0, 0)):
        """players: [(id, real, team, kills, deaths)] from the room's counters (the score table a player sees)."""
        if not self.auto or sec - self.last_judge < 5.0:
            return None
        self.last_judge = sec
        m = Match(rule=rule, playing=playing, wins=wins, tickets=tickets)
        for pid, real, tm, k, d in players:
            r = self.rings.setdefault(pid, Ring())
            sample(r, pid, sec, k, d)
            p = Player(pid, real, tm, k, d)
            s = strength(r)
            if s:
                p.known = True
                p.skill, p.conf = s
            m.players.append(p)
        said, old = step(self.st, self.base, self.lo, self.hi, me, team, m)
        if said:
            line = 'level %.2f -> %.2f (%s; enemies %.1f, allies %.1f, %s)' % (old, self.st.level, self.st.reason,
                                                                                 self.st.enemy, self.st.ally, self.st.stance)
            self.log.append((sec, line))
            return line
        return None
