#!/usr/bin/env python3
"""The Game Report's files that the program writes on the PC by itself (panel/src/gamefiles.cpp), after --live against
quick_server.sh's server: one file a day, its lines in order, each of that day, the player of the test's room in it.
  check_game_report.py <the folder "Game Report"> <a pattern that one line must match> [<the same folder as it was before>]
The third: after a second run by a program that knows nothing of the first (its settings lost), nothing is written twice:
each file begins as it was, and what it has gained is later."""
import glob
import os
import re
import sys

files = sorted(glob.glob(os.path.join(sys.argv[1], "*", "Host *", "*.log")))
bad, lines = [], 0
if not files:
    bad.append("no file under %s" % sys.argv[1])
found = False
for f in files:
    day, last = os.path.basename(f)[:-4], ""
    text = open(f, encoding="utf-8-sig", newline="").read()
    if not text.endswith("\r\n"):
        bad.append("%s: its last line is cut" % f)
    for line in text.split("\r\n")[:-1]:
        lines += 1
        m = re.match(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)  \S", line)
        if not m or m.group(1) != day or m.group(2) < last:
            bad.append("%s: line %d is not of that day, or not in order" % (os.path.basename(f), lines))
        else:
            last = m.group(2)
        found = found or re.search(sys.argv[2], line) is not None
if files and not found:
    bad.append("no line matches %s" % sys.argv[2])
for old in sorted(glob.glob(os.path.join(sys.argv[3], "*", "Host *", "*.log"))) if len(sys.argv) > 3 else []:
    new = os.path.join(sys.argv[1], os.path.relpath(old, sys.argv[3]))
    a, b = open(old, "rb").read(), open(new, "rb").read() if os.path.exists(new) else b""
    more = [x for x in b[len(a):].decode("utf-8").split("\r\n") if x]
    if not b.startswith(a) or (more and more[0][:19] <= a.decode("utf-8").rstrip().split("\r\n")[-1][:19]):
        bad.append("%s: lines written twice (%d more)" % (os.path.basename(old), len(more)))
for b in bad[:10]:
    print("FAIL  " + b)
print("check_game_report: %d file(s), %d lines, %s" % (len(files), lines, "FAILED" if bad else "PASS"))
sys.exit(1 if bad else 0)
