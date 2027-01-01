#!/usr/bin/env python3
"""The problem report opened and searched, by code that shares nothing with the program.

    MPO-Host --report-test FOLDER          (panel/src/report.cpp, Test: writes FOLDER/report.zip and FOLDER/raw.zip)
    python3 tests/panel/check_report.py FOLDER

raw.zip holds the same invented files without the masking: every private thing of the list must be found in it (else the
list tests nothing), and none in report.zip; what a report is for must still be readable in it.
    python3 tests/panel/check_report.py --zip REPORT.zip WORD [WORD ...]
searches any report for these words, and for addresses, MACs and e-mail addresses.
"""
import os
import re
import sys
import zipfile

# (what, how it is searched for: a text in any case, or a compiled pattern)
PRIVATE = [
    ("password", "Tr0ub4dor"), ("password lock", "PWLOCK77"), ("password with quotes", 's3rver "pass"'),
    ("password with quotes, in JSON", 's3rver \\"pass\\"'), ("password of 3 characters", "Zk9"), ("password of 2 characters, in quotes", '"K4"'), ("password of 2 characters", "lock K4"),
    ("password only a key names (JSON)", "UNKNOWNPW1"), ("password only a key names (env)", "UNKNOWNPW2"),
    ("password only a key names (game file)", "UNKNOWNPW3"),
    ("account id", "SNAKETESTID"), ("account id of 4 characters", re.compile(r"\bABC1\b", re.I)),
    ("account id only a key names (JSON)", "UNKNOWNID1"), ("account id only a key names (env)", "UNKNOWNID2"),
    ("the server's name", "mpo-owner.example.net"), ("the server's user", "bigbossuser"), ("the server's address", "203.0.113.24"),
    ("this PC's name", "OUTERHEAVEN-PC"), ("this PC's user as a word", re.compile(r"\bmap\b", re.I)),
    ("home folder (Windows)", "Jean Dupont"), ("home folder (Linux)", "jeandupont"), ("e-mail", "jean.dupont@"),
    ("player", "SOLID_EYE"), ("player", "Meryl"), ("player of 2 characters", re.compile(r"\bAb\b")), ("player called PLAYERTWO", "PLAYERTWO"),
    ("player on the server's list", "LISTEDNAME"), ("player in the room", "STATUSNAME"), ("player of 2 characters in the room", re.compile(r"\bQ7\b")),
    ("kicked player", "KICKEDNAME"),
    ("player's id", "31337"), ("player's id", "162342"), ("player's id, hexadecimal", "0x00007a69"), ("player's id beside a name the server masked", "445566"), ("the host account's id", "48151"),
    ("player's short id", re.compile(r'"id": 102\b|"102": \{"team"')),
    ("public address", "198.51.100.77"), ("public address against a word", "198.51.100.78"), ("LAN address", "192.168.1.42"), ("LAN address", "10.0.0.8"),
    ("address with dashes", "198-51-100-77"), ("IPv6", "2001:db8:85a3"), ("IPv6, link", "fe80::1ff"),
    ("MAC", "02:1a:2b:3c:4d:5e"), ("MAC with dashes", "02-1a-2b-3c-4d-5e"), ("the server's MAC", "fa:cb:e2:95:2c"),
    ("MAC without separators", "facbe2952c5b"),
    ("save file", "SAVEFILECONTENT"), ("key file", "KEYCONTENT"), ("save file's name", "PARAM.SFO"),
]
# still there: what the report is for
KEPT = ["MPO Host build 1.00", "build 1.00 0123456789ab", "round_time = 10", "level = 7", "TEST_BOT_1", "0x6F000001", "KEPTWORD", "KEPTNUMBER 7788990", "level 12",
        "20:55:08", "127.0.0.1:5820", "0.0.0.0", "[::1]", "XABC1X", "XK4X", "Abdomen", "maps 6", "mpohost@1.service", "udp 5820", "doll_joined",
        "2026-12-21T19:48:00.000Z"]
# whatever the words: a second look for the kinds of things that can be told by their form
FORMS = [
    ("IPv4 outside 127.x", re.compile(r"(?<![\d.])(?!127\.|0\.0\.0\.0)(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")),
    ("MAC", re.compile(r"(?<![0-9a-f:-])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![0-9a-f])", re.I)),
    ("e-mail", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.(?!service\b|timer\b|slice\b|socket\b)[a-z]{2,}", re.I)),
    ("home folder", re.compile(r"(?:/home/|[\\/]Users[\\/]+)(?!\*\*\*)[\w]", re.I)),
]
BAD_NAMES = re.compile(r"SAVEDATA|PARAM\.SFO|\.(iso|cso|bin|prx|pem|key|zip|gz)$|id_rsa|id_ed25519", re.I)


def texts(path):
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad:
            sys.exit("%s: damaged at %s" % (path, bad))
        return {i.filename: z.read(i).decode("utf-8", "replace") for i in z.infolist()}


def found(files, what):
    """The files a text (any case) or a pattern stands in, their names searched too."""
    hits = []
    for name, text in files.items():
        for t in (name, text):
            if what.search(t) if hasattr(what, "search") else what.lower() in t.lower():
                hits.append(name)
                break
    return hits


def main():
    fails = checks = 0

    def check(ok, text):
        nonlocal fails, checks
        checks += 1
        if not ok:
            fails += 1
            print("FAIL  " + text)

    if len(sys.argv) >= 3 and sys.argv[1] == "--zip":
        files = texts(sys.argv[2])
        words = sys.argv[3:]
        private = [("word %d" % (i + 1), w) for i, w in enumerate(words)]       # (never printed)
        print("%s: %d files, %d bytes of text" % (os.path.basename(sys.argv[2]), len(files), sum(len(t) for t in files.values())))
    elif len(sys.argv) == 2:
        raw, files = texts(os.path.join(sys.argv[1], "raw.zip")), texts(os.path.join(sys.argv[1], "report.zip"))
        private = PRIVATE
        for what, w in PRIVATE:
            # (the refused files' contents never reach either file: only their names, in raw.zip's list)
            check(found(raw, w) or what in ("save file", "key file"), "not in raw.zip, so it tests nothing: %s" % what)
        for k in KEPT:
            check(found(files, k), "lost from the report: %s" % k)
        for n in ("about.txt", "program/program.log", "program/about.json", "server/about.json", "server/etc/bot1.dolls", "server/logs/bot1/2026-12-21.log"):
            check("MPO Host report/" + n in files, "no %s" % n)
    else:
        sys.exit(__doc__)
    for what, w in private:
        hits = [h for h in found(files, w) if not (what == "save file's name" and h.endswith("about.txt"))]
        check(not hits, "%s is in the report: %s" % (what, ", ".join(hits)))
    for what, rx in FORMS:
        hits = found(files, rx)
        check(not hits, "%s in the report: %s" % (what, ", ".join(hits)))
    check(not [n for n in files if BAD_NAMES.search(n) and not n.startswith("MPO Host report/server/save/")], "a file that has no place in a report")
    print("check_report: %d checks, %d failed" % (checks, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
