# SPDX-License-Identifier: GPL-2.0-or-later
"""Which mesh belongs to the map that is really played (the project's notes). A map's name does not say it: SaveMGO can serve another
version of a custom map than the one our mesh was made for, and a doll would walk through its walls. So a mesh is chosen by the
SHA-256 of the map's collision file (.geom).

    <stages>/meshes.tsv            the list of the meshes shipped: SHA-256, CRC32, bytes, map, version, folder (no game data)
    <stages>/smgo/<map>            the newest version of a custom map; <map>@<version>: an older one
    <stages>/../made/smgo/<map>@<first 12 of the SHA-256>    made on this server from the served file (host/mpohostlib/stages.py)

Standard library only: the server's side uses it too."""
import hashlib
import json
import os
import zlib

LIST = 'meshes.tsv'


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def read(stages):
    """{sha256: [(map, version, folder)]} of the list, or None when there is none (a tree older than the list)."""
    try:
        with open(os.path.join(stages, LIST), encoding='utf-8') as f:
            rows = [ln.rstrip('\n').split('\t') for ln in f if ln.strip() and not ln.startswith('#')]
    except OSError:
        return None
    out = {}
    for r in rows:
        if len(r) >= 6:
            out.setdefault(r[0].lower(), []).append((r[3], r[4], r[5]))
    return out


def made_root(stages):
    return os.path.join(os.path.dirname(os.path.abspath(stages)), 'made')


def made_dir(stages, stage, sha):
    return os.path.join(made_root(stages), 'smgo', '%s@%s' % (stage, sha[:12]))


def usable(d):
    return os.path.isfile(os.path.join(d, 'navmesh.bin')) and os.path.isfile(os.path.join(d, 'rules.tsv'))


def find(stages, stage, sha):
    """(folder, version) of the mesh for this map's file, or (None, '')."""
    for m, version, folder in (read(stages) or {}).get(sha, []):
        d = os.path.join(stages, folder)
        if m == stage and usable(d):
            return d, version
    d = made_dir(stages, stage, sha)
    return (d, 'made here') if usable(d) else (None, '')


def geom_of(folder):
    """The collision file of a stage folder as the game is served it (one .geom), or None."""
    try:
        g = sorted(n for n in os.listdir(folder) if n.lower().endswith('.geom'))
    except OSError:
        return None
    return os.path.join(folder, g[0]) if len(g) == 1 else None


def on_stick(stick, stage):
    """The collision file of a custom map on a game's memory stick, or None: a stock map, read from the disc."""
    return geom_of(os.path.join(stick, 'savempo', 'files', 'stage', stage)) if stick else None


def _version(folder):
    """What the folder's source.json calls its version ("version": "final4"), or ''."""
    try:
        with open(os.path.join(folder, 'source.json'), encoding='utf-8') as f:
            return str(json.load(f).get('version') or '')
    except (OSError, ValueError, AttributeError):
        return ''


def rows(stages, versions):
    """The list's lines for the meshes under `stages`; versions {folder: version}, else the folder's own name for it. For the package
    (host/make_package.sh)."""
    out = []
    for s in sorted(os.listdir(stages)):
        p = os.path.join(stages, s)
        if not os.path.isdir(p):
            continue
        for n in sorted(os.listdir(p)):
            g = os.path.join(p, n, 'stage.geom')
            if not os.path.isfile(g) or not usable(os.path.join(p, n)):
                continue
            name, _, v = n.partition('@')
            with open(g, 'rb') as f:
                b = f.read()
            folder = '%s/%s' % (s, n)
            out.append('\t'.join((hashlib.sha256(b).hexdigest(), '%08X' % (zlib.crc32(b) & 0xFFFFFFFF), str(len(b)), name,
                                  versions.get(folder) or v or (_version(os.path.join(p, n)) if s == 'smgo' else 'disc'), folder)))
    return out


def main(argv):
    """python3 -m brain.meshlist STAGES [smgo/n16=final4 ...]: writes STAGES/meshes.tsv."""
    stages, versions = argv[0], dict(a.split('=', 1) for a in argv[1:])
    lines = rows(stages, versions)
    tmp = os.path.join(stages, LIST + '.new')
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('# SHA-256, CRC32 and bytes of the collision file each mesh was made for, map, version, folder (brain/meshlist.py)\n')
        f.write('\n'.join(lines) + '\n')
    os.replace(tmp, os.path.join(stages, LIST))
    print('%s: %d meshes' % (os.path.join(stages, LIST), len(lines)))
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main(sys.argv[1:]))
