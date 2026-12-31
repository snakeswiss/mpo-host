#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""MPO Host bot units (run with python3 -I).

  mpounit.py gen --game mpo|mpoplus --region US|EU|JP [--profile max] [--seed N] [--count 4]
                 [--tag BOT] [--types 20,21,30] [--equipment 1,0x4001] [--need 1..4]
                 [--loadout-level 1..10 [--limits BITS]] [--regions US,JP] [--characters TABLE] [--out UNIT.json]
  mpounit.py validate UNIT.json...
  mpounit.py write --unit UNIT.json --src SAVE_DIR --dst NEW_SAVE_DIR [--player-name NAME]
                   [--mpo-src DIR] [--ppsspp DIR] [--characters TABLE]
  mpounit.py check SAVE_DIR... [--data-only --disc ULUS10290] [--mpo-src DIR] [--ppsspp DIR]
  mpounit.py template --src GAME_SAVE_DIR --dst TEMPLATE_DIR [--player-name "BOT HOST"] [--plausible TABLE]
                      [--seed N] [--no-add] [--option NAME=VALUE ...]
  mpounit.py plausible --saves SAVE_DIR... [--boot DISC=BOOT.BIN ...] --out TABLE.json
  mpounit.py catalog --game mpo|mpoplus [--region US|EU|JP | --disc ID] [--plausible TABLE] [--characters TABLE]
  mpounit.py profile-check [--disc ID | --region R] [--plausible TABLE] [--characters TABLE] [--unit] < {"profile", "disc", "max_soldiers", "room"}

gen: a unit within the owner's caps (exit 2 if it cannot be made). validate: every rule a unit
file breaks (exit 1 if any). write: the unit into a copy of a save folder (the source is never
written; NEW_SAVE_DIR must not exist and starts with the same disc id; --team picks the sneaking
unit's team: MPO 0..3, default 0; MPO+ 0..7 = ALPHA..HOTEL, default the first team holding enough
recruits; MPO+ also sets the squad to that team). check: the game's own record checks on every used soldier record of a save
(counts and verdicts only, no names). template: a bot template from a game save (accounts emptied,
player name set; MPO+: team ALPHA filled to 4 from the barracks, then with new recruits made the game's
way when the save holds fewer, unless --no-add; prints how many recruits each team of the sneaking unit holds;
MPO+: the control options go to the game's defaults, --option stalking=toggle and the like set one: writer.PLUS_OPTIONS). plausible: per soldier type, what the game gave
the records it made in these MPO+ saves (perks, caps); gen --plausible TABLE keeps every soldier of a
type inside it (A5), validate --plausible TABLE checks it. --boot: the disc's BOOT.BIN for the unique
characters' cap keys (ULUS10290=path ...).
--characters: the disc's table of unique characters (probe_types.py --characters); with gen, a unit for a room that
admits them: one in four then holds one.
--mpo-src: the host program's source root (env MPO_PC_SRC); --ppsspp: PPSSPP source tree (env PPSSPP_SRC).
Profiles (MPO+): rookie, regular, veteran, elite, max. MPO units follow the owner's fixed caps.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import records as R  # noqa: E402
import unitgen as U  # noqa: E402


def _ints(s):
    return [int(x, 0) for x in s.split(",") if x.strip()] if s else None


def cmd_gen(a):
    try:
        unit = U.generate(a.game, a.region, a.profile, a.seed, a.count, a.tag, _ints(a.types), _ints(a.equipment),
                          U.load(a.plausible) if a.plausible else None, a.need,
                          {"level": a.loadout_level, "limits": a.limits} if a.loadout_level else None,
                          a.regions.upper().split(",") if a.regions else None,
                          U.load(a.characters) if a.characters else None)
    except U.UnitError as e:
        print("refused: %s" % e, file=sys.stderr)
        return 2
    if a.game == "mpoplus" and len(unit["soldiers"]) < a.count:
        print("note: %d soldiers (fewer than asked)" % len(unit["soldiers"]),
              file=sys.stderr)
    text = U.dump(unit, a.out)
    if not a.out:
        sys.stdout.write(text)
    else:
        print("%s: %s %s, %d soldiers, digest %s" % (a.out, unit["game"], unit["region"], len(unit["soldiers"]),
                                                   unit["digest"]))
    return 0


def cmd_validate(a):
    bad = 0
    for p in a.files:
        errs = U.validate(U.load(p), U.load(a.plausible) if a.plausible else None)
        bad += bool(errs)
        print("%s: %s" % (p, "OK" if not errs else "; ".join(errs)))
    return 1 if bad else 0


def cmd_write(a):
    import writer as W
    try:
        rep = W.write_folder(a.src, a.dst, U.load(a.unit), a.mpo_src, a.ppsspp, a.player_name, a.seed, a.team,
                             U.load(a.characters) if a.characters else None)
    except (W.Refused, RuntimeError) as e:
        print("refused: %s" % e, file=sys.stderr)
        return 2
    print("written %s: records %s%s" % (rep["folder"], rep["records"],
                                        (", squad %s" % rep["squad"]) if "squad" in rep else ""))
    return 0


def cmd_template(a):
    import writer as W
    try:
        rep = W.make_template(a.src, a.dst, a.player_name, a.mpo_src, a.ppsspp,
                              U.load(a.plausible) if a.plausible else None, not a.no_add, a.seed,
                              dict(o.split("=", 1) for o in a.option if "=" in o) if a.option else None)
    except (W.Refused, RuntimeError) as e:
        print("refused: %s" % e, file=sys.stderr)
        return 2
    print("template %s: %s" % (rep.pop("folder"), rep))
    return 0


def cmd_plausible(a):
    import json
    import plausible as PL
    import savecodec
    codec, cv, classic = savecodec.load(a.mpo_src, a.ppsspp)
    keys = {}
    for spec in a.boot or []:
        disc, path = spec.split("=", 1)
        keys.update({(disc, c): k for c, k in R.unique_keys_from_boot(path, disc).items()})
    plains, n = [], 0
    for d in a.saves:
        s = codec.Save(d)
        if s.game != "MPO+":
            continue
        plains.append((s.region, s.disc, s.plain))
    out = {"format": "mpohost-plausible/1", "sources": 0, "saves": len(plains), "regions": {}}

    def merge(dst, ty, e):
        if ty not in dst:
            dst[ty] = json.loads(json.dumps(e))
            return
        o = dst[ty]
        o["seen"] += e["seen"]
        for k in ("unique_ids", "perk_bits", "equipment"):
            o[k] = sorted(set(o[k]) | set(e[k]))
        for k in ("perks_max", "life_cap_max", "life_max", "stamina_cap_max"):
            o[k] = max(o[k], e[k])
        for k in ("skill_caps_max", "grades_max"):
            o[k] = [max(x, y) for x, y in zip(o[k], e[k])]

    for disc in sorted({x[1] for x in plains}):
        uk = {c: k for (dd, c), k in keys.items() if dd == disc} or None
        t = PL.build([(r, p) for r, dd, p in plains if dd == disc], uk)
        out["sources"] += t["sources"]
        for src, types in t["regions"].items():
            for dst_region in ("US", "EU", "JP"):    # the same soldier type in every program (the save converter's TYPE_ROWS)
                tmap = cv.type_map(src, dst_region) if dst_region != src else {int(x): int(x) for x in types}
                dst = out["regions"].setdefault(dst_region, {})
                for ty, e in types.items():
                    if int(ty) in tmap:
                        merge(dst, str(tmap[int(ty)]), e)
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    print("%s: %d game-made records from %d saves; types per region: %s" % (
        a.out, out["sources"], out["saves"], {r: len(t) for r, t in out["regions"].items()}))
    return 0


def cmd_check(a):
    import savecodec
    codec, cv, classic = savecodec.load(a.mpo_src, a.ppsspp)
    bad = 0
    for d in a.dirs:
        if a.data_only:
            disc = a.disc
            plain = savecodec.decode_data(codec, d, disc)
        else:
            s = codec.Save(d)
            disc, plain = s.disc, s.plain
        game, region = codec.TITLES[disc]
        verdicts = {}
        if game == "MPO+":
            for base, label in ((0, "first copy"), (codec.MIRROR, "second copy")):
                for i in range(cv.REC_COUNT):
                    r = base + cv.rec_off(i)
                    if R.u32(plain, r + 0x38) == R.ANCHOR:
                        why = R.check_plus(plain[r:r + 0xE4], region) or "pass"
                        verdicts[(label, why)] = verdicts.get((label, why), 0) + 1
        else:
            a_ = plain[4:]
            for r, used in classic.records(a_):
                if used:
                    why = R.check_mpo(a_[r:r + 0x88], region) or "pass"
                    verdicts[("roster", why)] = verdicts.get(("roster", why), 0) + 1
        bad += any(w != "pass" for _, w in verdicts)
        print("%s (%s %s): %s" % (os.path.basename(d.rstrip("/")), game, region,
                                  ", ".join("%s %s %d" % (k[0], k[1], n) for k, n in sorted(verdicts.items()))))
    return 1 if bad else 0


def _region(a):
    if a.disc:
        for (g, r), d in U.DISCS.items():
            if d == a.disc.upper():
                return r
        raise SystemExit("disc: one of " + ", ".join(sorted(U.DISCS.values())))
    return a.region


def cmd_catalog(a):
    import json
    import dollprofile as DP
    print(json.dumps(DP.catalogue(a.game, _region(a), U.load(a.plausible) if a.plausible else None,
                                  U.load(a.characters) if a.characters else None), indent=1))
    return 0


def cmd_profile_check(a):
    """stdin: {"profile": {...}, "disc": "ULUS10290", "max_soldiers": 4, "room": {limits, need, uniques, regions}} (or
    the profile alone with --disc); stdout: {"ok", "errors": [{path, code, args, text}], "notes": [the same shape: what
    other regions see, items left out], "profile" (when items were left out: the profile without them), "unit" (with
    --unit)}. room.regions: who can be in the room (default all three regions)."""
    import json
    import dollprofile as DP
    req = json.load(sys.stdin)
    prof = req.get("profile", req) if isinstance(req, dict) else req
    prof, dropped = DP.clean(prof)
    disc = (req.get("disc") if isinstance(req, dict) and "profile" in req else None) or a.disc
    region = next((r for (g, r), d in U.DISCS.items() if d == (disc or "").upper()), None) or a.region
    if region is None:
        print(json.dumps({"ok": False, "errors": [{"path": "disc", "code": "game", "args": [], "text": "disc unknown"}]}))
        return 2
    plaus = U.load(a.plausible) if a.plausible else None
    chars = U.load(a.characters) if a.characters else None
    room = req.get("room") if isinstance(req, dict) and "profile" in req else None
    errs = DP.validate(prof, region, plaus, room, int(req.get("max_soldiers", U.MAX_SOLDIERS))
                       if isinstance(req, dict) and "profile" in req else U.MAX_SOLDIERS, characters=chars)
    rs = (room or {}).get("regions")
    out = {"ok": not errs, "errors": errs, "notes": dropped + DP.notes(prof, region, rs)}
    if dropped:
        out["profile"] = prof
    if not errs and a.unit:
        out["unit"] = DP.to_unit(prof, region, regions=rs, characters=chars)
    print(json.dumps(out, indent=1))
    return 0 if not errs else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen")
    g.add_argument("--game", required=True, choices=U.GAMES)
    g.add_argument("--region", required=True, choices=U.REGIONS)
    g.add_argument("--profile", default="max", choices=U.PROFILES)
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--need", type=int, help="MPO+: the soldiers the room asks per unit (refused when fewer)")
    g.add_argument("--loadout-level", type=int, help="1..10: each soldier's own equipment drawn for this brain level")
    g.add_argument("--regions", help="US,EU,JP: the regions that can be in the room (default all: a public room); no "
                   "soldier type that crashes one of them is ever used")
    g.add_argument("--limits", type=lambda x: int(x, 0), default=0,
                   help="the room's WEAPON / ITEM LIMITS bits (+0x25C: 0x1 handguns .. 0x800 stealth) for the draw")
    g.add_argument("--count", type=int, default=U.MAX_SOLDIERS)
    g.add_argument("--tag", default=U.DEFAULT_TAG)
    g.add_argument("--types")
    g.add_argument("--equipment")
    g.add_argument("--out")
    g.add_argument("--plausible")
    g.add_argument("--characters", help="the disc's table of unique characters: only for a room that admits them")
    v = sub.add_parser("validate")
    v.add_argument("files", nargs="+")
    v.add_argument("--plausible")
    pl = sub.add_parser("plausible")
    pl.add_argument("--saves", nargs="+", required=True)
    pl.add_argument("--boot", nargs="*")
    pl.add_argument("--out", required=True)
    w = sub.add_parser("write")
    w.add_argument("--unit", required=True)
    w.add_argument("--src", required=True)
    w.add_argument("--dst", required=True)
    w.add_argument("--player-name")
    w.add_argument("--characters", help="the disc's table of unique characters, for a unit that holds one")
    w.add_argument("--seed", type=int, default=0, help="certificate keys")
    w.add_argument("--team", type=int, choices=range(8), help="team of the sneaking unit (MPO 0..3, MPO+ 0..7; default: MPO team 0, MPO+ the first team with enough recruits)")
    t = sub.add_parser("template")
    t.add_argument("--src", required=True)
    t.add_argument("--dst", required=True)
    t.add_argument("--player-name", default="BOT HOST")
    t.add_argument("--plausible", help="MPO+: the plausibility table for the recruits a template adds")
    t.add_argument("--seed", type=int, default=0, help="MPO+: the seed of the recruits a template adds")
    t.add_argument("--option", action="append", metavar="NAME=VALUE", help="MPO+: a control option other than the default")
    t.add_argument("--no-add", action="store_true", help="MPO+: never add recruits (keep the save's teams)")
    c = sub.add_parser("check")
    c.add_argument("dirs", nargs="+")
    c.add_argument("--data-only", action="store_true", help="arguments are data files without PARAM.SFO")
    c.add_argument("--disc")
    for p in (w, c, t, pl):
        p.add_argument("--mpo-src")
        p.add_argument("--ppsspp")
    ca = sub.add_parser("catalog")
    ca.add_argument("--game", required=True, choices=U.GAMES)
    pc = sub.add_parser("profile-check")
    for p in (ca, pc):
        p.add_argument("--region", choices=U.REGIONS)
        p.add_argument("--disc")
        p.add_argument("--plausible", help="MPO+: the private plausibility table (A5 limits per type)")
        p.add_argument("--characters", help="the disc's table of unique characters")
    pc.add_argument("--unit", action="store_true", help="also print the unit made from a valid profile")
    a = ap.parse_args()
    return {"gen": cmd_gen, "validate": cmd_validate, "write": cmd_write, "check": cmd_check,
            "template": cmd_template, "plausible": cmd_plausible, "catalog": cmd_catalog,
            "profile-check": cmd_profile_check}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
