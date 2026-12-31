#!/usr/bin/env python3
"""Proof of the bots' line test (nav/mpo_nav.cpp NavMesh::Clear: no sight and no shot through the collision, the MGO1 Host
wall-bang lesson; the project's notes): on each stage, N segments between places of the nav mesh (eye 1,300 over the feet to chest
800 over the feet) are tested by the C++ line test and by an independent one (numpy,
every face of the proven reader's collision, (the project's notes). The two must agree on every
segment, for every kind of line (nav/mpo_nav.h LineKind: every face, and the game's own masks of the project's notes), with the objects
the stage script places (objects.tsv). Then the same segments against the collision with 25 % of its faces removed (50 or 75 %
where 25 opens none): the check must see lines that became clear (it would catch a line test that misses walls).

    python3 -I tools/nav/check_los.py [N=1500] [key ...]      -> work/nav/check_los.txt
"""
import os
import random
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import navlib as N  # noqa: E402
import walkgraph as W  # noqa: E402

# the game's own ray masks (the project's notes), written here a second time on purpose: does a face of this material stop the ray?
STOPS = {'all': lambda m: True,
         'bullet': lambda m: m & 0x42,
         'walk': lambda m: m & 0x10 and not m & 0x20002,
         'sight': lambda m: m & 0x82 or (m & 0x2000 and not m & 0x2),
         'fire': lambda m: m & 0xC2 or (m & 0x2000 and not m & 0x2),
         'grenade': lambda m: m & 0x82,
         'rocket': lambda m: m & 0xC6}
KINDS = list(STOPS)              # in the order of LineKind (nav/mpo_nav.h)


def object_faces(g):
    """The placed objects' faces (0x042005 nodes, the project's notes), decoded by check_decoder.py's own Python reader."""
    import check_decoder as CD
    out = []
    for (coords, mat), n in CD.py_objects(g, exact=True).items():
        f = W.Face()
        f.v = np.array(coords, float).reshape(4, 3)
        f.mat = int(mat, 16)
        f.kind = 'object'
        out.append(f)
    return out


def script_faces(d):
    """The faces of the objects the stage script places (objects.tsv, tools/nav/objects.py)."""
    out = []
    path = os.path.join(d, 'objects.tsv')
    for ln in open(path) if os.path.isfile(path) else ():
        if ln.startswith('#'):
            continue
        w = ln.split()
        f = W.Face()
        f.v = np.array(w[5:17], float).reshape(4, 3)
        f.mat = int(w[1], 16)
        f.kind = 'object'
        out.append(f)
    return out


class Lines:
    def __init__(self, faces, skip=lambda f: False):
        tris, mats = [], []
        for f in faces:
            if skip(f):
                continue
            v = f.v
            for a, b, c in ((0, 1, 2), (0, 2, 3)):
                e1, e2 = v[b] - v[a], v[c] - v[a]
                if np.linalg.norm(np.cross(e1, e2)) < 1.0:
                    continue
                tris.append((v[a], v[b], v[c]))
                mats.append(f.mat)
        t = np.array(tris, float).reshape(-1, 3, 3)
        self.a, self.e1, self.e2 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
        self.lo, self.hi = t.min(axis=1), t.max(axis=1)
        self.mat = np.array(mats, dtype=np.int64)

    def clear(self, p, q):
        return not len(self.met(p, q))

    def met(self, p, q):
        """The materials of every face the segment crosses."""
        p, q = np.asarray(p, float), np.asarray(q, float)
        d = q - p
        lo, hi = np.minimum(p, q), np.maximum(p, q)
        m = np.all(self.hi >= lo - 1, axis=1) & np.all(self.lo <= hi + 1, axis=1)
        if not m.any():
            return self.mat[:0]
        a, e1, e2 = self.a[m], self.e1[m], self.e2[m]
        h = np.cross(d, e2)
        det = (e1 * h).sum(1)
        ok = np.abs(det) > 1e-6
        inv = np.where(ok, 1.0 / np.where(ok, det, 1), 0)
        s = p - a
        u = (s * h).sum(1) * inv
        qq = np.cross(s, e1)
        v = (qq * d).sum(1) * inv
        t = (qq * e2).sum(1) * inv
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-4) & (t < 1 - 1e-4)
        return self.mat[m][hit]


def main():
    args = sys.argv[1:]
    n = int(args.pop(0)) if args and args[0].isdigit() else 1500
    keys = args or [k for k in N.keys() if os.path.isfile(os.path.join(N.stage_dir(k), 'navmesh.bin'))]
    tool = os.path.join(N.WORK, 'bin', 'mpo_navtool')
    lines, bad = [], 0
    for key in keys:
        d = N.stage_dir(key)
        rng = random.Random(12345)
        pts = []
        for ln in open(os.path.join(d, 'sky.tsv')):
            if ln.startswith('#'):
                continue
            w = ln.split('\t')
            pts.append((float(w[0]), float(w[2]), float(w[1])))
        segs = []
        for _ in range(n):
            a, b = rng.choice(pts), rng.choice(pts)
            segs.append((a[0], a[1] + 1300.0, a[2], b[0], b[1] + 800.0, b[2]))
        tmp = os.path.join(d, 'los_segments.txt')
        with open(tmp, 'w') as f:
            for s in segs:
                f.write('%.1f %.1f %.1f %.1f %.1f %.1f\n' % s)
        out = subprocess.run([tool, 'lines', d, tmp], capture_output=True, text=True, check=True).stdout.split('\n')
        cpp = [tuple(int(x) for x in ln.split()) for ln in out if ln.strip()]
        g = N.load_geom(key)
        faces = W.unique_faces(g) + object_faces(g) + script_faces(d)
        whole = Lines(faces)
        # the sensitivity: faces taken out at random (25 %, else 50, else 75) until some lines open
        rnd = random.Random(7)
        frac, holed = 0.25, None
        blocked = [s for s, c in zip(segs, cpp) if not c[0]]
        for frac in (0.25, 0.5, 0.75):
            drop = set(id(f) for f in rnd.sample(faces, max(1, int(len(faces) * frac))))
            holed = Lines(faces, lambda f: id(f) in drop)
            if any(holed.clear(s[:3], s[3:]) for s in blocked[:300]):
                break
        differ, clear, opened = [0] * len(KINDS), [0] * len(KINDS), 0
        for s, c in zip(segs, cpp):
            p, q = s[:3], s[3:]
            met = [int(m) for m in set(whole.met(p, q).tolist())]
            mine = [not any(stop(m) for m in met) for stop in STOPS.values()]
            for i, (m, x) in enumerate(zip(mine, c)):
                differ[i] += m != bool(x)
                clear[i] += m
            opened += holed.clear(p, q) and not mine[0]
        ok = not any(differ) and opened > 0 and len(cpp) == len(segs) and all(len(c) == len(KINDS) for c in cpp)
        bad += not ok
        lines.append('%-14s %d segments: clear %s; C++ and numpy differ: %s; %d %% of faces removed: %d lines opened  %s'
                     % (key, len(segs), ', '.join('%s %d' % x for x in zip(KINDS, clear)), sum(differ) and dict(zip(KINDS, differ)) or 0,
                        int(frac * 100), opened, 'PASS' if ok else 'FAIL'))
        print(lines[-1], flush=True)
        os.remove(tmp)
    lines.append('%d stage(s) fail' % bad)
    open(os.path.join(N.WORK, 'check_los.txt'), 'w').write('\n'.join(lines) + '\n')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
