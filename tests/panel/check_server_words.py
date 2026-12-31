#!/usr/bin/env python3
"""Whatever the server side says has words in the program, so that no owner reads a bare code:
  - every type of event it puts in the Game Report (host/, harness/, and those the agent makes of the lobby proxy's),
    against App::EventText (panel/src/pages_logs.cpp);
  - install.sh's marks (msg <key>), build_host.sh's steps, the agent's reasons and warnings (@st_.., @w_..), against the
    program's texts.
  check_server_words.py <the generated i18n_table.inc>"""
import glob
import os
import re
import sys

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
# made of a word and a code, put into words by the program's own code: the doll editor's (dollprofile.cpp), st_port_*
PARTS = {"w_doll_", "w_doll_unit_out", "st_port", "st_port_"}


def read(p):
    return open(os.path.join(REPO, p), encoding="utf-8").read()


texts = set(re.findall(r'^\s*\{"([^"]+)",', open(sys.argv[1], encoding="utf-8").read(), re.M))
py = ["host/mpohost-agent", "host/mpohost-run", "host/mpodoll-manager"] + \
    [os.path.relpath(f, REPO) for f in glob.glob(os.path.join(REPO, "host/mpohostlib/*.py")) + glob.glob(os.path.join(REPO, "harness/*.py"))]
bad = 0

known = set(re.findall(r'type == "([a-z_]+)"', read("panel/src/pages_logs.cpp")))
events = {}
for p in py:
    for m in re.finditer(r'\b(?:note_admin|event|bot_event)\(\s*(?:\w+\.)?\w+(?:\[[^\]]*\])?,\s*"([a-z_]+)"', read(p)):
        events.setdefault(m.group(1), p)
m = re.search(r"PROXY_EVENTS = \{(.*?)\}", read("host/mpohost-agent"), re.S)
for v in re.findall(r': "([a-z_]+)"', m.group(1)) if m else []:
    events.setdefault(v, "the lobby proxy's")
for t in sorted(events):
    if t not in known:
        print("no words for the event %s (%s)" % (t, events[t]))
        bad += 1

keys = {}
for k in re.findall(r"\bmsg ((?:i[a-z]|mgo1)_[a-z_0-9]+)", read("host/install.sh")):
    keys.setdefault(k, "install.sh")
for k in re.findall(r"MISS\+=\(([a-z]+)\)", read("host/install.sh")):     # what @ie_parts names
    keys.setdefault("part_" + k, "install.sh")
    if k != "disc":
        keys.setdefault("lack_" + k, "install.sh")                                  # and what @iw_parts says of it
BUILD = "tools/build/build_host.sh"           # (private part)
for k in re.findall(r"(?m)^\s*step ([a-z]+)", read(BUILD) if os.path.isfile(os.path.join(REPO, BUILD)) else ""):
    if k != "done":
        keys.setdefault("mb_" + k, "build_host.sh")
for p in py + ["host/mpohost.sh", "host/mpodoll.sh"]:
    for k in re.findall(r"@((?:st|w)_[a-z_0-9]+)", read(p)) + re.findall(r"""\bwhy\(["'](st_[a-z_0-9]+)["']""", read(p)):
        keys.setdefault(k, p)
for k in sorted(keys):
    if k not in texts and k not in PARTS:
        print("no words for %s (%s)" % (k, keys[k]))
        bad += 1

print("check_server_words: %d events, %d messages, %s" % (len(events), len(keys), "%d without words" % bad if bad else "PASS"))
sys.exit(1 if bad or len(events) < 15 or len(keys) < 30 else 0)
