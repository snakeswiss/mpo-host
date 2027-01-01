"""A doll's unit (one save per doll, DESIGN D12): made by tools/units (unitgen.generate, then validate with
Snake's caps: MPO 4 soldiers, 210 life, S everywhere (190, or one grade at A, where the character may have no more online:
A29), perks Athlete, Artist, Quarterback, Scout; MPO+ up to 4
plausible characters, at most 400 life, grades up to S2 / S3, plausible perks). The server package carries tools/units
under /opt/mpohost/py/tools/units; the repository's is used when run from it.

The saves, from the owner's own data (the project's notes):
  - the owner gives one save his game made on each disc he hosts (agent `save-add`): it becomes the disc's template,
    SAVES_DIR/<DISC>/PSP/SAVEDATA/<DISC>001 (tools/units writer.make_template: the online accounts emptied, so the
    host's log-in types its account; the player name BOT HOST; team ALPHA filled from the barracks when it can be),
    with SAVES_DIR/<DISC>/template.json (its teams); the host bot plays this save;
  - each doll's save is the template with the doll's unit written into one team (writer.write_folder), made at the
    doll's start whenever its unit or the template changed: /var/lib/mpohost/doll<n>/template, with unit.written.json.
The writer needs the project's save code (MPO_PC_SRC: the host program's source the server's build used, /opt/mpohost/build/mpo, with
its ext/ppsspp: the console constants are read there) and tools/units' record and save code (records, mposave, compiled)."""
import glob
import hashlib
import importlib
import importlib.machinery
import io
import json
import os
import shutil
import sys
import tarfile
import time
import zipfile

from . import own
from . import paths as P
from . import table as T
from .util import Fail, read_json, write_json

_HERE = os.path.dirname(os.path.abspath(__file__))
_DIRS = [os.environ.get("MPOHOST_UNITS_DIR", ""), os.path.join(P.HOME, "py", "tools", "units"),
         os.path.join(_HERE, "..", "..", "tools", "units")]
PROFILES_PLUS = ("rookie", "regular", "veteran", "elite", "max")


def _records(d):
    """Whether tools/units in `d` has its record code: compiled for this Python, or its source."""
    return os.path.isfile(os.path.join(d, "records.py")) or any(
        os.path.isfile(os.path.join(d, "records" + x)) for x in importlib.machinery.EXTENSION_SUFFIXES)


def _unitgen():
    for d in _DIRS:
        if d and os.path.isfile(os.path.join(d, "unitgen.py")):
            if not _records(d):
                raise Fail("the record code of tools/units is not there for this server's Python (%d.%d): the dolls play the server's save"
                           % sys.version_info[:2], "unit", "records.py missing")
            if d not in sys.path:
                sys.path.insert(0, d)
            return importlib.import_module("unitgen")
    raise Fail("tools/units is not installed", "unit", "tools/units missing")


def can_make():
    """Whether this server can write units (its record code is there)."""
    return any(d and os.path.isfile(os.path.join(d, "unitgen.py")) and _records(d) for d in _DIRS)


def region_of(disc):
    return T.DISCS.get((disc or "").upper(), (None, "US"))[1]


def plausible_table(disc=None):
    """What the game gives an MPO+ recruit of each type: the disc's own limits, which the probe of
    install.sh writes with its characters, with the owner's measured table when there is one. None: neither."""
    p = os.path.join(P.CONF, "plausible.json")
    own = read_json(p) if os.path.isfile(p) else None
    t = read_json(characters_path(disc)) if disc else None
    if isinstance(t, dict) and t.get("disc") == disc and t.get("recruits"):
        return _units_module("plausible").merge(own, region_of(disc), t["recruits"])
    return own


def characters_path(disc):
    return os.path.join(P.STATE, "characters", "%s.json" % disc)


def characters_table(disc):
    """The disc's table of the game's unique characters (tools/units/characters.py), read from the owner's disc by
    install.sh (tools/units/probe_types.py --characters), or None: no unit holds one then."""
    t = read_json(characters_path(disc)) if disc else None
    return t if isinstance(t, dict) and t.get("disc") == disc and t.get("characters") else None


def default_request(slot, disc=None):
    return {"profile": "max", "seed": slot, "count": max_soldiers(disc)}


def room_need(settings, game=None):
    """The soldiers per unit the host's room asks (MPO+ MEMBER RESTRICTION 1..4 SOLDIERS: the game refuses a member, or
    the host's own CREATE GAME, whose unit holds fewer), or None (MPO, or no restriction in the game file)."""
    v = (settings or {}).get("values") or {}
    if game == "mpo" or "member_restrict" not in v:
        return None
    try:
        return max(1, min(4, int(v["member_restrict"]) + 1))
    except (TypeError, ValueError):
        return None


def fits(unit, game, disc, need=None, room=None):
    """A stored unit can still be played: of this game, with the soldiers the room asks and the template can hold, and
    nothing tools/units refuses today (a type that crashes a region's game, an MPO soldier the European game would cut to
    LIFE 1: units stored before those rules are drawn again). A generated one also has weapons drawn for it, none of them
    prohibited in the room (room_of), and a unique character only where the room admits them."""
    if not unit or unit.get("game") != ("mpo" if game == "mpo" else "mpoplus"):
        return False
    sol = unit.get("soldiers", [])
    if not (need or 1) <= len(sol) <= max_soldiers(disc):
        return False
    try:
        U, LO = _unitgen(), _units_module("loadout")
    except Fail:
        return True                 # tools/units is not here: nothing can be drawn again either
    if U.validate(pure(unit), characters=characters_table(disc)):
        return False
    if unit.get("from_profile"):
        return True
    if "loadout" not in unit:
        return False
    if room and any("unique" in s for s in sol) and not room.get("uniques"):
        return False
    return not room or not any(LO.limit_hit(w, room["limits"]) for s in sol for w in s.get("equipment") or [] if w)


# the server's own keys of a stored unit, outside its digest (unitgen's and the writer's checks do not know them)
OWN_KEYS = ("request", "from_profile", "drawn_for")


def pure(unit):
    return {k: v for k, v in unit.items() if k not in OWN_KEYS}


def drawn_for(room, level, disc):
    """What a generated unit is drawn for beside its request: the doll's level, the room's limits, characters or not."""
    return {"level": max(1, min(10, int(level or 5))), "limits": room["limits"],
            "characters": bool(room["uniques"] and characters_table(disc))}


def start_level(cfg, slot, ranked=False):
    """The level a doll starts at (dolls.effective): its weapons are drawn for it, the brain plays from it."""
    from . import dolls as D
    return D.effective(cfg, slot, ranked)["level"]


# ---- the doll editor's profiles (REQUIREMENTS A22, UNITS.md 4.6; format mpohost-doll/1) ----------------------------
# doll<n>/profile.json: the doll as its owner built it, kept for the next sessions; its unit (unit.json) is made from it
# at the doll's start, for the room it joins. Without one the unit comes from a request (make).

PROFILE_BYTES_MAX = 32768


def profile_path(n):
    return os.path.join(P.doll_state(n), "profile.json")


def load_profile(n):
    p = read_json(profile_path(n))
    return p if isinstance(p, dict) else None


def drop(n, *names):
    for f in names:
        try:
            os.unlink(os.path.join(P.doll_state(n), f))
        except OSError:
            pass


def save_profile(n, profile):
    if profile is None:
        drop(n, "profile.json")
    else:
        own.make_dirs(P.doll_state(n))
        write_json(profile_path(n), profile, 0o644)


def game_word(game):
    return "mpo" if game == "mpo" else "mpoplus"


def room_of(settings, game):
    """What the room asks of a unit, for dollprofile: its WEAPON / ITEM LIMITS bits, MEMBER RESTRICTION, UNIQUE CHARACTER."""
    v = (settings or {}).get("values") or {}
    return {"limits": sum(b for k, b in T.WEAPON_BITS.items() if v.get(k)), "need": room_need(settings, game),
            "uniques": bool(v.get("unique"))}


def catalogue(game, disc):
    """The doll editor's catalogue for a disc (dollprofile.catalogue), with the template's largest team."""
    c = _units_module("dollprofile").catalogue(game_word(game), region_of(disc),
                                               plausible_table(disc) if game != "mpo" else None, characters_table(disc))
    return dict(c, disc=disc, soldiers=dict(c["soldiers"], max=min(c["soldiers"]["max"], max_soldiers(disc))))


def profile_errors(profile, game, disc):
    """Every rule the profile breaks on this host's disc ([] = it can be saved): dollprofile.validate, and its game."""
    if not isinstance(profile, dict):
        return [{"path": "", "code": "format", "args": [], "text": "profile: an object"}]
    if len(json.dumps(profile)) > PROFILE_BYTES_MAX:
        return [{"path": "", "code": "too_large", "args": [PROFILE_BYTES_MAX],
                 "text": "the profile is over %d bytes" % PROFILE_BYTES_MAX}]
    DP = _units_module("dollprofile")
    if profile.get("game") in ("mpo", "mpoplus") and profile["game"] != game_word(game):
        return [{"path": "game", "code": "other_game", "args": [game_word(game)], "text": "a doll of the other game"}]
    return DP.validate(profile, region_of(disc), plausible_table(disc) if game != "mpo" else None, None, max_soldiers(disc),
                       characters=characters_table(disc))


def clean_profile(profile):
    """(profile, dropped): the items a soldier cannot use online taken out, one note for each (dollprofile.clean)."""
    if not isinstance(profile, dict) or len(json.dumps(profile)) > PROFILE_BYTES_MAX:
        return profile, []                      # refused by profile_errors
    return _units_module("dollprofile").clean(profile)


def profile_notes(profile, disc):
    """What players on the other regions' discs see of the profile's characters (dollprofile.notes): not errors."""
    return _units_module("dollprofile").notes(profile, region_of(disc))


def refused(errs):
    """The failure for a profile that breaks a rule: profile|<path>|<code>|<args>, every error in `errors`."""
    e = errs[0]
    f = Fail("profile refused: %s: %s" % (e["path"], e["text"]), "profile", e["path"], e["code"], *e["args"])
    f.extra = {"errors": errs}
    return f


def fit(profile, game, settings):
    """(the profile as it plays in the room, reasons): the profile itself, a copy with other weapons when its `fit` is
    "derive" and the room prohibits one, or (None, reasons): the doll stays out."""
    p, reasons = _units_module("dollprofile").fit_room(profile, room_of(settings, game))
    return (None, reasons) if p is None or reasons else (p, [])


def fit_summary(profile, game, settings):
    p, reasons = fit(profile, game, settings)
    return {"fits": p is not None, "derived": p is not None and p is not profile, "reasons": reasons}


def of_profile(profile, disc):
    """The unit (mpohost-unit/1) of a profile, exactly (dollprofile.to_unit)."""
    DP = _units_module("dollprofile")
    try:
        return dict(DP.to_unit(profile, region_of(disc), characters=characters_table(disc)), from_profile=True)
    except Exception as e:  # noqa: BLE001 - unitgen's UnitError and its checks
        raise Fail("unit refused: %s" % e, "unit", str(e)[:120])


def out_of_room(n, game, disc, settings):
    """Why doll n's profile keeps it out of the room ([] = it may join, or it has no profile)."""
    prof = load_profile(n)
    if prof is None:
        return []
    return profile_errors(prof, game, disc) or fit(prof, game, settings)[1]


def for_start(n, slot, game, disc, settings, level=None):
    """(unit, note, reasons) for a doll's start: its profile's unit for this room (other weapons drawn when it asks for
    that), else its generated unit, with the weapons of its level and of this room; (None, "", reasons) when its profile
    does not fit the room."""
    need = room_need(settings, game)
    prof, note = load_profile(n), ""
    if prof is not None:
        reasons = profile_errors(prof, game, disc)
        p = None
        if not reasons:
            p, reasons = fit(prof, game, settings)
        if reasons:
            return None, "", reasons
        u = of_profile(p, disc)
        note = "made from its profile" + ("" if p is prof else ", weapons drawn again for the room's limits")
    else:
        room, u = room_of(settings, game), load(n)
        if not fits(u, game, disc, need, room) or u.get("from_profile") or u.get("drawn_for") != drawn_for(room, level, disc):
            u = again(u, slot, game, disc, need, room, level)
    if load(n) != u:
        save(n, u)
    return u, note, []


def move_doll(a, b):
    """Doll b becomes doll a (a removed slot: the ones after it move down): its unit, its profile, its ejected mark; b's
    files go, so that a doll added there later starts fresh. b None: doll a itself goes."""
    drop(a, "unit.json", "profile.json", "ejected.json", "crashed.json")
    if b is None:
        return
    for f in ("unit.json", "profile.json", "ejected.json"):
        d = read_json(os.path.join(P.doll_state(b), f))
        if d is not None:
            own.make_dirs(P.doll_state(a))
            write_json(os.path.join(P.doll_state(a), f), d, 0o644)


def again(unit, slot, game, disc, need, room, level):
    """A doll's generated unit drawn again from its own request (the same soldiers, the weapons of today's level and
    room), or the default one when it has none or it can no longer be made."""
    req = (unit or {}).get("request") if not (unit or {}).get("from_profile") else None
    if req:
        try:
            return make(game, disc, req, need, room, level)
        except Fail:
            pass
    return make(game, disc, default_request(slot, disc), need, room, level)


def make(game, disc, req, need=None, room=None, level=None):
    """The unit for a request {profile, seed, count, types}; refused (Fail unit|<reason>) outside the caps, and before
    anything is made when the room asks more soldiers per unit (need, room_need) than the unit would hold. Its weapons are
    drawn for the doll's level (default 5) and the room (room_of: its WEAPON / ITEM LIMITS); a room that admits unique
    characters may get one in the unit, when the disc's table is there."""
    U = _unitgen()
    req = dict(req or {})
    g = "mpo" if game == "mpo" else "mpoplus"
    profile = req.get("profile", "max")
    if g == "mpoplus" and profile not in PROFILES_PLUS:
        raise Fail("profile: " + ", ".join(PROFILES_PLUS), "unit", "profile")
    seed = req.get("seed", 0)
    count = req.get("count", 4)
    for k, v in (("seed", seed), ("count", count)):
        if isinstance(v, bool) or not isinstance(v, int):
            raise Fail("%s: a whole number" % k, "unit", k)
    if not 1 <= count <= 4:
        raise Fail("1 to 4 soldiers", "unit", "count")
    if count > max_soldiers(disc):
        raise Fail("the disc's template save has %d recruits in its largest team: %d soldiers at most" % (
            max_soldiers(disc), max_soldiers(disc)), "unit", "count")
    if g == "mpoplus" and need and count < need:
        raise Fail("the room asks units of %d soldiers (MEMBER RESTRICTION) and this unit would hold %d%s" % (
            need, count, " (the disc's template save holds %d in its largest team)" % max_soldiers(disc)
            if max_soldiers(disc) < need else ""), "unit", "need %d have %d" % (need, count))
    types = req.get("types")
    if types is not None and not (isinstance(types, list) and all(isinstance(t, int) for t in types)):
        raise Fail("types: a list of soldier type numbers", "unit", "types")
    plaus = plausible_table(disc) if g == "mpoplus" else None
    want = drawn_for(room or {"limits": 0, "uniques": False}, level, disc)
    chars = characters_table(disc) if want["characters"] else None
    try:
        unit = U.generate(g, region_of(disc), profile=profile if g == "mpoplus" else "max", seed=seed, count=count,
                          types=types, plausible=plaus, need=need if g == "mpoplus" else None,
                          loadout={"level": want["level"], "limits": want["limits"]}, characters=chars)
    except Exception as e:  # noqa: BLE001 - unitgen's UnitError and its checks
        raise Fail("unit refused: %s" % e, "unit", str(e)[:120])
    errs = U.validate(unit, plaus, characters=chars)
    if errs:
        raise Fail("unit refused: %s" % "; ".join(errs[:3]), "unit", errs[0][:120])
    unit["request"] = {"profile": profile, "seed": seed, "count": count, "types": types}
    unit["drawn_for"] = want
    return unit


def summary(unit):
    if not unit:
        return None
    return {"game": unit.get("game"), "region": unit.get("region"), "profile": unit.get("profile"),
            "seed": unit.get("seed"), "digest": unit.get("digest"),
            "soldiers": [{"name": s.get("name"), "type": s.get("type"), "life": s.get("life"),
                          "grades": s.get("grades"), "perks": s.get("perks")} for s in unit.get("soldiers", [])]}


def unit_path(n):
    return os.path.join(P.doll_state(n), "unit.json")


def load(n):
    return read_json(unit_path(n))


def save(n, unit):
    write_json(unit_path(n), unit, 0o644)


def written(n):
    """Whether the doll's template save holds its unit (written by tools/units' writer: needs a template save and the
    project's save code)."""
    mark = read_json(os.path.join(P.doll_state(n), "template", "unit.written.json"))
    u = load(n)
    return bool(mark and u and mark.get("digest") == u.get("digest"))


# ---- the owner's saves: the disc's template and each doll's save -----------------------------------------------------

def _units_module(name):
    _unitgen()                      # puts tools/units on the path
    return importlib.import_module(name)


def saves_dir():
    from . import config as C
    return C.server().get("SAVES_DIR") or os.path.join(P.STATE, "saves")


def mpo_src():
    """The host program's source with its ext/ppsspp (the save code and the console constants it reads), as the server's build
    left it; MPO_PC_SRC in server.env overrides."""
    from . import config as C
    srv = C.server()
    return srv.get("MPO_PC_SRC") or os.path.join(P.HOME, "build", "mpo"), srv.get("PPSSPP_SRC") or None


def template_folder(disc):
    return os.path.join(saves_dir(), disc, "PSP", "SAVEDATA", disc + "001")


# What make_template makes of an owner's save today (tools/units/writer.py make_template). Raise it when that changes: a
# server's older templates are made again at its next update (refresh_templates). 1: without a `rules` field (before 21/12);
# 3: team ALPHA of an MPO save is recruits too, armed, and the characters left in each team are told (22/12); 4: no recruits waiting in
# an MPO+ template: a full unit with some waiting stopped the game in the base menu (22/12); 5: the UDP port 5730 in an MPO EU template,
# whose game takes its port from the save, 65535 in most (22/12); 6: no S3 in the skill of a weapon in team ALPHA of an MPO+ template, for
# which the game raises the damage with every kill of the round (22/12); 7: a soldier keeps the weapon that belongs to him (01/01/2027)
TEMPLATE_RULES = 7


def saves_for_report():
    """[(name, bytes)] of the hosts' saves for a problem report: only MPO+ ones whose online accounts are empty."""
    out = []
    for d in sorted(glob.glob(os.path.join(saves_dir(), "*", "PSP", "SAVEDATA", "*001"))):
        try:
            ms, pp = mpo_src()
            codec, cv, _ = _units_module("savecodec").load(ms, pp)
            s = codec.Save(d)
            if s.game != "MPO+" or not cv.accounts_empty(s.plain):
                continue
            for f in ("00000000.000", "PARAM.SFO"):
                with open(os.path.join(d, f), "rb") as fh:
                    out.append((os.path.basename(d) + "/" + f, fh.read(1 << 20)))
        except Exception:       # noqa: BLE001 (the report goes without it)
            continue
    return out


def template_old(disc):
    info = template_info(disc)
    return bool(info) and int(info.get("rules") or 1) < TEMPLATE_RULES


def refresh_templates():
    """The templates made by an older version made again from themselves: they keep all of the owner's soldiers and teams, so
    his save is not asked again. ([discs made again], [(disc, why not)]); one that is refused stays as it is."""
    done, failed = [], []
    for disc in sorted(T.DISCS):
        if template_old(disc):
            try:
                make_template(disc, src=template_folder(disc))
                done.append(disc)
            except Fail as e:
                failed.append((disc, str(e)))
    return done, failed


def _count(v):
    return v if isinstance(v, int) else len(v) if v else 0


def template_info(disc):
    return read_json(os.path.join(saves_dir(), disc or "", "template.json")) if disc else None


def max_soldiers(disc):
    """4, or fewer when the disc's template save holds fewer recruits in its largest team (the writer fills one team)."""
    info = template_info(disc)
    if info and info.get("max_team") is not None:
        return max(1, min(4, int(info["max_team"])))
    return 4


def _find_save(root, disc):
    """The save folder of `disc` under root (<DISC>NNN with a data file), as a PSP or PPSSPP memory stick holds it."""
    for d, dirs, files in os.walk(root):
        b = os.path.basename(d)
        if b.upper().startswith(disc) and len(b) >= 12 and b[9:12].isdigit() and any(
                f.upper() == "PARAM.SFO" for f in files):
            return d
    return None


def _extract(blob, into):
    """A .zip or .tar(.gz) archive into `into`, refusing links and paths that leave it."""
    real = os.path.realpath(into)

    def safe(name):
        p = os.path.realpath(os.path.join(into, name))
        if not (p == real or p.startswith(real + os.sep)):
            raise Fail("the archive holds a path outside its folder", "save", name[:60])
        return p
    if blob[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for i in z.infolist():
                p = safe(i.filename)
                if i.is_dir():
                    os.makedirs(p, exist_ok=True)
                    continue
                if i.file_size > 64 << 20:
                    raise Fail("a file in the archive is too large", "save", i.filename[:60])
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with z.open(i) as src, open(p, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        return
    try:
        t = tarfile.open(fileobj=io.BytesIO(blob))
    except tarfile.TarError:
        raise Fail("save: a .zip or .tar.gz of the save folder", "save", "archive")
    with t:
        for m in t.getmembers():
            p = safe(m.name)
            if m.isdir():
                os.makedirs(p, exist_ok=True)
            elif m.isfile():
                if m.size > 64 << 20:
                    raise Fail("a file in the archive is too large", "save", m.name[:60])
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with t.extractfile(m) as src, open(p, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            # links, devices: skipped


def make_template(disc, src=None, blob=None):
    """The disc's template from the owner's save (a folder `src`, or an archive `blob`). Returns template.json."""
    disc = (disc or "").upper()
    if disc not in T.DISCS:
        raise Fail("disc: one of %s" % ", ".join(sorted(T.DISCS)), "disc", disc)
    W = _units_module("writer")
    ms, pp = mpo_src()
    base = os.path.join(saves_dir(), disc)
    work = base + ".new"
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    try:
        if blob is not None:
            _extract(blob, os.path.join(work, "in"))
            src = _find_save(os.path.join(work, "in"), disc)
        elif src and os.path.isdir(src) and not os.path.isfile(os.path.join(src, "PARAM.SFO")):
            src = _find_save(src, disc)
        if not src or not os.path.isdir(src):
            raise Fail("no save of %s in what was given (a <DISC>NNN folder with PARAM.SFO)" % disc, "save", disc)
        dst = os.path.join(work, "PSP", "SAVEDATA", disc + "001")
        os.makedirs(os.path.dirname(dst))
        fill = "team ALPHA filled from the barracks"
        plaus = plausible_table(disc) if T.DISCS[disc][0] != "mpo" else None
        try:
            rep = W.make_template(src, dst, "BOT HOST", ms, pp, plaus)
            if rep.get("added"):
                fill = "team ALPHA filled from the barracks and %d new recruit(s)" % len(rep["added"])
            if rep.get("replaced"):
                n = rep["replaced"] if isinstance(rep["replaced"], int) else len(rep["replaced"])
                fill += "; %d soldier(s) unknown to another region's game replaced" % n
        except W.Refused as e:
            if "not enough recruits" not in str(e) and "no game-made recruit" not in str(e):
                raise Fail("save refused: %s" % e, "save", str(e)[:120])
            # a save without enough recruits to fill a team: its teams are kept as they are, and the dolls' units get
            # as many soldiers as its largest team holds
            orig = W.template_plus_plain
            W.template_plus_plain = lambda plain, codec, cv, player_name="BOT HOST", fill_team=0, *rest, **kw: \
                orig(plain, codec, cv, player_name, None, *rest, **kw)
            try:
                rep = W.make_template(src, dst, "BOT HOST", ms, pp)
            except W.Refused as e2:
                raise Fail("save refused: %s" % e2, "save", str(e2)[:120])
            finally:
                W.template_plus_plain = orig
            fill = "teams kept (fewer than 4 recruits in the barracks)"
        except RuntimeError as e:
            raise Fail("the project's save code is not available: %s" % e, "save", "mpo_src")
        teams = {str(k): v for k, v in (rep.get("teams") or {}).items()}
        h = hashlib.sha256()
        for f in sorted(os.listdir(dst)):
            with open(os.path.join(dst, f), "rb") as fh:
                h.update(f.encode() + fh.read())
        info = {"disc": disc, "game": T.DISCS[disc][0], "teams": teams,
                "max_team": max([int(v) if isinstance(v, int) else len(v) for v in teams.values()] or [0]),
                "uniques": {str(k): int(v) for k, v in (rep.get("uniques") or {}).items()}, "armed": int(rep.get("armed") or 0), "dropped": _count(rep.get("dropped")),
                "fill": fill, "template": h.hexdigest()[:16], "rules": TEMPLATE_RULES, "t": int(time.time())}
        shutil.rmtree(os.path.join(work, "in"), ignore_errors=True)
        write_json(os.path.join(work, "template.json"), info, 0o640)
        old = base + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if os.path.islink(base):
            os.unlink(base)
        elif os.path.isdir(base):
            os.rename(base, old)
        os.rename(work, base)
        own.give_tree(base)                 # the services read it, and a doll's start writes from it
        shutil.rmtree(old, ignore_errors=True)
        return info
    finally:
        shutil.rmtree(work, ignore_errors=True)


def write_doll_save(n, disc, unit, name=None):
    """The doll's save: the disc's template with the doll's unit (writer.write_folder). Returns the written mark."""
    info = template_info(disc)
    if not info:
        raise Fail("no template save for %s (agent save-add)" % disc, "save", disc)
    W = _units_module("writer")
    ms, pp = mpo_src()
    root = os.path.join(P.doll_state(n), "template")
    work = root + ".new"
    shutil.rmtree(work, ignore_errors=True)
    dst = os.path.join(work, "PSP", "SAVEDATA", disc + "001")
    os.makedirs(os.path.dirname(dst))
    try:
        rep = W.write_folder(template_folder(disc), dst, pure(unit), ms, pp, None, n, None,
                             characters_table(disc) if any("unique" in s for s in unit["soldiers"]) else None)
    except W.Refused as e:
        shutil.rmtree(work, ignore_errors=True)
        raise Fail("unit not written: %s" % e, "unit", str(e)[:120])
    except RuntimeError as e:
        shutil.rmtree(work, ignore_errors=True)
        raise Fail("the project's save code is not available: %s" % e, "unit", "mpo_src")
    mark = {"digest": unit.get("digest"), "template": info.get("template"), "records": rep.get("records"),
            "squad": rep.get("squad"), "soldiers": len(unit.get("soldiers", [])), "t": int(time.time())}
    write_json(os.path.join(work, "unit.written.json"), mark, 0o644)
    shutil.rmtree(root, ignore_errors=True)
    os.rename(work, root)
    return mark


def written_for(n, disc):
    """The doll's save holds its unit and was made from the disc's current template."""
    mark = read_json(os.path.join(P.doll_state(n), "template", "unit.written.json"))
    u = load(n)
    info = template_info(disc)
    return bool(mark and u and info and mark.get("digest") == u.get("digest") and mark.get("template") == info.get("template"))


def host_uniques(settings, disc):
    """How many unique characters the host's own team (ALPHA) still holds when the room admits none (UNIQUE CHARACTER, DON'T
    ADD): the game then makes no room at all ("Les personnages speciaux sont interdits"). Else 0.
    Only a save without enough recruits to take their places keeps any there."""
    if ((settings or {}).get("values") or {}).get("unique"):
        return 0
    return int(((template_info(disc) or {}).get("uniques") or {}).get("0") or 0)


def members_short(settings, disc):
    """(need, have) when the room's MEMBER RESTRICTION asks more soldiers than the host's save holds in its largest team
    (the game then refuses CREATE GAME and goes back to Host Info), else None. MPO+ only."""
    v = (settings or {}).get("values") or {}
    if "member_restrict" not in v:
        return None
    info = template_info(disc)
    if not info or info.get("max_team") is None:
        return None
    need, have = int(v["member_restrict"]) + 1, int(info["max_team"])
    return (need, have) if need > have else None
