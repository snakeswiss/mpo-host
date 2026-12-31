#!/usr/bin/env python3
"""SERVER's MAPS FROM A FOLDER, without a window or a server: the program packs a folder of invented maps (--pack-maps) and the server's own
agent takes the pack (maps-add, the project's notes). A memory stick with maps deep in it, a pack with stage/<map>.zip, a .zip as it is, a
folder without a map, an owner's other files that must stay at home.
  maps_test.py THE_PROGRAM"""
import base64
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PROG = os.path.abspath(sys.argv[1])
TMP = tempfile.mkdtemp(prefix="mpo_mapstest.")
N = [0, 0]


def check(what, ok, more=""):
    N[0] += 1
    N[1] += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", what, "" if ok else "  " + str(more)[:600]))


def a_map(m, without=()):
    f = {"data.cnf": b"n24.rlc\n@cache.dar\n@cache.qar\n@n24.geom\n.\nscenerio.gcx\nminifont.fcx\n", "n24.geom": b"GEOM" + m.encode(), "cache.dar": b"DAR", "cache.qar": b"QAR"}
    for r in ("us", "eu", "jp"):
        f.update({"scenerio.gcx_" + r: b"GCX", "minifont.fcx_" + r: b"FCX", "n24.rlc_" + r: b"RLC"})
    return {k: v for k, v in f.items() if k not in without}


def put(top, files):
    os.makedirs(top, exist_ok=True)
    for n, b in files.items():
        with open(os.path.join(top, n), "wb") as f:
            f.write(b)


def zipped(top, files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            z.writestr(top + n, d)
    return b.getvalue()


def pack(path):
    out = os.path.join(TMP, "pack.zip")
    if os.path.exists(out):
        os.unlink(out)
    r = subprocess.run([PROG, "--pack-maps", path, out], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, HOME=TMP), timeout=120)
    return r.returncode, r.stdout.decode("utf-8", "replace"), open(out, "rb").read() if os.path.exists(out) else b""


def agent(blob, root):
    r = subprocess.run([sys.executable, "-B", os.path.join(REPO, "host", "mpohost-agent"), "maps-add"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
                       input=json.dumps({"archive": base64.b64encode(blob).decode()}).encode(), env=dict(os.environ, MPOHOST_ROOT=root))
    try:
        return json.loads(r.stdout.decode())
    except ValueError:
        return {"out": r.stdout.decode()[-300:], "err": r.stderr.decode()[-300:]}


stick = os.path.join(TMP, "stick")
put(os.path.join(stick, "PSP", "SAVEDATA", "ULUS10290001"), {"PARAM.SFO": b"MY SAVE"})
put(os.path.join(stick, "PSP", "GAME", "savempo", "files", "stage", "n16"), a_map("n16"))
put(os.path.join(stick, "PSP", "GAME", "savempo", "files", "stage", "n003a"), a_map("n003a"))
put(os.path.join(stick, "PSP", "GAME", "savempo", "files", "stage", "n12"), a_map("n12"))           # (a map of the disc: not a custom one)
put(os.path.join(stick, "photos", "n17"), {"holiday.jpg": b"MY PHOTO"})                                 # (its name alone makes no map)
rc, out, b = pack(stick)
names = sorted(zipfile.ZipFile(io.BytesIO(b)).namelist()) if b else []
check("a memory stick: packed", rc == 0 and b, (rc, out))
check("the two custom maps' files, nothing else", {n.split("/")[0] for n in names} == {"n16", "n003a"} and len(names) == 2 * len(a_map("n16")), names)
r = agent(b, os.path.join(TMP, "r1"))
check("the server's agent takes both", r.get("ok") and sorted(r["added"]) == ["n003a", "n16"] and not r["incomplete"], r)

put(os.path.join(TMP, "final", "stage"), {"n11.zip": zipped("n11/", a_map("n11")), "s01a.zip": zipped("s01a/", a_map("s01a", ("n24.geom", "cache.dar"))), "notes.zip": b"other"})
put(os.path.join(TMP, "final", "stage", "n15"), a_map("n15"))
put(os.path.join(TMP, "final", "stage", "n17"), a_map("n17", ("cache.dar",)))
rc, out, b = pack(os.path.join(TMP, "final"))
names = sorted(zipfile.ZipFile(io.BytesIO(b)).namelist()) if b else []
check("a pack with stage/<map>.zip: packed as such", rc == 0 and "stage/n11.zip" in names and "stage/s01a.zip" in names and not any("notes" in n for n in names), (rc, out, names))
r = agent(b, os.path.join(TMP, "r2"))
check("the whole ones are taken", r.get("ok") and r["added"] == ["n11", "n15"], r)
check("a map with a file missing is named, not taken", r.get("ok") and "n17" in r["incomplete"], r)

z = os.path.join(TMP, "mine.zip")
with open(z, "wb") as f:
    f.write(zipped("n16/", a_map("n16")))
rc, out, b = pack(z)
check("a .zip goes as it is", rc == 0 and b == open(z, "rb").read(), (rc, out))
put(os.path.join(TMP, "photos"), {"a.jpg": b"x"})
rc, out, b = pack(os.path.join(TMP, "photos"))
check("a folder without a map: refused in words, nothing packed", rc != 0 and not b and "data.cnf" in out, (rc, out))
rc, out, b = pack(os.path.join(TMP, "nowhere"))
check("no such folder: refused", rc != 0 and not b and "nowhere" in out, (rc, out))

shutil.rmtree(TMP, ignore_errors=True)
print("maps_test: %d checks, %d failed" % tuple(N))
sys.exit(N[1] > 0)
