#!/usr/bin/env python3
"""Coordinates of the NAV data against places the project's map audit measured in the game or in the files (the project's notes).
Each check names its source; = seen in the running game by that audit.

    python3 -I tools/nav/check_coords.py        -> work/nav/check_coords.txt
"""
import hashlib
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import navlib as N  # noqa: E402

TOOL = os.path.join(N.WORK, 'bin', 'mpo_navtool')


def at(key, x, y, z):
    return subprocess.run([TOOL, 'at', N.stage_dir(key), str(x), str(y), str(z)], capture_output=True, text=True).stdout.strip()


def point(key, name):
    s = json.load(open(os.path.join(N.stage_dir(key), 'spawns.json')))
    for e in s['rules'].values():
        for role in ('first', 'respawn', 'objectives'):
            for o in e[role]:
                for p in o['points']:
                    if p['name'] == name:
                        return p
    return None


def report(key):
    return json.load(open(os.path.join(N.stage_dir(key), 'report.json')))


def detail(key, name):
    return next((p for p in report(key)['point_detail'] if p['name'] == name), None)


def main():
    out, fails = [], 0

    def check(ok, text):
        nonlocal fails
        fails += not ok
        out.append('%s  %s' % ('PASS' if ok else 'FAIL', text))

    # 1, 2: w01s02n storeys
    r = at('smgo/w01s02n', 15476, 3028, -15725)
    check('storey 2' in r and 'mesh yes' in r, 'w01s02n (15476, 3028, -15725): the game showed storey 2 there [RUN COMPAT gate F]; NAV: ' + r)
    r = at('smgo/w01s02n', 25619, 2513, -12137)
    check('storey 2' in r, 'w01s02n (25619, 2513, -12137): the game showed storey 2 with the feet under the storey 2 start 3,000 '
          '(it takes the storey from above the feet) [RUN COMPAT gate F]; NAV (feet + 800 rule): ' + r)
    # 3: tanker RED first spawn
    p = point('smgo/w00a', 'bcd39f')
    d = detail('smgo/w00a', 'bcd39f')
    check(p and abs(p['pos'][0] + 15844) < 1 and abs(p['pos'][2] + 11486) < 1 and d['main'],
          'w00a TCM1_A bcd39f: RED spawned at (-15844, 10, -11486) [RUN m1, tree build of 17/08]; NAV final build: %s, mesh y %s, main part %s'
          % (p and p['pos'], d and d['mesh_y'], d and d['main']))
    # 4: F1
    p = point('smgo/w00a', '32195f')
    d = detail('smgo/w00a', '32195f')
    check(p and abs(p['pos'][0] - 8441.4) < 1 and abs(p['pos'][2] + 1560) < 1 and d['main'],
          'w00a TDMR_B 32195f moved to (8441.4, 10, -1560) (F1) and reached in the game [MANIFEST, RUN 6.5 run 4]; NAV: %s main %s' % (p and p['pos'], d and d['main']))
    # 5: n02kai RED first spawn
    p = point('mpop/n02kai', 'bcd39f')
    check(p and p['pos'] == [51500.0, 0.0, -500.0], 'n02kai TCM1_A bcd39f: RED spawned at (51500, 0, -500) [RUN m1]; NAV: %s' % (p and p['pos']))
    # 6: tanker storey 3 at bcd7a2
    p = point('smgo/w00a', 'bcd7a2')
    r = at('smgo/w00a', *p['pos'])
    check('storey 3' in r, 'w00a bcd7a2 %s: storey 3 shown at the pause [RUN 6.5 run 4]; NAV: %s' % (p['pos'], r))
    # 7: the tanker places walked to in run 4, from the BLUE start
    walked = ['bcd7a2', 'bcd7a5', '321962', '321965', '2b1ac6', '2b1ac7', '6260ea', 'bbab0e', '32195f', 'bbab12', 'bbab0f', 'bcd7a4']
    rep = report('smgo/w00a')
    det = {p['name']: p for p in rep['point_detail']}
    ok = all(det[n]['main'] and det[n]['no_path_to'] == 0 for n in walked)
    check(ok, 'w00a: the 12 points walked to in the game (run 4 of 6.5: %s) are on the main part with paths from every spawn place: %s'
          % (' '.join(walked), ', '.join('%s %s/%d' % (n, det[n]['main'], det[n]['no_path_to']) for n in walked)))
    # 8: Shadow Moses, the shipped file is the 12/08 build MAP_AUDIT 2.3 measured
    g = open(os.path.join(N.stage_dir('smgo/s01a'), 'stage.geom'), 'rb').read()
    rep = report('smgo/s01a')
    first = [p for p in rep['point_detail'] if p['group'] in ('TDM1_A', 'TDM1_B', 'TCM1_A', 'TCM1_B')]
    nofloor = [p for p in rep['point_detail'] if p['kind'] == 'spawn' and p['component'] < 0]
    high = [p for p in rep['point_detail'] if p['kind'] in ('spawn', 'objective') and p['component'] >= 0 and p['pos'][1] - p['mesh_y'] > 1500]
    out.append('INFO  s01a: shipped n01kai.geom md5 %s (MAP_AUDIT 2.3 audited 50d65975..., the 12/08 build whose spawn table is stock n24\'s); '
               'NAV: %d spawn places, %d spawn pairs without a path of %d, %d spawns with no mesh under them, %d points 1,500+ over the mesh '
               '(MAP_AUDIT 2.3 on the walk model: 6 spawns with no floor, 9 points 2,000 to 3,000 over the floor, the first-spawn lists unreachable '
               'from each other)' % (hashlib.md5(g).hexdigest(), rep['spawn_places'], rep['spawn_pairs_no_path'], rep['spawn_pairs'], len(nofloor), len(high)))
    a = [p for p in first if p['group'] in ('TDM1_A',)]
    b = [p for p in first if p['group'] in ('TDM1_B',)]
    comps_a = {p['component'] for p in a}
    comps_b = {p['component'] for p in b}
    out.append('INFO  s01a: TDM first lists in mesh parts A %s, B %s (paths A->B fail for %d of %d)' % (
        sorted(comps_a), sorted(comps_b), sum(p['no_path_from'] for p in a), len(a) * (rep['spawn_places'] - 1)))
    out.append('%d check(s) fail' % fails)
    txt = '\n'.join(out)
    print(txt)
    open(os.path.join(N.WORK, 'check_coords.txt'), 'w').write(txt + '\n')
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
