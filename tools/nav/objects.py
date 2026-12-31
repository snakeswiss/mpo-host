#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""The collision objects a stage's script places during a round: doors, gates, trucks, walls that break (the project's notes). They are not in
the grid of the .geom; the game keeps them in a list of its own, and every ray of a bullet, a sight or a walker tests that list too.
 Writes <stage>/objects.tsv: one line per face, in the world, which the mesh builder and the line tests add to the
grid's faces (nav/mpo_geom.cpp LoadStage).

  python3 -I tools/nav/objects.py [SET/ID ...]      (default: every stage of NAV_WORK/stages)

Where the values come from:
  - the .geom's chunk of type 1 (the object group) is a table of entries of 0x70 bytes: +0x00 half extents, +0x0C the box's material (the
    faces' bits put together: not used), +0x10 centre, +0x1C name hash, +0x20 a matrix, +0x60 the first descriptor of its faces; the same
    record as at + 0x18 of a grid object node (0x042005), read by the same code below;
  - the script creates one with a command of class 0xBD8D95: its id, -c the entry's name hash, then -p x y z with -r rx ry rz, or -e a
    locator of the .geom. 65,536 is a full turn. An argument is a constant, the k-th argument of the procedure's call, the k-th value
    of a row of the script's loop (class 0x542B2D: -a values a row, -r rows, -d the values, -e the block), or an expression.
Checked: n02kai's two gates come out where the grid's own nodes have them; the doors of n01kai where bots were held 410 before them."""
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import navlib as N                                   # noqa: E402
import spawns as S                                   # noqa: E402

OBJECT = 0xBD8D95
LOOP = 0x542B2D
TURN = 65536.0


def entries(g):
    """The object group: name hash -> (half, centre, first descriptor)."""
    c = next((c for c in g.chunks if str(c).startswith('type 1 ')), None)
    out = {}
    if c is None:
        return out
    d, o, end = g.d, c.off, c.off + c.size
    while o + 0x70 <= end:
        half, centre = struct.unpack_from('<3f', d, o), struct.unpack_from('<3f', d, o + 0x10)
        name, desc = struct.unpack_from('<I', d, o + 0x1C)[0], struct.unpack_from('<I', d, o + 0x60)[0]
        # the table ends where its first descriptors begin
        if not c.off < desc < c.off + c.size or not all(math.isfinite(v) and abs(v) < 1e6 for v in half + centre):
            break
        end = min(end, desc)
        out[name] = (half, centre, desc)
        o += 0x70
    return out


def faces(d, desc):
    """The faces under a descriptor (a run ends with bit 0 of the type byte), in the object's own frame: [(4 points, stored normal,
    material)]."""
    out = []
    for _ in range(64):
        kind, o = d[desc], struct.unpack_from('<I', d, desc + 8)[0]
        for _ in range(4096):
            if not o:
                break
            flag, nxt, _prev, size = struct.unpack_from('<Iiii', d, o)
            leaf = o if flag & 7 == 2 else (o + 16 * size if size > 0 else 0)
            if leaf and struct.unpack_from('<I', d, leaf)[0] & 7 == 2:
                for s in range(struct.unpack_from('<I', d, leaf)[0] >> 24):
                    fo = leaf + 0x18 + 16 * s
                    bits = struct.unpack_from('<Q', d, fo)[0]
                    at = [fo + 8 * ((bits >> (10 * i)) & 0x3FF) for i in range(6)]
                    t = struct.unpack_from('<3f', d, at[5])
                    v = [tuple(a + b for a, b in zip(struct.unpack_from('<3h', d, p), t)) for p in at[:4]]
                    n = tuple(c / 32000.0 for c in struct.unpack_from('<3h', d, at[4]))
                    out.append((v, n, struct.unpack_from('<I', d, fo + 12)[0]))
            if nxt == 0:
                break
            o += 16 * nxt
        if kind & 1:
            break
        desc += 24
    return out


def matrix(rot):
    """Row vectors (x' = x M): the grid's gates have rot y 49,153 and the rows (0, 0, 1), (0, 1, 0), (-1, 0, 0)."""
    m = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    for axis, r in enumerate(rot):
        a = r * 2 * math.pi / TURN
        c, s = math.cos(a), math.sin(a)
        k = [[[1, 0, 0], [0, c, s], [0, -s, c]], [[c, 0, -s], [0, 1, 0], [s, 0, c]], [[c, s, 0], [-s, c, 0], [0, 0, 1]]][axis]
        m = [[sum(m[i][j] * k[j][n] for j in range(3)) for n in range(3)] for i in range(3)]
    return m


SIZES = {0x01: 2, 0x02: 1, 0x03: 1, 0x04: 1, 0x06: 3, 0x09: 4, 0x0A: 4, 0x0D: 4, 0x11: 3}      # bytes after the kind


def argument(kind, args):
    k = kind - 0x41
    return args[k] if args is not None and k < len(args) else None


def expression(raw, args, variables):
    """An expression (kind 0x30, postfix): constants, arguments, variables (0x11 and 3 bytes), 0xA4 plus, 0xA6 times, 0xA7 divided
    by, 0xB6 the assignment, 0xA0 the end. Examples: n05kai's gate, 65536 * variable / 360 (its matrix in RAM); n18's crates, argument + 500
    (they then fill the strip the stage's own rims run round; with minus they would stand in the rock). None when it holds anything else."""
    stack, o = [], 0
    while o < len(raw):
        b = raw[o]
        n = SIZES.get(b, 0)
        body = raw[o + 1:o + 1 + n]
        o += 1 + n
        if b == 0xA0:
            break
        if b == 0x11:
            stack.append(('var', bytes(body)))
        elif 0x41 <= b <= 0x4F:
            stack.append(argument(b, args))
        elif b >= 0xC0:
            stack.append((b & 0x3F) - 1)
        elif b == 0x01:
            stack.append(struct.unpack('<h', body)[0])
        elif b in (0x02, 0x03, 0x04):
            stack.append(body[0])
        elif b in (0x09, 0x0A, 0x0D):
            stack.append(struct.unpack('<i', body)[0])
        elif b in (0xA4, 0xA6, 0xA7, 0xB6) and len(stack) >= 2:
            y, x = stack.pop(), stack.pop()
            if b == 0xB6 and isinstance(x, tuple):
                y = variables.get(y[1]) if isinstance(y, tuple) else y
                variables[x[1]] = y
                stack.append(y)
                continue
            x, y = (variables.get(v[1]) if isinstance(v, tuple) else v for v in (x, y))
            stack.append(None if x is None or y is None or (b == 0xA7 and not y) else x + y if b == 0xA4 else x * y if b == 0xA6
                         else int(x / y))
        else:
            return None
    v = stack[-1] if len(stack) == 1 else None
    return variables.get(v[1]) if isinstance(v, tuple) else v


def value(t, args, variables):
    """A script value: an integer, the k-th argument (kind 0x41 = the first) of the row or call it stands in, a variable, an expression."""
    if 0x41 <= t.kind <= 0x4F:
        return argument(t.kind, args)
    if t.kind == 0x30:
        return expression(t.raw, args, variables)
    if t.kind == 0x11:
        return variables.get(bytes(t.raw[1:4]))
    return S.small_int(t)


def placements(x):
    """Every object the script creates: [{id, group, at, rot, locator, proc, open}]; `open` lists what could not be read."""
    starts = {x.proc_start(k): k + 1 for k in range(len(x.procs))}
    procs = {}
    cur = 0
    for t in x.body:
        cur = starts.get(t.off, cur)
        procs.setdefault(cur, []).append(t)
    out, done, variables = [], set(), {}

    def options(t):
        return {chr(o.raw[0]): o.items for o in t.items[1] if o.kind == 0x50 and o.raw}

    def visit(t, args, proc):
        if t.kind == 0x60 and len(t.items) == 2:
            a = [value(i, args, variables) if i.kind < 0x50 or i.kind >= 0xC0 else None for i in t.items[0]]
            opt = options(t)
            if LOOP in a and 'a' in opt and 'd' in opt and 'e' in opt:
                n = value(opt['a'][0], args, variables) or 1
                data = [value(i, args, variables) for i in opt['d'] if i.kind != 0]
                for r in range(0, len(data) - n + 1, n):
                    for b in opt['e']:
                        visit(b, data[r:r + n], proc)
                return
            if OBJECT in a:
                o = dict(id=next((v for v in a if v is not None and v != OBJECT), None), proc=proc, open=[],
                         group=value(opt['c'][0], args, variables) if 'c' in opt else None, at=None, rot=(0, 0, 0), locator=None)
                num = lambda k: [value(i, args, variables) for i in opt[k] if i.kind != 0][:3]      # noqa: E731
                if 'p' in opt:
                    o['at'] = num('p')
                    if 'r' in opt:
                        o['rot'] = num('r')
                    if None in o['at'] or None in o['rot']:
                        o['open'].append('place')
                elif 'e' in opt:
                    o['locator'] = value(opt['e'][0], args, variables)
                key = (o['id'], o['group'], tuple(o['at'] or ()), o['locator'])
                if key not in done:
                    done.add(key)
                    out.append(o)
                return
        if t.kind == 0x30:
            expression(t.raw, args, variables)                # an assignment
            return
        if t.kind == 0x70:
            # a call: the procedure once more with these arguments
            n, a = struct.unpack('<H', t.raw)[0], [value(i, args, variables) for i in t.items if i.kind != 0]
            if any(v is not None for v in a) and n in procs and (n, tuple(a)) not in done:
                done.add((n, tuple(a)))
                for b in procs[n]:
                    visit(b, a, n)
        for i in t.items:
            for j in (i if isinstance(i, list) else [i]):
                visit(j, args, proc)

    for n, body in procs.items():
        for t in body:
            visit(t, None, n)
    for t in x.main:
        visit(t, None, 0)
    # a procedure's own turn without arguments leaves its arguments open: the turns of its calls replace it
    whole = lambda o: o['group'] is not None and (o['locator'] is not None or (o['at'] and None not in o['at']))      # noqa: E731
    known = {o['proc'] for o in out if whole(o)}
    return [o for o in out if whole(o) or o['proc'] not in known]


def stage(key):
    """(objects, faces in the world [(object number, 4 points, normal, material)])."""
    d = N.stage_dir(key)
    g = N.load_geom(key)
    x = N.Gcx(open(os.path.join(d, 'scenerio.gcx'), 'rb').read())
    group, loc = entries(g), {n.name: n for n in g.locs}
    objs, out = placements(x), []
    for k, o in enumerate(objs):
        if o['locator'] is not None:
            n = loc.get(o['locator'])
            if n is None:
                o['open'].append('locator %06x' % o['locator'])
            else:
                o['at'], o['rot'] = [float(c) for c in n.pos[:3]], tuple(n.rot[:3]) if n.rot else (0, 0, 0)
        e = group.get(o['group'])
        if e is None:
            o['open'].append('no collision entry' if o['group'] is None else 'no entry %06x' % o['group'])
        if o['at'] is None and not o['open']:
            o['open'].append('place')
        if o['open']:
            continue
        m, t = matrix(o['rot']), o['at']
        o['faces'] = 0
        for v, nrm, mat in faces(g.d, e[2]):
            out.append((k, [tuple(sum(p[i] * m[i][n] for i in range(3)) + t[n] for n in range(3)) for p in v],
                        tuple(sum(nrm[i] * m[i][n] for i in range(3)) for n in range(3)), mat))
            o['faces'] += 1
    return objs, out


def main():
    keys = sys.argv[1:] or [k for k in N.keys() if os.path.isfile(os.path.join(N.stage_dir(k), 'scenerio.gcx'))]
    for key in keys:
        try:
            objs, fs = stage(key)
        except (ValueError, StopIteration) as e:
            print('%-14s not read: %s' % (key, e))
            continue
        path = os.path.join(os.environ.get('NAV_OBJECTS_OUT', ''), key, 'objects.tsv') if os.environ.get('NAV_OBJECTS_OUT') \
            else os.path.join(N.stage_dir(key), 'objects.tsv')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.new', 'w') as f:
            f.write('# objects the script places (tools/nav/objects.py): object, material, normal x y z, 4 points x y z\n')
            for k, v, nrm, mat in fs:
                f.write('%d\t%08x\t%s\n' % (k, mat, '\t'.join(['%.4f' % c for c in nrm] + ['%.3f' % c for p in v for c in p])))
        os.replace(path + '.new', path)
        for k, o in enumerate(objs):
            v = [p for n, q, _, _ in fs if n == k for p in q]
            box = 'X %d..%d Y %d..%d Z %d..%d' % tuple(round(f(p[a] for p in v)) for a in range(3) for f in (min, max)) if v else '-'
            print('%-14s %2d id %s group %s %s faces %s %s%s' % (key, k, o['id'] and '%06x' % (o['id'] & 0xFFFFFFFF), o['group'] and '%06x' % o['group'],
                  'locator %06x' % o['locator'] if o['locator'] is not None else 'place', o.get('faces', '-'), box,
                  '  NOT PLACED: ' + ', '.join(o['open']) if o['open'] else ''))
        if not objs:
            print('%-14s no object placed by the script' % key)


if __name__ == '__main__':
    main()
