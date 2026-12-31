# SPDX-License-Identifier: GPL-2.0-or-later
"""The stage's navigation for the brain: the NAV library's queries through brain/native/navserve (one process per
doll, line protocol), and the per-stage tables (rules.tsv spawns / objectives, chokes, sniper spots, cover) of
the project's notes. Data are derived from the owner's disc (work/nav/stages/<set>/<id>), never shipped."""
import os
import random
import subprocess
import time

from . import meshlist

NAVSERVE = os.environ.get('MPO_NAVSERVE', '/opt/mpohost/dev/brain/bin/navserve')
STAGES = os.environ.get('MPO_NAV_STAGES', '/opt/mpohost/dev/nav/stages')

AREA_STAND, AREA_CRAWL, AREA_DROP, AREA_CLIMB, AREA_LADDER, AREA_VAULT = 1, 3, 4, 5, 6, 7
AREA_LEAP = 8           # a drop of 6,000 to 8,500 that costs LIFE, on a path only where no other way leads on (the project's notes)
# which faces of the collision a line test holds (nav/mpo_nav.h, the project's notes): every one; those that stop a bullet, hold a walker,
# stop the sight (the game's camera and lock-on masks), stop the sight or a bullet
LINE_ALL, LINE_BULLET, LINE_WALK, LINE_SIGHT, LINE_FIRE = 0, 1, 2, 3, 4
# what a doll sees through: nothing at all, until pictures of the game have shown that the faces LINE_SIGHT leaves out are not drawn
# (MPO_BRAIN_SIGHT=1 for the runs that test it). Without it a doll does not see over a ledge whose rim is an invisible wall.
SIGHT = LINE_SIGHT if os.environ.get('MPO_BRAIN_SIGHT', '0') == '1' else LINE_ALL
SIGHT_NAMES = {LINE_ALL: 'all', LINE_SIGHT: 'game'}


def stage_mesh(stage, disc='ULUS10290', stick=''):
    """(folder, version, checksum) of the mesh for the map that is really loaded. A custom map lies on the game's memory stick, and
    SaveMGO may serve another version than the mesh of its name was made for: then the mesh is taken by the SHA-256 of the map's
    collision file (meshlist.py), and an unknown one has none (folder None): walking by a wrong mesh is worse than by sight. A tree
    without a list (meshes.tsv), and a stock map, which comes from the disc, go by the name as before."""
    geom = meshlist.on_stick(stick, stage) if disc in ('ULUS10290', 'ULES01003', 'ULJM05261') else None
    if geom is None or meshlist.read(STAGES) is None:
        return stage_dir(stage, disc), '', ''
    sha = meshlist.sha256(geom)
    d, version = meshlist.find(STAGES, stage, sha)
    return d, version, sha


def stage_dir(stage, disc='ULUS10290'):
    """The NAV folder of a stage name as the game shows it (stage name buffer). MPO+ stock stages are
    mpop/<id> (US .geom = EU's byte for byte); custom SaveMGO maps smgo/<id>; MPO classic mpo_us / mpo_eu.
    On an MPO+ disc the custom builds win: n11, n15, n16, n17 are in mpop/ too (MPO EU's unreleased folders),
    but an MPO+ room on those ids plays SaveMGO's WARHEAD STORAGE, GUEST HOUSE, AIRPORT, POWER SUBSTATION (smgo/; the
    test agent's map audit BT1). smgo/ holds custom ids only, so the stock stages still come from mpop/."""
    if disc in ('ULUS10290', 'ULES01003', 'ULJM05261'):
        sets = ['smgo', 'mpop']
    elif disc == 'ULES00645':
        sets = ['mpo_eu', 'mpo_us', 'smgo']
    else:
        sets = ['mpo_us', 'mpo_eu', 'smgo']
    for s in sets:
        d = os.path.join(STAGES, s, stage)
        if os.path.exists(os.path.join(d, 'navmesh.bin')):
            return d
    return None


class Waypoint:
    __slots__ = ('p', 'area', 'link')

    def __init__(self, p, area, link):
        self.p, self.area, self.link = p, area, link


class NavError(RuntimeError):
    """The navigation server gives no answer. No OSError on purpose: the runtime takes those for a broken connection to
    the game and restarts it."""


class Nav:
    RESPAWN_S = 2.0           # a server that dies again within this long is not started again yet

    def __init__(self, binary=NAVSERVE):
        self.binary = binary
        self.proc = self._spawn()
        self.respawns, self.respawn_t = 0, -1e9
        self.dir = None
        self.points = []        # (rule, role, team, list, x, y, z, yaw)
        self.chokes = []
        self.sniper = []
        self.cover = []
        self.queries = 0

    def _spawn(self):
        return subprocess.Popen([self.binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)

    def _talk(self, line):
        """The answer's line, or None when the server is gone."""
        try:
            self.proc.stdin.write(line + '\n')
            self.proc.stdin.flush()
            r = self.proc.stdout.readline()
        except (OSError, ValueError):
            return None
        return r.strip() if r else None

    def ask(self, line):
        self.queries += 1
        r = self._talk(line)
        if r is None:
            # the server died: a new one with the same stage, and the question once more
            now = time.monotonic()
            if now - self.respawn_t < self.RESPAWN_S:
                raise NavError('navserve is gone')
            self.respawn_t = now
            self.close()
            try:
                self.proc = self._spawn()
            except OSError as e:
                raise NavError('navserve does not start: %s' % e) from None
            self.respawns += 1
            if self.dir and not line.startswith('load ') and not (self._talk('load ' + self.dir) or '').startswith('ok'):
                raise NavError('navserve does not load %s again' % self.dir)
            r = self._talk(line)
            if r is None:
                raise NavError('navserve dies on: %s' % line[:80])
        return r

    def load(self, d):
        r = self.ask('load ' + d)
        if not r.startswith('ok'):
            raise RuntimeError('navserve: %s' % r)
        self.dir = d
        self.points, self.chokes, self.sniper, self.cover = [], [], [], []
        for line in open(os.path.join(d, 'rules.tsv')):
            if line.startswith('#'):
                continue
            f = line.rstrip('\n').split('\t')
            if len(f) >= 10:
                self.points.append((int(f[0]), f[1], f[2], f[3], float(f[6]), float(f[7]), float(f[8]), int(f[9])))
        for name, dest in (('chokes.tsv', self.chokes), ('sniper.tsv', self.sniper), ('cover.tsv', self.cover)):
            p = os.path.join(d, name)
            if os.path.exists(p):
                for line in open(p):
                    if line.startswith('#') or not line.strip():
                        continue
                    f = line.split('\t')
                    try:
                        dest.append(tuple(float(x) for x in f[:3]) + tuple(f[3:]))
                    except ValueError:
                        pass
        # a place to roam to or to snipe from that no way leads to is none (n02kai's (26000, 2009, -34000): drawn 25 times, no path)
        frm = [p[4:7] for p in self.points if p[1] in ('first', 'respawn')]
        frm = [frm[i * len(frm) // 3] for i in range(min(3, len(frm)))]
        if frm:
            for lst in (self.chokes, self.sniper):
                lst[:] = [q for q in lst if any(self.path(a, q[:3])[0] for a in frm)]
        return r

    def path(self, a, b):
        r = self.ask('path %d %d %d %d %d %d' % (a[0], a[1], a[2], b[0], b[1], b[2])).split()
        if not r or r[0] != 'ok':
            return None, 0
        length, n = int(r[1]), int(r[2])
        w = []
        for i in range(n):
            x, y, z, area, link = (int(v) for v in r[3 + 5 * i:8 + 5 * i])
            w.append(Waypoint((x, y, z), area, bool(link)))
        return w, length

    def clear_many(self, segs, kind=LINE_ALL):
        if not segs:
            return []
        parts = ['clear %d' % kind]
        for a, b in segs:
            parts.append('%d %d %d %d %d %d' % (a[0], a[1], a[2], b[0], b[1], b[2]))
        r = self.ask(' '.join(parts)).split()
        return [x == '1' for x in r]

    def clear(self, a, b, kind=LINE_ALL):
        return self.clear_many([(a, b)], kind)[0]

    def ceiling(self, p):
        try:
            return float(self.ask('ceil %d %d %d' % (p[0], p[1], p[2])))
        except ValueError:
            return 1e30

    def indoor(self, p):
        return self.ask('indoor %d %d %d' % (p[0], p[1], p[2])) == '1'

    def near(self, p):
        r = self.ask('near %d %d %d' % (p[0], p[1], p[2])).split()
        if r and r[0] == 'ok':
            return (int(r[1]), int(r[2]), int(r[3])), int(r[4]), int(r[5])
        return None, 0, -1

    def rule_points(self, rule, role=None, team=None):
        r = rule if rule in (0, 1, 2, 3, 4) else 5
        return [(p[4], p[5], p[6]) for p in self.points
                if p[0] == r and (role is None or p[1] == role) and (team is None or p[2] == team)]

    def roam_goals(self, rule):
        """Places worth walking to when nothing is known: the rule's spawn places (where enemies appear), the choke
        points and the sniper spots."""
        g = self.rule_points(rule, 'respawn') + self.rule_points(rule, 'first')
        g += [c[:3] for c in self.chokes] + [s[:3] for s in self.sniper]
        g += self.rule_points(rule, 'objective')
        return g or [p[4:7] for p in self.points]

    def random_goal(self, rule, rng=random, near=None, far_from=None, min_d=6000.0):
        # capture rules: the Kerotan and the goals first (their script places); where the Kerotan is once
        # taken is not read yet
        obj = self.rule_points(rule, 'objective') if rule in (2, 3) else []
        if obj and rng.random() < 0.6:
            g = obj
            if far_from is not None:
                g = [p for p in obj if (p[0] - far_from[0]) ** 2 + (p[2] - far_from[2]) ** 2 > 3000.0 ** 2] or obj
            return rng.choice(g)
        g = self.roam_goals(rule)
        if far_from is not None:
            g2 = [p for p in g if (p[0] - far_from[0]) ** 2 + (p[2] - far_from[2]) ** 2 > min_d ** 2]
            g = g2 or g
        return rng.choice(g) if g else None

    def close(self):
        try:
            self.proc.stdin.write('quit\n')
            self.proc.stdin.flush()
            self.proc.wait(2)
        except Exception:  # noqa: BLE001
            self.proc.kill()
            self.proc.wait()
        for f in (self.proc.stdin, self.proc.stdout):
            try:
                f.close()
            except (OSError, ValueError):
                pass
