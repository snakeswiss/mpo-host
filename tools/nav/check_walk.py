#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Proof that a stage's mesh stays on the floors of its collision (the project's notes), with this file's own reading of the faces (numpy, not the mesh
builder's code). Two faults of 22/12 passed every other check: false floors inside blocks, and a crawl space joined to the block's top.

    python3 -I tools/nav/check_walk.py [PAIRS=250] [key ...]      -> work/nav/check_walk.txt        (navserve: MPO_NAVSERVE)

floors  every sampled standing place (sky.tsv) has a face under it that carries a player (material & 0x10, not & 0x424002), or stands on the edge
        of a step beside an upright face
points  no spawn place or objective is taken to a place under the floor it stands on, or to a height without a floor
ways    along sampled ways, between two corners without a link, the floor leads from the one height to the other in steps a player walks
"""
import math
import os
import random
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..')]
import json  # noqa: E402

import check_los as L  # noqa: E402
import navlib as N  # noqa: E402
import walkgraph as W  # noqa: E402
from brain.nav import NAVSERVE, Nav  # noqa: E402

UP, DOWN = 540.0, 660.0              # a step walked up (500) and down, with the voxels' rounding
NEAR = 80.0                          # a mesh height against its face
WAY_OFF = 300.0                      # the end of a piece of way against the floor that leads there


def holds(m):
    """the project's notes, written a second time on purpose."""
    return bool(m & 0x10) and not m & 0x20002


def slides(m):
    return bool(m & 0x404000)


class Edges:
    """The upright faces that hold a player: beside a step the mesh draws a short ramp, on no floor of its own."""

    def __init__(self, faces):
        v = [np.asarray(f.v, float) for f in faces if holds(f.mat) and abs(normal_y(f)) < 0.5]
        self.lo = np.array([x.min(axis=0) for x in v]).reshape(-1, 3)
        self.hi = np.array([x.max(axis=0) for x in v]).reshape(-1, 3)
        # the face's line on the ground: its two points farthest apart
        a, b = [], []
        for x in v:
            q = x[:, [0, 2]]
            i, j = max(((i, j) for i in range(4) for j in range(i)), key=lambda t: np.linalg.norm(q[t[0]] - q[t[1]]))
            a.append(q[i])
            b.append(q[j])
        self.a, self.b = np.array(a).reshape(-1, 2), np.array(b).reshape(-1, 2)

    def beside(self, x, z, y, off=75.0):
        k = (self.lo[:, 1] <= y + NEAR) & (self.hi[:, 1] >= y - NEAR) & (self.lo[:, 0] <= x + off) & (self.hi[:, 0] >= x - off) \
            & (self.lo[:, 2] <= z + off) & (self.hi[:, 2] >= z - off)
        if not k.any():
            return False
        a, d, p = self.a[k], self.b[k] - self.a[k], np.array([x, z])
        t = np.clip(((p - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-9), 0, 1)
        return bool((np.linalg.norm(p - a - d * t[:, None], axis=1) <= off).any())


class Floors:
    def __init__(self, faces):
        t = np.array([[f.v[i] for i in tri] for f in faces for tri in ((0, 1, 2), (0, 2, 3))], dtype=float).reshape(-1, 3, 3)
        a, b, c = t[:, 0], t[:, 1], t[:, 2]
        d = (b[:, 2] - c[:, 2]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 2] - c[:, 2])
        k = np.abs(d) > 1
        self.a, self.b, self.c, self.d = a[k], b[k], c[k], d[k]
        self.lo, self.hi = t.min(axis=1)[k], t.max(axis=1)[k]

    def box(self, x0, x1, z0, z1):
        return np.nonzero((self.lo[:, 0] <= x1 + 5) & (self.hi[:, 0] >= x0 - 5) & (self.lo[:, 2] <= z1 + 5) & (self.hi[:, 2] >= z0 - 5))[0]

    def heights(self, x, z, ii=None):
        ii = self.box(x, x, z, z) if ii is None else ii
        a, b, c, d = self.a[ii], self.b[ii], self.c[ii], self.d[ii]
        u = ((b[:, 2] - c[:, 2]) * (x - c[:, 0]) + (c[:, 0] - b[:, 0]) * (z - c[:, 2])) / d
        v = ((c[:, 2] - a[:, 2]) * (x - c[:, 0]) + (a[:, 0] - c[:, 0]) * (z - c[:, 2])) / d
        w = 1 - u - v
        k = (u >= -.01) & (v >= -.01) & (w >= -.01)
        return u[k] * a[k, 1] + v[k] * b[k, 1] + w[k] * c[k, 1]

    def at(self, x, z, y, near=NEAR):
        """A floor at this height here, or beside it (the voxels are 25 wide)."""
        return any((np.abs(self.heights(x + dx, z + dz) - y) <= near).any() for dx, dz in ((0, 0), (40, 0), (-40, 0), (0, 40), (0, -40)))


    def under_all(self, pts, near=NEAR):
        """at() for many places: face by face over the places sorted by X."""
        o = np.argsort(pts[:, 0])
        x, z, y = pts[o, 0], pts[o, 1], pts[o, 2]
        ok = np.zeros(len(pts), bool)
        for a, b, c, d, lo, hi in zip(self.a, self.b, self.c, self.d, self.lo, self.hi):
            i, j = np.searchsorted(x, (lo[0] - 41, hi[0] + 41))
            k = i + np.nonzero(~ok[i:j] & (z[i:j] >= lo[2] - 41) & (z[i:j] <= hi[2] + 41))[0]
            for dx, dz in ((0, 0), (40, 0), (-40, 0), (0, 40), (0, -40)):
                if not len(k):
                    break
                u = ((b[2] - c[2]) * (x[k] + dx - c[0]) + (c[0] - b[0]) * (z[k] + dz - c[2])) / d
                v = ((c[2] - a[2]) * (x[k] + dx - c[0]) + (a[0] - c[0]) * (z[k] + dz - c[2])) / d
                w = 1 - u - v
                hit = (u >= -.01) & (v >= -.01) & (w >= -.01) & (np.abs(u * a[1] + v * b[1] + w * c[1] - y[k]) <= near)
                ok[k[hit]] = True
                k = k[~hit]
        out = np.zeros(len(pts), bool)
        out[o] = ok
        return out


def places(d):
    for ln in open(os.path.join(d, 'sky.tsv')):
        if not ln.startswith('#'):
            w = ln.split('\t')
            yield float(w[0]), float(w[1]), float(w[2])


def stage(key, pairs):
    d = N.stage_dir(key)
    faces = W.unique_faces(N.load_geom(key))
    faces += L.object_faces(N.load_geom(key)) + L.script_faces(d)
    ups = [f for f in faces if holds(f.mat) and normal_y(f) >= 0.5]
    stand, walk = Floors([f for f in ups if not slides(f.mat)]), Floors(ups)
    pts = np.array(list(places(d)))
    n = len(pts)
    edges = Edges(faces)
    no_floor = [(int(x), int(y), int(z)) for x, z, y in pts[~stand.under_all(pts)] if not edges.beside(x, z, y)]
    points = [p for p in json.load(open(os.path.join(d, 'report.json')))['point_detail']
              if p['kind'] in ('spawn', 'objective') and p.get('group') != 'TARGET' and p.get('mesh_y') is not None]
    wrong = []
    for p in points:
        x, y, z = p['pos']
        under = [h for h in stand.heights(x, z) if h <= y + 260]
        if (under and p['mesh_y'] < max(under) - 100) or (not p.get('mesh_offset') and not stand.at(x, z, p['mesh_y'])):
            wrong.append((p['group'], p['name'], int(y), 'floor', int(max(under)) if under else None, 'mesh', p['mesh_y']))
    r, seen, off = random.Random(3), set(), {}
    nav = Nav(NAVSERVE)
    nav.load(d)
    todo = [(r.choice(points), g) for g in points if g['kind'] == 'objective' for _ in range(4)]
    todo += [(r.choice(points), r.choice(points)) for _ in range(pairs)]
    for a, b in todo:
        w, _ = nav.path(tuple(a['pos']), tuple(b['pos']))
        for p, q in zip(w or [], (w or [])[1:]):
            if p.link or (p.p, q.p) in seen:
                continue
            seen.add((p.p, q.p))
            if leads(walk, p.p, q.p) > WAY_OFF:
                off[p.p, q.p] = (a['name'], b['name'])
    nav.close()
    ok = len(no_floor) <= n / 1000 and not wrong and not off
    return ok, ('%-14s %6d places, no floor under %3d; %3d points, wrong %d; %4d pieces of way, the floor leads elsewhere %d  %s'
                % (key, n, len(no_floor), len(points), len(wrong), len(seen), len(off), 'PASS' if ok else 'FAIL')), no_floor, wrong, off


def normal_y(f):
    if getattr(f, 'n', None) is not None:
        return f.n[1]
    n = np.cross(f.v[1] - f.v[0], f.v[2] - f.v[0])
    return abs(n[1]) / (np.linalg.norm(n) or 1.0)


def leads(fl, p, q):
    """How far the floors end from q's height, walked from p (every height a walk may be at: a floor over a floor)."""
    dx, dz = q[0] - p[0], q[2] - p[2]
    m = max(1, int(math.hypot(dx, dz) / 50))
    ii = fl.box(min(p[0], q[0]), max(p[0], q[0]), min(p[2], q[2]), max(p[2], q[2]))
    at = {float(p[1])}
    for i in range(1, m + 1):
        h, now = fl.heights(p[0] + dx * i / m, p[2] + dz * i / m, ii), set()
        for y in at:
            c = [round(float(v)) for v in h if -DOWN <= v - y <= UP]
            now.update(c or [y])
        at = now
    # (the last point may lie on a stair's or a step's edge: the floors a hand's breadth beside it count too)
    for y in list(at):
        for ex, ez in ((60, 0), (-60, 0), (0, 60), (0, -60)):
            at.update(float(v) for v in fl.heights(q[0] + ex, q[2] + ez) if -DOWN <= v - y <= UP)
    return min(abs(y - q[1]) for y in at)


def main():
    args = sys.argv[1:]
    pairs = int(args.pop(0)) if args and args[0].isdigit() else 250
    keys = args or [k for k in N.keys() if os.path.isfile(os.path.join(N.stage_dir(k), 'navmesh.bin'))]
    out, bad = [], 0
    for key in keys:
        ok, line, *found = stage(key, pairs)
        bad += not ok
        out.append(line)
        print(line, flush=True)
        for name, x in zip(('no floor', 'points', 'ways'), found):
            if x and not (ok and name == 'no floor'):
                out.append('    %s: %s' % (name, list(x.items() if isinstance(x, dict) else x)[:6]))
                print(out[-1], flush=True)
    out.append('%d stage(s) fail' % bad)
    print(out[-1])
    open(os.path.join(N.WORK, 'check_walk.txt'), 'w').write('\n'.join(out) + '\n')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
