# SPDX-License-Identifier: GPL-2.0-or-later
"""Seats of the host bot's room: one seat always free for a real player,
a doll leaves when a real player takes the last one and comes back as soon as two are free, dolls never play a round alone. The one that
leaves comes from the side with more players (the newest there), so that three against two is the worst a team rule sees.

The lobby proxy sees every join and leave the host's game reports (real players and
dolls) and the room's maximum. From them this module writes one small JSON file per doll
(the doll's brain reads it, the "seat signal") and a summary for the proxy's status (the doll manager reads it):

  <seat dir>/doll<n>.json   {"v": 1, "doll": n, "id": "0x6F00000n", "name", "time", "seq",
                             "room": bool, "in_room": bool, "play": bool, "real_players": k, "dolls_in_room": d,
                             "seats": s, "free_seats": f, "may_join": bool,
                             "leave": bool, "leave_reason": "seat" | "rename" | "room_ended" | null, "leave_since"}
  <seat dir>/doll<n>.reply.json   (written by the doll, optional) {"seq": k, "decline": "<why>"}: this doll cannot
                             leave now (it carries the Kerotan, it is its team's last player); the next newest goes.

A round with one playing member left ends 10 s later, and the player who has just come waits about 50 s for the next.
 So a seat order that would leave fewer than two playing (the host if he plays, the dolls that stay,
the real players who have their soldier) waits until the new player has his, 60 s after he came in at the latest.

Seats for joiners = the room's maximum less one (the host's own place; with HOST-ONLY the game sends the shown
maximum plus one). Dolls wanted = seats - real players - keep (keep = 1).
"""
import json
import os
import time

DECLINE_HOLD = 30.0          # a doll that declined is not asked again for this long
SOLDIER_WAIT = 60.0          # a doll whose leaving would end the round stays this long at most for a player who is still loading


class Seats:
    def __init__(self, room, seat_dir, keep=1, play_alone=False, clock=time.time, log=None):
        self.room = room
        self.dir = seat_dir
        self.keep = max(0, int(keep))
        self.play_alone = bool(play_alone)
        self.clock = clock
        self.log = log or (lambda s: None)
        self.state = {}              # uid -> {'leave', 'reason', 'since', 'seq', 'name_at_join', 'declined_until'}
        self.written = {}            # uid -> last dict written (without time)
        self.room_written = None     # room.json as last written (without its number and time)
        self.room_seq = 0
        self.names_stat = None       # players.json as last read
        self.teams = {}              # the host's brain's word on who is on which side: id -> 0 red, 1 blue (players.json)
        self.was_room = False
        self.joined_names = {}       # uid -> the name the doll had when it joined (a rename makes it leave)
        self.history = []            # (time, event) for the tests and the status

    # ---- the room's numbers
    def numbers(self):
        r = self.room
        maxp = r.settings['common']['maxPlayers'] if r.settings else 0
        seats = max(0, maxp - 1) if r.created and maxp else 0
        real = len(r.real)
        dolls = len(r.dolls)
        # With nobody real in the room the bots only wait, so the first player's own seat is left free as well: he finds two
        # free seats, no doll has to go when he comes, and a second player seconds later still gets in.
        counted = real if self.play_alone else max(real, 1)
        want = max(0, seats - counted - self.keep) if seats else 0
        return {'max_players': maxp, 'seats': seats, 'real_players': real, 'dolls_in_room': dolls,
                'dolls_wanted': want, 'free_seats': max(0, seats - real - dolls), 'host_plays': r.host_plays}

    def play(self):
        """Do the bots play? Only while a real player is in the room (or the test switch says so)."""
        return bool(self.room.created and (self.room.real or self.play_alone))

    def _st(self, uid):
        s = self.state.get(uid)
        if s is None:
            s = self.state[uid] = {'leave': False, 'reason': None, 'since': None, 'seq': 0, 'declined_until': 0.0}
        return s

    def _order(self, uid, reason):
        s = self._st(uid)
        if s['leave'] and s['reason'] == reason:
            return False
        s.update(leave=True, reason=reason, since=round(self.clock(), 3))
        s['seq'] += 1
        self.history.append((round(self.clock(), 3), 'leave 0x%08X %s' % (uid, reason)))
        self.log('seats: doll 0x%08X (%s) told to leave: %s' % (uid, self.room.doll_name(uid), reason))
        self.room.event('doll_leave_order', id='0x%08X' % uid, reason=reason, name=self.room.doll_name(uid))
        return True

    def _clear(self, uid):
        s = self._st(uid)
        if s['leave']:
            s.update(leave=False, reason=None, since=None)
            s['seq'] += 1

    def _declined(self, uid):
        """A reply file of this doll for its current order: the doll stays, the next newest is asked."""
        s = self._st(uid)
        if not s['leave'] or not self.dir:
            return False
        try:
            with open(os.path.join(self.dir, 'doll%d.reply.json' % self.n(uid))) as f:
                rep = json.load(f)
        except (OSError, ValueError):
            return False
        if rep.get('seq') == s['seq'] and rep.get('decline'):
            s['declined_until'] = self.clock() + DECLINE_HOLD
            self.log('seats: doll 0x%08X declined to leave (%s)' % (uid, rep.get('decline')))
            self.room.event('doll_leave_declined', id='0x%08X' % uid, why=str(rep.get('decline'))[:40])
            s.update(leave=False, reason=None, since=None)
            s['seq'] += 1
            return True
        return False

    def n(self, uid):
        lo = next((lo for lo, hi in self.room.ids.ranges if lo <= uid <= hi), None)
        return uid - (lo - 1) if lo is not None else uid & 0xFF

    def _round_would_end(self, need, now):
        """Would `need` more dolls leaving end the round while a real player is still on his way to his soldier?"""
        r = self.room
        ready = [u for u in r.real if u in r.real_ready]
        playing = (1 if r.host_plays else 0) + len([u for u in r.dolls if not self._st(u)['leave']]) - need + len(ready)
        return playing < 2 and any(u not in r.real_ready and 0 <= now - (r.real_since.get(u) or 0) < SOLDIER_WAIT for u in r.real)

    # ---- one evaluation (called after every room change and twice a second)
    def update(self):
        self.read_names()
        r = self.room
        now = self.clock()
        num = self.numbers()
        if r.created:
            self.was_room = True
            for uid, d in r.dolls.items():
                self.joined_names.setdefault(uid, r.doll_name(uid))
            for uid in [u for u in self.joined_names if u not in r.dolls]:
                del self.joined_names[uid]
            for uid in r.dolls:
                self._declined(uid)
            # a doll renamed while in the room leaves and comes back under its new name (A8)
            for uid in r.dolls:
                if r.doll_name(uid) != self.joined_names.get(uid):
                    self._order(uid, 'rename')
            # seats: the dolls beyond the wanted number leave, from the bigger side, the newest first (not one that declined)
            if num['seats']:
                excess = len(r.dolls) - num['dolls_wanted']
                leaving = [u for u in r.dolls if self._st(u)['leave']]
                need = excess - len(leaving)
                if need > 0 and self._round_would_end(need, now):
                    pass                                            # the next evaluation looks again
                elif need > 0:
                    for _ in range(need):
                        cands = [u for u in r.dolls if not self._st(u)['leave'] and self._st(u)['declined_until'] <= now]
                        if not cands:
                            break
                        self._order(max(cands, key=lambda u: (self._more(u), r.dolls[u].get('since') or 0)), 'seat')
                elif excess <= 0:
                    for uid in r.dolls:
                        if self._st(uid)['reason'] == 'seat':
                            self._clear(uid)
            # a doll no longer in the room has no order left (it left, or its old room ended)
            for uid, s in self.state.items():
                if uid not in r.dolls and s['leave']:
                    self._clear(uid)
        elif self.was_room:
            self.was_room = False
            for uid in list(self.state) + [u for u in self.joined_names]:
                self._order(uid, 'room_ended')
            self.joined_names.clear()
        else:
            for uid, s in self.state.items():
                if s['leave'] and s['reason'] == 'room_ended' and now - (s['since'] or now) > 120:
                    self._clear(uid)
        self.write(num)
        return num

    def _more(self, uid):
        """How many more play on this doll's side than on the other, those already told to leave not counted. 0 where the sides are not known."""
        mine = self.teams.get(uid)
        if mine not in (0, 1):
            return 0
        here = [self.teams.get(u) for u in list(self.room.real) + [u for u in self.room.dolls if not self._st(u)['leave']]]
        return here.count(mine) - here.count(1 - mine)

    def signal(self, uid, num):
        r = self.room
        s = self._st(uid)
        in_room = uid in r.dolls
        may_join = r.created and not in_room and not s['leave'] and \
            num['dolls_in_room'] < num['dolls_wanted']
        return {'v': 1, 'doll': self.n(uid), 'id': '0x%08X' % uid, 'name': r.doll_name(uid), 'seq': s['seq'],
                'room': bool(r.created), 'in_room': in_room, 'play': self.play(),
                'real_players': num['real_players'], 'dolls_in_room': num['dolls_in_room'], 'seats': num['seats'],
                'free_seats': num['free_seats'], 'may_join': bool(may_join),
                'leave': s['leave'], 'leave_reason': s['reason'], 'leave_since': s['since']}

    def _put(self, name, obj):
        path = os.path.join(self.dir, name)
        try:
            os.makedirs(self.dir, exist_ok=True)
            tmp = path + '.tmp'
            with open(tmp, 'w') as f:
                json.dump(obj, f)
            os.replace(tmp, path)
        except OSError as e:
            self.log('seats: %s not written (%s)' % (path, e))

    def write_room(self):
        """room.json: the real players who are in the room now, for the host's brain (the project's notes). Ids only: the
        game keeps the same id beside the player's name (player set +0xC0), so no name has to be matched or stored here."""
        r = self.room
        real = [{'id': u, 'since': r.real_since.get(u)} for u in r.real] if r.created else []
        now = {'room': bool(r.created), 'play': self.play(), 'real': real}
        if now != self.room_written:
            self.room_written = now
            self.room_seq += 1
            self._put('room.json', dict(now, v=1, seq=self.room_seq, time=round(self.clock(), 3)))

    def read_names(self):
        """players.json: {"v": 1, "names": {"<id>": "<name>"}}, written by the host's brain from the game's player sets. The
        lobby gives the proxy a joiner's id only, so his name in status.json and in the events comes from here."""
        if not self.dir:
            return
        try:
            path = os.path.join(self.dir, 'players.json')
            st = os.stat(path)
            if (st.st_mtime_ns, st.st_size) == self.names_stat and not any(u not in self.room.real_names for u in self.room.real):
                return
            with open(path) as f:
                d = json.load(f)
            names = d.get('names') or {}
            self.teams = {int(u): t for u, t in (d.get('teams') or {}).items()}
            self.names_stat = (st.st_mtime_ns, st.st_size)
            for u in self.room.real:
                n = names.get(str(u))
                if isinstance(n, str) and n and self.room.real_names.get(u) != n[:16]:
                    self.room.real_names[u] = n[:16]
                    self.room.changed = True
        except (OSError, ValueError, AttributeError):
            return                     # not there, or not whole: as without it

    def write(self, num):
        if not self.dir:
            return
        self.write_room()
        uids = set(self.state) | set(self.room.dolls)
        for uid in uids:
            sig = self.signal(uid, num)
            if self.written.get(uid) == sig:
                continue
            self.written[uid] = sig
            out = dict(sig, time=round(self.clock(), 3))
            self._put('doll%d.json' % sig['doll'], out)

    def status(self):
        num = self.numbers()
        num['keep'] = self.keep
        num['play'] = self.play()
        num['orders'] = {('0x%08X' % u): {'reason': s['reason'], 'since': s['since']}
                         for u, s in self.state.items() if s['leave']}
        return num
