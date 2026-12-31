# SPDX-License-Identifier: GPL-2.0-or-later
"""The second rocket: the RPG-7 is loaded while nobody is about.

A soldier carries one rocket in the tube and one or two more. Until 22/12 nobody loaded them: of 48 empty tubes in the rooms of that day none was filled,
 and the combo was still begun with an empty one, whose loading takes 1.5 to 2 s in front of the enemy (m53: dead in it). Now, as a player does between
two fights: the RPG-7 to hand, raised, SQUARE (brain/mpo_brain.py, _reload), and the main gun again once the tube is full. That the same two buttons load
it as a rifle is a GUESS until a room shows `rocket_loaded`."""
LONGEST = 140                           # ticks for all of it (loading 29 to 43 by the grade, the wheel, raising it)
AGAIN = 600


class Rocket:
    def __init__(self, brain, rpg7, saa):
        self.b, self.rpg7, self.saa = brain, rpg7, saa
        self.proc, self.next = None, 0

    def maybe(self, snap, me, sk):
        """Starts it: a level that plays the combo, an empty tube, a rocket and an SAA left, roaming or on an old trace, nobody seen or heard for 5 s."""
        b = self.b
        row = next((x for x in b.loadout if x[1] == self.rpg7), None)
        if self.proc is not None or b.ticks < self.next or not sk.rpg_saa or row is None or row[3] or not row[4] \
                or not any(x[1] == self.saa and (x[3] or x[4]) for x in b.loadout) or b.mode not in ('roam', 'hunt') or b.equip is not None \
                or me.dead or me.fpv or me.stance != 'stand' or b.hit_tick > 0 and b.ticks - b.hit_tick < 200 \
                or any(b.ticks - c.tick < 100 for c in b.perc.contacts.values()):
            return False
        self.next, self.proc = b.ticks + AGAIN, dict(t=b.ticks, had=False)
        b.event('rocket_load', reserve=row[4])
        b._select(row[0], 'load the rocket')
        return True

    def step(self, snap, me, vis):
        """The next tick of it as (buttons, stick), or None when it is not at work."""
        b, p = self.b, self.proc
        if p is None:
            return None
        if me.dead:
            self.proc = None
            return None
        age = b.ticks - p['t']
        p['had'] = p['had'] or b.weapon[0] == self.rpg7
        full = p['had'] and b.weapon[0] == self.rpg7 and b.weapon[1]
        if vis or full or age > LONGEST:
            b.event('rocket_loaded' if full else 'rocket_not_loaded', ticks=age, why=None if full else 'an enemy in sight' if vis else 'too long', had=p['had'])
            self.proc = None
            s = b._main_gun_slot()
            if s is not None:
                b._select(s, 'after the rocket')
        return set(), (0.0, 0.0)
