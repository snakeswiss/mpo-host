# SPDX-License-Identifier: GPL-2.0-or-later
"""How the bots wait while no real player is in the room (the project, 21/12: the dolls wait in the room, as MGO1's do).

A doll does not answer its rule card (every rule) nor TEAM SELECT (team rules). In DEATHMATCH the card closes by itself 30 s
after it came up, and after a restarted round there is none:
 the doll then has a soldier, the round's clock runs, and both bots stand in the field with
nothing to shoot at (MpoBrain._play); rounds end 0 to 0 and the rotation goes on. The host bot alone stands in its round as
every lone host does: its clock never ran in 47 rooms of 47. In a team rule TEAM SELECT stays open: two dolls stayed there
534 and 479 s, the round's clock stood and the map did not change.

As soon as somebody real is accepted (the seat signal's `play`, the proxy's word), the card and the team are answered; he
himself still loads the map then (map to spawn: 10 to 67 s, median 36 s, 130 joins). When the last real player
leaves in the middle of a round, the dolls stand until it ends (MpoBrain._play) and wait at the next card.

EJECT FOR BEING INACTIVE is a 300 s timer in each guest's own game, 0 at any button, never the host's:
 one direction button a minute, which chooses nothing on the card nor in TEAM SELECT."""

NOT_A_MAP = ('ntmenu2', 'ntconnect', 'title', 'briefing', 'init', '', None)


class Waiting:
    PRESS_EVERY = 1200                   # ticks: a button a minute

    def __init__(self, brain):
        self.b = brain
        self.since = None                # tick the wait at the card began

    def play(self):
        """False only when it is known that nobody real is in the room; not known = play on, as before. A doll by its seat
        file, the host bot by the proxy's room file (`play` in it: true too when test dolls play alone)."""
        b = self.b
        if b.seat_file:
            return b.seat.get('play', True) is not False
        if b.room_file and b.host:
            real = b._room_real()
            return True if real is None else bool(real) or bool(b.room_play)
        return True

    @staticmethod
    def _on_map(snap):
        return bool(snap is not None and snap.ok and snap.room and snap.stage not in NOT_A_MAP)

    def cut_join(self, snap):
        """A doll on the map whose join script still runs: the script's last presses would answer the card."""
        return not self.b.host and self._on_map(snap) and not self.play()

    def hold(self, snap):
        """True while a doll without a soldier waits: the card and TEAM SELECT stay unanswered."""
        b = self.b
        if b.host or not self._on_map(snap):
            return False
        if self.play():
            if self.since is not None:
                b.event('wait_over', secs=round((b.ticks - self.since) / 20.0), phase=snap.room.phase)
                self.since = None
            return False
        if snap.in_match or snap.room.phase not in (1, 2):
            return False                 # in a round still running, or its results: those are put away as always
        if self.since is None:
            self.since = b.ticks
            b.event('waiting_for_a_player', stage=snap.stage, rule=snap.rule)
        if (b.ticks - self.since) % self.PRESS_EVERY == self.PRESS_EVERY - 1:
            b.taps.tap('left')
        return True
