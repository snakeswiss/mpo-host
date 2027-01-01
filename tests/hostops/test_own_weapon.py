#!/usr/bin/env python3
"""The host's save: a soldier who must carry a weapon of his own keeps it (without it the game stops for good in the base
menu), and one who has lost it gets it back. Needs PPSSPP_SRC and SAVE, an MPO+ save folder with such a soldier."""
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools", "units"))
import records as R  # noqa: E402
import savecodec  # noqa: E402
import writer as W  # noqa: E402

codec, cv, _ = savecodec.load(None, os.environ["PPSSPP_SRC"])
src, tmp = os.environ["SAVE"], tempfile.mkdtemp()
region = W.PLUS_REGIONS[codec.Save(src).disc]


def those(p):
    return [r for r in (cv.rec_off(i) for i in range(cv.REC_COUNT) if cv.record_state(p, i) == "used")
            if R.own_weapon(p[r:r + 0xE4], region) is not None]


def host_save(take, name):
    s = codec.Save(src)
    for r in those(s.plain) if take else ():
        rec = bytearray(s.plain[r:r + 0xE4])
        struct.pack_into("<4H", rec, 0x4C, 0x0E, 0x29, 0, 0)
        R.set_hash(rec)
        s.plain[r:r + 0xE4] = rec
    cv._second_copy_from_first(s.plain)
    codec.fix_integrity(s.plain)
    d, out = (os.path.join(tmp, name + k, s.disc + "001") for k in ("", "_host"))
    W._write(codec, s, d)
    W.make_template(d, out, "BOT HOST", None, os.environ["PPSSPP_SRC"])
    q = codec.Save(out).plain
    return len(those(q)), [why for why in (R.check_plus(q[r:r + 0xE4], region) for r in those(q)) if why]


for take, name in ((False, "kept"), (True, "given back")):
    n, bad = host_save(take, "t%d" % take)
    print("%s: %d soldiers, refused by the game: %s" % (name, n, bad or "none"))
    if bad or not n:
        sys.exit(1)
