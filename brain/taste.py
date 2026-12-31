# SPDX-License-Identifier: GPL-2.0-or-later
"""A taste profile per doll (COVERAGE 4.2 item 11): two dolls of the same level do not chat, taunt, salute or look
at the menus alike. Drawn once from the doll's own name (the same name always gets the same taste), so a regular
player meets the same "person" again. Taste changes how often and which way a doll does an optional thing; never
what it may know, never the game's rules, never its combat level (levels.py owns that).

Used by brain/social.py and brain/chatter.py. The combat fields at the end (strafe_ticks, crouch_rate, burst_scale,
roam_bias) are offered to brain/mpo_brain.py (the BRAIN part's) as hooks; nothing here reads them."""
import random
import zlib

# motion table indexes: 0 BOW, 1 WAVE, 2 PROVOKE, 3 VICTORY, 4 BITTER DEFEAT, 5 RIGHT ON!, 6 GOOD
# SENSE, 7 PURE HAPPINESS, 8 SHRUG, 9 NO WAY, 10 HERO1, 11 HERO2, 12 HERO3, 13 HERO4, 14 HERO5, 15 HERO?
BOW, WAVE, PROVOKE, VICTORY, DEFEAT, RIGHT_ON, GOOD_SENSE, HAPPY, SHRUG, NO_WAY = range(10)
HEROES = (10, 11, 12, 13, 14)

# the pools a taste orders: the first motion the doll's save offers is played (social._start_motion)
POOLS = {
    'taunt': (PROVOKE, GOOD_SENSE, VICTORY) + HEROES + (BOW,),
    'win': (VICTORY, RIGHT_ON, HAPPY) + HEROES + (BOW,),
    'lose': (DEFEAT, NO_WAY, SHRUG, BOW),
    'thanks': (RIGHT_ON, BOW, WAVE),
    'sorry': (BOW, SHRUG),
    'greet': (WAVE, BOW),
}

# the words a doll may type in the chat window (lead's default D8 b): short, what players type; one spelling per doll
TYPED = {
    'gg': ('gg', 'gg', 'GG', 'gg!'),
    'zero': ('0',),
    'sorry': ('sry', 'sorry', 'srry'),          # no space on the keyboard page
    'thanks': ('ty', 'thx', 'thanks'),
    'nice': ('nice', 'gj', 'nice!'),
}


class Taste:
    def __init__(self, key):
        self.key = str(key)
        r = random.Random(zlib.crc32(self.key.encode('utf-8', 'replace')))
        self.chatty = round(r.uniform(0.35, 1.0), 2)       # optional lines and motions
        self.polite = round(r.uniform(0.2, 1.0), 2)        # THANKS, SORRY, GOOD GAME, congratulations
        self.cocky = round(r.uniform(0.4, 1.3), 2)         # taunts, the T-bag, the "0", "SHOW ME WHAT YOU GOT!"
        self.humble = round(1.3 - self.cocky, 2)           # "YOU GUYS ARE TOO GOOD", a bow
        self.typer = round(r.choice((0.0, 0.0, 0.2, 0.5, 0.8)), 2)   # typed chat instead of the preset
        self.curious = round(r.choice((0.0, 0.05, 0.12, 0.25)), 2)   # a look at the pause menu when dead
        self.salute_keen = round(r.uniform(0.75, 1.15), 2)
        self.jitter = round(r.uniform(0.85, 1.2), 2)       # its social delays
        self.motions = {k: self._order(r, v) for k, v in POOLS.items()}
        self.words = {k: r.choice(v) for k, v in TYPED.items()}
        # combat hooks offered to the brain (not used here)
        lo = r.randint(5, 9)
        self.strafe_ticks = (lo, lo + r.randint(8, 14))   # STRAFF: ticks before changing side
        self.crouch_rate = round(r.uniform(0.6, 1.5), 2)   # STRAFF crouch / stand, times the level's
        self.burst_scale = round(r.uniform(0.85, 1.2), 2)  # burst lengths, times the level's
        self.roam_bias = round(r.uniform(0.0, 1.0), 2)     # 0 prefers the spawn places, 1 the choke and sniper spots

    @staticmethod
    def _order(r, pool):
        """A doll's own order of a pool: most dolls keep the pool's own first motion first (PROVOKE, VICTORY, BITTER
        DEFEAT ...), the others put another favourite first; the rest shuffled; the last one (the fallback every save
        has, BOW or WAVE) stays last."""
        head, mid, last = pool[0], list(pool[1:-1]), pool[-1]
        r.shuffle(mid)
        if r.random() < 0.4 and mid:
            head, mid[0] = mid[0], head
        return (head,) + tuple(mid) + (last,)

    def p(self, base, trait='chatty', lo=0.0, hi=1.0):
        """A probability scaled by one of its traits, kept within [lo, hi]."""
        v = base * getattr(self, trait)
        return max(lo, min(hi, v))

    def delay(self, ticks):
        return int(ticks * self.jitter)

    def typed(self, kind):
        return self.words.get(kind)

    def summary(self):
        return dict(key=self.key, chatty=self.chatty, polite=self.polite, cocky=self.cocky, typer=self.typer,
                    curious=self.curious, salute_keen=self.salute_keen, jitter=self.jitter,
                    taunt=list(self.motions['taunt'][:3]), words=dict(self.words), strafe_ticks=list(self.strafe_ticks),
                    crouch_rate=self.crouch_rate, burst_scale=self.burst_scale, roam_bias=self.roam_bias)
