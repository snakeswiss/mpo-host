#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""The soldier type tables of a disc (MPO+ or MPO), read from the running game (docs/UNITS.md 2.7): boots the disc on mpo-host,
waits until the game's script has filled the tables and dumps them (reads only; game data: --out stays out of the repo).

  python3 -B tools/units/probe_types.py --disc ULUS10290 --boot DISC.iso --out DIR             every table
  python3 -B tools/units/probe_types.py --disc ULUS10290 --boot DISC.iso --characters FILE     the server's table

One instance, no window, no sound, no network game; about 5 s on a free core. It ends by itself: --limit wall seconds (90)
at most, then exit 1 with the game stopped and no FILE written. The program is MPO_HOST_BINARY (brain/channel.py).

Per type, MPO+: the model entry (0x70 bytes, filled by the disc's script, command ids 0x1F869 + type; +0x0C is the
key of the character's portrait, the same on every disc), the recruit template (0xC4 bytes) and the static name key (u32,
in the main program). MPO: the model entry (0x64 bytes). characters.bin: the game's own record of each unique character
(MPO+ 36 slots of 0xE8, MPO 64 of 0x88), which it copies when the story gives the character (MPO+ US 0x2BF9C, MPO US
0x2E918). --characters writes them as the table tools/units/characters.py reads, and for MPO+ the limits of every recruit type
with it ("recruits": plausible.from_disc) (game data of the owner's own disc: it stays on the machine that made it).
"""
import argparse
import json
import os
import shutil
import signal
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
from brain import channel as C            # noqa: E402
from harness import instance as inst       # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import typemap as TM                       # noqa: E402

BASE = 0x08804000
# disc: (types, {table: (link address, entry size, entries)}): MPO+ the accessors US 0x2B89C, 0x39588, 0xF0FB8 and their EU / JP
# twins; MPO the accessor US 0x2FF6C and its twins
def _model(game, region, n):
    return TM.MODEL_TABLES[game, region] + (n,)


def _plus(n, region, recruit, names, chars):
    return n, {'model': _model('mpoplus', region, n), 'recruit': (recruit, 0xC4, n), 'names': (names, 4, n),
               'characters': (chars, 0xE8, 36)}


def _mpo(n, region, chars):
    return n, {'model': _model('mpo', region, n), 'characters': (chars, 0x88, 64)}


TABLES = {'ULUS10290': _plus(122, 'US', 0x1D9278, 0x17D5B8, 0x1D6DB8),
          'ULES01003': _plus(83, 'EU', 0x1DFD28, 0x184E0C, 0x1DD868),
          'ULJM05261': _plus(135, 'JP', 0x1D9938, 0x17D678, 0x1D7478),
          'ULUS10202': _mpo(54, 'US', 0x26F4B8), 'ULES00645': _mpo(58, 'EU', 0x264448),
          'ULJM05193': _mpo(54, 'JP', 0x26F578)}


def write_characters(ch, disc, tables, path):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import characters as CH
    import records as R
    import unitgen as U
    game, region = next(k for k, d in U.DISCS.items() if d == disc)
    keys = CH.keys_from_memory(ch.read(BASE + R.UNIQUE_KEY_TABLE[disc], 12 * 33)) if game == 'mpoplus' else None
    addr, size, count = tables['characters']
    t = CH.from_memory(ch.read(BASE + addr, size * count), game, region, disc, keys)
    if 'recruit' in tables:      # what the game's recruit generator gives each type: the limits of a unit's recruits
        import plausible as PL
        addr, size, count = tables['recruit']
        t['recruits'] = PL.from_disc(ch.read(BASE + addr, size * count))
    tmp = path + '.new'
    with open(tmp, 'w') as f:
        json.dump(t, f, indent=1)
    os.replace(tmp, path)
    return len(t['characters'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--disc', required=True, choices=sorted(TABLES))
    ap.add_argument('--out', help='dump every table under this folder (without it: a temporary one, removed)')
    ap.add_argument('--number', type=int, default=74)
    ap.add_argument('--boot', help='the disc image (default /opt/mpohost/dev/games/<DISC>.iso)')
    ap.add_argument('--characters', help='write the table of the unique characters (MPO+: and of the recruits) here')
    ap.add_argument('--seconds', type=float, default=60.0, help='emulated seconds at most')
    ap.add_argument('--fixture', help='memory stick folder (default: none, the title)')
    ap.add_argument('--limit', type=int, default=90, help='wall seconds at most')
    a = ap.parse_args()
    if not a.out and not a.characters:
        ap.error('--out or --characters')

    def late(*_):
        raise SystemExit('probe_types: %s: not done after %d s' % (a.disc, a.limit))
    signal.signal(signal.SIGALRM, late)
    signal.alarm(a.limit)
    own = None if a.out else tempfile.mkdtemp(prefix='mpohost-probe-')
    try:
        probe(a, a.out or own)
    finally:
        signal.alarm(0)
        if own:
            shutil.rmtree(own, ignore_errors=True)


def probe(a, root):
    n, tables = TABLES[a.disc]
    model, size, _ = tables['model']
    out = os.path.join(root, a.disc)
    os.makedirs(out, exist_ok=True)
    base = inst.InstanceSpec(name=a.disc, number=a.number, boot=a.boot or '/opt/mpohost/dev/games/%s.iso' % a.disc,
                             run_root=os.path.join(root, 'run'), binary=C.HOST_BINARY, graphics='null', nice=19,
                             fixture=a.fixture)
    spec = C.ChannelSpec(base, 'mpo-host-types-%d' % os.getpid(), role='doll', pace=0.0, wait_s=30.0)
    os.setpriority(os.PRIO_PROCESS, 0, 19)
    spec.prepare()
    proc = inst.launch(spec, os.path.join(out, 'instance.out'))
    try:
        ch = C.open_retry(spec.channel, proc.pid, deadline_s=30, alive=lambda: proc.poll() is None)
        ch.attach()
        filled, last = 0, -1
        while True:
            t = ch.wait_tick(timeout=30.0)
            if t is None or t.us > a.seconds * 1e6:
                break
            if t.tick % 60 == 0:
                d = ch.read(BASE + model, size * n)
                filled = sum(1 for i in range(n) if struct.unpack_from('<I', d, size * i)[0])
                if filled and filled == last:
                    break
                last = filled
            ch.finish_tick()
        rep = {'disc': a.disc, 'types': n, 'filled': filled, 'emulated_s': round(t.us / 1e6, 1) if t else None}
        for k, (addr, size, count) in tables.items():
            with open(os.path.join(out, k + '.bin'), 'wb') as f:
                f.write(ch.read(BASE + addr, size * count))
        if a.characters:
            rep['characters'] = write_characters(ch, a.disc, tables, a.characters)
        ch.detach()
        json.dump(rep, open(os.path.join(out, 'report.json'), 'w'), indent=1)
        print(json.dumps(rep))
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:
            proc.kill()


if __name__ == '__main__':
    main()
