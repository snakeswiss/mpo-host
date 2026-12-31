#!/usr/bin/env python3
"""Checks the strings of the 11 languages and writes the C++ table (i18n_table.inc); from settings_table.py
(the one table of the host's CREATE GAME settings) it writes settings_table.inc next to it and adds the
settings' labels, help and values to the strings.

    python3 i18n/gen_i18n.py <out.inc>

The rows: strings_*.py and settings_table.py hold key, en, fr, de, it, es, ja; xl_*.py hold key, pt-BR, ru, ko,
zh-Hans, zh-Hant for the same keys (xl_mgo1.py: the rows whose English text is MGO1 Host's, with MGO1 Host's own
translations). Checks: every key in all 11 languages (I18N_ALLOW_MISSING_LANG=1: English in their place, listed),
no xl_ key without its row, no key twice, no empty English text, no em or en dash, the same printf conversions
(in the same order) in every language, every key the sources use (T("..."), TF("..."), "@key|" messages) is here.
A key "<key>@posix" is <key>'s text on Linux.
"""
import glob
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
LANGS = ["en", "fr", "de", "it", "es", "pt-BR", "ru", "ja", "ko", "zh-Hans", "zh-Hant"]   # MGO1 Host's order
BASE = ["en", "fr", "de", "it", "es", "ja"]          # the columns of strings_*.py and settings_table.py
EXTRA = ["pt-BR", "ru", "ko", "zh-Hans", "zh-Hant"]  # the columns of xl_*.py
CONV = re.compile(r"%[-+ #0]*\d*(?:\.\d+)?(?:hh|h|ll|l|z)?[diouxXeEfgGcsp%]")


def convs(s):
    return [c for c in CONV.findall(s) if c != "%%"]


def c_string(s):
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ord(ch) < 32:
            raise ValueError("control character in %r" % s)
        else:
            out.append(ch)
    # a "?" followed by another "?" could form a trigraph: break them apart
    return '"' + "".join(out).replace("??", '?" "?') + '"'


def load_rows():
    rows = []
    for path in sorted(glob.glob(os.path.join(HERE, "strings_*.py"))):
        spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3], path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        rows += [(os.path.basename(path), r) for r in mod.ROWS]
    return rows


def load_extra():
    """key -> (pt-BR, ru, ko, zh-Hans, zh-Hant) from xl_*.py; a key twice is an error."""
    extra, errors = {}, []
    for path in sorted(glob.glob(os.path.join(HERE, "xl_*.py"))):
        spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3], path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for r in mod.ROWS:
            if len(r) != 1 + len(EXTRA):
                errors.append("%s: %r: %d columns" % (os.path.basename(path), r[0], len(r)))
            elif r[0] in extra:
                errors.append("%s: %s twice (also %s)" % (os.path.basename(path), r[0], extra[r[0]][0]))
            else:
                extra[r[0]] = (os.path.basename(path), tuple(r[1:]))
    return extra, errors


def widen(rows, extra, errors, allow_missing):
    """The base rows (key + BASE) with the EXTRA columns put in, in LANGS' order."""
    out, missing = [], []
    for src, r in rows:
        if len(r) != 1 + len(BASE):
            errors.append("%s: %r: %d columns" % (src, r[0], len(r)))
            continue
        col = dict(zip(BASE, r[1:]))
        x = extra.get(r[0])
        if x:
            col.update(zip(EXTRA, x[1]))
        else:
            missing.append(r[0])
            col.update({l: "" if allow_missing else None for l in EXTRA})
        out.append((src, (r[0],) + tuple(col[l] for l in LANGS)))
    keys = set(r[0] for _, r in rows)
    for k, (src, _) in extra.items():
        if k not in keys:
            errors.append("%s: %s has no row in strings_*.py or settings_table.py" % (src, k))
    if missing and not allow_missing:
        errors.append("%d keys without pt-BR / ru / ko / zh-Hans / zh-Hant (xl_*.py), e.g. %s" % (len(missing), ", ".join(missing[:12])))
    elif missing:
        print("gen_i18n.py: WARNING %d keys without the five added languages (English shown): %s" % (len(missing), " ".join(missing[:40])))
    return out


def settings_rows_and_table():
    spec = importlib.util.spec_from_file_location("settings_table", os.path.join(HERE, "settings_table.py"))
    st = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(st)
    rows, cpp, errors = [], [], []
    shared_keys = {"yesno": ["v_no", "v_yes"], "allow": ["v_allowed", "v_prohibited"], "onoff": ["v_off", "v_on"]}
    for name, keys in shared_keys.items():
        for k, v in zip(keys, st.SHARED[name]):
            rows.append(("settings_table.py", (k,) + tuple(v)))
    for u, v in st.UNITS.items():
        rows.append(("settings_table.py", ("u_" + u,) + tuple(v)))
    kinds = {"choice": "SK_CHOICE", "number": "SK_NUMBER", "text": "SK_TEXT", "fixed": "SK_FIXED"}
    games = {"both": 3, "mpo": 1, "plus": 2}
    seen = set()
    for e in st.SETTINGS:
        k = e["key"]
        if k in seen:
            errors.append("settings_table.py: %s twice" % k)
        seen.add(k)
        for f in ("section", "games", "type", "default", "decoded", "seen", "where", "label", "help"):
            if f not in e:
                errors.append("settings_table.py: %s: no %s" % (k, f))
        if errors:
            continue
        rows.append(("settings_table.py", ("sl_" + k,) + tuple(e["label"])))
        rows.append(("settings_table.py", ("sh_" + k,) + tuple(e["help"])))
        choices = []
        vals = e.get("values")
        if isinstance(vals, str):
            choices = shared_keys[vals]
        elif vals:
            for i, v in enumerate(vals):
                rows.append(("settings_table.py", ("sv_%s_%d" % (k, i),) + tuple(v)))
                choices.append("sv_%s_%d" % (k, i))
        t = e["type"]
        if t in ("choice", "fixed"):
            if not choices:
                errors.append("settings_table.py: %s: no values" % k)
            lo, hi, step = 0, max(0, len(choices) - 1), 1
        elif t == "number":
            lo, hi, step = e["lo"], e["hi"], e.get("step", 1)
        else:
            lo, hi, step = 0, e["default"], 1
        # the game's option list (RIGHT order): every value in the row's range, the default one of them
        steps = list(e.get("steps") or [])
        if steps:
            if len(set(steps)) != len(steps) or any(not isinstance(x, int) or not lo <= x <= hi for x in steps):
                errors.append("settings_table.py: %s: steps %r outside %d..%d or twice" % (k, steps, lo, hi))
            if e["default"] not in steps:
                errors.append("settings_table.py: %s: default %r not in steps" % (k, e["default"]))
        unit = ("u_" + e["unit"]) if e.get("unit") else ""
        zero = "nullptr"
        if e.get("zero"):   # a number's 0 shown as a word (TEAM CAPTURE MISSION's tickets: NOT AVAILABLE)
            rows.append(("settings_table.py", ("sz_" + k,) + tuple(e["zero"])))
            zero = c_string("sz_" + k)
        cpp.append('    {%s, %s, %d, %s, %d, %d, %d, %d, {%s}, %s, %d, %s, %s, %s, %s, %s, %s, {%s}},' % (
            c_string(k), c_string(e["section"]), e.get("rule", -1), kinds[t], lo, hi, e["default"], step,
            ", ".join(c_string(c) for c in choices), c_string(unit), games[e["games"]], "true" if e["decoded"] else "false",
            "true" if e["seen"] else "false", c_string(e["where"]), c_string("sl_" + k), c_string("sh_" + k), zero,
            ", ".join(str(x) for x in steps)))
    # the presets (the rows each one writes) and whether MPO's rows were checked on an MPO disc
    keys = set(e["key"] for e in st.SETTINGS)
    extra = ["static const SettingPreset kPresetTable[] = {"]
    for p, vals in sorted(getattr(st, "PRESETS", {}).items()):
        for k, v in sorted(vals.items()):
            if k not in keys:
                errors.append("settings_table.py: preset %d: no setting %s" % (p, k))
            ent = next((e for e in st.SETTINGS if e["key"] == k), None)
            if ent and ent.get("steps") and v not in ent["steps"]:
                errors.append("settings_table.py: preset %d: %s = %r is not one of the game's options" % (p, k, v))
            extra.append("    {%d, %s, %d}," % (p, c_string(k), v))
    extra.append("};")
    extra.append("static const bool kMpoMapped = %s;" % ("true" if getattr(st, "MPO_MAPPED", False) else "false"))
    return rows, cpp, errors, "\n".join(extra) + "\n"


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    errors = []
    seen = {}
    srows, scpp, serr, sextra = settings_rows_and_table()
    errors += serr
    xl, xerr = load_extra()
    errors += xerr
    rows = widen(load_rows() + srows, xl, errors, bool(os.environ.get("I18N_ALLOW_MISSING_LANG")))
    for src, r in rows:
        if len(r) != 1 + len(LANGS):
            errors.append("%s: %r: %d columns" % (src, r[0], len(r)))
            continue
        key = r[0]
        if key in seen:
            errors.append("%s: key %s twice (also %s)" % (src, key, seen[key]))
        seen[key] = src
        if not r[1]:
            errors.append("%s: %s: no English text" % (src, key))
        if any(t is None for t in r):
            continue
        ref = convs(r[1])
        for i, t in enumerate(r[1:]):
            if "—" in t or "–" in t:
                errors.append("%s: %s (%s): em or en dash" % (src, key, LANGS[i]))
            if t and convs(t) != ref:
                errors.append("%s: %s (%s): conversions %r, English %r" % (src, key, LANGS[i], convs(t), ref))
    for key in list(seen):
        if key.endswith("@posix") and key[:-6] not in seen:
            errors.append("%s without %s" % (key, key[:-6]))
    used = set()
    for path in glob.glob(os.path.join(SRC, "*.cpp")) + glob.glob(os.path.join(SRC, "*.h")):
        text = open(path, encoding="utf-8").read()
        used.update(re.findall(r'\bTF?\("([a-z][a-z0-9_]*)"', text))
        used.update(re.findall(r'\bTIn\([^,()]+,\s*"([a-z][a-z0-9_]*)"', text))
        used.update(re.findall(r'"@([a-z][a-z0-9_]*)[|"]', text))
    used -= {"key", "posix"}          # (the "@key|arg" and "@posix" words of comments)
    used = {k for k in used if not k.endswith("_")}   # ("@e_" + code: a prefix the code completes, not a key)
    missing = [k for k in sorted(used) if k not in seen]
    if os.environ.get("I18N_LIST_MISSING"):
        print("\n".join(missing))
        sys.exit(0)
    if missing and os.environ.get("I18N_ALLOW_MISSING"):
        print("gen_i18n.py: WARNING %d keys missing (I18N_ALLOW_MISSING)" % len(missing))
        missing = []
    for key in missing:
        errors.append("key used in the sources, missing here: %s" % key)
    if errors:
        print("\n".join(errors))
        sys.exit("gen_i18n.py: %d errors" % len(errors))
    out = ["// Generated by i18n/gen_i18n.py: do not edit. Columns: key, " + ", ".join(LANGS) + ".",
           "static const char* const kStrings[][%d] = {" % (1 + len(LANGS))]
    for _, r in rows:
        out.append("    {" + ", ".join(c_string(x) for x in r) + "},")
    out.append("};")
    os.makedirs(os.path.dirname(os.path.abspath(sys.argv[1])), exist_ok=True)

    def write(path, text):
        if os.path.exists(path) and open(path, encoding="utf-8").read() == text:
            return
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    write(sys.argv[1], "\n".join(out) + "\n")
    write(os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "settings_table.inc"),
          "// Generated by i18n/gen_i18n.py from i18n/settings_table.py: do not edit.\n"
          "// key, section, rule, kind, lo, hi, default, step, values, unit, games (1 MPO, 2 MPO+), decoded, seen, where, label, help\n"
          "static const SettingDef kSettingsTable[] = {\n" + "\n".join(scpp) + "\n};\n" + sextra)
    print("gen_i18n.py: %d strings (%d settings), %d used by the sources -> %s" % (len(rows), len(scpp), len(used), sys.argv[1]))


if __name__ == "__main__":
    main()
