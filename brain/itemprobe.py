# SPDX-License-Identifier: GPL-2.0-or-later
"""RE probe inside a playing doll (option --probe-items): where is the Kerotan?

The capture rules' Kerotan starts at its script place (nav rules.tsv, objective KEROTAN). Once in the match the probe
searches the user RAM for float32 triples (x, y, z) within 400 units of that place in x and z, logs each hit with the
words around it, then follows every hit's x, y, z once a second next to the doll's own position. A hit that moves with a carrier is the Kerotan's place; its actor and holder
field follow from the words logged. This reads memory for research only; the brain's decisions never use it."""
import struct


from . import game as G

LO = G.RAM_LO


class ItemProbe:
    def __init__(self, points, radius=400.0):
        self.points = points            # [(name, (x, y, z))]
        self.radius = radius
        self.cands = []                 # [(name, addr)]
        self.scans = 0

    def scan(self, ctx):
        import numpy as np                  # RE runs on this machine only (--probe-items); no server needs it
        buf = G.read_heap(ctx)
        buf = buf[:len(buf) & ~3]
        f = np.frombuffer(buf, dtype='<f4')
        out = []
        for name, (x, y, z) in self.points:
            with np.errstate(invalid='ignore'):
                m = (np.abs(f[:-2] - x) < self.radius) & (np.abs(f[2:] - z) < self.radius)
            for i in np.nonzero(m)[0][:60]:
                addr = LO + 4 * int(i)
                around = [round(float(v), 1) if np.isfinite(v) and abs(v) < 1e7 else None
                          for v in f[max(0, i - 8):i + 12]]
                words = [hex(w) for w in np.frombuffer(buf[4 * max(0, i - 8):4 * (i + 12)], dtype='<u4')]
                out.append(dict(name=name, addr=hex(addr), xyz=[round(float(v), 1) for v in f[i:i + 3]],
                                floats=around, words=words))
                if (name, addr) not in self.cands:
                    self.cands.append((name, addr))
        self.scans += 1
        self.cands = self.cands[:120]
        return out

    def watch(self, ctx):
        rows = []
        for name, addr in self.cands:
            try:
                b = ctx.read(addr, 12)
            except Exception:
                continue
            x, y, z = struct.unpack('<3f', b)
            rows.append((hex(addr), round(x), round(y), round(z)))
        return rows
