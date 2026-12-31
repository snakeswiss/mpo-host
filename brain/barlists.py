# SPDX-License-Identifier: GPL-2.0-or-later
"""The command bar's MOTION list and radio calls (MPO+), step by step from what the game holds; nothing is counted.

The bar's actor and its popup are found by squadbar.py (the member change uses the same popup). +0x44 = the bar's state:
0 closed, 1 open while SELECT is held, 2 a radio category chosen, 7 the MOTION list, 3 for a tick while a list closes;
+0xDE0 how many motions this save offers, +0xDE4 their numbers in the list's order. The popup's list is of the pause
menu's class: the row the bar is on, each row's id = the motion's number (the unused rows are greyed, 0x18). CIRCLE writes
the number to the "requested motion" word.


Before (until 21/12) SELECT was held 5 ticks, SQUARE pressed 2, DOWN pressed as many times as motions stand before the
wanted one, then CIRCLE: a press the game dropped played another motion, or walked with the list open."""
from .pausemenu import SKIP, u32
from .squadbar import BAR_CODE

CLOSED, OPEN, RADIO, MOTIONS = 0, 1, 2, 7


class BarLists:
    OPEN_TICKS, LIST_TICKS, PICK_TICKS, CLOSE_TICKS = 30, 24, 80, 60
    SHUT_KEY = 'cross'                  # closes the list in 5 ticks; TRIANGLE and START do nothing there

    def __init__(self, brain):
        self.b = brain

    def read(self, ctx):
        """{state, motions: [numbers in the list's order], list: {row, rows, focus} or None} or None (not readable)."""
        try:
            sb = self.b.squadbar
            a = sb._find(ctx)
            if a is None:
                return None
            if sb.code is not BAR_CODE:                  # MPO classic: the state alone (0 to 3, the same numbers)
                state = u32(ctx, a + 0x44)
                return dict(state=state, motions=[], list=None) if state <= 3 else None
            state, n = u32(ctx, a + 0x44), u32(ctx, a + 0xDE0)
            if state > 7 or n > 16:
                return None
            ids = [u32(ctx, a + 0xDE4 + 4 * i) for i in range(n)]
            return dict(state=state, motions=ids if all(i < 16 for i in ids) else [],
                        list=sb._list(ctx, a) if state == MOTIONS else None)
        except Exception:  # noqa: BLE001 (a read across a stage change)
            return None

    @staticmethod
    def _press(p, t, key, also=(), ticks=2):
        """`key` held 2 ticks from now on (with `also`)."""
        p['key'], p['press_t'], p['also'], p['hold'] = key, t, set(also), ticks
        return {key} | p['also']

    def _held(self, p, t):
        """The press going on, or None."""
        return {p['key']} | p['also'] if p.get('key') and t - p['press_t'] < p.get('hold', 2) else None

    def motion(self, ctx, p):
        """One tick of playing a motion; p['want'] = the wanted motions, the best first. (buttons held, None) while it goes
        on, (.., 'sent') once the game has taken p['motion'], (.., why not) otherwise, with the list closed again."""
        t = self.b.ticks
        ph = p.setdefault('phase', 'open')
        age = t - p.setdefault('pt', t)
        hold = self._held(p, t)
        if hold is not None:
            return hold, None
        r = self.read(ctx)
        if r is None:
            return set(), None if age < 10 else 'the command bar cannot be read'
        since = t - p.get('press_t', -99)

        def go(x):
            p['phase'], p['pt'] = x, t
        if ph == 'open':
            if r['state'] == MOTIONS:
                go('pick')
                return set(), None
            if r['state'] == OPEN and since >= 6:
                return self._press(p, t, 'square', ('select',)), None
            if age > self.OPEN_TICKS + self.LIST_TICKS:
                return set(), 'the MOTION list does not open' if p.get('key') else 'the command bar does not open'
            return {'select'}, None
        if ph == 'pick':
            if r['state'] != MOTIONS:
                return set(), 'the MOTION list closed'
            lst = r['list']
            if age > self.PICK_TICKS:
                return self._shut(p, go, 'the MOTION list does not follow')
            if not lst or not lst['focus'] or since < 5:
                return set(), None
            free = [i for i, f in lst['rows'] if not f & (SKIP | 0x8)]
            p['motion'] = next((i for i in p['want'] if i in free), None)
            if p['motion'] is None:
                return self._shut(p, go, 'not in the MOTION list')
            want = [i for i, _ in lst['rows']].index(p['motion'])
            p['row'] = lst['row']
            if lst['row'] == want:
                go('asked')
                return self._press(p, t, 'circle'), None
            return self._press(p, t, 'down' if want > lst['row'] else 'up'), None
        if ph == 'asked':
            p['requested'] = self.requested(ctx)
            if p['requested'] == p['motion'] and r['state'] != MOTIONS:
                return set(), 'sent'
            if age <= 20:
                return set(), None
            return self._shut(p, go, 'CIRCLE was not taken') if r['state'] == MOTIONS else (set(), 'no motion was taken')
        # 'shut': the list closed again before the procedure ends
        if r['state'] != MOTIONS:
            return set(), p['why_not']
        if age > self.CLOSE_TICKS:
            return set(), p['why_not'] + '; the list stayed open'
        return (self._press(p, t, self.SHUT_KEY) if since >= 8 else set()), None

    def radio(self, ctx, p):
        """One tick of a radio call, SELECT held throughout: the category's button once the bar is open, the phrase's once
        the bar shows that category. (buttons, None), then 'sent' or why not; the message slots tell what really went out.
        MPO classic does not take a button on the tick its bar opens: cl2 pressed there once, for 2 ticks, and
        none of 15 calls opened a category; RE's calls, held 3 ticks, came 0.8 s later. So there a little later and longer, and
        on both games once more while the bar still stands open."""
        t = self.b.ticks
        classic = self.b.squadbar.code is not BAR_CODE
        ph = p.setdefault('phase', 'open')
        age = t - p.setdefault('pt', t)
        hold = self._held(p, t)
        if hold is not None:
            return hold, None
        r = self.read(ctx)
        if r is None:
            return set(), None if age < 10 else 'the command bar cannot be read'
        if ph == 'sent':
            return ({'select'}, None) if age < 6 else (set(), 'sent')
        if age > self.OPEN_TICKS:
            return set(), 'the command bar does not open' if ph == 'open' else 'the category does not open'
        ticks = 3 if classic else 2
        if ph == 'open' and r['state'] == OPEN and t - p.setdefault('open_t', t) >= (6 if classic else 0):
            p['phase'], p['pt'] = 'category', t
            return self._press(p, t, p['cat'], ('select',), ticks), None
        if ph == 'category' and r['state'] == OPEN and t - p['press_t'] >= 10:
            p['again'] = p.get('again', 0) + 1
            return self._press(p, t, p['cat'], ('select',), ticks), None
        if ph == 'category' and r['state'] == RADIO and t - p['press_t'] >= (8 if classic else 4):
            p['phase'], p['pt'] = 'sent', t
            return self._press(p, t, p['ph'], ('select',), ticks), None
        return {'select'}, None

    def _shut(self, p, go, why):
        p['why_not'] = why
        go('shut')
        return set(), None

    def motions_open(self, ctx):
        r = self.read(ctx)
        return r is not None and r['state'] == MOTIONS

    def shut(self, ctx, p, is_open):
        """A list or window closed, whatever left it open: (buttons, None) while it goes on, then 'closed' or why not."""
        t = self.b.ticks
        hold = self._held(p, t)
        if hold is not None:
            return hold, None
        if not is_open(ctx):
            return set(), 'closed'
        if t - p['t0'] > self.CLOSE_TICKS:
            return set(), 'it stayed open'
        if t - p.get('press_t', -99) < 8:
            return set(), None
        return self._press(p, t, self.SHUT_KEY), None

    def requested(self, ctx):
        try:
            return u32(ctx, self.b.layout.t.motions['requested'])
        except Exception:  # noqa: BLE001
            return None
