# SPDX-License-Identifier: GPL-2.0-or-later
"""The host bot's EJECT PLAYER (`kick NAME` in its command file, and the black / white lists): the right player or nobody.

m26: `kick BOT BRDOLLB` ejected BOT BRDOLLA (counted presses on the wrong row, found by BRAIN in the kill
feed and the lobby's log), and the brain's verdict did not see it. Hence:
- OFF by default: orders and lists are refused with an event until a run proves the row check (`allow`, run.py
  --allow-kick, for that run);
- the row is chosen by brain/playerlist.py (shared with SEND EJECTION WARNING): the list's own cursor, the player's id
  under it, read again at the YES / NO dialog; no press on a guess;
- the verdict is WHO was nominated, ejected or left (the game's kill feed: 0x31 from = the nominee, 0x14 to = the
  ejected, 0x33 from = the nominee voted down, MEMORY_MAP 16.3; and the characters present), never "a name is gone": a
  member who left keeps his name in the player sets (m8). Anybody else ejected = `kick_wrong_player`, and every later
  kick of this run is refused."""
from .pausemenu import PauseMenu
from .social import Board

NOMINATED, EJECTED, VOTED_DOWN = 0x31, 0x14, 0x33
CHECK_TICKS = 300            # 15 s after the last press: a vote runs 5 s
KICK_TRIES = 4               # as mpo_brain's
GONE_TICKS = 60              # no character for 3 s: he left (a dead player keeps his)


class Kick:
    def __init__(self, brain):
        self.b = brain
        self.allow = False
        self.locked = None                   # why no kick is made any more in this run
        self.board = None
        self.menu = PauseMenu(brain)
        self.told = None
        self.test_hold = 0                   # test only: the list left open this many ticks before a row is chosen

    def refusal(self):
        if self.locked:
            return self.locked
        if not self.allow:
            return 'kick is off until the EJECT PLAYER row check is proven in a match'
        if self.b.host is False:
            return 'not the host bot'
        if not self.menu.known():               # (MPO classic by the map's stage module, read by RE; no KICK TYPE there: YES ejects)
            return 'no EJECT PLAYER list known on this disc'
        return None

    def order(self, name, how):
        """True when the kick may be queued; else `kick_refused`, once per name and reason."""
        why = self.refusal()
        if why is None:
            self.b.event('kick_order', name=name, how=how)
            return True
        key = (name.lower(), how, why)
        if how == 'command' or key != self.told:
            self.told = key
            self.b.event('kick_refused', name=name, how=how, why=why)
        return False

    # ---- the procedure ---------------------------------------------------------------------------------------------
    def start(self, ctx, snap, target):
        b = self.b
        if self.board is None and b.layout.t.msg:
            self.board = Board(b.layout.t.msg)
        if self.board is not None:
            self.board.new(ctx)              # learn what the slots hold now: only later lines count
        st = self.menu.host_row('EJECT PLAYER')
        pick = b.playerlist.steps()
        if self.test_hold:
            pick[2:2] = [('gate', 'never', self.test_hold)]       # scores may change meanwhile (the proof run)
        st += pick
        how = 'HOST-ONLY MENU, EJECT PLAYER, the player, each by the bar and id the game holds; LEFT + CIRCLE'
        names = {p.id: p.name for p in snap.psets.values() if p.name}
        here = {w.id for w in snap.works if w.id not in (snap.my_id, 0xFF)}
        b.event('kick_start', name=target.name, pid=target.id, others=sorted((i, names.get(i)) for i in here), how=how,
                kick_type=self._type(snap))
        b._shot_now = True
        return {'kind': 'kick', 'try': 1, 'how': how, 't': b.ticks, 'steps': st, 'name': target.name, 'row': None,
                'pid': target.id,
                'here': here, 'names': names, 'lines': [], 'absent': {}, 'scores0': self._scores(snap)}

    @staticmethod
    def _scores(snap):
        """[(player id, points, kills, deaths)] now: to compare with the list's order."""
        return [(p.id, p.round[5], p.round[0], p.round[1]) for p in snap.psets.values() if p.name]

    @staticmethod
    def _type(snap):
        s = snap.set22 or b''
        return None if len(s) <= 5 else 'vote' if s[5] == 1 else 'immediate'

    def watch(self, ctx, snap, rp):
        """Every tick of the procedure: the ejection lines, who has no character any more, and whether the ordered id
        still is the ordered player (an id is given again to the next one who joins)."""
        b = self.b
        if self.board is not None and b.ticks % 5 == 0:
            rp['lines'] += [(r['code'], r['sender'], r['target']) for r in self.board.new(ctx) if r['list'] == 2]
        now = {w.id for w in snap.works}
        for i in rp['here']:
            rp['absent'][i] = 0 if i in now else rp['absent'].get(i, 0) + 1
        p = snap.psets.get(rp['pid'])
        if rp['steps'] and 'closing' not in rp and (p is None or p.name != rp['name'] or rp['absent'].get(rp['pid'], 0) >= GONE_TICKS):
            del rp['steps'][:]
            rp['aborted'] = 'the player of id %d is not %s any more' % (rp['pid'], rp['name'])

    def verdict(self, rp, waited):
        """(event, details) or None while it is still open."""
        pid, lines = rp['pid'], rp['lines']
        ejected = [t for c, s, t in lines if c == EJECTED]
        named = [s for c, s, t in lines if c == NOMINATED]
        wrong = [i for i in ejected + named if i != pid]
        if wrong:
            return 'kick_wrong_player', dict(got=sorted({(i, rp['names'].get(i)) for i in wrong}),
                                             ejected=any(i != pid for i in ejected))
        if pid in ejected:
            return 'kick_done', dict(proof='kill feed: ejected')
        if rp.get('aborted'):
            return 'kick_refused_wrong_row', dict(why=rp['aborted'])
        if pid in [s for c, s, t in lines if c == VOTED_DOWN]:
            return 'kick_voted_down', {}
        gone = [i for i, n in rp['absent'].items() if n >= GONE_TICKS]
        if gone and waited >= GONE_TICKS:
            # no 0x14 line: he may have left by himself, and so may another player
            if pid in gone:
                return 'kick_target_left', dict(proof='no character any more, no ejection line')
            if waited >= CHECK_TICKS:
                return 'kick_other_left', dict(left=[(i, rp['names'].get(i)) for i in gone])
        return ('kick_failed', {}) if waited >= CHECK_TICKS else None

    def verify(self, ctx, snap, rp):
        """After the last press (or an abort): the verdict, then the menus closed. True while it owns the pad."""
        b = self.b
        if 'closing' not in rp:
            v = self.verdict(rp, b.ticks - rp['verify'])
            if v is None:
                return True
            kind, more = v
            rp['closing'] = b.ticks
            b.event(kind, name=rp['name'], pid=rp['pid'], row=rp.get('row'), cursor=rp.get('cursor'),
                    confirmed=rp.get('confirmed_row'), kick_type=self._type(snap), lines=rp['lines'][:12],
                    secs=round((b.ticks - rp['t']) / 20.0, 1), scores=self._scores(snap), scores0=rp['scores0'], **more)
            b._shot_now = True
            n = rp['name'].lower()
            if kind == 'kick_wrong_player':
                self.locked = 'a kick reached the wrong player in this run'
                b.kick_q = []
            elif kind in ('kick_failed', 'kick_refused_wrong_row'):
                if snap.room is None or snap.room.phase == 2:       # (a round that ended meanwhile closed the menu: no try of his)
                    b.kick_fail[n] = b.kick_fail.get(n, 0) + 1
                if b.kick_fail.get(n, 0) < KICK_TRIES:
                    b.kick_q.append(rp['name'])       # once more, checked all over again
            rp['steps'] = self.menu.close()           # by the menu's own state; back here when it is closed
            return True
        if b.taps.q or b.ticks - rp['closing'] < 20:
            return True
        b.room_proc = None
        b.kick_cool = b.ticks + 200
        return True
