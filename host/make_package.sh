#!/bin/bash
# The server package of MPO Host: a folder with install.sh and everything it installs, made from this repository.
#   bash host/make_package.sh --out DIR --public [--label TEXT]     the package of a release: the engine's source (the server builds the
#       game program from it and the owner's disc), the lobby side and the save code compiled (prebuilt/), the scripts, the dolls
#   bash host/make_package.sh --out DIR --owner --custom-maps DIR [...]    the same with the part that loads SaveMGO's custom maps
#       (not in the public repository). It is never published.
#   bash host/make_package.sh --out DIR --test [...]       for tests with stand-ins: install.sh does not look what is missing
# Single parts: --program PATH (mpo-host, or mpo-test with its lib/, instead of the source), --navserve PATH, --cipher FILE (for tests
# without a disc), --weapon-params FILE (the dolls' spare weapon values), --plausible FILE, --nav-stages DIR (meshes made before;
# without: the server makes them), --prebuilt DIR.
# In no package: disc data, generated game code, saves.
# The last steps clean the text files of this machine's folders and working names, and refuse the package when one is left
# (clean_package.py).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
OUT=""; PROG=""; NAVSERVE=""; CIPHER=""; CMAPS=""; PLAUS=""; NAVST=""; LABEL=""; MODE=""; PREBUILT=$REPO/prebuilt
while [ $# -gt 0 ]; do
    case "$1" in
        --out) OUT=$2; shift 2 ;;
        --program) PROG=$2; shift 2 ;;
        --navserve) NAVSERVE=$2; shift 2 ;;
        --cipher) CIPHER=$2; shift 2 ;;
        --custom-maps) CMAPS=$2; shift 2 ;;
        --prebuilt) PREBUILT=$2; shift 2 ;;
        --plausible) PLAUS=$2; shift 2 ;;
        --weapon-params) WPARAMS=$2; shift 2 ;;
        --nav-stages) NAVST=$2; shift 2 ;;            # the stages' meshes (tools/nav output, from the discs: private)
        --owner|--public|--test) MODE=${1#--}; shift ;;
        --label) LABEL=$2; shift 2 ;;                 # e.g. "beta 1": VERSION "build 1.00 beta 1 <hash>"
        *) sed -n '2,20p' "$0"; exit 2 ;;
    esac
done
[ -n "$OUT" ] || { sed -n '2,20p' "$0"; exit 2; }
case "$OUT" in /*) ;; *) OUT=$PWD/$OUT ;; esac          # (files are copied from inside other folders)
[ -n "$MODE" ] || { echo "one of --public, --owner, --test"; exit 2; }
[ "$MODE" != owner ] || [ -f "$CMAPS/savempo/core.cmake" ] || { echo "--owner: --custom-maps DIR (savempo/ and net/) is needed"; exit 2; }
if [ "$MODE" = public ]; then
    for w in "program:$PROG" "navserve:$NAVSERVE" "plausible:$PLAUS" "cipher:$CIPHER" "custom-maps:$CMAPS"; do
        [ -z "${w#*:}" ] || { echo "--public: no --${w%%:*} in a public package"; exit 2; }
    done
    ls "$PREBUILT"/hostnet/proxy.*.so >/dev/null 2>&1 || { echo "--public: no compiled lobby side in $PREBUILT"; exit 2; }
    [ -f "$PREBUILT/custommaps/maps.o" ] || { echo "--public: no custommaps/maps.o in $PREBUILT"; exit 2; }
fi
rm -rf "$OUT"; mkdir -p "$OUT/py/tools" "$OUT/bin"
H=$REPO/host
cp "$H"/install.sh "$H"/README.md "$H"/mpohost.sh "$H"/mpodoll.sh "$H"/mpohost-run "$H"/mpohost-agent "$H"/mpodoll-manager \
   "$H"/mpolog "$H"/mpohostctl "$H"/mgo1.sh "$H"/mpohost@.service "$H"/mpodoll@.service "$H"/mpodoll-manager.service \
   "$H"/server.env.example "$H"/bot.env.example "$H"/doll.env.example "$H"/game.ini.example "$H"/mpo-host-mac "$OUT/"
cp "$H/mpo-dollgate" "$OUT/"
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
# the lobby side and the save code: compiled, one file for each Python version, in the place of their source
if ls "$PREBUILT"/hostnet/*.so >/dev/null 2>&1; then
    for so in "$PREBUILT"/hostnet/*.so "$PREBUILT"/tools/units/*.so; do
        d=${so#"$PREBUILT"/}; cp "$so" "$OUT/py/$d"
        n=${d%%.*}; rm -f "$OUT/py/$n.py"
    done
fi
# build/: the engine's source, the host's own part of it and the script that builds them with the owner's disc
if [ -z "$PROG" ]; then
    mkdir -p "$OUT/build/src"; cp "$REPO/tools/build/build_host.sh" "$REPO/tools/build/overlay_host.sh" "$OUT/build/"
    cp -r "$REPO/src/host" "$OUT/build/src/host"
    (cd "$REPO" && tar -cf - --exclude=__pycache__ --exclude=ext --exclude=games --exclude=work --exclude=src/gen --exclude=src/host engine) | tar -xf - -C "$OUT/build"
    # what loads SaveMGO's custom maps: compiled (prebuilt/custommaps), or the owner's source of it
    if [ -n "$CMAPS" ]; then cp -r "$CMAPS/savempo" "$OUT/build/engine/src/"; cp "$CMAPS"/net/* "$OUT/build/engine/src/net/"
    elif [ -f "$PREBUILT/custommaps/maps.o" ]; then
        S=$OUT/build/engine/src/savempo; mkdir -p "$S"
        cp "$PREBUILT/custommaps/maps.o" "$PREBUILT/custommaps/core.cmake" "$S/"; cp "$PREBUILT/custommaps/maps.h" "$S/savempo.h"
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
echo "$MODE" > "$OUT/KIND"          # public, owner; test: install.sh does not look what is missing
find "$OUT" -name __pycache__ -prune -exec rm -rf {} +     # compiled caches of the copied sources
# nothing of this machine, no working name, no file that never goes out
python3 -B "$H/clean_package.py" clean "$OUT"
if ! python3 -B "$H/clean_package.py" check "$OUT"; then
    [ "$MODE" = test ] || { mv "$OUT" "$OUT.refused"; echo "not a package: see above ($OUT.refused)"; exit 1; }
fi
chmod +x "$OUT"/*.sh "$OUT"/mpo-host-mac "$OUT"/mpohost-run "$OUT"/mpohost-agent "$OUT"/mpodoll-manager "$OUT"/mpolog "$OUT"/mpohostctl
chmod +x "$OUT/mpo-dollgate"
# what the package holds, for install.sh: a package that lost files on its way is refused, not installed in part
(cd "$OUT" && find . -type f ! -path ./VERSION ! -path ./MANIFEST.sha256 -print0 | sort -z | xargs -0 sha256sum) > "$OUT/MANIFEST.sha256"
# the package's own hash, always: every file but VERSION, by path and content. A server keeps this line (PACKAGE), so that any
# other package is seen as another one, also with the same host program or without a label
PH=$(cd "$OUT" && find . -type f ! -path ./VERSION -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-12)
echo "build 1.00 ${LABEL:-source} $PH" > "$OUT/VERSION"
echo "package: $OUT ($(cat "$OUT/VERSION"), $(du -sh "$OUT" | cut -f1))"
