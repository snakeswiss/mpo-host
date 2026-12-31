#!/usr/bin/env python3
"""Shared helpers of the NAV tools (the project's notes): where the inputs are, the stage list, the proven
readers of the project (geomfile.py, gcxfile.py, zar.py; byte-for-byte proofs in
the project's notes), loaded from MPO_PC_SRC rather than copied.

Environment (defaults are the paths of the MPO Host dev machine):
  MPO_PC_SRC   the host program's source tree (tools/mapaudit, tools/net)
  NAV_STOCK    folder of the MPO+ stage folders ("n01kai (COMM BASE PLUS)", ...)
  NAV_CUSTOM   folder of the SaveMGO custom stage zips (<stage>.zip holding <stage>/...)
  NAV_WORK     output folder (derived data: never in git)
"""
import hashlib
import json
import os
import re
import struct
import sys

MPO_PC_SRC = os.environ.get('MPO_PC_SRC', '/opt/mpohost/dev/mposrc')
STOCK_DIR = os.environ.get('NAV_STOCK', '/opt/mpohost/dev/stages/MPO+ Stages')
CUSTOM_DIR = os.environ.get('NAV_CUSTOM', '/opt/mpohost/dev/mapsfinal/final/stage')
SMGO_TREE = os.environ.get('NAV_SMGO_TREE', '/opt/mpohost/dev/smgo/stage')
WORK = os.environ.get('NAV_WORK', '/opt/mpohost/dev/nav')
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

for sub in ('tools/mapaudit', 'tools/net'):
    p = os.path.join(MPO_PC_SRC, sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import geomfile as _geomfile  # noqa: E402
from geomfile import strcode24, MAGIC as GEOM_MAGIC  # noqa: E402,F401


class Geom(_geomfile.Geom):
    """the PC program's reader plus descriptor runs (the project's notes): in a grid cell the descriptors of one type run on until
    one has bit 0 of its type byte set (0x10 = more follow, 0x11 = last), as the game's grid loader walks them
    (ULUS10290 link 0x86D64..0x86DB4). geomfile.py of 11/12 takes the first only and misses chains on n003a, n011a,
    n21, n23, n25, n25kai. Idempotent: a reader that already follows runs gains nothing here."""

    def __init__(self, data):
        super().__init__(data)
        g = self.grid
        if not g:
            return
        d, base = self.d, g['desc_off']
        added = False
        cell_descs = []
        for types, idx in g['cell_descs']:
            full = []
            for j in idx:
                while True:
                    if j not in full:
                        full.append(j)
                    if d[base + 24 * j] & 1:
                        break
                    j += 1
            cell_descs.append((types, full))
            for j in full:
                if j not in g['descs']:
                    t, cnt, esz, tail, sep, ptr, z1, z2, ms = struct.unpack_from('<BBHHHIIII', d, base + 24 * j)
                    g['descs'][j] = dict(type=t, cnt=cnt, esz=esz, tail=tail, sep=sep, ptr=ptr, z1=z1, z2=z2, matsig=ms)
                    self._claim(base + 24 * j, 24)
                    added = True
        if not added:
            return
        g['cell_descs'] = cell_descs
        g['descs'] = {i: g['descs'][i] for i in sorted(g['descs'])}
        chains = {}
        for i, de in g['descs'].items():          # chains in the order of their first descriptor, as the base reader
            if de['ptr'] not in chains:
                chains[de['ptr']] = g['chains'].get(de['ptr']) or self._parse_chain(de['ptr'], de['esz'])
        g['chains'] = chains
        self.runs_added = True
from gcxfile import Gcx, walk as gcx_walk  # noqa: E402,F401
import zar as zarfile  # noqa: E402

PW_MAGIC = 0x0BF81E1A          # collision files of the "PW" folders: another format (the project's notes)

# display names of the SaveMGO custom stages (the project's notes)
CUSTOM_NAMES = {'w00a': 'TANKER DECK', 's01a': 'SHADOW MOSES', 'n003a': 'CITY UNDER SIEGE',
                'w03s04n': 'RUINAS DE XOCHIQUETZAL', 'w01s02n': 'BOSQUE DEL ALBA',
                'n11': 'WARHEAD STORAGE', 'n15': 'GUEST HOUSE', 'n16': 'AIRPORT',
                'n17': 'POWER SUBSTATION', 'n25kai': 'KILLHOUSE C (VR)', 'n24kai': 'KILLHOUSE B (SHELL)',
                'n18bkai': 'SILO ENTRANCE (NIGHT)', 'n011a': 'KILLHOUSE A',
                's091a': 'GROZNYJ GRAD', 's121a': "SHAGOHOD'S HANGAR"}


def md5(b):
    return hashlib.md5(b).hexdigest()


def stage_dir(key):
    """work/nav/stages/<set>/<id> for a key '<set>/<id>' (sets: mpop = MPO+ disc folders,
    smgo = SaveMGO custom, mpo_us / mpo_eu = MPO classic discs ULUS10202 / ULES00645)."""
    return os.path.join(WORK, 'stages', key)


def stock_folders():
    """[(id, display name, variant, folder path)] of the MPO+ stage folders."""
    out = []
    if not os.path.isdir(STOCK_DIR):
        return out
    for d in sorted(os.listdir(STOCK_DIR)):
        m = re.match(r'^(\S+)\s+\((.*)\)$', d)
        if not m:
            continue
        sid, label = m.group(1), m.group(2)
        words = label.split()
        variant = next((w for w in ('PLUS', 'POPS', 'PW') if w in words), '')
        name = ' '.join(w for w in words if w not in ('PLUS', 'POPS', 'PW', 'UNRELEASED', 'MAP'))
        if 'UNRELEASED' in words:
            variant += ' unreleased'
        out.append((sid, name, variant, os.path.join(STOCK_DIR, d)))
    return out


def custom_zips():
    out = []
    if not os.path.isdir(CUSTOM_DIR):
        return out
    for f in sorted(os.listdir(CUSTOM_DIR)):
        if f.endswith('.zip'):
            sid = f[:-4]
            out.append((sid, CUSTOM_NAMES.get(sid, sid.upper()), 'SaveMGO custom', os.path.join(CUSTOM_DIR, f)))
    return out


def tree_folders(skip=()):
    """[(id, name, variant, folder)] of the server tree's stage folders that hold a .geom and the scripts (ids in skip
    left out: the final package's zips are newer)."""
    out = []
    if not os.path.isdir(SMGO_TREE):
        return out
    for d in sorted(os.listdir(SMGO_TREE)):
        p = os.path.join(SMGO_TREE, d)
        if d in skip or not os.path.isdir(p):
            continue
        names = os.listdir(p)
        if any(n.endswith('.geom') for n in names) and 'scenerio.gcx_us' in names:
            out.append((d, CUSTOM_NAMES.get(d, d.upper()), 'SaveMGO custom (server tree)', p))
    return out


def keys():
    """Every stage key extracted under work/nav/stages, in a stable order."""
    out = []
    base = os.path.join(WORK, 'stages')
    for s in ('mpop', 'smgo', 'mpo_us', 'mpo_eu'):
        p = os.path.join(base, s)
        if os.path.isdir(p):
            out += ['%s/%s' % (s, d) for d in sorted(os.listdir(p)) if os.path.isfile(os.path.join(p, d, 'source.json'))]
    return out


def load_source(key):
    return json.load(open(os.path.join(stage_dir(key), 'source.json')))


def load_geom(key):
    return Geom(open(os.path.join(stage_dir(key), 'stage.geom'), 'rb').read())


def gcx_header_only(d):
    """A Gcx with its string table but no token tree (for scripts whose tokens the reader refuses)."""
    x = Gcx.__new__(Gcx)
    x.d = d
    x.stamp = struct.unpack_from('<I', d, 0)[0]
    o, x.procs = 4, []
    while struct.unpack_from('<I', d, o)[0] != 0xFFFFFFFF:
        x.procs.append(struct.unpack_from('<I', d, o)[0])
        o += 4
    x.hbase = o + 4
    x.hdr = struct.unpack_from('<5I', d, x.hbase)
    nstr = (x.hdr[2] - x.hdr[1]) // 4
    x.str_offs = list(struct.unpack_from('<%dI' % nstr, d, x.hbase + x.hdr[1]))
    x.str_data = x.hbase + x.hdr[2]
    x.body = x.main = None
    return x


def write_json(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(obj, f, indent=1, sort_keys=False)
    os.replace(tmp, path)
