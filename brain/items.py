# SPDX-License-Identifier: GPL-2.0-or-later
"""The doll's items (COVERAGE 4.2 item 5): which one it has in hand, and when.

Measured by RE; on the other discs by the same fields (game.py says which are
read in the code and which only carried over), no run there yet:
- a soldier's four equipment slots hold weapons and items alike; an item is a holder instance with flag 1, its id in the
  id byte; the slot order is the wheel's (UP, RIGHT, DOWN, LEFT); a weapon and an item can be in hand together;
- CIRCLE held, the slot's direction tapped, CIRCLE released: in hand (work+0xEAC = id << 8); the same again: put away;
- 7 thermal goggles, 8 night vision, 9 mine detector, 20 stealth camouflage run on a counter (+0x1C) that drains while
  they are on (the camouflage lasts about 18 s in all and was not refilled within a minute, thermal goggles about 2
  minutes); 10 body armour is passive and does not drain; 11 the cardboard box is worn at once (action 0x5B);
- MPO+ takes medical kits, rations and pentazemin (1 to 5) out of the slots online: nothing heals there.
Not used by the brain yet: 6 binoculars, 8 night vision, 9 mine detector.

When is the brain's choice, by what a player would know: stealth camouflage, sparingly, while it closes in on somebody
it knows of within 25 m or carries the Kerotan; thermal goggles when hit by nobody in sight; the box at a `hide` order's place, nobody in sight; the
armour otherwise."""
from .geometry import dist2d

THERMAL, ARMOUR, BOX, STEALTH = 7, 10, 11, 20
DRAINS = (THERMAL, 8, 9, STEALTH)
ACT_BOX = 0x5B
LOW = 5                          # a counter this low is left alone


class Items:
    def __init__(self, brain):
        self.b = brain
        self.have = []                       # [(slot, id, counter)]
        self.test = None                     # test only: these items in hand in turn, 40 s each (0 = none)
        self.fails, self.next, self.asked = 0, 0, None
        self.keep, self.keep_until = 0, -1
        self.used = set()

    def read(self, raw, barred=()):
        """raw: the holder's four instances (4 x 0x2C); barred: the ids the room prohibits."""
        self.have = [(i, raw[0x2C * i + 0x10], int.from_bytes(raw[0x2C * i + 0x1C:0x2C * i + 0x20], 'little'))
                     for i in range(4) if raw[0x2C * i] & 3 == 1 and raw[0x2C * i + 0x10] and raw[0x2C * i + 0x10] not in barred]

    def _slot(self, k):
        return next((s for s, i, c in self.have if i == k and (k not in DRAINS or c > LOW)), None)

    def wish(self, snap, me):
        """(item id or 0, why)."""
        b = self.b
        if self.test is not None:
            return self.test[(b.ticks // 800) % len(self.test)], 'test'
        seen = bool(b.perc and b.perc.visible())
        if b.level.now(None) < 3.5:
            return self._worn(0, 'level')
        if b.cmd_order and b.cmd_order['kind'] == 'hide' and b.mode == 'order' and not seen and self._slot(BOX) is not None \
                and b.ticks - b.hit_tick > 100 and b.ticks - getattr(b, 'order_still_t', b.ticks) > 60:
            return BOX, 'hiding on order'
        if not seen and b.hit_tick > 0 and b.ticks - b.hit_tick < 60 and self._slot(THERMAL) is not None:
            return self._hold(THERMAL, 160, 'hit, nobody in sight')
        near = b.cap_state == 'carry' or (b.mode == 'hunt' and b.perc and any(
            b.ticks - c.tick < 60 and dist2d(c.pos, me.pos) < 25000 for c in b.perc.known(b.ticks)))
        if near and self._slot(STEALTH) is not None:
            return self._hold(STEALTH, 60, 'carrying' if b.cap_state == 'carry' else 'closing in')
        if b.ticks < self.keep_until and self._slot(self.keep) is not None:
            return self.keep, 'kept'
        return self._worn(ARMOUR if self._slot(ARMOUR) is not None else 0, 'default')

    def _hold(self, k, ticks, why):
        self.keep, self.keep_until = k, self.b.ticks + ticks
        return k, why

    @staticmethod
    def _worn(k, why):
        return k, why

    def step(self, snap, me):
        """Starts the wheel for the wished item when it is safe (a second still, no shot), or puts a wrong one away; the
        wheel itself runs in MpoBrain._equip. Returns True when it started one."""
        b = self.b
        hand = getattr(me, 'item', None)
        if hand is None or b.equip is not None or b.gren is not None or b.ticks < self.next or me.dead or me.fpv:
            return False
        if self.asked is not None:
            k, was = self.asked
            self.asked = None
            ok = hand == k
            self.fails = 0 if ok else self.fails + 1
            b.event('item_in_hand' if ok else 'item_not_taken', item=hand, asked=k, before=was)
            if not ok and self.fails >= 3:
                self.next = b.ticks + 600                # three wheels for nothing: not before 30 s
                self.fails = 0
                return False
        boxed = me.act == ACT_BOX
        busy = b.fight is not None or (b.perc and b.perc.visible())
        if busy and not (boxed or self.test is not None):
            return False
        k, why = self.wish(snap, me)
        if busy and boxed and self.test is None:
            k, why = 0, 'an enemy in sight'
        if k == hand or (k == 0 and hand not in DRAINS + (BOX,)):
            return False
        slot = self._slot(k) if k else next((s for s, i, c in self.have if i == hand), None)
        if slot is None:
            return False
        d = b.WHEEL[slot]
        b.equip = dict(slot=slot, why='item', item=k, steps=b._wheel_steps(d), n=0, wait=6,
                       t=b.ticks)
        self.asked, self.next = (k, hand), b.ticks + 30
        b.event('select_item', item=k, hand=hand, slot=slot, dir=d, why=why, counters=[(i, c) for s, i, c in self.have])
        return True
