#!/bin/bash
# The server package of MPO Host (the project's notes): a folder with install.sh and everything it installs, made from
# this repository.
#   bash host/make_package.sh --out DIR --owner --mpo-src FOLDER [--nav-stages DIR] [--label TEXT]
#       the complete package, with MPO Host's private part (not in the public repository). It is never published.
#   bash host/make_package.sh --out DIR --public [...]     without the private part: what a release holds. install.sh ends well and says
#       what this server cannot do; over a complete installation it keeps the private part
#   bash host/make_package.sh --out DIR --test [...]       for tests with stand-ins: install.sh does not look
# Without one of the three words a package that lacks a part is refused. Single parts: --program PATH (mpo-host, or mpo-test with
# its lib/), --navserve PATH, --cipher FILE (for tests
# without a disc), --mpo-src (folder or mpo-pc-src-*.tar.xz / .zip),
# --weapon-params FILE (SaveMGO's text/weapon_params.bin, the dolls' spare), --plausible FILE, --units-records FILE, --nav-stages DIR.
# In no package: disc data, generated game code, saves. Nor in the owner's: a built program, plausible.json (it stems from saves).
# The last steps clean the text files of this machine's folders and working names, and refuse the package when one is left
# (clean_package.py).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
OUT=""; PROG=""; NAVSERVE=""; CIPHER=""; MPOSRC=""; PLAUS=""; RECORDS=""; NAVST=""; LABEL=""; MODE=""
while [ $# -gt 0 ]; do
    case "$1" in
        --out) OUT=$2; shift 2 ;;
        --program) PROG=$2; shift 2 ;;
        --navserve) NAVSERVE=$2; shift 2 ;;
        --cipher) CIPHER=$2; shift 2 ;;
        --mpo-src) MPOSRC=$2; shift 2 ;;
        --plausible) PLAUS=$2; shift 2 ;;
        --weapon-params) WPARAMS=$2; shift 2 ;;
        --units-records) RECORDS=$2; shift 2 ;;
        --nav-stages) NAVST=$2; shift 2 ;;            # the stages' meshes (tools/nav output, from the discs: private)
        --owner|--public|--test) MODE=${1#--}; shift ;;
        --label) LABEL=$2; shift 2 ;;                 # e.g. "beta 1": VERSION "build 1.00 beta 1 <hash>"
        *) sed -n '2,20p' "$0"; exit 2 ;;
    esac
done
[ -n "$OUT" ] || { sed -n '2,20p' "$0"; exit 2; }
case "$OUT" in /*) ;; *) OUT=$PWD/$OUT ;; esac          # (files are copied from inside other folders)
if [ "$MODE" = owner ]; then
    for w in "program:$PROG" "navserve:$NAVSERVE" "plausible:$PLAUS" "cipher:$CIPHER"; do
        [ -z "${w#*:}" ] || { echo "--owner: no --${w%%:*} in the owner's package"; exit 2; }
    done
    [ -d "$MPOSRC" ] || { echo "--owner: --mpo-src FOLDER (the source of the host program) is needed"; exit 2; }
    [ ! -e "$MPOSRC/src/gen" ] && [ ! -e "$MPOSRC/src/host" ] || {
        echo "--owner: $MPOSRC is a tree a build has worked in (src/gen: generated game code, src/host: the overlay, laid in again on the server): give the source as it came"; exit 2; }
    RECORDS=${RECORDS:-$REPO/tools/units/records.py}
    NAVST=${NAVST:-${NAV_WORK:-$REPO/../work/nav}/stages}
fi
lack=""
[ -n "$PROG$MPOSRC" ] || lack="$lack, the host program or its source (--program, --mpo-src)"
[ -f "$RECORDS" ] || lack="$lack, the soldier records' code (--units-records)"
[ -d "$NAVST" ] || lack="$lack, the stages' meshes (--nav-stages)"
if [ -n "$lack" ] && { [ "$MODE" = owner ] || [ -z "$MODE" ]; }; then
    echo "this package would lack ${lack#, }: not written (--public: without its private parts; --test: for tests)"; exit 2
fi
rm -rf "$OUT"; mkdir -p "$OUT/py/tools" "$OUT/bin"
H=$REPO/host
cp "$H"/install.sh "$H"/README.md "$H"/mpohost.sh "$H"/mpodoll.sh "$H"/mpohost-run "$H"/mpohost-agent "$H"/mpodoll-manager \
   "$H"/mpolog "$H"/mpohostctl "$H"/mgo1.sh "$H"/mpohost@.service "$H"/mpodoll@.service "$H"/mpodoll-manager.service \
   "$H"/server.env.example "$H"/bot.env.example "$H"/doll.env.example "$H"/game.ini.example "$H"/mpo-host-mac "$OUT/"
[ ! -f "$H/mpo-dollgate" ] || [ "$MODE" = public ] || cp "$H/mpo-dollgate" "$OUT/"
mkdir -p "$OUT/mpohostlib"
cp "$H"/mpohostlib/*.py "$OUT/mpohostlib/"
cp "$REPO/panel/i18n/settings_table.py" "$OUT/mpohostlib/settings_table.py"     # the one settings table (REQUIREMENTS 8)
for pkg in brain harness hostnet; do
    mkdir -p "$OUT/py/$pkg"
    # (brain/scenarios, harness/configs: menu scripts and set-ups of this machine's tests; a server's are written by mpohostlib)
    (cd "$REPO/$pkg" && find . -name '__pycache__' -prune -o -name 'tests' -prune -o -name 'tools' -prune -o -name 'scenarios' -prune -o \
        -name 'configs' -prune -o -name 'build.sh' -prune -o -name 'itemprobe.py' -prune -o \
        \( -name '*.py' -o -name '*.json' -o -name '*.cpp' -o -name '*.sh' \) -print | cpio -pdm --quiet "$OUT/py/$pkg")
done
# a public package holds these files of hostnet/ and no other
if [ "$MODE" = public ]; then
    for f in "$OUT"/py/hostnet/*; do
        case "${f##*/}" in __init__.py|names.py|natstatus.py|peerwatch.py|portcheck.py|roomtext.py|seats.py|webfiles.py) ;; *) rm -rf "$f" ;; esac
    done
fi
# the dolls' stage queries (navserve): the NAV library, Recast / Detour (zlib licence) and navserve.cpp, compiled by
# install.sh with the system's g++ (sources only)
mkdir -p "$OUT/src/nav/recast"
cp "$REPO"/nav/*.cpp "$REPO"/nav/*.h "$OUT/src/nav/"
cp "$REPO"/nav/recast/* "$OUT/src/nav/recast/" 2>/dev/null || true
cp "$REPO/brain/native/navserve.cpp" "$OUT/src/navserve.cpp"
# the brain's address tables of the six discs (the RE part's tools/re/addr, brain/game.py ADDR_DIR): addresses and
# offsets read off the discs' code, no game data
mkdir -p "$OUT/py/tools/re/addr"
cp "$REPO"/tools/re/addr/*.json "$OUT/py/tools/re/addr/"
mkdir -p "$OUT/py/tools/units"
cp "$REPO"/tools/units/*.py "$OUT/py/tools/units/"
# tools/units/records.py is in the private part: only with --units-records
rm -f "$OUT/py/tools/units/records.py"
if [ -n "$RECORDS" ]; then mkdir -p "$OUT/private"; cp "$RECORDS" "$OUT/private/records.py"; chmod 600 "$OUT/private/records.py"; fi
# build/ (build_host.sh and the overlay) only with the host program's source it builds from: without it install.sh could not
# build, and keeps an installed program or waits for one (the project's notes)
if [ -n "$MPOSRC" ] && [ -f "$REPO/tools/build/build_host.sh" ]; then
    mkdir -p "$OUT/build/src"; cp "$REPO/tools/build/build_host.sh" "$REPO/tools/build/overlay_host.sh" "$OUT/build/"      # (the rest there: this project's tests)
    cp -r "$REPO/src/host" "$OUT/build/src/host"                  # the overlay build_host.sh applies (BUILD.md 2)
    find "$OUT/build" -name '__pycache__' -prune -exec rm -rf {} +
fi
if [ -n "$MPOSRC" ]; then
    case "$(basename "$MPOSRC")" in mpo-pc-src-*) ;; *) echo "--mpo-src: an mpo-pc-src-* folder or archive"; exit 2 ;; esac
    PARTS=$REPO/tools/build/source_parts.txt
    if [ -d "$MPOSRC" ] && [ -f "$PARTS" ]; then          # only what the build and the server's tools need
        T=$OUT/build/$(basename "$MPOSRC"); mkdir -p "$T"
        # (a line: a file, a folder with all in it, or <folder>/* for its own files only; # begins a comment)
        (cd "$MPOSRC" && sed 's/ *#.*//; /^ *$/d' "$PARTS" | while read -r f; do
            case "$f" in *'*'*) L=$(find "${f%/*}" -maxdepth 1 -type f -name "${f##*/}" | sort) ;; *) L=$(ls -d "$f" 2>/dev/null || true) ;; esac
            [ -n "$L" ] || { echo "source_parts.txt: no $f in $MPOSRC" >&2; exit 1; }
            echo "$L"
        done > "$OUT/parts.lst" && tar -cf - --exclude=__pycache__ --exclude=src/gen --exclude=src/host -T "$OUT/parts.lst") | (cd "$T" && tar -xf -)
        rm -f "$OUT/parts.lst"
    else
        [ "$MODE" != owner ] || { echo "--owner: no $PARTS"; exit 2; }
        cp -r "$MPOSRC" "$OUT/build/"
    fi
fi
# SaveMGO's online weapon values (its web's public text/weapon_params.bin): the dolls' spare while that web does not answer (hostnet/webfiles.py)
if [ -n "${WPARAMS:-}" ]; then mkdir -p "$OUT/private"; cp "$WPARAMS" "$OUT/private/weapon_params.bin"; chmod 644 "$OUT/private/weapon_params.bin"; fi
if [ -n "$PLAUS" ]; then mkdir -p "$OUT/private"; cp "$PLAUS" "$OUT/private/plausible.json"; chmod 600 "$OUT/private/plausible.json"; fi
if [ -n "$PROG" ]; then
    cp "$PROG" "$OUT/bin/"
    [ -d "$(dirname "$PROG")/lib" ] && [ "$(basename "$PROG")" = mpo-test ] && cp -r "$(dirname "$PROG")/lib" "$OUT/bin/lib"
    # mpo-host's assets stay next to it (the project's notes)
    [ -d "$(dirname "$PROG")/assets" ] && [ "$(basename "$PROG")" = mpo-host ] && cp -r "$(dirname "$PROG")/assets" "$OUT/bin/assets"
fi
echo "build 1.00 ${LABEL:-source}" > "$OUT/VERSION"         # its hash once every file is in (below)
if [ -n "$NAVST" ]; then
    # the stages' meshes the project derived (navmesh, cover, paths, spawns ...) and the custom SaveMGO stages (smgo,
    # the owner's own maps); never a file of a disc: the stock stages' stage.geom and scenerio.gcx come from the
    # owner's disc image at install (install.sh, tools/nav/extract.py --disc), and the previews (*.obj) and the stages
    # not on any MPO / MPO+ disc (the PW variants) are left out
    # the meshes and the program that reads them (nav/, brain/native/navserve.cpp) belong together: since NAV's e6a320a both know the
    # objects a script places (objects.tsv beside each mesh); an older set with a newer program, or the reverse, does not go out
    if grep -q 'objects\.tsv' "$REPO/nav/mpo_geom.cpp"; then knows=1; else knows=0; fi
    odd=$(for d in "$NAVST"/*/*/; do
        [ -f "$d/navmesh.bin" ] || continue
        if [ -f "$d/objects.tsv" ]; then has=1; else has=0; fi
        [ "$has" = "$knows" ] || echo "$(basename "$(dirname "$d")")/$(basename "$d")"
    done | grep -v 'pw$' | head -5 | tr '\n' ' ' || true)
    [ -z "$odd" ] || { echo "the meshes in $NAVST and nav/ do not belong together (objects.tsv: $odd...)"; exit 2; }
    # the rules a mesh was made by have a number (nav/mpo_nav.h kMeshRules, each report.json "mesh_rules"; without one: 1)
    R=$(sed -n 's/.*kMeshRules[^0-9]*\([0-9][0-9]*\).*/\1/p' "$REPO/nav/mpo_nav.h" | head -n 1); R=${R:-1}
    odd=$(python3 -I - "$NAVST" "$R" <<'PYRULES'
import glob, json, os, sys
for d in sorted(glob.glob(sys.argv[1] + "/*/*/")):
    if d.endswith("pw/") or not os.path.isfile(d + "navmesh.bin"):
        continue
    try:
        n = json.load(open(d + "report.json")).get("mesh_rules", 1)
    except (OSError, ValueError):
        n = 1
    if str(n) != sys.argv[2]:
        print("%s: %s" % ("/".join(d.split("/")[-3:-1]), n))
PYRULES
)
    [ -z "$odd" ] || { echo "the tool makes meshes by rules $R, these in $NAVST were made by others: $(echo "$odd" | head -n 6 | tr '\n' ' ')($(echo "$odd" | wc -l) in all)"; exit 2; }
    # (sky.tsv, paths.tsv, report.json, *.obj: 115 MB that only the project's own checks and pictures read)
    mkdir -p "$OUT/private/nav/stages"; (cd "$NAVST" && tar -cf - --exclude='*.obj' --exclude=sky.tsv --exclude=paths.tsv --exclude=report.json .) | tar -xf - -C "$OUT/private/nav/stages"
    ST=$OUT/private/nav/stages
    echo "$R" > "$ST/mesh_rules"
    # which mesh belongs to which version of a custom map: the checksum of the map's file, no game data (stages.py, brain/nav.py)
    python3 -B "$REPO/brain/meshlist.py" "$ST" >/dev/null || { echo "the list of the meshes (meshes.tsv) could not be written"; exit 2; }
    # a custom stage's file equal to a disc's file (a custom map that kept a stock stage's geometry or script) is left
    # out too: from_disc.tsv (custom path, set, stock path, sha256) lets install.sh copy it from the disc's stages
    (cd "$ST" && for set in */; do
        [ "$set" = smgo/ ] && continue
        find "$set" -path "*pw/*" -prune -o -type f \( -name stage.geom -o -name 'scenerio.gcx*' \) -print0 | xargs -0 -r sha256sum
    done) > "$OUT/stock.sha"
    : > "$ST/from_disc.tsv"
    if [ -d "$ST/smgo" ]; then
        (cd "$ST" && find smgo -type f \( -name stage.geom -o -name 'scenerio.gcx*' \) -print0 | xargs -0 -r sha256sum) |
        while read -r sum f; do
            src=$(grep -m 1 "^$sum " "$OUT/stock.sha" | cut -c67- || true)
            [ -n "$src" ] || continue
            printf '%s\t%s\t%s\t%s\n' "$f" "${src%%/*}" "${src#*/}" "$sum" >> "$ST/from_disc.tsv"
            rm -f "$ST/$f"
            [ "$(basename "$f")" = stage.geom ] && rm -f "$ST/$(dirname "$f")/objects.tsv"      # made from it again at install
        done
    fi
    rm -f "$OUT/stock.sha"
    for set in "$ST"/*/; do
        find "$set" -name '*.obj' -delete
        [ "$(basename "$set")" = smgo ] && continue
        find "$set" \( -name stage.geom -o -name 'scenerio.gcx*' -o -name objects.tsv \) -delete      # objects.tsv: faces of the disc's models
        for d in "$set"*pw; do [ -d "$d" ] && rm -rf "$d"; done
    done
fi
# the stage tools install.sh runs on the owner's disc image (the stock stages' files)
mkdir -p "$OUT/py/tools/nav"; cp "$REPO"/tools/nav/extract.py "$REPO"/tools/nav/objects.py "$REPO"/tools/nav/spawns.py "$REPO"/tools/nav/navlib.py "$REPO"/tools/nav/iso9660.py "$OUT/py/tools/nav/"
if [ -n "$NAVSERVE" ]; then
    if grep -q 'objects\.tsv' "$REPO/nav/mpo_geom.cpp" && ! grep -qa 'objects\.tsv' "$NAVSERVE"; then
        echo "$NAVSERVE is older than nav/ (it does not read objects.tsv): build it again"; exit 2
    fi
    cp "$NAVSERVE" "$OUT/bin/navserve"
fi
if [ -n "$CIPHER" ]; then mkdir -p "$OUT/private"; cp "$CIPHER" "$OUT/private/mpo_cipher_table.inc"; chmod 600 "$OUT/private/mpo_cipher_table.inc"
    MPO_CIPHER_TABLE=$CIPHER python3 -B -c 'import sys; sys.path.insert(0, sys.argv[1]); from hostnet import wire; wire.write_keys(sys.argv[2])' \
        "$REPO" "$OUT/private/mpo_lobby_keys"
fi
echo "${MODE:-full}" > "$OUT/KIND"          # what install.sh does when a part is missing on the server: owner, full: an error; public: told; test: nothing
find "$OUT" -name __pycache__ -prune -exec rm -rf {} +     # compiled caches of the copied sources
# nothing of this machine, no working name, no file that never goes out
python3 -B "$H/clean_package.py" clean "$OUT"
if ! python3 -B "$H/clean_package.py" check "$OUT"; then
    [ "$MODE" = test ] || { mv "$OUT" "$OUT.refused"; echo "not a package: see above ($OUT.refused)"; exit 1; }
fi
chmod +x "$OUT"/*.sh "$OUT"/mpo-host-mac "$OUT"/mpohost-run "$OUT"/mpohost-agent "$OUT"/mpodoll-manager "$OUT"/mpolog "$OUT"/mpohostctl
[ ! -f "$OUT/mpo-dollgate" ] || chmod +x "$OUT/mpo-dollgate"
# what the package holds, for install.sh: a package that lost files on its way is refused, not installed in part
(cd "$OUT" && find . -type f ! -path ./VERSION ! -path ./MANIFEST.sha256 -print0 | sort -z | xargs -0 sha256sum) > "$OUT/MANIFEST.sha256"
# the package's own hash, always: every file but VERSION, by path and content. A server keeps this line (PACKAGE), so that any
# other package is seen as another one, also with the same host program or without a label
PH=$(cd "$OUT" && find . -type f ! -path ./VERSION -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-12)
echo "build 1.00 ${LABEL:-source} $PH" > "$OUT/VERSION"
echo "package: $OUT ($(cat "$OUT/VERSION"), $(du -sh "$OUT" | cut -f1))"
