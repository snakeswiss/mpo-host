#!/usr/bin/env python3
"""Spawn and respawn points per rule, objectives and storeys of a stage, read from its own script (scenerio.gcx)
and collision file's locator tree (the project's notes).

    python3 -I tools/nav/spawns.py [key ...]        every extracted stage (or these keys)

Writes into work/nav/stages/<key>/: spawns.json (per rule: first spawns, respawns, objectives, with the script's list
names and the points' positions and yaw), points.txt (input of mpo_navtool build), script_uses.tsv (every place the
script names a point list or a point, with the rules and conditions it is under).

How: the script is walked token by token (the proven reader tools/mapaudit/gcxfile.py); an "if" command (0x000d86)
whose condition is "global 0x428 == v" (the rule, the project's notes) puts its branch under rule v; its -i branches
under their own v, its -e branch under the rules no branch named. Every string id that is an array of locator names and
every hash that names a locator is recorded with the rule set, the other conditions (team) and the procedure it is in.
The lists are then named by their first hash (MAP_AUDIT 1.4) and the procedures classed as "first spawn" (the one that
uses the TDM / TCM first lists) and "respawn" (the one that uses the TDM / TCM respawn lists). The result is compared,
rule by rule, with MAP_AUDIT 1.5's table (proven there on stock n01kai and n24, three regions).
"""
import collections
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import navlib as N  # noqa: E402

IF_CMD = 0x000D86
SWITCH_CMD = 0xA65DB5      # switch: an expression, then -c <value> <block> cases and a -d <block> default
MAP_CMD, MAP_CLASS = 0x082BC9, 0xBFC6FF
# the rule's global: the one the script sets from the call 8b69c92b0804066c221e0000 (global 0x428 in the MPO+ scripts,
# MAP_AUDIT 1.5; 0x1cc in the older scripts of the unreleased stages, set from the same call)
RULE_SET = re.compile(r'^19([0-9a-f]{6})8b69c92b0804066c221e0000b6a0$')
# MAP_AUDIT 1.5: rule numbers of the script (global 0x428), their keys,
# the names the host menu shows ( for 0 to 3)
RULES = {0: ('dm', 'DEATHMATCH'), 1: ('tdm', 'TEAM DEATHMATCH'), 2: ('cap', 'CAPTURE MISSION'),
         3: ('tcap', 'TEAM CAPTURE MISSION'), 4: ('range', 'SHOOTING RANGE'), 5: ('chat', 'CHAT ROOM (any other rule value)')}
ALL_RULES = frozenset(RULES)
LIST_NAMES = {0x6260E6: 'DM', 0x258BA6: 'TDM1_A', 0x258FA6: 'TDM1_B', 0x32155F: 'TDMR_A', 0x32195F: 'TDMR_B',
              0xBCD39F: 'TCM1_A', 0xBCD79F: 'TCM1_B', 0x2B16C2: 'TCMR_A', 0x2B1AC2: 'TCMR_B', 0xBBAB0A: 'CM_GOAL',
              0x23C894: 'TARGET'}
SINGLE_NAMES = {0xF5B721: 'KEROTAN', 0x08B6E3: 'GOAL_A', 0x08B6E4: 'GOAL_B', 0xA3E0C6: 'CAMERA'}
# MAP_AUDIT 1.5 table: rule -> (first spawn lists, respawn lists, objectives)
CANON = {0: ({'DM': 12}, {'DM': 12}, set()),
         1: ({'TDM1_A': 8, 'TDM1_B': 8}, {'TDMR_A': 8, 'TDMR_B': 8}, set()),
         2: ({'DM': 8}, {'DM': 12}, {'KEROTAN', 'CM_GOAL'}),
         3: ({'TCM1_A': 8, 'TCM1_B': 8}, {'TCMR_A': 8, 'TCMR_B': 8}, {'KEROTAN', 'GOAL_A', 'GOAL_B'}),
         4: ({'TDM1_A': 8, 'TDM1_B': 8}, {'TDMR_A': 8, 'TDMR_B': 8}, {'TARGET'}),
         5: ({'DM': 12}, {'DM': 12}, set())}
TEAM_OF = {'TDM1_A': 'A', 'TDM1_B': 'B', 'TDMR_A': 'A', 'TDMR_B': 'B', 'TCM1_A': 'A', 'TCM1_B': 'B', 'TCMR_A': 'A',
           'TCMR_B': 'B', 'GOAL_A': 'A', 'GOAL_B': 'B'}


def h24(raw):
    return raw[0] | raw[1] << 8 | raw[2] << 16


def small_int(t):
    b = t.raw[0] if t.raw else None
    if b is None:
        return None
    if b >= 0xC0:
        return (b & 0x3F) - 1
    if b == 0x01:
        return struct.unpack_from('<h', t.raw, 1)[0]
    if b in (0x02, 0x03, 0x04):
        return t.raw[1]
    if b in (0x09, 0x0A, 0x0D):
        return struct.unpack_from('<i', t.raw, 1)[0]
    if b == 0x06:
        return h24(t.raw[1:4])
    return None


def hash_lists(x, names):
    """{string id: [hashes]} for the strings that are arrays of locator names."""
    out = {}
    for k in range(len(x.str_offs)):
        raw = x.string(k)
        if not raw or len(raw) < 4 or len(raw) % 4 or any(raw[j + 3] for j in range(0, len(raw), 4)):
            continue
        arr = [struct.unpack_from('<I', raw, j)[0] for j in range(0, len(raw), 4)]
        if any(a in names for a in arr):
            out[k] = arr
    return out


def rule_global(x):
    found = set()

    def fn(t, depth):
        if t.kind == 0x30:
            m = RULE_SET.match(t.raw.hex())
            if m:
                found.add(m.group(1))
    N.gcx_walk(x.body, fn)
    N.gcx_walk(x.main, fn)
    return sorted(found)


def analyse(x, lists, names):
    """Every use of a point list or a point: (proc, rules, conds, cmd, option, kind, what, count)."""
    uses = []
    rg = rule_global(x)
    if len(rg) != 1:
        raise ValueError('rule global: %s' % rg)
    RULE_EXPR = re.compile(r'^19%s([c-f][0-9a-f])aba0$' % rg[0])
    RULE_SWITCH = '19%sa0' % rg[0]
    starts = {x.proc_start(k): k + 1 for k in range(len(x.procs))}

    def scan_values(items, ctx, cmd, opt, ncount=None):
        for i, t in enumerate(items):
            if t.kind == 0x0E:
                sid = struct.unpack_from('<H', t.raw, 1)[0]
                if sid in lists:
                    nxt = small_int(items[i + 1]) if i + 1 < len(items) and items[i + 1].kind not in (0x50, 0x60, 0x80) else None
                    if nxt is None:
                        nxt = ncount            # the count given by the command's -n option
                    uses.append(dict(proc=ctx['proc'], rules=ctx['rules'], conds=ctx['conds'], cmd='%06x' % cmd, opt=opt,
                                     kind='list', sid=sid, first='%06x' % lists[sid][0], count=nxt))
            elif t.kind == 0x06:
                hv = h24(t.raw[1:4])
                if hv in names:
                    uses.append(dict(proc=ctx['proc'], rules=ctx['rules'], conds=ctx['conds'], cmd='%06x' % cmd, opt=opt,
                                     kind='point', hash='%06x' % hv, count=None))

    def visit_seq(items, ctx):
        for t in items:
            if ctx['top'] and t.off in starts:
                ctx = dict(ctx, proc=starts[t.off])
            visit(t, dict(ctx, top=False))
            if ctx['top']:
                pass

    def visit(t, ctx):
        if t.kind == 0x60:
            cmd = h24(t.raw)
            args, opts = t.items
            if cmd == IF_CMD and len(args) >= 2 and args[0].kind == 0x30 and args[1].kind == 0x80:
                branches = [(args[0].raw.hex(), args[1])]
                els = None
                for o in opts:
                    if o.kind == 0x50 and o.raw == b'i' and len(o.items) >= 2:
                        branches.append((o.items[0].raw.hex() if o.items[0].kind == 0x30 else '?', o.items[1]))
                    elif o.kind == 0x50 and o.raw == b'e' and o.items:
                        els = o.items[0]
                named = set()
                all_rule = True
                for cond, blk in branches:
                    m = RULE_EXPR.match(cond)
                    if m:
                        v = (int(m.group(1), 16) & 0x3F) - 1
                        named.add(v)
                        visit_seq(blk.items, dict(ctx, rules=ctx['rules'] & {v}))
                    else:
                        all_rule = False
                        visit_seq(blk.items, dict(ctx, conds=ctx['conds'] + (cond,)))
                if els is not None and els.kind == 0x80:
                    if all_rule:
                        visit_seq(els.items, dict(ctx, rules=ctx['rules'] - named))
                    else:
                        visit_seq(els.items, dict(ctx, conds=ctx['conds'] + ('not ' + '|'.join(c for c, _ in branches),)))
                return
            if cmd == SWITCH_CMD and args and args[0].kind == 0x30:
                rule_sw = args[0].raw.hex() == RULE_SWITCH
                named = set()
                for o in opts:
                    if o.kind == 0x50 and o.raw == b'c' and len(o.items) >= 2 and o.items[1].kind == 0x80:
                        v = small_int(o.items[0])
                        named.add(v)
                        if rule_sw:
                            visit_seq(o.items[1].items, dict(ctx, rules=ctx['rules'] & {v}))
                        else:
                            visit_seq(o.items[1].items, dict(ctx, conds=ctx['conds'] + ('%s == %s' % (args[0].raw.hex(), v),)))
                for o in opts:
                    if o.kind == 0x50 and o.raw == b'd' and o.items and o.items[0].kind == 0x80:
                        if rule_sw:
                            visit_seq(o.items[0].items, dict(ctx, rules=ctx['rules'] - named))
                        else:
                            visit_seq(o.items[0].items, dict(ctx, conds=ctx['conds'] + ('%s default' % args[0].raw.hex(),)))
                return
            ncount = None
            for o in opts:
                if o.kind == 0x50 and o.raw == b'n' and o.items:
                    ncount = small_int(o.items[0])
            scan_values(args, ctx, cmd, '', ncount)
            for o in opts:
                if o.kind == 0x50:
                    scan_values(o.items, ctx, cmd, chr(o.raw[0]), ncount)
                    for it in o.items:
                        if it.kind in (0x60, 0x70, 0x80):
                            visit(it, ctx)
                elif o.kind in (0x60, 0x70, 0x80):
                    visit(o, ctx)
            for a in args:
                if a.kind in (0x60, 0x70, 0x80):
                    visit(a, ctx)
        elif t.kind in (0x70, 0x80):
            for it in t.items:
                visit(it, ctx)
        elif t.kind == 0x50:
            for it in t.items:
                visit(it, ctx)

    base = dict(proc=0, rules=ALL_RULES, conds=(), top=True)
    visit_seq(x.body, base)
    visit_seq(x.main, dict(base, proc='main'))
    return uses, rg[0]


def ladders(x, g):
    """The ladders the script places: a call whose values are (id, foot volume, top volume, x, y, z, height, yaw), the two volumes
    zones of the collision grid. The called procedure is the script's "climb trap placement" (debug text in it: EUC-JP
    "のぼりトラップ配置"; the caller's "梯子表示もされてますかー！", "are the ladders shown too?"): stock n01kai proc 68."""
    zc = {}
    for fl, zid, half, cen, off in g.zones():
        zc.setdefault(zid, (half, cen))
    out = []

    def fn(t, depth):
        if t.kind != 0x70:
            return
        vals = [small_int(i) if i.kind < 0x30 or i.kind >= 0xC0 else None for i in t.items]
        if len(vals) < 8 or not all(isinstance(v, int) for v in vals[:8]):
            return
        if vals[1] in zc and vals[2] in zc:
            fh, fc = zc[vals[1]]
            th, tc = zc[vals[2]]
            out.append({'id': '%08x' % (vals[0] & 0xFFFFFFFF), 'proc': struct.unpack('<H', t.raw)[0], 'foot_zone': '%06x' % vals[1],
                        'top_zone': '%06x' % vals[2], 'base': vals[3:6], 'height': vals[6], 'yaw': vals[7] & 0xFFFF,
                        'foot': [round(fc[0], 1), round(fc[1] - fh[1], 1), round(fc[2], 1)],
                        'top': [round(tc[0], 1), round(tc[1] - th[1], 1), round(tc[2], 1)]})
    N.gcx_walk(x.body, fn)
    N.gcx_walk(x.main, fn)
    return out


def map_command(x):
    """The mini map command's storeys {B|1|2|3: start height} (MAP_AUDIT 5.1)."""
    found = []

    def fn(t, depth):
        if t.kind == 0x60 and h24(t.raw) == MAP_CMD and t.items[0] and small_int(t.items[0][0]) == MAP_CLASS:
            found.append(t)
    N.gcx_walk(x.body, fn)
    N.gcx_walk(x.main, fn)
    if not found:
        return None
    st = {}
    for it in found[0].items[1]:
        if it.kind == 0x50 and chr(it.raw[0]) in 'B123':
            st[chr(it.raw[0])] = small_int(it.items[0])
    return st


def stage(key):
    d = N.stage_dir(key)
    src = N.load_source(key)
    res = {'key': key, 'name': src['name'], 'variant': src['variant']}
    if src['format'] != 'mpo':
        res['error'] = 'collision file not read (format %s): no positions' % src['format']
        N.write_json(os.path.join(d, 'spawns.json'), res)
        return res
    g = N.load_geom(key)
    loc = {n.name: n for n in g.leaves()}
    regions = sorted(f for f in os.listdir(d) if f.startswith('scenerio.gcx_'))
    main_gcx = 'scenerio.gcx'
    x = N.Gcx(open(os.path.join(d, main_gcx), 'rb').read())
    lists = hash_lists(x, loc)
    uses, rg = analyse(x, lists, loc)
    res['rule_global'] = '0x' + rg.lstrip('0')
    # storeys (and the same for the regional scripts of the custom stages)
    res['storeys'] = map_command(x)
    if regions:
        res['storeys_by_region'] = {}
        for r in regions:
            xr = N.Gcx(open(os.path.join(d, r), 'rb').read())
            res['storeys_by_region'][r[-2:]] = map_command(xr)
    # list names
    lname = {}
    for sid, arr in lists.items():
        lname[sid] = LIST_NAMES.get(arr[0], 'LIST_%06x' % arr[0])
    # procedures: first spawn / respawn
    proc_role = {}
    for u in uses:
        if u['kind'] != 'list':
            continue
        n = lname[u['sid']]
        if n in ('TDM1_A', 'TDM1_B', 'TCM1_A', 'TCM1_B'):
            proc_role[u['proc']] = 'first'
        elif n in ('TDMR_A', 'TDMR_B', 'TCMR_A', 'TCMR_B'):
            proc_role.setdefault(u['proc'], 'respawn')

    def pts_of(hashes):
        out = []
        for h in hashes:
            n = loc.get(h)
            if n is None:
                out.append({'name': '%06x' % h, 'missing': True})
                continue
            yaw = n.rot[1] if n.rot else None
            out.append({'name': '%06x' % h, 'pos': [round(c, 1) for c in n.pos[:3]], 'yaw': yaw})
        return out

    rules = {}
    for r in sorted(ALL_RULES):
        key_, menu = RULES[r]
        entry = {'rule': r, 'server_key': key_, 'name': menu, 'first': [], 'respawn': [], 'objectives': []}
        for u in uses:
            if r not in u['rules']:
                continue
            if u['kind'] == 'list':
                n = lname[u['sid']]
                arr = lists[u['sid']]
                cnt = u['count'] if isinstance(u['count'], int) and 0 < u['count'] <= len(arr) else len(arr)
                item = {'list': n, 'team': TEAM_OF.get(n), 'count': cnt, 'cmd': u['cmd'], 'proc': u['proc'],
                        'points': pts_of(arr[:cnt])}
                if n in ('CM_GOAL', 'TARGET') or n.startswith('LIST_'):
                    if not any(o.get('list') == n for o in entry['objectives']):
                        entry['objectives'].append(item)
                else:
                    role = proc_role.get(u['proc'])
                    if role and not any(o['list'] == n and o['count'] == cnt for o in entry[role]):
                        entry[role].append(item)
            elif u['opt'] not in ('r', 'L'):     # (-r / -L: the mini map's red and blue X, MAP_AUDIT 5.1)
                hv = int(u['hash'], 16)
                sname = SINGLE_NAMES.get(hv)
                if sname in ('KEROTAN', 'GOAL_A', 'GOAL_B') and not any(o.get('single') == sname for o in entry['objectives']):
                    entry['objectives'].append({'single': sname, 'team': TEAM_OF.get(sname), 'cmd': u['cmd'], 'proc': u['proc'],
                                                'points': pts_of([hv])})
        rules[str(r)] = entry
    res['rules'] = rules
    res['lists'] = {lname[s]: {'string_id': s, 'count': len(a), 'first_hash': '%06x' % a[0]} for s, a in lists.items()}
    cam = loc.get(0xA3E0C6)
    res['camera'] = [round(c, 1) for c in cam.pos[:3]] if cam else None
    res['ladders'] = ladders(x, g)
    # comparison with MAP_AUDIT 1.5
    check = {}
    for r, (first, resp, objs) in CANON.items():
        e = rules[str(r)]
        got_first = {o['list']: o['count'] for o in e['first']}
        got_resp = {o['list']: o['count'] for o in e['respawn']}
        got_obj = {o.get('list') or o.get('single') for o in e['objectives']}
        diffs = []
        if got_first != first:
            diffs.append('first %s (table %s)' % (got_first, first))
        if got_resp != resp:
            diffs.append('respawn %s (table %s)' % (got_resp, resp))
        if got_obj != objs:
            diffs.append('objectives %s (table %s)' % (sorted(got_obj), sorted(objs)))
        check[str(r)] = 'as MAP_AUDIT 1.5' if not diffs else '; '.join(diffs)
    res['check_against_map_audit'] = check
    N.write_json(os.path.join(d, 'spawns.json'), res)
    # script_uses.tsv
    with open(os.path.join(d, 'script_uses.tsv'), 'w') as f:
        f.write('proc\trole\trules\tconditions\tcmd\toption\tkind\twhat\tcount\n')
        for u in uses:
            what = lname[u['sid']] if u['kind'] == 'list' else SINGLE_NAMES.get(int(u['hash'], 16), u['hash'])
            f.write('%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' % (u['proc'], proc_role.get(u['proc'], ''), ','.join(map(str, sorted(u['rules']))),
                                                         ' & '.join(u['conds']), u['cmd'], u['opt'], u['kind'], what, u['count']))
    # rules.tsv: one line per point per rule and role (the doll runtime's table: nav/mpo_navdata.h)
    with open(os.path.join(d, 'rules.tsv'), 'w') as f:
        f.write('# rule role team list count name x y z yaw   (rule: script value of the rule global; role: first, respawn, objective; '
                'team A / B or -; yaw 65536 = one turn, -1 none)\n')
        for r in sorted(ALL_RULES):
            e = rules[str(r)]
            for role, key_ in (('first', 'first'), ('respawn', 'respawn'), ('objective', 'objectives')):
                for o in e[key_]:
                    grp = o.get('list') or o.get('single')
                    for p in o['points']:
                        if 'pos' in p:
                            f.write('%d\t%s\t%s\t%s\t%d\t%s\t%.1f\t%.1f\t%.1f\t%d\n' % (
                                r, role, o.get('team') or '-', grp, o.get('count', 1), p['name'], *p['pos'], -1 if p['yaw'] is None else p['yaw']))
    # points.txt: every distinct point with its first list name (spawns), objectives, camera; storeys
    with open(os.path.join(d, 'points.txt'), 'w') as f:
        f.write('# kind group name x y z   (tools/nav/spawns.py; game units)\n')
        done = set()
        for r in sorted(ALL_RULES):
            e = rules[str(r)]
            for role in ('first', 'respawn'):
                for o in e[role]:
                    for p in o['points']:
                        if 'pos' in p and ('spawn', o['list'], p['name']) not in done:
                            done.add(('spawn', o['list'], p['name']))
                            f.write('spawn %s %s %.1f %.1f %.1f\n' % (o['list'], p['name'], *p['pos']))
            for o in e['objectives']:
                grp = o.get('list') or o.get('single')
                for p in o['points']:
                    kind = 'target' if grp == 'TARGET' else 'objective'    # (SR targets stand in the air: not walked to)
                    if 'pos' in p and (kind, grp, p['name']) not in done:
                        done.add((kind, grp, p['name']))
                        f.write('%s %s %s %.1f %.1f %.1f\n' % (kind, grp, p['name'], *p['pos']))
        if cam:
            f.write('camera CAMERA a3e0c6 %.1f %.1f %.1f\n' % tuple(cam.pos[:3]))
        for k, v in sorted((res['storeys'] or {}).items()):
            f.write('storey %s %d\n' % (k, v))
        for L in res['ladders']:      # ladder id foot(x y z: the foot volume's bottom) top(x y z) base(x y z) height yaw
            f.write('ladder %s %.1f %.1f %.1f %.1f %.1f %.1f %d %d %d %d %d\n' % (L['id'], *L['foot'], *L['top'], *L['base'], L['height'], L['yaw']))
    return res


def main():
    keys = sys.argv[1:] or N.keys()
    for key in keys:
        r = stage(key)
        if 'error' in r:
            print('%-14s %s' % (key, r['error']))
            continue
        nfirst = {k: sum(len(o['points']) for o in v['first']) for k, v in r['rules'].items()}
        nresp = {k: sum(len(o['points']) for o in v['respawn']) for k, v in r['rules'].items()}
        nobj = {k: sum(len(o['points']) for o in v['objectives']) for k, v in r['rules'].items()}
        bad = {k: v for k, v in r['check_against_map_audit'].items() if v != 'as MAP_AUDIT 1.5'}
        print('%-14s storeys %-28s ladders %d first %s resp %s obj %s %s' % (
            key, r['storeys'], len(r['ladders']), '/'.join(str(nfirst[k]) for k in sorted(nfirst)), '/'.join(str(nresp[k]) for k in sorted(nresp)),
            '/'.join(str(nobj[k]) for k in sorted(nobj)), 'TABLE OK' if not bad else 'DIFF %s' % bad))


if __name__ == '__main__':
    main()
