#!/usr/bin/env python3
"""The guides that come with the program (panel/guide/README.txt; French: panel/i18n/guide_fr.txt) against its texts: every name written in capitals in them must be a text of the program, or part of one, or made of the words below; both guides
have the same parts.   check_guide.py <the generated i18n_table.inc>"""
import os
import re
import sys

GUIDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "panel", "guide")
# not the program's: names of things
OTHER = set("PSP PPSSPP SAVEDATA PARAM SFO MPO MGO SAVEMGO SAVEMPO GB GO EUR USD CX CPX ARM VPS UDP TCP SSH PC EU US JP VR AMD CPU ULUS "
            "BOT CREATE ACCOUNT GAME INFRASTRUCTURE LANGUAGE STEP ÉTAPE METAL GEAR SOLID PORTABLE OPS PLUS DE A À Z FROM TO".split())
CAP = "A-ZÀ-Þ"


def main():
    texts = ([], [])
    for m in re.finditer(r'^\s*\{"[^"]+", (.*)\},?\s*$', open(sys.argv[1], encoding="utf-8").read(), re.M):
        cols = re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1))
        for i in (0, 1):
            texts[i].append(cols[i].replace('\\"', '"').upper())
    # (the maps' names stand in rules.cpp, the same in every language)
    for t in texts:
        t += re.findall(r'"([A-Z][A-Z0-9 ()]+)", \d', open(os.path.join(GUIDE, "..", "src", "rules.cpp"), encoding="utf-8").read())
    bad, parts, seen = 0, [], 0
    for i, name in enumerate(("README.txt", "../i18n/guide_fr.txt")):
        t = open(os.path.join(GUIDE, name), encoding="utf-8").read()
        heads = re.findall(r"(?m)^(\d+)\. (.+)\n-{5,}$", t)
        parts.append([n for n, _ in heads])
        lines = [x for x in t.splitlines()[3:] if x.split(". ", 1)[-1] not in {h for _, h in heads}]
        # columns apart; a name may go on after the end of a line, or another one start there
        flat = re.sub(r"\s*\n\s*(?=[%s]{2})" % CAP, " / ", re.sub(r"(?<=\S) {2,}", " | ", "\n".join(lines)))
        word = r"(?:[%s0-9]+'?)+(?![a-zß-ÿ-])" % CAP
        for m in re.finditer(r"(?<![\w-])%s(?:(?:,? | : |: | / |')%s)*" % (word, word), flat):
            label = m.group(0)
            if not re.search("[%s]{2}" % CAP, label):
                continue
            seen += 1
            whole = label.replace(" / ", " ")
            for p in [whole] if any(whole in x for x in texts[i]) else re.split(r" ?[,:/] ", label):
                rest = [w for w in re.findall("[%s]+" % CAP, p) if len(w) > 1 and w not in OTHER]
                if rest and not any(p in x for x in texts[i]):
                    print("%s: not a text of the program: %s" % (name, p))
                    bad += 1
    if parts[0] != parts[1]:
        print("the guides have different parts: %s, %s" % tuple(parts))
        bad += 1
    print("check_guide: %d parts, %d names, %s" % (len(parts[0]), seen, "PASS" if not bad else "%d to look at" % bad))
    return 1 if bad or not seen else 0


if __name__ == "__main__":
    sys.exit(main())
