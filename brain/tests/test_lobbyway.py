# SPDX-License-Identifier: GPL-2.0-or-later
"""The way from the lobby's first page into a room (brain/lobbyway.py) against a toy lobby: the screens as recorded on MPO+ US
(probes sp2, sp3, sp5: rows' ids and flags, which lists close and come back), with a server that is late, silent, or gone."""
import os
import struct
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
from brain.lobbyway import BASE_MENU, LobbyWay  # noqa: E402

INFO = [(k, 0x10 if k in (0, 14, 22) else 0x4201) for k in range(49)] + [(5, 0x0)]
MATCH = {1, 2, 3}                                 # the base menu's actors with the MATCH list open
SCREENS = {                                                  # name: (rows, the bar's first row, what CIRCLE leads to by the row's id)
    'page': ([(0, 0)], 0, {0: ('base', 1)}),
    'base': ([(0, 0)], 0, {}),
    'bar': ([(k, 0) for k in range(8)], 0, {4: ('match', 0)}),
    'match': ([(0, 0)], 0, {0: ('server', 1)}),
    'server': ([(1, 0x4128), (2, 0x5000), (1, 0x4128), (0, 0)], 3, {0: ('terms', 1)}),
    'terms': ([(1, 0), (0, 0)], 0, {1: ('welcome', 1), 0: ('server', 0)}),
    'welcome': ([(0, 0x3601)], 0, {0: ('connect', 0)}),
    'connect': ([(k, 1) for k in range(4)], 0, {0: ('form', 0)}),
    'form': ([(0, 0x5200), (1, 0x5200), (2, 0x4128), (3, 0)], 3, {0: ('form', 0), 1: ('form', 0), 3: ('sure', 0)}),
    'sure': ([(1, 0x201), (0, 0x202)], 1, {1: ('registered', 0), 0: ('form', 0)}),
    'registered': ([(1, 0x201)], 0, {1: ('lobbies', 1)}),
    'lobbies': ([(0xFFFFFFFF, 0x7010), (50, 0x5001)], 1, {50: ('menu', 1)}),
    'menu': ([(k, 0) for k in (5, 1, 2, 6, 7, 8, 3, 4, 9, 11)], 0, {5: ('quick', 1), 1: ('rooms', 1), 2: ('basic', 1)}),
    'basic': ([(k, 0x3401) for k in range(7)], 0, {6: ('rules', 0)}),
    'rules': ([(k // 2, 0x4001) for k in range(33)] + [(99, 0)], 0, {99: ('detail', 0)}),
    'detail': ([(1, 1), (2, 1), (3, 1), (0, 1)], 0, {0: ('info', 0)}),
    'info': (INFO, 1, {5: ('team', 0)}),
    'team': ([(0, 1)] + [(k, 9) for k in range(1, 8)], 0, {0: ('final', 0)}),
    'rooms': ([(0xFFFFFFFF, 0x12010), (0, 0x11001)], 1, {0: ('popup', 0)}),
    'none': ([(0xFFFFFFFF, 0x12010), (0, 0x11009)], 1, {}),  # (no room, or a full one)
    'empty': ([(0xFFFFFFFF, 0x12010), (0xFFFFFFFF, 0x11040)], 1, {}),      # (no room: a row without an id)
    'full': ([(1, 0x201)], 0, {1: ('rooms', 0)}),
    'popup': ([(1, 0), (3, 0), (2, 0)], 0, {1: ('info', 1)}),
    'lock': ([(0, 0x5200), (1, 0)], 0, {0: ('lock', 0), 1: ('info', 1)}),         # (a private room; the ids and flags)
    'final': ([(1, 0x201), (0, 0x202)], 1, {1: ('map', 1), 0: ('team', 0)}),
}


class ToyLobby:
    """The game's side: one screen, presses that take effect on the edge, a server that answers `delay` s later."""

    def __init__(self, delay=0.5, first='server'):
        self.ticks, self.delay, self.stage = 0, delay, 'ntmenu2'
        self.screen, self.row, self.coming, self.dialog, self.after = first, SCREENS[first][1], None, None, None
        self.held, self.snap, self.typed, self.values = set(), self, [], {}
        self.lost, self.drops, self.void, self.asked, self.own, self.pages, self.asks = 0, {}, 0, 0, 0, 0, 0

    layout = property(lambda self: self)
    t = property(lambda self: SimpleNamespace(classic=False))
    disc = 'TOY'
    a = property(lambda self: {'stage_name': 0})
    _on_map = staticmethod(lambda t: t.stage == 'n01a')

    def actors(self):
        return MATCH if self.screen == 'match' else MATCH - {3} if self.stage == 'briefing' else {9}

    def read(self, at, n):
        if at == 2 << 20 | 0x54:                             # the base menu's bar
            return struct.pack('<I', self.row)
        if at == 1 << 20 | 0x80:                             # the base menu itself: shows something of its own for 4 s
            return struct.pack('<I', self.asks or (1 if self.ticks > self.own and not self.pages else 11))
        if at == 2 << 20 | 0x5C:
            return struct.pack('<I', {'base': 1, 'bar': 4}.get(self.screen, 6))
        return self.stage.encode().ljust(n, b'\0')

    def lists(self, _ctx):
        if self.screen in (None, 'match', 'base', 'bar') or self.dialog:
            return []
        rows = SCREENS[self.screen][0]
        return [(0x9000000 + sorted(SCREENS).index(self.screen) * 0x100, 1, 0, dict(focus=True, row=self.row, rows=rows))]

    def go(self, to, server, row=None):
        self.screen, wait = None, int((self.delay if server else 0.4) * 30)
        self.coming = (self.ticks + max(6, wait), to, row)

    def tick(self, held):
        self.ticks += 1
        new, self.held = held - self.held, held
        if self.coming and self.ticks >= self.coming[0]:
            (_, to, row), self.coming = self.coming, None
            if to == 'map':
                self.stage, self.screen = 'n01a', None
            elif to.startswith('!'):
                self.dialog, self.after = to[1:].split('|', 1)
            else:
                self.screen, self.row = to, SCREENS[to][1] if row is None else row
                self.stage = 'briefing' if to in ('match', 'base', 'bar') else 'title' if to == 'page' else 'ntmenu2'
        if not new:
            return
        if self.dialog:
            if 'cross' in new:
                self.dialog, _ = None, self.go(self.after, False)
            return
        if self.screen is None:
            self.void += 1
            return
        if self.pages and self.screen == 'base':             # (pages that wait for CIRCLE)
            self.pages -= 'circle' in new
            return
        if self.lost:                                        # (a press the game did not see)
            self.lost -= 1
            return
        rows, _, leads = SCREENS[self.screen]
        if self.screen == 'base' and 'cross' in new:
            return self.go('bar', False)
        for d, k in (('right', 1), ('left', -1)) if self.screen == 'bar' else (('down', 1), ('up', -1)):
            if d in new:
                self.row = (self.row + k) % len(rows)
                while rows[self.row][1] & 0x10:
                    self.row = (self.row + k) % len(rows)
        if 'triangle' in new and self.screen in ('rooms', 'none', 'empty'):
            self.asked += 1
            self.go('rooms' if self.asked >= 3 else self.screen, True)
        if new & {'left', 'right'} and self.screen == 'info':
            self.values[self.row] = self.values.get(self.row, 0) + (1 if 'right' in new else -1)
        if 'circle' in new and self.screen not in (None, 'base') and not rows[self.row][1] & 8:
            i = rows[self.row][0]
            if self.screen == 'form' and i < 2:
                self.typed.append(i)
            if self.screen == 'lock':
                self.typed.append('password' if i == 0 else 'ok')
            to, server = leads[i]
            self.go(self.drops.pop((self.screen, i), to), server, self.row if to == self.screen in ('form', 'lock') else None)


BASE_MENU['TOY'] = (1, 2, 3)


def run(toy, goal='host', seconds=400, **kw):
    said = []
    way = LobbyWay(toy, goal, log=said.append, **kw)
    way.lists, way.message, way.match = toy.lists, lambda _ctx, _stage: toy.dialog, MATCH
    way.ring = lambda _ctx: {k: k << 20 for k in toy.actors()}
    for _ in range(int(seconds * 30)):
        toy.tick(way.tick(toy, now=toy.ticks / 30.0))
        if way.done or way.failed:
            break
    return way, said


class Host(unittest.TestCase):
    def test_a_quick_lobby(self):
        toy = ToyLobby()
        way, said = run(toy)
        self.assertTrue(way.done, said)
        self.assertEqual(toy.typed, [0, 1])
        self.assertEqual(toy.void, 0)
        self.assertLess(toy.ticks / 30.0, 60)

    def test_5_10_30_seconds_late_nothing_pressed_into_the_void(self):
        for d in (5, 10, 30):
            toy = ToyLobby(d)
            way, said = run(toy)
            self.assertTrue(way.done, (d, said))
            self.assertEqual((toy.void, way.errors), (0, 0), d)

    def test_lost_presses_are_made_again(self):
        toy = ToyLobby()
        toy.lost = 3
        way, said = run(toy)
        self.assertTrue(way.done, said)
        self.assertTrue(any('again' in x for x in said), said)

    def test_the_connection_drops_once(self):
        for at in (('sure', 1), ('lobbies', 50), ('menu', 2), ('final', 1)):
            toy = ToyLobby(2)
            toy.drops[at] = '!The connection to the server was lost.|server'
            way, said = run(toy)
            self.assertTrue(way.done, (at, said))
            self.assertEqual(way.errors, 1)
            self.assertIn('lost', way.state['says'])
            self.assertEqual(way.state['times']['server'], 2)
            self.assertEqual(toy.void, 0)

    def test_after_an_error_the_game_is_back_at_the_base_menu(self):
        toy = ToyLobby(2)
        toy.drops[('final', 1)] = '!An error occurred while connecting to the server.|match'
        way, said = run(toy)
        self.assertTrue(way.done, said)
        self.assertEqual((way.state['times']['match'], way.state['times']['team'], toy.void), (1, 2, 0))

    def test_what_it_waits_for_page_by_page(self):
        toy, seen = ToyLobby(20), []
        way = LobbyWay(toy, 'host')
        way.lists, way.message, way.ring = toy.lists, lambda _c, _stage: None, lambda _c: {}
        for _ in range(300 * 30):
            toy.tick(way.tick(toy, now=toy.ticks / 30.0))
            st = way.status(toy.ticks / 30.0)
            if st.get('waits_s', 0) >= 12 and (not seen or seen[-1] != st['waits_for']):
                seen.append(st['waits_for'])
            if way.done:
                break
        self.assertEqual(seen, ['Terms of Use', 'a message with OK', 'Select Lobby', 'Lobby Menu', 'CREATE GAME: Basic Info', 'the room'])

    def test_a_pause_that_grows_before_it_goes_in_again(self):
        toy, ins = ToyLobby(1), []
        rows, bar, leads = SCREENS['server']
        try:
            SCREENS['server'] = (rows, bar, {0: ('!Failed to connect to Lobby|match', 1)})
            way = LobbyWay(toy, 'host', log=lambda s: ins.append(toy.ticks / 30.0) if s.startswith('way: in again') else None)
            way.lists, way.message, way.ring = toy.lists, lambda _c, _stage: toy.dialog, lambda _c: {k: k << 20 for k in toy.actors()}
            words = set()
            for _ in range(400 * 30):
                toy.tick(way.tick(toy, now=toy.ticks / 30.0))
                words.add(way.status(toy.ticks / 30.0)['words'].split(' in ')[0])
        finally:
            SCREENS['server'] = (rows, bar, leads)
        gaps = [b - a for a, b in zip(ins, ins[1:])]
        self.assertTrue(all(b >= a - 1 for a, b in zip(gaps, gaps[1:])) and gaps[1] > gaps[0] + 8, gaps)
        self.assertIn('the game says "Failed to connect to Lobby"; trying again', words)
        self.assertTrue(way.failed and way.status()['words'].startswith('no room: the game says'))
        self.assertEqual(way.status()['code'], 'failed')

    def test_a_slow_lobby_in_plain_words(self):
        toy = ToyLobby(1e6, first='lobbies')
        way, _ = run(toy, seconds=30)
        self.assertEqual((way.status(30.0)['code'], way.status(30.0)['at']), ('slow', 'lobbies'))
        self.assertRegex(way.status(30.0)['words'], r'^the lobby answers slowly, waiting \(\d+ s\) for: Lobby Menu$')

    def test_a_save_that_has_its_account_types_the_password_alone(self):
        toy = ToyLobby()
        rows, bar, leads = SCREENS['form']
        try:
            SCREENS['form'] = ([(0, 0x4328)] + rows[1:], bar, leads)
            way, said = run(toy)
        finally:
            SCREENS['form'] = (rows, bar, leads)
        self.assertTrue(way.done, said)
        self.assertEqual(toy.typed, [1])

    def refuse(self, text, times):
        toy = ToyLobby(1)
        rows, bar, leads = SCREENS['registered']
        asked = []
        try:
            SCREENS['registered'] = (rows, bar, {1: ('!%s|connect' % text, 1)})
            way = LobbyWay(toy, 'host', log=lambda s: asked.append(s) if 'Is this OK' in s else None)
            way.lists, way.message, way.ring = toy.lists, lambda _c, _s: toy.dialog, lambda _c: {}
            for _ in range(200 * 30):
                toy.tick(way.tick(toy, now=toy.ticks / 30.0))
        finally:
            SCREENS['registered'] = (rows, bar, leads)
        self.assertEqual(len(asked), times)
        self.assertIn('refused the log-in', way.failed)
        return way.status()

    def test_a_refused_log_in_is_tried_twice_a_banned_account_once(self):
        st = self.refuse('Server login failed.\n(Error : P816 MC0FFEE01)', 2)
        self.assertEqual((st['code'], st['why'], st['error'], st['server']), ('failed', 'login', 'P816', 'C0FFEE01'))
        self.refuse('Server login failed.\n(Error : P816 MC0FFEE02)', 1)

    def test_two_messages_for_one_fault_count_once(self):
        toy = ToyLobby(1)
        toy.drops[('final', 1)] = '!Failed to create host.|!An error occurred.|lobbies'
        way, said = run(toy)
        self.assertTrue(way.done, said)
        self.assertEqual((way.errors, way.state['says'], sum('the game says' in x for x in said)), (1, 'Failed to create host.', 2))

    def test_what_the_base_menu_looks_like_is_learned_on_the_way_in(self):
        toy = ToyLobby()
        way = LobbyWay(toy, 'host')
        for stage, ring in (('title', {9}), ('briefing', {1}), ('briefing', MATCH), ('briefing', {1, 2}), ('ntconnect', {7}), ('ntmenu2', {8}), ('briefing', {1})):
            toy.stage, way.ring = stage, lambda _ctx, r=ring: dict.fromkeys(r, 0)
            for _ in range(5 if ring != {1, 2} else 1):
                way.observe(toy)
        self.assertEqual(way.match, MATCH)

    def test_the_error_that_stays_ends_it_with_the_game_s_words(self):
        toy = ToyLobby(1)
        rows, bar, leads = SCREENS['server']
        try:
            SCREENS['server'] = (rows, bar, {0: ('!Failed to connect to Lobby|server', 1)})
            way, said = run(toy)
        finally:
            SCREENS['server'] = (rows, bar, leads)
        self.assertFalse(way.done)
        self.assertIn('Failed to connect to Lobby', way.failed)

    def test_no_answer_at_all(self):
        toy = ToyLobby(1e6)
        way, said = run(toy)
        self.assertFalse(way.done)
        self.assertIn('no list', way.failed)
        self.assertLessEqual(toy.void, 3)                    # the three steps back, nothing else

    def test_host_info_rows_by_presses(self):
        toy = ToyLobby()
        way, said = run(toy, presses=[(11, 'right', 4), (12, 'left', 1)])
        self.assertTrue(way.done, said)
        self.assertEqual(toy.values, {12: 4, 13: -1})        # (the headers are skipped by the bar)

    def test_the_status_says_where_it_is(self):
        toy = ToyLobby(1e6, first='lobbies')
        way, _ = run(toy, seconds=20)
        st = way.state
        self.assertEqual((st['step'], st['waits_for'], st['try']), ('Select Lobby', 'Lobby Menu', 1))
        self.assertTrue(0 < st['n'] < st['of'])


    def test_from_the_base_menu(self):
        toy = ToyLobby(first='base')
        toy.stage = 'briefing'
        toy.lost = 1
        way, said = run(toy)
        self.assertTrue(way.done, said)
        self.assertEqual([way.state['times'][k] for k in ('base', 'bar', 'match', 'server')], [1, 1, 1, 1])
        self.assertEqual(toy.void, 0)

    def test_pages_of_the_base_menu_that_wait_for_circle(self):
        toy = ToyLobby(first='base')
        toy.stage, toy.pages = 'briefing', 3
        way, said = run(toy)
        self.assertTrue(way.done, said)
        self.assertEqual((toy.pages, [way.state['times'][k] for k in ('pages', 'base', 'bar', 'match')]), (0, [1, 1, 1, 1]))

    def test_a_save_that_asks_its_owner_something_is_told_at_once(self):
        toy = ToyLobby(first='base')
        toy.stage, toy.asks = 'briefing', 6
        way, said = run(toy)
        self.assertLess(toy.ticks / 30.0, 30)
        self.assertIn('Load it once in the game', way.failed)
        self.assertEqual([way.status()[k] for k in ('code', 'why')], ['failed', 'save'])

    def test_an_online_save_shows_a_page_first_and_the_base_menu_takes_its_time(self):
        toy = ToyLobby(first='page')
        toy.stage, toy.own = 'title', 200
        way = LobbyWay(toy, 'host')
        way.lists, way.message, way.ring = toy.lists, lambda _c, _s: None, lambda _c: {k: k << 20 for k in toy.actors()}
        toy.screen = None                                    # the title screen before the save is loaded
        self.assertFalse(way.begins(toy, False))
        self.assertFalse(way.begins(toy, True))              # nothing on it: the base menu loads by itself
        toy.screen = 'page'
        self.assertTrue(way.begins(toy, True))
        for _ in range(100 * 30):
            toy.tick(way.tick(toy, now=toy.ticks / 30.0))
            if way.done:
                break
        self.assertTrue(way.done)
        self.assertEqual([way.state['times'][k] for k in ('page', 'pages', 'base', 'bar', 'match')], [1, 1, 1, 1, 1])
        self.assertEqual(toy.void, 0)


class Join(unittest.TestCase):
    def test_from_the_list(self):
        for d in (0.5, 10, 30):
            toy = ToyLobby(d)
            way, said = run(toy, 'join')
            self.assertTrue(way.done, (d, said))
            self.assertEqual((toy.void, toy.asked), (0, 0))

    def test_a_private_room(self):
        # the password is typed once, then OK; after a refusal it is typed again
        t = ToyLobby()
        t.drops[('popup', 1)] = 'lock'
        w = run(t, 'join')[0]
        self.assertTrue(w.done, w.failed)
        self.assertEqual(t.typed[2:], ['password', 'ok'])
        t = ToyLobby()
        t.drops[('popup', 1)] = 'lock'
        t.drops[('lock', 1)] = '!Failed to connect to host.|rooms'
        go = t.go

        def again(to, server, row=None):
            go('lock' if t.screen == 'popup' and to == 'info' else to, server, row)
        t.go = again
        w = run(t, 'join')[0]
        self.assertTrue(w.done, w.failed)
        self.assertEqual(t.typed[2:], ['password', 'ok'] * 2)

    def test_waits_for_its_host_however_long(self):
        toy = ToyLobby()
        way, said = run(toy, 'join', seconds=2400, ready=lambda: toy.ticks > 1500 * 30)
        self.assertTrue(way.done, said)
        self.assertGreater(toy.ticks, 1500 * 30)

    def test_no_room_yet_asks_again(self):
        for what in ('none', 'empty'):
            toy = ToyLobby()
            toy.drops[('menu', 1)] = what
            way, said = run(toy, 'join')
            self.assertTrue(way.done, said)
            self.assertEqual(toy.asked, 3)
            self.assertFalse(any('nothing' in x for x in said), said)

    def test_a_full_room_is_asked_again_after_a_pause(self):
        toy, again = ToyLobby(), []
        lead = SCREENS['final']
        try:
            SCREENS['final'] = (lead[0], lead[1], {1: ('full', 1), 0: ('team', 0)})
            way = LobbyWay(toy, 'join', log=lambda s: again.append((toy.ticks / 30.0, s)))
            way.lists, way.message, way.ring = toy.lists, lambda _c, _s: toy.dialog, lambda _c: {}
            for k in range(600 * 30):
                toy.tick(way.tick(toy, now=toy.ticks / 30.0))
                if sum('refused' in s for _, s in again) == 2:
                    SCREENS['final'] = lead                  # (a seat is free now)
                if way.done:
                    break
        finally:
            SCREENS['final'] = lead
        self.assertTrue(way.done, again)
        t = [a for a, s in again if 'refused' in s or 'in again' in s]
        self.assertEqual(len(t), 4)
        self.assertTrue(4 < t[1] - t[0] < 8 and 14 < t[3] - t[2] < 18, t)
        self.assertEqual(toy.asked, 2)                       # a new list each time

    def test_a_join_that_failed_starts_from_a_new_list(self):
        toy = ToyLobby()
        toy.drops[('final', 1)] = '!This game has ended.|rooms'
        way, said = run(toy, 'join')
        self.assertTrue(way.done, said)
        self.assertEqual((toy.asked, way.errors), (1, 1))


class Reading(unittest.TestCase):
    def test_the_message_of_the_psp_in_main_and_in_the_stage_s_module(self):
        base, block = 0x09000000, 0x09100000
        for dl, at in ((dict(ptr=0x089D0980, stage={}, text=0xA4), 0x089D0980), (dict(ptr=None, stage={'ntmenu2': 0x7B690}, text=0x2AC), base + 0x7B690)):
            for state, want in ((2, 'Failed to connect to Lobby / P803'), (0, None)):
                mem = {at: struct.pack('<I', block), 0x100: struct.pack('<I', base), block + 0x40: struct.pack('<I', state),
                       block + dl['text']: b'Failed to connect to Lobby\nP803\0'}
                ctx = SimpleNamespace(read=lambda a, n, m=mem: m.get(a, b'').ljust(n, b'\0'))
                way = LobbyWay(SimpleNamespace(disc='X', layout=SimpleNamespace(a=dict(stage_base=0x100), t=SimpleNamespace(dialog=dl))), 'host')
                self.assertEqual(way.message(ctx, 'ntmenu2'), want)
        self.assertIsNone(way.message(ctx, 'title'))         # (classic: no place known there)

    def test_names(self):
        want = dict(empty='rooms', page='box', full='box', base='box', match='box', bar='team', none='rooms', welcome='box', registered='box', sure='question', final='question')
        for k, (rows, _, _) in SCREENS.items():
            self.assertEqual(LobbyWay.name(1, rows), want.get(k, k), k)
        self.assertEqual(LobbyWay.name(1, [(7, 0), (9, 0)])[0], '?')

    def test_names_on_mpo_classic(self):
        self.assertEqual(LobbyWay.name(2, [(k, 1) for k in range(5)]), 'connect')
        self.assertEqual(LobbyWay.name(3, [(0, 0x5000), (1, 0x5000), (2, 0x4128), (3, 0)]), 'form')
        self.assertEqual(LobbyWay.name(1, [(k, 0) for k in range(4)]), 'team')
        self.assertEqual(LobbyWay.name(2, [(5, 0x13000), (1, 0x14000), (2, 0x14000), (6, 0x14000)]), 'menu')
        self.assertEqual(LobbyWay.name(30, [(0, 0x2010)] + [(k, 0x4128) for k in range(1, 36)]), 'info')

    def test_the_shorter_way_round(self):
        rows = [(k, 0) for k in range(10)]
        self.assertEqual([LobbyWay.way_to(rows, 0, k) for k in (1, 4, 6, 9)], ['down', 'down', 'up', 'up'])


if __name__ == '__main__':
    unittest.main()
