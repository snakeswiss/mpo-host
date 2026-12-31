# SPDX-License-Identifier: GPL-2.0-or-later
"""The game's own peer connections, read from its memory (the project's notes): why a player is dropped.

In play the host's game closes a player's connection in four cases only: his game
says it leaves, no datagram of his came for 30 s, the owner ejects him, or the peer layer below has given the connection up. That
layer gives up when one of its confirmed messages has run out its timer (1.8 to 3.6 s each time) for the 11th time without the
other side's confirmation (0x66978), or when a queue is full (0x656F0, 0x66054). The first two and the last look the same from
outside; this module reads the numbers that tell them apart. It only reads.

  w = PeerWatch(read, disc)            read(addr, size) -> bytes
  for event in w.sample(now): ...      about once a second; dicts with "kind": "p2p_trouble" or "p2p_lost"
"""
import json
import os
import struct
import time

# MPO+ only: session table, 10 entries of 0x150. MPO classic has an older peer layer: not read yet.
ENTRIES = {'ULUS10290': 0x089C2368, 'ULES01003': 0x089C8BE8, 'ULJM05261': 0x089C2A28}
COUNT, STRIDE = 10, 0x150
MANAGER = -0x4320            # the peer layer's own block, seen from ENTRIES; +0x5C -> its 1024 channels of 0x10 bytes
PEER = 0xB0
IN_PLAY = 0x216              # the entry's state once the player is in the match
EJECT_STATE, EJECT_FLAG = 0x217, 0x400     # the host's game is ejecting him 
RESENDS_DEAD = 11
RESENDS_SAY = 4              # from here on the trouble is told, once for each further resend
SILENT_SAY = 10.0            # a player who stands still sends a sign of life every 5 s
FULL_SAY = 0.75
KEEP = 12                    # samples told with a loss


def ram(a):
    return 0x08800000 <= a < 0x0A000000


class PeerWatch:
    def __init__(self, read, disc):
        self.read = read
        self.base = ENTRIES.get(disc)
        self.last = {}               # player id -> his latest samples
        self.heard = {}              # player id -> (time stamp of his last datagram in the game's clock, our time)
        self.said = {}               # player id -> what was told last
        self.trace_file = None
        self.channels = {}
        self.numbers = {}
        folder = os.environ.get('MPO_P2P_TRACE')     # test runs: the whole layer at every sample, one file per game
        if folder and self.base is not None:
            try:
                os.makedirs(folder, exist_ok=True)
                self.trace_file = open(os.path.join(folder, '%s_%d.jsonl' % (time.strftime('%m%d_%H%M%S'), os.getpid())), 'w', buffering=1)
                self.trace_file.write(json.dumps({'disc': disc, 'cwd': os.getcwd(), 'argv': open('/proc/self/cmdline').read().split('\0')}) + '\n')
            except OSError:
                self.trace_file = None

    def queue(self, addr, walk=False):
        """A message queue: u16 size, u16 used, then entries {u32 channel, u16 timer, u16 length, u8 expiries, u8 flags, u8 number}."""
        if not ram(addr):
            return None
        size, used = struct.unpack('<HH', self.read(addr, 4))
        q = {'size': size, 'used': max(0, used - 8)}
        if walk and 8 < used <= size <= 0x4000:
            b = self.read(addr, used)
            o, n, worst = 8, 0, None
            while o + 12 <= used and n < 200:
                ch, timer, length, expired, flags, number = struct.unpack_from('<IHHBBB', b, o)
                if length < 12:
                    break
                n += 1
                if flags < 0x80 and (worst is None or expired > worst[0]):
                    worst = (expired, '%08X' % ch, number, length)
                o += (length + 3) & ~3
            q.update(n=n, worst=worst and list(worst))
        return q

    def peer(self, entry, now):
        pid, state = entry[0], struct.unpack_from('<H', entry, 2)[0]
        p, flags = struct.unpack_from('<II', entry, 4)
        s = {'id': pid, 'state': state, 'flags': flags}
        if not ram(p):
            return s
        b = self.read(p, PEER)
        stamp = b[0x48:0x50]
        if self.heard.get(pid, (None,))[0] != stamp:
            self.heard[pid] = (stamp, now)
        s.update(link=b[0], bad=struct.unpack_from('<H', b, 2)[0], silent=round(now - self.heard[pid][1], 1),
                 timer=struct.unpack_from('<I', b, 0x6C)[0], rate=struct.unpack_from('<I', b, 0x7C)[0],
                 expired=struct.unpack_from('<H', b, 0x8C)[0], rtt=struct.unpack_from('<h', b, 0x90)[0])
        send, flight, got = struct.unpack_from('<III', b, 0x18)
        s.update(send=self.queue(send), flight=self.queue(flight, walk=True), got=self.queue(got))
        return s

    def trace(self):
        """For a test run: everything of the layer as it is now. {id: {state, flags, peer (hex), send / flight / got: the queue's
        entries [channel, timer, length, expiries, flags, number]}, 'open': {channel: [flags, next, confirmed, sent, expected]}}."""
        out = {}
        table = self.read(self.base, COUNT * STRIDE)
        for i in range(COUNT):
            e = table[i * STRIDE:i * STRIDE + 12]
            p = struct.unpack_from('<I', e, 4)[0]
            if e[0] == 0xFF or not ram(p):
                continue
            b = self.read(p, PEER)
            r = {'state': struct.unpack_from('<H', e, 2)[0], 'flags': struct.unpack_from('<I', e, 8)[0], 'peer': b.hex()}
            for k, a in zip(('send', 'flight', 'got'), struct.unpack_from('<III', b, 0x18)):
                r[k] = self.entries(a)
                r[k + '_bytes'] = struct.unpack('<HH', self.read(a, 4))[1] - 8 if ram(a) else None
            out[e[0]] = r
        chan = struct.unpack('<I', self.read(self.base + MANAGER + 0x5C, 4))[0]
        if ram(chan):
            b = self.read(chan, 0x4000)
            out['open'] = {'%08X' % struct.unpack_from('<I', b, o)[0]: [b[o + 0xA], b[o + 0xB], b[o + 0xC], b[o + 0xD], b[o + 0xE]]
                           for o in range(0, 0x4000, 0x10) if b[o + 0xA] & 0x80}
        return out

    def write_trace(self, now):
        d = self.trace()
        chan = d.pop('open', None) or {}
        if set(chan) != set(self.channels):
            d['opened'], d['closed'] = sorted(set(chan) - set(self.channels)), sorted(set(self.channels) - set(chan))
        used = {q[0] for v in d.values() if isinstance(v, dict) for k in ('send', 'flight') for q in v.get(k) or []}
        d['chan'] = {c: chan[c] for c in used if c in chan}
        # the numbered channels whose numbers moved: [next to send, not confirmed, next expected]
        num = {c: [v[1], v[3], v[4]] for c, v in chan.items() if v[0] & 2}
        d['num'] = {c: v for c, v in num.items() if self.numbers.get(c) != v}
        self.numbers = num
        self.channels = chan
        if len(d) > 1:
            self.trace_file.write(json.dumps(dict(d, w=round(time.time(), 3), t=round(now, 2))) + '\n')

    def entries(self, addr):
        if not ram(addr):
            return None
        size, used = struct.unpack('<HH', self.read(addr, 4))
        out = []
        if 8 < used <= size <= 0x4000:
            b, o = self.read(addr, used), 8
            while o + 12 <= used and len(out) < 60:
                ch, timer, length, expired, flags, number = struct.unpack_from('<IHHBBB', b, o)
                if length < 12:
                    break
                out.append(['%08X' % ch, timer, length, expired, flags, number])
                o += (length + 3) & ~3
        return out

    @staticmethod
    def brief(s):
        q = lambda k: '%d/%d' % (s[k]['used'], s[k]['size']) if s.get(k) else '-'      # noqa: E731
        w = (s.get('flight') or {}).get('worst')
        return {'flags': s.get('flags', 0), 'link': s.get('link'), 'silent': s.get('silent'), 'worst': w and w[0], 'of': w and w[1:], 'send': q('send'),
                'flight': q('flight'), 'got': q('got'), 'rate': s.get('rate'), 'rtt': s.get('rtt'), 'bad': s.get('bad')}

    @staticmethod
    def how(hist):
        """What the last samples say about a loss: 'unconfirmed' / 'silent' / 'queue' = the connection was given up; 'ejected' = the
        game was ejecting him; 'left' = none of these: he left, or he was ejected between two samples (the kill feed's line 0x14
        tells the two apart)."""
        _, state, b = hist[-1]
        full = [k for k in ('send', 'got') if '/' in b[k] and int(b[k].split('/')[0]) >= max(1, FULL_SAY * int(b[k].split('/')[1]))]
        if any(st == EJECT_STATE or x['flags'] & EJECT_FLAG for _, st, x in hist[-3:]):
            return 'ejected'
        if (b['worst'] or 0) >= RESENDS_DEAD - 2:
            return 'unconfirmed'
        if (b['silent'] or 0) >= 28:
            return 'silent'
        return 'queue' if full else 'left'

    def sample(self, now):
        if self.base is None:
            return []
        if self.trace_file is not None:
            self.write_trace(now)
        out, here = [], {}
        table = self.read(self.base, COUNT * STRIDE)
        for i in range(COUNT):
            e = table[i * STRIDE:i * STRIDE + 12]
            if e[0] != 0xFF and struct.unpack_from('<H', e, 2)[0]:
                s = self.peer(e, now)
                here[s['id']] = s
        for pid, s in here.items():
            old = self.last.setdefault(pid, [])
            old.append((round(now, 1), s['state'], self.brief(s)))
            del old[:-KEEP]
            worst = ((s.get('flight') or {}).get('worst') or [0])[0]
            full = [k for k in ('send', 'flight', 'got') if s.get(k) and s[k]['size'] and s[k]['used'] >= FULL_SAY * s[k]['size']]
            what = (worst if worst >= RESENDS_SAY else 0, tuple(full), int(s.get('silent', 0) >= SILENT_SAY))
            if s['state'] != IN_PLAY:        # joining, loading or leaving: silence is normal there
                what = (0, (), 0)
            if any(what) and what != self.said.get(pid):
                out.append(dict(self.brief(s), kind='p2p_trouble', id=pid, state='0x%X' % s['state'],
                                why='; '.join((['a message unconfirmed, timer run out %d of %d times' % (worst, RESENDS_DEAD)] if what[0] else [])
                                              + ['%s queue nearly full' % k for k in full]
                                              + (['no datagram for %.0f s (limit 30)' % s['silent']] if what[2] else []))))
            self.said[pid] = what
        for pid in [p for p in self.last if p not in here]:
            hist = self.last.pop(pid)
            self.heard.pop(pid, None)
            self.said.pop(pid, None)
            if any(st == IN_PLAY for _, st, _ in hist):
                out.append({'kind': 'p2p_lost', 'id': pid, 'how': self.how(hist), 'samples': [[t, '0x%X' % st, b] for t, st, b in hist]})
        return out
