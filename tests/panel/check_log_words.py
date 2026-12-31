#!/usr/bin/env python3
"""LOG says the server's own sentences in the program's words (panel/src/loglines.cpp):
  - every text it looks for is still written by the server side (host/): a sentence changed there would silently become a technical line;
  - a start's steps have words (startway.cpp) by the brain's names (brain/lobbyway.py);
  - every code of a kick's end, a run's end and a doll's leaving has words (evk_, exw_, evw_);
  - real lines (log_lines.txt) become the messages they should: run through the program's --log-words.
  check_log_words.py [the program]            without it: the first part only"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..", "..")
read = lambda p: open(os.path.join(REPO, p), encoding="utf-8").read()      # noqa: E731
bad = 0

# a text of loglines.cpp may go over the parts of a printf format: its pieces between the numbers and names must be there
sources = "".join(read(p) for p in ("host/mpohost-run", "host/mpohost.sh", "host/mpodoll-manager", "host/mpodoll.sh", "host/mpohostlib/capacity.py", "host/mpohostlib/stages.py"))
sources = re.sub(r'"\s*\n?\s*"', "", sources).replace('\\"', '"')
code = read("panel/src/loglines.cpp")
texts = set()
for m in re.finditer(r'(?:Has|Starts)\((?:t|line), ((?:"(?:[^"\\]|\\.)*"))\)|for \(const char\* s : \{(.*?)\}\)|kWhy\[\] = \{(.*?)\};', code, re.S):
    if m.group(1):
        texts.add(m.group(1)[1:-1])
    elif m.group(2):
        texts.update(re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(2)))
    else:
        texts.update(a for a in re.findall(r'\{"((?:[^"\\]|\\.)*)", "@', m.group(3)))
short = {"plus ", "mpo ", "mpohost: ", "bot ", "mpodoll: ", "host ", "doll ", "kick "}  # (parts of a line, not sentences)
put = {" ended by itself (": "ended by itself", " stopped (": '"stopped" if stop', "(ranked, Real Combat": '"ranked, Real Combat"'}       # (put into the line from a word of its own)
for t in sorted(x.replace('\\"', '"') for x in texts):
    if t not in short and put.get(t, t) not in sources:
        print("no longer written by the server side: %r" % t)
        bad += 1

# every code with a word of its own: how a kick ended, how a host's run ended, why a doll left
keys = set(re.findall(r'^\s*\("(ev[kw]_\w+|exw_\w+)"', "".join(read("panel/i18n/" + f) for f in sorted(os.listdir(os.path.join(REPO, "panel/i18n"))) if f.startswith("strings_")), re.M))
run, manager = read("host/mpohost-run"), read("host/mpodoll-manager")
codes = {"evk_" + v for v in re.findall(r'"kick_\w+": "(\w+)"', run)} - {"evk_done"}
codes |= {"exw_" + v for v in re.findall(r"(\d+): \"", re.search(r"EXIT_WORDS = \{(.*?)\}", run, re.S).group(1))}
for args in re.findall(r"self\.stop_doll\(h, [^\n]*", manager):
    codes |= {"evw_" + v for v in re.findall(r'"(\w+)"', args)} - {"evw_reason"}
for k in sorted(codes - keys):
    print("no words for %s" % k)
    bad += 1

# a start's steps (startway.cpp) are the brain's own names for its screens
words = re.search(r"^WORDS = \{(.*?)\}$", read("brain/lobbyway.py"), re.S | re.M).group(1)
steps = {eval(v) for v in re.findall(r"""'\w+': ('(?:[^'\\]|\\.)*')""", words)}
known = {v.replace('\\"', '"') for v in re.findall(r'\{"((?:[^"\\]|\\.)*)", "way_', read("panel/src/startway.cpp"))}
for v in sorted(steps ^ known):
    print("a start's step %s: %r" % ("without words in startway.cpp" if v in steps else "that the brain does not name", v))
    bad += 1

n = 0
if len(sys.argv) > 1:
    rows = [x.rstrip("\n").split("\t", 1) for x in open(os.path.join(HERE, "log_lines.txt"), encoding="utf-8") if not x.startswith("#")]
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write("".join(line + "\n" for _, line in rows))
    out = subprocess.run([sys.argv[1], "--log-words", f.name], capture_output=True, encoding="utf-8").stdout.splitlines()
    os.unlink(f.name)
    if len(out) != len(rows):
        print("--log-words: %d lines for %d" % (len(out), len(rows)))
        bad += 1
    for (want, line), got in zip(rows, out):
        n += 1
        key, words = (got.split("\t", 1) + [""])[:2]
        if key != want or (key not in ("", "-") and (not words or "@" in words or "_" in re.sub(r"SAVEMGO_BOT_\d+", "", words))):
            print("%s\n   wanted %s, got %s (%s)" % (line, want, key, words))
            bad += 1
print("check_log_words: %d texts, %d codes, %d lines, %s" % (len(texts), len(codes), n, "%d to look at" % bad if bad else "PASS"))
sys.exit(1 if bad or len(texts) < 40 or len(codes) < 20 else 0)
