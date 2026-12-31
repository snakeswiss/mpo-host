#!/usr/bin/env python3
"""The last step of make_package.sh: a package shows nothing of the machine it was made on.

    clean_package.py clean DIR     folders of the machine that made it and working names out of the text files' comments and defaults
    clean_package.py check DIR     every file, programs too, looked at for them; exit 1 and the places when one is left
                                   (and for files that never go into a package: disc images, encrypted modules, saves ...)

Not in a package itself."""
import os
import re
import stat
import sys

TEXT_MAX = 8 << 20
# another project's files stay as they are: PPSSPP's patches must still apply to them (looked at all the same)
SKIP_CLEAN = re.compile(r"src/nav/recast/|build/mpo-pc-src-[^/]*/(src/|.*\.patch$)")
NAMES = r"cl" + "aude|anth" + "ropic|open" + "ai|chat" + r"gpt|\bcop" + r"ilot\b|\bgem" + r"ini\b|\bllm\b"
AREAS = "BRAIN|BUILD|HARNESS|HOSTOPS|LIGHT|MAPS|NAV|NET|PANEL|RE|SPEED|TEST|UNITS"
SUBST = (
    (re.compile(r"/home/" + "cl" + r"aude/(?:work|in)\b"), "/opt/mpohost/dev"),
    (re.compile(r"/home/" + "cl" + r"aude\b"), "/opt/mpohost/dev"),
    (re.compile(r"\b(%s)-[A-F]\b(?!-)" % AREAS), r"\1"),                      # BRAIN's -> BRAIN's
    (re.compile(r"\b(?:the )?LOCAL" + r"PC\b"), "the server tests"),
    (re.compile(r"\b([Tt])he (%s|build|harness|net|brain|panel|units|nav|re|test) agent\b" % AREAS), r"\1he \2 part"),
    (re.compile(r"\b(%s) agent\b" % AREAS), r"\1 part"),
    (re.compile(r"\b([Tt])he lead\b"), r"\1he project"),
)
LEFT = (
    ("a name that does not belong there", re.compile(r"(?<![a-z])(?:" + NAMES + r")(?![a-z])", re.I)),      # (not inside a longer word: PPSSPP's files name people)
    ("a folder of the machine it was made on", re.compile(r"/home/(?!<)[a-z0-9_.-]+/|/root/\.|/tmp/(?:tmp|cl)")),
    ("a working name", re.compile(r"\b(?:%s)-[A-F]\b(?!-)|\bLOCAL" % AREAS + r"PC\b|\b(?:%s) agent\b|\b[Tt]he lead\b" % AREAS)),
)
# one look at a file's bytes tells whether a closer one is worth it (the meshes are 60 MB of numbers)
HINT = [x.encode() for x in ["/home/", "/root/", "/tmp/", "local" + "pc", " agent", "the project"] +
        [a.lower() + "-" for a in AREAS.split("|")] + [n.replace("\\b", "") for n in NAMES.split("|")]]
NEVER = re.compile(r"(?i)(\.(iso|cso|pbp|prx|edat|gcda|gcno|pyc)$|(^|/)(PARAM\.SFO|DATA\.BIN|EBOOT\.BIN|plausible\.json|fakegame[^/]*)$|(^|/)(src/gen|SAVEDATA|__pycache__|\.git)/)")


def files(root):
    for d, ds, fs in os.walk(root):
        ds.sort()
        for f in sorted(fs):
            p = os.path.join(d, f)
            if not os.path.islink(p):
                yield os.path.relpath(p, root), p


def text_of(path):
    """A text file's text, "" when nothing in it is worth a look, None for a program or data."""
    b = open(path, "rb").read()
    low = b.lower()
    if not any(h in low for h in HINT):
        return ""
    if len(b) > TEXT_MAX or b"\0" in b:
        return None
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return None


def clean(root):
    n = 0
    for rel, p in files(root):
        if SKIP_CLEAN.match(rel):
            continue
        t = text_of(p)
        if t is None:
            continue
        s = t
        for a, b in SUBST:
            s = a.sub(b, s)
        if s != t:
            m = stat.S_IMODE(os.stat(p).st_mode)
            os.chmod(p, m | stat.S_IWUSR)
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(s)
            os.chmod(p, m)
            n += 1
    return n


def check(root):
    """[(file, line or 0, what)]"""
    out = []
    for rel, p in files(root):
        if NEVER.search(rel):
            out.append((rel, 0, "never in a package"))
        for what, r in LEFT:
            if r.search(rel):
                out.append((rel, 0, what + " (the file's name)"))
        t = text_of(p)
        if t is None:                              # a program or data: its readable strings
            b = open(p, "rb").read()
            for s in re.findall(rb"[\x20-\x7e]{6,}", b):
                s = s.decode("ascii")
                for what, r in LEFT[:2]:
                    if r.search(s):
                        out.append((rel, 0, what + ": " + s[:90]))
            continue
        for i, line in enumerate(t.split("\n"), 1):
            for what, r in LEFT:
                m = r.search(line)
                if m:
                    out.append((rel, i, "%s: %s" % (what, line[max(0, m.start() - 30):m.end() + 40].strip())))
    return out


def main(a):
    if len(a) != 2 or a[0] not in ("clean", "check") or not os.path.isdir(a[1]):
        print(__doc__)
        return 2
    if a[0] == "clean":
        print("%d text files cleaned" % clean(a[1]))
        return 0
    left = check(a[1])
    for rel, i, what in left[:60]:
        print("%s%s: %s" % (rel, ":%d" % i if i else "", what))
    if left:
        print("%d places left: no package" % len(left))
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
