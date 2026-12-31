#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Makes src/doll_catalogue.inc, the doll editor's built-in catalogues, from tools/units/mpounit.py catalog (needs the
private tools/units/records.py, so it is run by hand when the catalogue changes, not by the build).
    python3 panel/doll_catalogue.py [folder of mpounit.py]"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
UNITS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "tools", "units")
HEAD = "// The doll editor's catalogues for a program without a server (the project's notes, REQUIREMENTS A22): the output of\n// `tools/units/mpounit.py catalog --game mpo` and `--game mpoplus` (no region: only the characters that are the same on the\n// three discs of the game, so a doll made without a server is safe in any room): ids, classes, limits, the names of\n// characters, weapons and items and the validator's English texts; nothing of records.py or of the private plausibility\n// table. kTypes: the characters of each region's own disc (`--region`), with what players on the other regions' discs\n// see for them. A server's `unit-catalog` replaces it when the agent has it. Made by panel/doll_catalogue.py."
out = [HEAD]
for game, var in (("mpo", "kCatalogueMpo"), ("mpoplus", "kCataloguePlus")):
    r = subprocess.run([sys.executable, os.path.join(UNITS, "mpounit.py"), "catalog", "--game", game], capture_output=True, text=True, check=True)
    j = json.loads(r.stdout)
    j.pop("characters_ok", None)            # only a server can say it (it reads their values from its disc)
    s = json.dumps(j, separators=(",", ":"), ensure_ascii=True)
    assert ')~"' not in s
    out.append("static const char* const %s =\n    %s;" % (var, "\n    ".join('R"~(%s)~"' % s[i:i + 12000] for i in range(0, len(s), 12000))))
out.append("struct RegionTypes { const char* game; const char* region; const char* types; const char* characters; };\nstatic const RegionTypes kTypes[] = {")
for game in ("mpo", "mpoplus"):
    for region in ("US", "EU", "JP"):
        r = subprocess.run([sys.executable, os.path.join(UNITS, "mpounit.py"), "catalog", "--game", game, "--region", region],
                           capture_output=True, text=True, check=True)
        two = []
        for k in ("types", "characters"):
            s = json.dumps(json.loads(r.stdout).get(k, []), separators=(",", ":"), ensure_ascii=True)
            assert ')~"' not in s
            two.append("\n    ".join('R"~(%s)~"' % s[i:i + 12000] for i in range(0, len(s), 12000)))
        out.append('    {"%s", "%s",\n    %s},' % (game, region, ",\n    ".join(two)))
out.append("};")
with open(os.path.join(HERE, "src", "doll_catalogue.inc"), "w") as f:
    f.write("\n".join(out) + "\n")
print("doll_catalogue.inc:", sum(map(len, out)), "characters")
