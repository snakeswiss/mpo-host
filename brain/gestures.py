# SPDX-License-Identifier: GPL-2.0-or-later
"""The salute and the pose at a round's end, for brain/social.py.

The salute (both games): SELECT held until the command bar is open, then R pressed anew and held with it: actions 0x2D raising, 0x2E held, 0x2F
lowering. An R that goes down before the bar is open is the first person, and held on it never becomes a salute.

A teammate's salute is answered whenever the doll sees it and the place is safe, turned to him, and held as long as he holds his.

The pose at a round's end (MPO+ only, MPO classic has no motions): from the round's end on the command bar stays shut (194 of 194 tries). The game
has a rule of its own for that time: SQUARE, standing, plays ONE OF the motions the save owns, drawn by the game; nobody can choose it.
 So the doll presses it, and again after a
pose that does not fit the result, three at most."""
import math
import os

from . import nav as N
from .geometry import wrap

SALUTE_UP, SALUTE_HELD, SALUTE_DOWN = 0x2D, 0x2E, 0x2F
SALUTING = (SALUTE_UP, SALUTE_HELD)
OPEN = 1                                # the command bar's state while SELECT is held (barlists.py)
SEES = 25000.0                          # from here on a raised hand is too small to make out
NEAR = 15000.0                          # an enemy nearer than this: a dangerous place
AGAIN = 100                             # ticks after an exchange of salutes until the next one with him is answered


def off_deg(facing, a, b):
    """Degrees between a facing and the direction from a to b."""
    if not facing:
        return 0.0
    return abs(math.degrees(wrap(math.atan2(b[0] - a[0], b[2] - a[2]) - math.atan2(facing[0], facing[2]))))


class Gestures:
    def __init__(self, social):
        self.s, self.b = social, social.b
        self.seen = {}                  # teammate id -> the last tick the doll saw him salute
        self.shown = {}                 # teammate id -> his action at the last look (the log's)
        self.first = {}                 # teammate id -> the tick the doll first saw this salute of his
        self.told = {}                  # teammate id -> tick of the last "not now" (one line a salute)
        self.done_t = {}                # teammate id -> tick the last salute between the two ended
        self.greeted_t = {}             # teammate id -> tick the doll last thought of greeting him
        self.greet_t = -10 ** 6
        # test only: the player whose name holds MPO_BRAIN_TEST_SALUTE is a stand-in who does not fight, keeps in front of a teammate and
        # salutes him every 10 s
        self.mate_name, self.mate = os.environ.get('MPO_BRAIN_TEST_SALUTE', ''), False

    # ---------------------------------------------------------------- seeing one
    def sees(self, snap, me, w):
        """The teammate is on the doll's screen and nothing stands between."""
        b = self.b
        if b.perc is None:
            return True
        p = (w.pos[0], w.pos[1] + 300.0, w.pos[2])
        if not b.perc.in_view(snap, me, p, min(b.level.skill(None).field, 30.75)):
            return False
        try:
            return bool(b.nav.clear_many([(b.perc.eye(me), p)], N.SIGHT)[0])
        except Exception:  # noqa: BLE001 (no mesh, no line test)
            return True

    def tick(self, snap, me):
        if self.mate_name and not self.mate and self.mate_name in self.s._name(snap, snap.my_id):
            self.mate = self.b.roam_only = True
            self.s.ev('test_stand_in', what='salutes')
        for w in self.s._allies(snap):
            if w.act in SALUTING or w.act == SALUTE_DOWN:
                d = math.dist(w.pos, me.pos)
                see = d < SEES and not me.dead and self.sees(snap, me, w)
                if see:
                    if self.b.ticks - self.seen.get(w.id, -10 ** 6) > 20:
                        self.first[w.id] = self.b.ticks
                    self.seen[w.id] = self.b.ticks
                if self.shown.get(w.id) != (w.act, see):
                    self.s.ev('ally_salute_seen', ally=w.id, act=w.act, dist=int(d), view=see)
                self.shown[w.id] = (w.act, see)
            else:
                self.shown[w.id] = None

    def danger(self, snap, me, busy=False):
        """Why no salute now, or None: the place is safe. busy: during one (an R pressed too early shows the first person for a moment)."""
        b = self.b
        if me is None or me.dead:
            return 'dead'
        if b.fight is not None or me.fpv and not busy:
            return 'in a fight'
        if getattr(b, 'cap_state', None) == 'carry':
            return 'carrying the Kerotan'
        if b.ticks - b.hit_tick < 60:
            return 'under fire'
        if me.life_max and me.life < 0.3 * me.life_max:
            return 'badly hurt'
        mates = [w.pos for w in self.s._allies(snap) if not w.dead]
        for c in (b.perc.contacts.values() if b.perc else ()):
            if not c.dead and c.pos is not None and b.ticks - c.tick < 40 and math.dist(c.pos, me.pos) < NEAR \
                    and not (c.id < 0 and any(math.dist(c.pos, m) < 3000.0 for m in mates)):       # (steps beside a teammate are his)
                return 'an enemy near'
        return None

    def maybe(self, snap, me):
        """A16.1: a teammate's salute is answered, always, unless it is dangerous; a real ally near it is greeted now and then."""
        s, b = self.s, self.b
        if not s._team_rule(snap) or not b.layout.t.radio:
            return
        for w in s._allies(snap):
            d = math.dist(w.pos, me.pos)
            if b.ticks - self.seen.get(w.id, -10 ** 6) < 10 and b.ticks - self.done_t.get(w.id, -10 ** 6) > AGAIN:
                why = self.danger(snap, me)
                if why is None:
                    self.done_t[w.id] = b.ticks
                    s._schedule('salute', s._delay(0.3, 0.6, 0.2, 0.5), life=60, who=w.id, mirror=True, seen=self.first.get(w.id, b.ticks),
                                why='answer %d\'s salute' % w.id)
                elif b.ticks - self.told.get(w.id, -10 ** 6) > AGAIN:
                    self.told[w.id] = b.ticks
                    s.ev('social_not_now', act='salute', to=w.id, why=why)
                return
            if d < 10000 and s._real(snap, w.id) and b.ticks - self.greet_t > 3600 and b.ticks - self.greeted_t.get(w.id, -10 ** 6) > 3600 \
                    and b.ticks - self.done_t.get(w.id, -10 ** 6) > 3600 and self.danger(snap, me) is None and self.sees(snap, me, w):
                # (a clock of its own: until 22/12 a greeting not made still closed the ear for his salute for 20 s: cap4_A_h, c1a_d2)
                self.greet_t = self.greeted_t[w.id] = b.ticks
                if b.rng.random() < 0.2:
                    s._schedule('salute', s._delay(1.0, 2.0, 0.5, 1.0), life=100, who=w.id, why='greet a real ally %d' % w.id)
                return

    # ---------------------------------------------------------------- the salute
    def start_salute(self, q):
        s, b = self.s, self.b
        s.proc = dict(kind='salute', k=0, t0=b.ticks, why=q['why'], who=q.get('who'), acts=[], q=q, mirror=q.get('mirror', False), held_k=None,
                      his=[], end_k=None, hold=q.get('hold') or (b.rng.randint(30, 50) if not s.test else 90), tries=0, ph='turn', pt=None)
        if q.get('who') is not None:
            self.done_t[q['who']] = b.ticks
        s.ev('social_salute', why=q['why'], to=q.get('who'), mirror=q.get('mirror', False),
             after=b.ticks - q['seen'] if q.get('seen') else None)
        b._shot_now = True
        return set(), (0.0, 0.0)

    def step_salute(self, ctx, snap, me, p):
        """Turned to him, SELECT until the bar is open, R pressed anew and held; until his ends (an answer) or for a while (a greeting)."""
        s, b, t, k = self.s, self.b, self.b.ticks, p['k']
        stand, still = b.layout.t.act_stand, (set(), (0.0, 0.0))
        p['acts'].append(me.act)
        him = next((w for w in snap.works if w.id == p['who']), None) if p['who'] is not None else None
        if him is not None:
            p['his'].append(him.act)
        if s._motion_of(me.act) is not None and t - p['t0'] < 160:
            p['pt'] = None                                  # a motion still plays: the salute waits for its end
            return still
        if p['mirror'] and p['end_k'] is None:
            p['broken'] = self.danger(snap, me, busy=True)
            if p['broken'] is not None:
                p['end_k'] = k                              # an enemy comes: the hand goes down
        if p['pt'] is None:
            p['pt'] = t
        age = t - p['pt']

        def go(x):
            p['ph'], p['pt'] = x, t
        ph = p['ph'] if p['end_k'] is None else 'down'
        if ph == 'turn':
            off = off_deg(me.facing, me.pos, him.pos) if him is not None else 0.0
            # a push of 2 ticks towards him, then rest until it is done: he answers 5 ticks late (pushes until he faced him ran past him, 39 and 62
            # degrees off at the end); it stops a running man, too: a running man gets no bar
            u = age % 8
            if u == 0 and (off > 15.0 or me.act != stand) and age < 32:
                p['push'] = him is not None
            elif u == 0:
                p['push'] = None
            if p.get('push') is not None and age < 32:
                return b._move_dir(snap, me, (him.pos[0] - me.pos[0], him.pos[2] - me.pos[2]), set()) if p['push'] and u < 2 else still
            go('bar')
            return {'select'}, (0.0, 0.0)
        if ph == 'bar':
            r = s.bar.read(ctx)
            if r is not None and r['state'] == OPEN:
                # (MPO classic takes no button on the tick its bar opens)
                if t - p.setdefault('open_t', t) >= (6 if getattr(b.layout.t, 'classic', False) else 1):
                    go('raise')
                    return {'select', 'rtrigger'}, (0.0, 0.0)
            elif r is None and age >= 8:                    # the bar cannot be read: by the time, as before
                go('raise')
                return {'select', 'rtrigger'}, (0.0, 0.0)
            elif age > 30:
                p['failed'], p['end_k'] = 'the command bar does not open', k
                return still
            return {'select'}, (0.0, 0.0)
        if ph == 'raise':
            if me.act in SALUTING:
                p['rise_t'] = t
                go('held')
            elif age >= 10:
                p['tries'] += 1
                if p['tries'] >= 3:
                    p['failed'], p['end_k'] = 'R gave no salute', k
                    return still
                p.pop('open_t', None)
                go('bar')                                   # R let go: only a new press counts
                return {'select'}, (0.0, 0.0)
            return {'select', 'rtrigger'}, (0.0, 0.0)
        if ph == 'held':
            if me.act == SALUTE_HELD and p['held_k'] is None:
                p['held_k'], p['off'] = k, int(off_deg(me.facing, me.pos, him.pos)) if him is not None else None
                p['up_t'] = t
                b._shot_now = True
            over = False
            if p['held_k'] is None:
                over = age > 40
            elif p['mirror']:
                # his salute as his remote work shows it, 0x2E for 0.15 s while he held it 4.5 s: his end counts only after 10 ticks
                # without it, and an answer is held 1.5 s at least
                p['his_off'] = 0 if him is not None and him.act in SALUTING else p.get('his_off', 0) + 1
                over = (p['his_off'] >= 10 and k - p['held_k'] >= 30) or k - p['held_k'] > 600
            else:
                over = k - p['held_k'] >= p['hold']
            if not over:
                return {'select', 'rtrigger'}, (0.0, 0.0)
            p['end_k'] = k
        # the hand comes down
        if me.act in SALUTING + (SALUTE_DOWN,) and k - p['end_k'] < 40:
            return still
        seq = []
        for a in p['his']:
            if not seq or seq[-1][0] != a:
                seq.append([a, 1])
            else:
                seq[-1][1] += 1
        ok = p['held_k'] is not None
        s.ev('social_salute_done' if ok else 'social_salute_failed', to=p['who'], mirror=p['mirror'], why=p.get('failed') or p.get('broken'),
             held_s=round((p['end_k'] - p['held_k']) * 0.05, 2) if ok else None, off_deg=p.get('off'), tries=p['tries'] + 1,
             after_s=round((p['up_t'] - p['q']['seen']) * 0.05, 2) if ok and p['q'].get('seen') else None,
             rise_s=round((p['rise_t'] - p['q']['seen']) * 0.05, 2) if ok and p['q'].get('seen') else None,
             his_held_s=round(sum(a == SALUTE_HELD for a in p['his']) * 0.05, 2) if p['his'] else None,
             acts=sorted(set(p['acts']))[:12], his_acts=seq[:20])
        if p['who'] is not None:
            self.done_t[p['who']] = t
        b._shot_now = True
        s.proc = None
        return still

    # ---------------------------------------------------------------- the pose at a round's end
    def start_pose(self, q):
        s, b = self.s, self.b
        if b.own is not None and getattr(b.own, 'ladder', False):
            s.ev('social_not_now', act='pose', why='on a ladder')
            return None
        won = b._round_won(b.snap)
        s.proc = dict(kind='pose', k=0, t0=b.ticks, why='round end: %s' % ('won' if won else 'lost'), pool=s.chat.pool('win' if won else 'lose'),
                      got=[], presses=0, acts=[], q=q, ph='rest', pt=b.ticks)
        s.ev('social_emote', motion=None, why=s.proc['why'], drawn=True)
        b._shot_now = True
        return set(), (0.0, 0.0)

    def step_pose(self, snap, me, p):
        s, b, t = self.s, self.b, self.b.ticks
        still, age, m = (set(), (0.0, 0.0)), t - p['pt'], s._motion_of(me.act)
        p['acts'].append(me.act)

        def go(x):
            p['ph'], p['pt'] = x, t

        def end(why=None):
            got = p['got']
            s.ev('social_emote_done' if got else 'social_emote_failed', motion=got[-1] if got else None, why=why or p['why'], drawn=True,
                 fits=bool(got) and got[-1] in p['pool'], got=got, presses=p['presses'], acts=sorted(set(p['acts']))[:12])
            b._shot_now = True
            s.proc = None
            return still
        if snap.room is None or snap.room.phase not in (3, 4):
            return end('the next round')
        if p['ph'] == 'rest':
            if m is not None:                               # one from before the end still plays
                p['pt'] = t
                return still
            if me.act == b.layout.t.act_stand and age >= 2:
                p['presses'] += 1
                go('press')
                return {'square'}, (0.0, 0.0)
            return end('he does not come to a stand') if age > 60 else still
        if p['ph'] == 'press':
            if age < 2:
                return {'square'}, (0.0, 0.0)
            go('look')
            return still
        if p['ph'] == 'look':
            if m is not None:
                p['got'].append(m)
                b._shot_now = True
                go('plays')
            elif age > 20:
                if p['presses'] >= 4:
                    return end('the game took no button')
                go('rest')
            return still
        if m is not None:
            return still
        if p['got'][-1] in p['pool'] or len(p['got']) >= 3 or t - p['t0'] > 160:
            return end()
        go('rest')
        return still

    # ---------------------------------------------------------------- the stand-in (test only)
    def mate_step(self, snap, me):
        """In front of the nearest teammate, his face in view, a salute of 4 s every 10 s, in danger too: what he does is what is tested."""
        s, b = self.s, self.b
        allies = [w for w in s._allies(snap) if not w.dead]
        if not allies or not me.facing:
            return None
        w = min(allies, key=lambda x: math.dist(x.pos, me.pos))
        d = math.dist(w.pos, me.pos)
        ready = b.ticks - self.done_t.get(w.id, -10 ** 6) >= 200 and me.stance == 'stand' and me.act != 0x3
        if ready and 1500 < d < 14000 and off_deg(w.facing, w.pos, me.pos) < 28 and self.sees(snap, me, w):
            return self.start_salute(dict(why='test: stand-in', who=w.id, hold=80))
        n = math.hypot(w.facing[0], w.facing[2]) or 1.0
        at = (w.pos[0] + 5000.0 * w.facing[0] / n, w.pos[1] - 1030.0, w.pos[2] + 5000.0 * w.facing[2] / n)
        if math.hypot(at[0] - me.pos[0], at[2] - me.pos[2]) < 1500:
            return b._move_dir(snap, me, (w.pos[0] - me.pos[0], w.pos[2] - me.pos[2]), set()) \
                if off_deg(me.facing, me.pos, w.pos) > 20 and b.ticks % 8 < 2 else (set(), (0.0, 0.0))
        q, _, _ = b.nav.near(at)
        if q is None:
            q = (w.pos[0], w.pos[1] - 1030.0, w.pos[2])
        if b.goal is None or b.goal_why != 'mate' or math.dist(b.goal, q) > 2500:
            b._set_goal(tuple(float(v) for v in q), 'mate')
        return b._move_to_goal(snap, me, b.level.skill(None), 'mate')
