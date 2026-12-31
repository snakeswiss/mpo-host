#!/usr/bin/env python3
"""Proof that the C++ .geom reader of the bots (nav/mpo_geom.cpp) reads what the project's proven reader
(tools/mapaudit/geomfile.py, byte-for-byte round trip) reads: on every extracted stage, the same distinct faces
(4 vertices as 32-bit floats to 0.001, stored normal, material word), the same number of cell copies of each, the same locators
(name, parent group, position, yaw). The placed objects (0x042005 nodes, which the proven reader leaves unread) are
compared with an independent decode here (py_objects): the same faces to 1 unit and material.

    python3 -I tools/nav/check_decoder.py [mpo_navtool]      -> work/nav/check_decoder.txt
"""
import collections
import os

import numpy as np
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import navlib as N  # noqa: E402


def py_side(g):
    faces = collections.Counter()
    seen = {}
    for f in g.faces():
        key = (tuple(tuple(round(c) for c in v) for v in f.verts), f.mat)
        full = (tuple('%.3f' % float(np.float32(c)) for v in f.verts for c in v),
                tuple('%d' % c for c in f.normal[:3]), '%08x' % f.mat)
        if key not in seen:
            seen[key] = full
        faces[seen[key]] += 1
    locs = set()
    for n in g.leaves():
        par = n.parent.name if n.parent is not None else 0
        yaw = n.rot[1] if n.rot else -1
        locs.add(('%06x' % n.name, '%06x' % par, '%.3f' % n.pos[0], '%.3f' % n.pos[1], '%.3f' % n.pos[2], str(yaw)))
    return faces, locs


def py_objects(g, exact=False):
    """Placed objects (0x042005 grid nodes), decoded here independently of the C++ (MGO1 doll_geom's layout): the instance box
    at node + 0x18, its 4 x 4 matrix at + 0x38 (row vectors), its first descriptor at + 0x78; the object's chain of leaves holds
    local faces. Returns a Counter of (12 world coordinates rounded to 1 unit, material)."""
    d = g.d
    out = collections.Counter()
    seen = set()
    for ptr, nodes in g.grid['chains'].items():
        for n in nodes:
            if n.flag & 0xFFFFFF != 0x042005:
                continue
            ua = n.off + 0x18
            key = d[ua + 0x20:ua + 0x64]
            if key in seen:
                continue
            seen.add(key)
            m = np.array(struct.unpack_from('<16f', d, ua + 0x20), dtype=np.float64).reshape(4, 4)
            desc = struct.unpack_from('<I', d, ua + 0x60)[0]
            for _ in range(64):
                dtype = d[desc]
                o = struct.unpack_from('<I', d, desc + 8)[0]
                for _ in range(4096):
                    if not o:
                        break
                    flag, nxt, prev, size = struct.unpack_from('<Iiii', d, o)
                    leaf = o if flag & 7 == 2 else (o + 16 * size if size > 0 else 0)
                    if leaf and struct.unpack_from('<I', d, leaf)[0] & 7 == 2:
                        nf = struct.unpack_from('<I', d, leaf)[0] >> 24
                        for s in range(nf):
                            fo = leaf + 0x18 + 16 * s
                            b58 = struct.unpack_from('<Q', d, fo)[0]
                            tg = [fo + 8 * ((b58 >> (10 * i)) & 0x3FF) for i in range(6)]
                            tr = np.array(struct.unpack_from('<3f', d, tg[5]), dtype=np.float64)
                            vs = [np.array(struct.unpack_from('<3h', d, t), dtype=np.float64) + tr for t in tg[:4]]
                            w = [v[0] * m[0, :3] + v[1] * m[1, :3] + v[2] * m[2, :3] + m[3, :3] for v in vs]
                            mat = struct.unpack_from('<I', d, fo + 12)[0]
                            if exact:
                                out[(tuple(float(np.float32(c)) for v in w for c in v), '%08x' % mat)] += 1
                            else:
                                out[(tuple(int(round(c)) for v in w for c in v), '%08x' % mat)] += 1
                    if nxt == 0:
                        break
                    o += 16 * nxt
                if dtype & 1:
                    break
                desc += 24
    return out


def same_objects(a, b):
    """The same faces within 1.5 units (the matrices' 1e-7 terms put some coordinates on either side of a .5)."""
    la = sorted(((m, c) for (c, m), n in a.items() for _ in range(n)), key=lambda x: (x[0], tuple(round(v / 10) for v in x[1])))
    lb = sorted(((m, c) for (c, m), n in b.items() for _ in range(n)), key=lambda x: (x[0], tuple(round(v / 10) for v in x[1])))
    if len(la) != len(lb):
        return False
    unmatched = list(lb)
    for m, c in la:
        for k, (m2, c2) in enumerate(unmatched):
            if m == m2 and max(abs(x - y) for x, y in zip(c, c2)) <= 1.5:
                del unmatched[k]
                break
        else:
            return False
    return True


def cpp_side(tool, path):
    out = subprocess.run([tool, 'dump', path], capture_output=True, text=True, check=True).stdout.splitlines()
    faces = collections.Counter()
    objs = collections.Counter()
    locs = set()
    for ln in out:
        w = ln.split()
        if w[0] == 'F':
            faces[(tuple(w[1:13]), tuple(w[13:16]), w[16])] += int(w[17])
        elif w[0] == 'O':
            objs[(tuple(int(round(float(c))) for c in w[1:13]), w[16])] += 1
        elif w[0] == 'L':
            locs.add(tuple(w[1:7]))
    return faces, locs, objs


def norm0(t):
    return tuple('0.000' if x == '-0.000' else x for x in t)


def main():
    tool = sys.argv[1] if len(sys.argv) > 1 else os.path.join(N.WORK, 'bin', 'mpo_navtool')
    lines, bad = [], 0
    for key in N.keys():
        src = N.load_source(key)
        if src['format'] != 'mpo':
            lines.append('%-14s not an MPO .geom (%s): not read by either' % (key, src['format']))
            continue
        path = os.path.join(N.stage_dir(key), 'stage.geom')
        g = N.Geom(open(path, 'rb').read())
        pf, pl = py_side(g)
        cf, cl, co = cpp_side(tool, path)
        po = py_objects(g)
        pf = collections.Counter({(norm0(a), b, c): n for (a, b, c), n in pf.items()})
        cf = collections.Counter({(norm0(a), b, c): n for (a, b, c), n in cf.items()})
        same_f = pf == cf
        same_l = pl == cl
        same_o = same_objects(po, co)
        ok = same_f and same_l and same_o
        bad += not ok
        lines.append('%-14s faces %5d / %5d (records %6d / %6d) %s; locators %4d / %4d %s; placed object faces %4d / %4d %s' % (
            key, len(pf), len(cf), sum(pf.values()), sum(cf.values()), 'SAME' if same_f else 'DIFFERENT',
            len(pl), len(cl), 'SAME' if same_l else 'DIFFERENT', sum(po.values()), sum(co.values()), 'SAME' if same_o else 'DIFFERENT'))
        if not same_f:
            lines.append('   only python: %s' % list((pf - cf).items())[:2])
            lines.append('   only c++:    %s' % list((cf - pf).items())[:2])
    lines.append('%d stage(s) differ' % bad)
    txt = '\n'.join(lines)
    print(txt)
    open(os.path.join(N.WORK, 'check_decoder.txt'), 'w').write(txt + '\n')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
