#!/usr/bin/env python3
"""Copy each stage's collision file and script out of the inputs into work/nav/stages/<set>/<id>/
(stage.geom, scenerio.gcx and, for the custom stages, scenerio.gcx_us / _eu / _jp), with
source.json: where they came from, md5s, the collision format, the reader round trip.

    python3 -I tools/nav/extract.py            all stages
    python3 -I tools/nav/extract.py n24 w00a   only these ids
    python3 -I tools/nav/extract.py --disc <iso> <set> [id ...]     the online stage folders (stage/n*) of a disc image
    python3 -I tools/nav/extract.py --compare <iso> <set>           a disc's stage files against <set>/<id> already extracted

MPO+ folders: the packed _zar is read when there is one (the file the game loads); a folder's
loose extract/_zar copies are compared with it (crosscheck). Folders without _zar (PW) give
their loose files. Custom stages: <stage>.zip of the final build (member <stage>/<module>.geom).
"""
import os
import re
import struct
import subprocess
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import navlib as N  # noqa: E402


def geom_format(b):
    m = struct.unpack_from('<I', b, 0)[0] if len(b) >= 4 else 0
    return 'mpo' if m == N.GEOM_MAGIC else 'pw' if m == N.PW_MAGIC else 'unknown %08x' % m


def roundtrip(b):
    """The proven reader's rebuild of the file: EXACT or the error."""
    try:
        g = N.Geom(b)
        out, gaps = g.rebuild()
        return ('EXACT' if out == b else 'DIFFERENT'), len(g.faces()), len(g.leaves())
    except Exception as e:  # noqa: BLE001 (reported, not hidden)
        return 'ERROR %s' % e, 0, 0


def put(key, info, geom, gcx):
    d = N.stage_dir(key)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, 'stage.geom'), 'wb').write(geom)
    for suffix, b in gcx.items():
        open(os.path.join(d, 'scenerio.gcx' + suffix), 'wb').write(b)
    if '' not in gcx and '_us' in gcx:
        open(os.path.join(d, 'scenerio.gcx'), 'wb').write(gcx['_us'])
    info['format'] = geom_format(geom)
    info['geom_size'], info['geom_md5'] = len(geom), N.md5(geom)
    info['gcx'] = {('scenerio.gcx' + s): {'size': len(b), 'md5': N.md5(b)} for s, b in gcx.items()}
    rt, nf, nl = roundtrip(geom) if info['format'] == 'mpo' else ('not read (format %s)' % info['format'], 0, 0)
    info['reader_roundtrip'], info['face_records'], info['locators_with_position'] = rt, nf, nl
    N.write_json(os.path.join(d, 'source.json'), info)
    print('%-14s %-28s %-4s geom %-16s %8d  %s' % (key, info['name'][:28], info['format'], info['geom_name'], len(geom), rt))


def _has_7z():
    import shutil
    return shutil.which('7z') is not None


def disc_read(iso, member):
    """One file of a disc image (7z reads ISO 9660; without 7z, iso9660.py), bytes or None."""
    if not _has_7z():
        import iso9660
        return iso9660.read(iso, member)
    r = subprocess.run(['7z', 'e', '-so', iso, member], capture_output=True)
    return r.stdout if r.returncode == 0 and r.stdout else None


def disc_stages(iso):
    if not _has_7z():
        import iso9660
        names = ['Path = ' + p for p in iso9660.files(iso)]
    else:
        names = subprocess.run(['7z', 'l', '-slt', iso], capture_output=True, text=True).stdout.splitlines()
    ids = []
    for ln in names:
        m = re.match(r'^Path = PSP_GAME/USRDIR/stage/(n\w+)/_zar$', ln.strip(), re.I)
        if m:
            ids.append(m.group(1))
    return sorted(ids)


def from_disc(iso, set_name, only=(), names=None, write=True):
    """The online stage folders (stage/n*) of a disc image: written as <set_name>/<id> (write) and returned
    {id: (geom bytes, gcx bytes, geom name)}."""
    disc = os.path.basename(iso).split('.')[0]
    got = {}
    for sid in disc_stages(iso):
        if only and sid not in only:
            continue
        raw = disc_read(iso, 'PSP_GAME/USRDIR/stage/%s/_zar' % sid)
        if raw is None:
            print('%s %s: _zar not read' % (disc, sid))
            continue
        files = dict(N.zarfile.unpack_raw(zlib.decompress(raw[4:])))
        geoms = [nm for nm in files if nm.endswith('.geom')]
        if len(geoms) != 1 or 'scenerio.gcx' not in files:
            print('%s %s: geom %s, script %s: skipped' % (disc, sid, geoms, 'scenerio.gcx' in files))
            continue
        got[sid] = (files[geoms[0]], files['scenerio.gcx'], geoms[0])
        if write:
            name, variant = (names or {}).get(sid, (sid.upper(), ''))
            info = {'key': '%s/%s' % (set_name, sid), 'set': set_name, 'id': sid, 'name': name, 'variant': variant, 'source': iso,
                    'disc': disc, 'container': 'PSP_GAME/USRDIR/stage/%s/_zar on the disc image (%d members)' % (sid, len(files)),
                    'zar_md5': N.md5(raw), 'geom_name': geoms[0]}
            put(info['key'], info, files[geoms[0]], {'': files['scenerio.gcx']})
    return got


def main():
    if len(sys.argv) > 2 and sys.argv[1] == '--disc':
        # --disc <iso> <set> [id ...]: the online stage folders of a disc image (MPO classic: set mpo)
        names = {sid: (nm, var.replace('POPS', 'MPO').replace('PLUS', 'MPO+')) for sid, nm, var, _ in N.stock_folders()}
        from_disc(sys.argv[2], sys.argv[3], set(sys.argv[4:]), names)
        return
    if len(sys.argv) > 2 and sys.argv[1] == '--compare':
        # --compare <iso> <set>: the disc's stage .geom and script against the stages already extracted as <set>/<id>
        got = from_disc(sys.argv[2], sys.argv[3], write=False)
        for sid, (g, x, gn) in sorted(got.items()):
            d = N.stage_dir('%s/%s' % (sys.argv[3], sid))
            if not os.path.isdir(d):
                print('%-8s %-14s geom %s: no %s/%s to compare' % (sid, gn, N.md5(g)[:8], sys.argv[3], sid))
                continue
            g0 = open(os.path.join(d, 'stage.geom'), 'rb').read()
            x0 = open(os.path.join(d, 'scenerio.gcx'), 'rb').read()
            print('%-8s %-14s geom %s %s; script %d vs %d bytes %s' % (sid, gn, 'SAME' if g == g0 else 'DIFFERENT', N.md5(g)[:8], len(x), len(x0),
                                                               'SAME' if x == x0 else 'different'))
        return
    only = set(sys.argv[1:])
    for sid, name, variant, path in N.stock_folders():
        if only and sid not in only:
            continue
        info = {'key': 'mpop/' + sid, 'set': 'mpop', 'id': sid, 'name': name, 'variant': variant,
                'source': path}
        zpath = os.path.join(path, '_zar')
        files = {}
        if os.path.isfile(zpath):
            files = dict(N.zarfile.unpack(zpath))
            info['container'] = '_zar (%d members)' % len(files)
            info['zar_md5'] = N.md5(open(zpath, 'rb').read())
            # loose copies made by hand next to it: same bytes?
            cross = {}
            for nm, b in files.items():
                loose = os.path.join(path, 'extract', '_zar', nm)
                if os.path.isfile(loose):
                    cross[nm] = 'same' if N.md5(open(loose, 'rb').read()) == N.md5(b) else 'DIFFERENT'
            info['crosscheck_loose'] = cross
        else:
            for nm in os.listdir(path):
                if nm.endswith('.geom') or nm == 'scenerio.gcx':
                    files[nm] = open(os.path.join(path, nm), 'rb').read()
            info['container'] = 'loose files'
        geoms = [nm for nm in files if nm.endswith('.geom')]
        if len(geoms) != 1 or 'scenerio.gcx' not in files:
            print('%s: geom %s, script %s: skipped' % (sid, geoms, 'scenerio.gcx' in files))
            continue
        info['geom_name'] = geoms[0]
        put(info['key'], info, files[geoms[0]], {'': files['scenerio.gcx']})
    zipped = {sid for sid, _, _, _ in N.custom_zips()}
    for sid, name, variant, path in N.tree_folders(skip=zipped):
        if only and sid not in only:
            continue
        info = {'key': 'smgo/' + sid, 'set': 'smgo', 'id': sid, 'name': name, 'variant': variant, 'source': path,
                'container': 'server tree folder'}
        geoms = [n for n in os.listdir(path) if n.endswith('.geom')]
        gcx = {r: open(os.path.join(path, 'scenerio.gcx' + r), 'rb').read() for r in ('_us', '_eu', '_jp')
               if os.path.isfile(os.path.join(path, 'scenerio.gcx' + r))}
        if len(geoms) != 1:
            print('%s: geom %s: skipped' % (sid, geoms))
            continue
        info['geom_name'] = geoms[0]
        geom = open(os.path.join(path, geoms[0]), 'rb').read()
        # the same file as a stock stage's? (by md5 against every extracted MPO+ stage)
        for k in N.keys():
            if k.startswith('mpop/') and N.load_source(k)['geom_md5'] == N.md5(geom):
                info.setdefault('geom_same_as', []).append(k)
        put(info['key'], info, geom, gcx)
    for sid, name, variant, path in N.custom_zips():
        if only and sid not in only:
            continue
        info = {'key': 'smgo/' + sid, 'set': 'smgo', 'id': sid, 'name': name, 'variant': variant,
                'source': path, 'container': 'zip', 'zip_md5': N.md5(open(path, 'rb').read())}
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            geoms = [n for n in names if n.endswith('.geom')]
            gcx = {}
            for r in ('_us', '_eu', '_jp'):
                n = '%s/scenerio.gcx%s' % (sid, r)
                if n in names:
                    gcx[r] = z.read(n)
            if len(geoms) != 1 or not gcx:
                print('%s: geom %s, scripts %s: skipped' % (sid, geoms, list(gcx)))
                continue
            info['geom_name'] = os.path.basename(geoms[0])
            put(info['key'], info, z.read(geoms[0]), gcx)


if __name__ == '__main__':
    main()
