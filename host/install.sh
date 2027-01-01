#!/bin/bash
# Installs or updates MPO Host's server side on an x86-64 Debian / Ubuntu server, as root, from this package folder
# (host/make_package.sh made it; the project's notes):
#   /opt/mpohost        the scripts, mpohostlib/, py/ (brain, harness, hostnet, tools/units), bin/ (the host program),
#                       VERSION ("build 1.00 <12 hex digits of the host program's SHA-256>")
#   /etc/mpohost        server.env, bot<N>.env (root only), bot<N>.game, bot<N>.dolls.json, the lists
#   /var/lib/mpohost    discs/ (your disc images), saves/, nav/, the hosts' and dolls' folders
#   /var/log/mpohost    the daily logs and problem reports
#   systemd             mpohost@.service, mpodoll@.service, mpodoll-manager.service, their slices
# Python 3 from the system, its standard library and cryptography (the owner's save). The host program: bin/mpo-host (or the test build bin/mpo-test with
# its lib/) from the package, else built here from your own disc by build/build_host.sh (the build part's,
# the project's notes) when the package has it. Settings, accounts and lists stay on an update; running hosts restart with
# the new version. MPOHOST_ROOT=<folder>: everything under that folder instead (tests; no user, no firewall).
#   bash install.sh [--disc <image.iso>]... [--save <a save folder <DISC>NNN, a memory stick, or its .zip / .tar.gz>]... [--stop-mgo1]
# --stop-mgo1: MGO1 Host's services on this server are stopped first, for good; nothing of it is deleted (mgo1.sh brings them back)
set -euo pipefail
export LC_ALL=C                 # every answer read below is in English, whatever the server speaks
SRC=$(cd "$(dirname "$0")" && pwd)
ROOT=${MPOHOST_ROOT:-}
OPT=$ROOT/opt/mpohost; ETC=$ROOT/etc/mpohost; VAR=$ROOT/var/lib/mpohost; LOG=$ROOT/var/log/mpohost
UNITS=${MPOHOST_SYSTEMD_DIR:-$ROOT/etc/systemd/system}; BIN=$ROOT/usr/local/bin
SYSTEMCTL=${MPOHOST_SYSTEMCTL:-systemctl}
msg() {   # key, English text, arguments: MPO Host asks for "@key|argument" lines (MPOHOST_MARKS=1), a shell for the text
    local k=$1 t=$2; shift 2
    if [ "${MPOHOST_MARKS:-0}" = 1 ]; then local IFS='|'; echo "@$k${*:+|$*}"; else echo "$t"; fi
}
APTLOG=${TMPDIR:-/tmp}/mpohost-install-apt.log
apt_do() {   # apt-get, waiting up to 10 minutes for another apt: a server just rented runs its own updates first
    local i r
    for i in $(seq 1 60); do
        r=0; DEBIAN_FRONTEND=noninteractive apt-get -q -o DPkg::Lock::Timeout=600 "$@" >"$APTLOG.now" 2>&1 || r=$?
        cat "$APTLOG.now" >>"$APTLOG"
        if [ "$r" = 0 ]; then rm -f "$APTLOG.now"; return 0; fi
        grep -qE "Could not get lock|Unable to lock|Unable to acquire" "$APTLOG.now" || return "$r"
        [ "$i" = 1 ] && msg is_apt_wait "   the server is installing its own updates: waiting for it"
        sleep 10
    done
    return 1
}
DISCS=()
SAVES=()
STOP_MGO1=0
while [ $# -gt 0 ]; do
    case "$1" in
        --disc) DISCS+=("$2"); shift 2 ;;
        --save) SAVES+=("$2"); shift 2 ;;
        --stop-mgo1) STOP_MGO1=1; shift ;;
        *) msg ie_usage "install.sh [--disc <image.iso>]... [--save <save folder or archive>]... [--stop-mgo1]"; exit 2 ;;
    esac
done
if [ -z "$ROOT" ]; then
    [ "$(id -u)" = 0 ] || { msg ie_root "install: run it as root"; exit 1; }
    [ "$(uname -m)" = x86_64 ] || { msg ie_arch "install: this server is $(uname -m); MPO Host needs x86_64" "$(uname -m)"; exit 1; }
    # the system the game program was built and played on, and two the server side was installed and restarted on: there the install goes on,
    # with a warning (README.md: what is tested where). Any other is refused before anything is changed; MPOHOST_ANY_OS=1 tries it all the same
    OSID=$(. /etc/os-release 2>/dev/null; echo "${ID:-}:${VERSION_ID:-}"); OSNAME=$(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-an unknown system}")
    case "$OSID" in
        ubuntu:24.04) ;;
        ubuntu:22.04|debian:12) msg il_os_new "install: warning: this server runs $OSNAME; the game program was only tested on Ubuntu 24.04; going on" "$OSNAME" ;;
        *) [ "${MPOHOST_ANY_OS:-0}" = 1 ] || {
               msg ie_os "install: this server runs $OSNAME; MPO Host needs Ubuntu 24.04 (Ubuntu 22.04 and Debian 12 work too, less tested). Nothing was changed. Rent or reinstall the server with Ubuntu 24.04" "$OSNAME"; exit 1; }
           msg il_os_new "install: warning: this server runs $OSNAME, on which nothing was tested; going on (MPOHOST_ANY_OS=1)" "$OSNAME" ;;
    esac
fi
if [ -f "$SRC/MANIFEST.sha256" ]; then
    # the package whole and unchanged (make_package.sh lists its files)
    BAD=$( (cd "$SRC" && sha256sum -c --quiet MANIFEST.sha256 2>/dev/null) | sed -n 's/: FAILED.*$//p' || true)
    if [ -n "$BAD" ]; then
        N=$(echo "$BAD" | wc -l); F=$(echo "$BAD" | head -n 1 | sed 's|^\./||')
        msg ie_files "install: the package is not whole: $N files are missing or changed (the first: $F); send it again" "$N" "$F"; exit 1
    fi
fi
# MGO1 Host on the same server (mgo1.sh): stopped before the build when the owner wants it, else said: both together are too much for a small
# server, and an MPO host whose UDP port one of its hosts holds cannot start
if [ -f "$SRC/mgo1.sh" ]; then
    IFS='|' read -r _ MGO1 M_HOSTS M_DOLLS M_BOOT M_PORTS M_MB M_VER < <(MPOHOST_MARKS=1 bash "$SRC/mgo1.sh" look) || true
    if [ "${MGO1:-none}" = on ] && [ "$STOP_MGO1" = 1 ]; then
        bash "$SRC/mgo1.sh" stop || exit 1
    elif [ "${MGO1:-none}" = on ]; then
        msg iw_mgo1 "install: warning: MGO1 Host is on this server, too ($M_HOSTS hosts and $M_DOLLS dolls run, UDP ${M_PORTS:-none}): a small server cannot run both, and two hosts cannot share a UDP port. Its services are stopped, and nothing of it deleted, by: bash $OPT/mgo1.sh stop" "$M_HOSTS" "$M_DOLLS" "$M_PORTS"
    fi
fi
if ! python3 -c 'import cryptography' >/dev/null 2>&1; then
    # python3, and its cryptography package: the owner's save is ciphered (the project's save code reads it with AES)
    command -v apt-get >/dev/null 2>&1 || {
        msg ie_apt "install: python3 and its cryptography package are needed, and this system has no apt-get: install both with its own package manager, then run this again"; exit 1; }
    msg is_python "== python3 (apt-get)"
    { apt_do update && apt_do install -y --no-install-recommends python3 python3-cryptography; } \
        || { msg ie_apt "install: apt-get could not install python3 and python3-cryptography ($APTLOG)"; exit 1; }
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || { msg ie_python "install: python 3.8 or newer is needed"; exit 1; }

msg is_files "== the user and the folders"
if [ -z "$ROOT" ]; then
    id mpohost >/dev/null 2>&1 || useradd --system --home-dir /var/lib/mpohost --create-home --shell /usr/sbin/nologin mpohost
fi
install -d -m 0755 "$OPT" "$OPT/bin" "$BIN" "$UNITS"
install -d -m 0755 "$ETC"
install -d -m 0755 "$VAR" "$VAR/discs" "$VAR/saves" "$VAR/nav" "$VAR/nav/made" "$VAR/maps"      # maps: SaveMGO's own maps as fetched, nav/made: their meshes made here
install -d -m 0750 "$LOG"

# the host program: the package's, else built here from the owner's disc
PROG=""
for p in mpo-host mpo-test; do [ -f "$SRC/bin/$p" ] && { PROG=$p; break; }; done
for d in "${DISCS[@]+"${DISCS[@]}"}"; do
    [ -f "$d" ] || { msg ie_disc "install: no disc image $d" "$d"; exit 1; }
    id=$(basename "$d" .iso | tr a-z A-Z)
    msg is_disc "== disc $id" "$id"
    [ "$d" -ef "$VAR/discs/$id.iso" ] && continue
    rm -f "$VAR/discs/$id.iso.new"
    # the program's own upload folder: the same file under a second name (a disc is 1.2 GB); any other file of the owner is copied
    case "$d" in */mpohost-install/discs/*) ln "$d" "$VAR/discs/$id.iso.new" 2>/dev/null || cp "$d" "$VAR/discs/$id.iso.new" ;; *) cp "$d" "$VAR/discs/$id.iso.new" ;; esac
    mv -f "$VAR/discs/$id.iso.new" "$VAR/discs/$id.iso"
done
# the program is built here, from a package carrying build_host.sh and the engine's source (build/engine); without both, a program
# already installed is kept, else the hosts wait for one (iw_program)
CAN_BUILD=0
if [ -f "$SRC/build/build_host.sh" ] && [ -f "$SRC/build/engine/SOURCE-MANIFEST.txt" ]; then CAN_BUILD=1; fi
[ "${MPOHOST_BUILD:-1}" = 0 ] && CAN_BUILD=0      # tests only: the program comes from elsewhere
if [ -z "$PROG" ] && [ "$CAN_BUILD" = 1 ]; then
    DISC=$(ls "$VAR"/discs/*.iso 2>/dev/null | head -n 1 || true)
fi
if [ -z "$PROG" ] && [ "$CAN_BUILD" = 1 ] && [ -z "${DISC:-}" ]; then
    msg iw_build_later "install: no disc image yet: the host program is built at the next install.sh --disc <image.iso>"
elif [ -z "$PROG" ] && [ "$CAN_BUILD" = 1 ]; then
    # build/build_host.sh (BUILD's, the project's notes): every disc image of the owner, the engine's source and the overlay
    # carried in build/; its @mh_ marks go to the program, its whole log to <work>/logs/build_host.log
    msg is_build "== building the host program from your discs (the project's notes; log: $OPT/build/logs/build_host.log)"
    BD=(); for d in "$VAR"/discs/*.iso; do BD+=(--disc "$d"); done
    set +e
    bash "$SRC/build/build_host.sh" "${BD[@]}" --work "$OPT/build" --out "$OPT/bin" 2>>"$LOG/build.log" \
        | while IFS= read -r line; do
              case "$line" in @mh_*) [ "${MPOHOST_MARKS:-0}" = 1 ] && echo "$line" ;; esac
              echo "$line" >> "$LOG/build.log"
          done
    BRC=${PIPESTATUS[0]}
    set -e
    [ "$BRC" = 0 ] || { msg ie_build "install: the build failed ($BRC): $(tail -n 1 "$LOG/build.log")" "$(tail -n 1 "$LOG/build.log" | tr '|' ' ')"; exit 1; }
    for p in mpo-host mpo-test; do [ -f "$OPT/bin/$p" ] && { PROG=$p; break; }; done
elif [ -n "$PROG" ]; then
    install -m 0755 "$SRC/bin/$PROG" "$OPT/bin/$PROG.new" && mv -f "$OPT/bin/$PROG.new" "$OPT/bin/$PROG"
    for d in lib assets; do          # mpo-test's lib/, mpo-host's assets/: next to the program (the project's notes)
        if [ -d "$SRC/bin/$d" ]; then rm -rf "$OPT/bin/$d.new"; cp -r "$SRC/bin/$d" "$OPT/bin/$d.new"; rm -rf "$OPT/bin/$d"; mv "$OPT/bin/$d.new" "$OPT/bin/$d"; fi
    done
fi
# the dolls' stage queries. The program and the stages' meshes belong together (an older navserve reads newer meshes without the doors
# and trucks a script places): built again whenever its sources changed; when that fails, the old pair stays, program and meshes
NAVSUM=$(cd "$SRC/src" 2>/dev/null && find . -type f | LC_ALL=C sort | xargs -r sha256sum | sha256sum | cut -c1-16 || true)
NAV_KEEP=0
nav_build() {   # navserve (unless $1 is "tool") and mpo_navtool, which makes the mesh of a map the package has none for (mpohostlib/stages.py)
    local N=$SRC/src/nav O; O=$(mktemp -d)
    ls "$N"/*.cpp "$N"/recast/*.cpp "$SRC/src/navserve.cpp" | nice -n 15 xargs -P "$(nproc)" -I{} sh -c \
        'g++ -std=c++17 -O2 -I"$1" -c "$2" -o "$3/$(basename "$2" .cpp).o"' x "$N" {} "$O" >>"$LOG/build.log" 2>&1 || { rm -rf "$O"; return 1; }
    mv "$O/navserve.o" "$O/navserve.main"; mv "$O/mpo_navtool.o" "$O/tool.main"
    g++ -o "$OPT/bin/mpo_navtool.new" "$O"/*.o -x none "$O/tool.main" >>"$LOG/build.log" 2>&1 && mv -f "$OPT/bin/mpo_navtool.new" "$OPT/bin/mpo_navtool" || { rm -rf "$O"; return 1; }
    [ "${1:-}" = tool ] || { g++ -o "$OPT/bin/navserve.new" "$O"/*.o -x none "$O/navserve.main" >>"$LOG/build.log" 2>&1 && mv -f "$OPT/bin/navserve.new" "$OPT/bin/navserve"; } || { rm -rf "$O"; return 1; }
    echo "$NAVSUM" > "$OPT/bin/navserve.src"; rm -rf "$O"
}
if [ -f "$SRC/bin/navserve" ]; then
    install -m 0755 "$SRC/bin/navserve" "$OPT/bin/navserve"
    if [ -f "$SRC/src/nav/mpo_navtool.cpp" ] && command -v g++ >/dev/null 2>&1; then nav_build tool || true; fi
    echo "$NAVSUM" > "$OPT/bin/navserve.src"
elif [ -f "$SRC/src/navserve.cpp" ] && { [ ! -f "$OPT/bin/navserve" ] || [ ! -f "$OPT/bin/mpo_navtool" ] || [ "$(cat "$OPT/bin/navserve.src" 2>/dev/null)" != "$NAVSUM" ]; }; then
    if ! command -v g++ >/dev/null 2>&1 && [ -z "$ROOT" ] && command -v apt-get >/dev/null 2>&1; then
        # (a build of the host program here brought it already)
        msg is_gxx "== g++ (apt-get), for the dolls' stage queries"
        apt_do update && apt_do install -y --no-install-recommends g++ || true
    fi
    if command -v g++ >/dev/null 2>&1; then
        msg is_navserve "== the dolls' stage queries (navserve: a few minutes)"
        nav_build || { NAV_KEEP=1; msg iw_navserve "install: navserve not built (see $LOG/build.log)"; }
    else
        NAV_KEEP=1
        msg iw_navserve "install: no g++: navserve (the dolls' stage queries) not built (apt-get install g++, then install.sh again)"
    fi
fi
[ -f "$OPT/bin/navserve" ] || NAV_KEEP=0        # none at all: the new meshes wait for it
if [ -z "$PROG" ]; then
    for p in mpo-host mpo-test; do [ -f "$OPT/bin/$p" ] && { PROG=$p; break; }; done   # installed before: kept
fi
if [ "$PROG" = mpo-host ]; then
    # the libraries the program is linked with (one built here has them already)
    libs_missing() { { ldd "$OPT/bin/$PROG" 2>/dev/null || true; } | sed -n 's/^[[:space:]]*\([^ ]*\) => not found.*/\1/p' | sort -u | tr '\n' ' ' | sed 's/ $//'; }
    LACK=$(libs_missing)
    if [ -n "$LACK" ] && [ -z "$ROOT" ] && command -v apt-get >/dev/null 2>&1; then
        msg is_libs "== the host program's libraries (apt-get)"
        apt_do update || true
        PK=()
        for l in $LACK; do
            case "$l" in
                libpng16.so.*) if apt-cache show libpng16-16t64 >/dev/null 2>&1; then PK+=(libpng16-16t64); else PK+=(libpng16-16); fi ;;   # its name from Ubuntu 24.04 on
                libz.so.*) PK+=(zlib1g) ;; libGL.so.*) PK+=(libgl1) ;; libGLEW.so.2.2) PK+=(libglew2.2) ;; libEGL.so.*) PK+=(libegl1) ;;
                libOpenGL.so.*) PK+=(libopengl0) ;; libGLU.so.*) PK+=(libglu1-mesa) ;; libGLX.so.*) PK+=(libglx0) ;; libX11.so.*) PK+=(libx11-6) ;;
                libXext.so.*) PK+=(libxext6) ;; libSM.so.*) PK+=(libsm6) ;; libICE.so.*) PK+=(libice6) ;;
            esac
        done
        [ "${#PK[@]}" = 0 ] || apt_do install -y --no-install-recommends "${PK[@]}" || true
        LACK=$(libs_missing)
    fi
    [ -z "$LACK" ] || { msg ie_libs "install: the host program cannot run here, libraries are missing: $LACK ($APTLOG)" "$LACK"; exit 1; }
fi
if [ -n "$PROG" ] && [ -f "$OPT/bin/$PROG" ]; then
    # the package's label ("beta 1") kept before the program's hash
    LBL=$(head -n 1 "$SRC/VERSION" 2>/dev/null | sed -n 's/^build 1\.00 \(.*\) [^ ]*$/\1/p' | grep -v '^source$' || true)
    echo "build 1.00${LBL:+ $LBL} $(sha256sum "$OPT/bin/$PROG" | cut -c1-12)" > "$OPT/VERSION"
else
    msg iw_program "install: no host program yet (bin/mpo-host): the hosts cannot start until it is installed"
    head -n 1 "$SRC/VERSION" > "$OPT/VERSION" 2>/dev/null || echo "build 1.00 source" > "$OPT/VERSION"
fi

msg is_scripts "== the scripts"
for f in mpohost.sh mpodoll.sh mpohost-run mpohost-agent mpodoll-manager mpolog mpohostctl mpo-dollgate mgo1.sh; do
    install -m 0755 "$SRC/$f" "$OPT/$f.new" && mv -f "$OPT/$f.new" "$OPT/$f"
done
for f in server.env.example bot.env.example doll.env.example game.ini.example README.md; do install -m 0644 "$SRC/$f" "$OPT/$f"; done
for d in mpohostlib py; do
    rm -rf "$OPT/$d.new"; cp -r "$SRC/$d" "$OPT/$d.new"
    rm -rf "$OPT/$d"; mv "$OPT/$d.new" "$OPT/$d"
done
find "$OPT" -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
chmod -R a+rX "$OPT"
if [ -f "$SRC/private/plausible.json" ]; then     # the plausibility table of MPO+ units (UNITS 2.6, from the owner's saves)
    install -m 0640 "$SRC/private/plausible.json" "$ETC/plausible.json"
    [ -z "$ROOT" ] && chgrp mpohost "$ETC/plausible.json"
fi
if [ -f "$SRC/private/mpo_cipher_table.inc" ]; then
    install -d -m 0750 "$OPT/private"; install -m 0640 "$SRC/private/mpo_cipher_table.inc" "$OPT/private/"
    [ -f "$SRC/private/mpo_lobby_keys" ] && install -m 0640 "$SRC/private/mpo_lobby_keys" "$OPT/private/"
    [ -z "$ROOT" ] && chgrp -R mpohost "$OPT/private"
fi
if [ -f "$SRC/private/weapon_params.bin" ]; then      # SaveMGO's weapon values as the package knows them: the dolls' spare (hostnet/webfiles.py)
    install -d -m 0750 "$OPT/private"; install -m 0640 "$SRC/private/weapon_params.bin" "$OPT/private/"
    [ -z "$ROOT" ] && chgrp -R mpohost "$OPT/private"
fi
# the lobby side and the save code are compiled, one file for each Python version: is this server's among them?
if [ -f "$SRC/py/hostnet/run.py" ] && ! (cd "$OPT/py" && python3 -B -c 'import hostnet.wire, hostnet.lobbyfilter') >>"$LOG/build.log" 2>&1; then
    PV=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
    msg ie_python_lobby "install: the lobby part does not run on this server's Python $PV: it comes for Python 3.10 to 3.13 (Ubuntu 22.04 and 24.04, Debian 12 and 13)" "$PV"; exit 1
fi
# what the lobby proxy and the doll gate need of the owner's disc
if [ ! -s "$OPT/private/mpo_cipher_table.inc" ] || [ ! -s "$OPT/private/mpo_lobby_keys" ]; then
    install -d -m 0750 "$OPT/private"
    for d in "$VAR"/discs/*.iso; do
        [ -f "$d" ] && (cd "$OPT/py" && python3 -B -m hostnet.run lobbykeys --disc "$d" --out "$OPT/private" --programs "$OPT/build/mpo/games/fs") >>"$LOG/build.log" 2>&1 && break
    done
    for f in mpo_cipher_table.inc mpo_lobby_keys; do [ -f "$OPT/private/$f" ] && chmod 0640 "$OPT/private/$f"; done
    [ -z "$ROOT" ] && chgrp -R mpohost "$OPT/private"
fi
if [ -d "$SRC/private/nav/stages" ] && [ "$NAV_KEEP" = 0 ]; then          # the stages' meshes for the dolls' stage queries (navserve)
    msg is_nav "== the stages' meshes"
    rm -rf "$VAR/nav/stages.new"; cp -r "$SRC/private/nav/stages" "$VAR/nav/stages.new"
    # keep the stock stages' files already taken from the owner's discs (an update brings meshes only)
    if [ -d "$VAR/nav/stages" ]; then
        (cd "$VAR/nav/stages" && find . \( -name stage.geom -o -name 'scenerio.gcx*' \) -print0 | while IFS= read -r -d '' f; do
            d="$VAR/nav/stages.new/$(dirname "$f")"
            case "$f" in ./smgo/*)       # a custom map on a stock stage's geometry: only while the new package's map uses the very same file
                want=$(awk -F'\t' -v p="${f#./}" '$1 == p { print $4 }' "$VAR/nav/stages.new/from_disc.tsv" 2>/dev/null || true)
                [ -n "$want" ] && [ "$(sha256sum < "$f" | cut -d' ' -f1)" = "$want" ] || continue ;;
            esac
            if [ -d "$d" ] && [ ! -e "$d/$(basename "$f")" ]; then cp -p "$f" "$d/"; fi
        done)
    fi
    rm -rf "$VAR/nav/stages"; mv "$VAR/nav/stages.new" "$VAR/nav/stages"
fi
# the stock stages' own files (stage.geom, scenerio.gcx) from the owner's disc images: the package carries none
# (tools/nav/extract.py --disc reads the online stage folders of the image, with 7z or tools/nav/iso9660.py and the engine's
# map readers, build/engine/tools); never over a file already there (MPOHOST_NAV_AGAIN=1: each disc read again, its files
# written over). Without meshes in the package (the public one) they are made here from the same files, about 5 s a map.
# The custom stages' files that are a disc's own (from_disc.tsv, make_package.sh) are copied from the files read
# when their SHA-256 matches. Each disc is read once a package (nav/discs_read/<DISC> holds the package's VERSION).
NAVSRC=$SRC/build/engine
[ -d "$NAVSRC/tools/mapaudit" ] || NAVSRC="$OPT/build/mpo"
NAV_MAKE=0
if [ ! -d "$SRC/private/nav/stages" ] && [ "$NAV_KEEP" = 0 ] && [ -x "$OPT/bin/mpo_navtool" ]; then NAV_MAKE=1; install -d -m 0755 "$VAR/nav/stages"; fi
FD=$VAR/nav/stages/from_disc.tsv
if [ -d "$VAR/nav/stages" ] && [ -f "$OPT/py/tools/nav/extract.py" ] && ls "$VAR"/discs/*.iso >/dev/null 2>&1; then
    install -d -m 0755 "$VAR/nav/discs_read"
    PKGV=$(head -n 1 "$SRC/VERSION" 2>/dev/null || echo source)
    for iso in "$VAR"/discs/*.iso; do
        id=$(basename "$iso" .iso)
        case "$id" in ULUS10290|ULES01003|ULJM05261) set=mpop ;; ULES00645) set=mpo_eu ;; ULUS10202|ULJM05193) set=mpo_us ;; *) continue ;; esac
        [ -d "$VAR/nav/stages/$set" ] || [ "$NAV_MAKE" = 1 ] || continue
        if [ "$(cat "$VAR/nav/discs_read/$id" 2>/dev/null)" = "$PKGV" ] && [ "${MPOHOST_NAV_AGAIN:-0}" != 1 ]; then
            continue                                     # read at an earlier install of this package
        fi
        if [ ! -d "$NAVSRC/tools/mapaudit" ]; then
            msg iw_nav_disc "install: the stock stages of $id cannot be read here (the project's map readers missing): the dolls walk without their maps" "$id"
            continue
        fi
        tmp=$(mktemp -d)
        if ! NAV_WORK=$tmp NAV_STOCK=/nonexistent NAV_CUSTOM=/nonexistent NAV_SMGO_TREE=/nonexistent MPO_PC_SRC=$NAVSRC \
                nice -n 15 python3 -I "$OPT/py/tools/nav/extract.py" --disc "$iso" "$set" >> "$LOG/nav_extract.log" 2>&1 ||
                ! ls "$tmp/stages/$set"/*/stage.geom >/dev/null 2>&1; then      # (it ends well too when it finds no stage at all: a damaged image)
            msg iw_nav_disc "install: the stock stages of $id could not be read (see $LOG/nav_extract.log): the dolls walk without their maps" "$id"
            rm -rf "$tmp"; continue
        fi
        n=0
        for d in "$tmp/stages/$set"/*/; do
            [ -f "$d/stage.geom" ] || continue
            t="$VAR/nav/stages/$set/$(basename "$d")"
            if [ ! -d "$t" ]; then
                [ "$NAV_MAKE" = 1 ] || continue
                mkdir -p "$t"; cp "$d/source.json" "$t/"
            fi
            for g in "$d"/stage.geom "$d"/scenerio.gcx*; do
                [ -f "$g" ] || continue
                if [ ! -e "$t/$(basename "$g")" ] || [ "${MPOHOST_NAV_AGAIN:-0}" = 1 ]; then cp "$g" "$t/"; fi
            done
            n=$((n + 1))
        done
        if [ -s "$FD" ]; then
            (cd "$tmp/stages/$set" && find . -type f \( -name stage.geom -o -name 'scenerio.gcx*' \) -print0 | xargs -0 -r sha256sum) > "$tmp/sums"
            while IFS=$'\t' read -r dst fset fsrc sum; do
                [ -n "$sum" ] && [ "$fset" = "$set" ] || continue
                [ -f "$VAR/nav/stages/$dst" ] && [ "${MPOHOST_NAV_AGAIN:-0}" != 1 ] && continue
                f=$(grep -m 1 "^$sum " "$tmp/sums" | cut -c67- || true)
                if [ -n "$f" ]; then cp "$tmp/stages/$set/$f" "$VAR/nav/stages/$dst"; fi
            done < "$FD"
        fi
        rm -rf "$tmp"
        echo "$PKGV" > "$VAR/nav/discs_read/$id"
        msg is_nav_disc "== the stock stages of $id read from your disc: $n" "$id" "$n"
    done
fi
# the meshes of the maps this package has none for: by the tool's rules (their number in stages/mesh_rules), again when those changed
if [ "$NAV_MAKE" = 1 ] && [ -d "$NAVSRC/tools/mapaudit" ]; then
    RULES=$("$OPT/bin/mpo_navtool" version 2>/dev/null || echo 0)
    [ "$(cat "$VAR/nav/stages/mesh_rules" 2>/dev/null)" = "$RULES" ] || find "$VAR/nav/stages" -mindepth 3 -maxdepth 3 -name navmesh.bin -delete
    MK=(); for d in "$VAR"/nav/stages/*/*/; do
        [ -f "$d/stage.geom" ] && [ -f "$d/scenerio.gcx" ] && [ ! -f "$d/navmesh.bin" ] || continue
        d=${d%/}; MK+=("$(basename "$(dirname "$d")")/$(basename "$d")")
    done
    if [ ${#MK[@]} -gt 0 ]; then
        msg is_nav_make "== the ways of ${#MK[@]} maps for the dolls, made from your disc (some minutes)" "${#MK[@]}"
        export NAV_WORK=$VAR/nav NAV_STOCK=/nonexistent NAV_CUSTOM=/nonexistent NAV_SMGO_TREE=/nonexistent MPO_PC_SRC=$NAVSRC
        for t in spawns objects; do nice -n 15 python3 -I "$OPT/py/tools/nav/$t.py" "${MK[@]}" >> "$LOG/nav_extract.log" 2>&1 || true; done
        # shellcheck disable=SC2016
        printf '%s\n' "${MK[@]}" | nice -n 15 xargs -P "$(nproc)" -I{} sh -c '"$1" build "$2/stages/$3" >/dev/null 2>&1 || rm -f "$2/stages/$3/navmesh.bin"' x "$OPT/bin/mpo_navtool" "$VAR/nav" {} || true
        unset NAV_WORK NAV_STOCK NAV_CUSTOM NAV_SMGO_TREE MPO_PC_SRC
        n=0; for k in "${MK[@]}"; do if [ -f "$VAR/nav/stages/$k/navmesh.bin" ]; then n=$((n + 1)); fi; done
        find "$VAR/nav/stages" -mindepth 3 -maxdepth 3 \( -name '*.obj' -o -name sky.tsv -o -name paths.tsv -o -name report.json \) -delete
        echo "$RULES" > "$VAR/nav/stages/mesh_rules"
        echo "$(date -u +%FT%TZ) meshes made here: $n of ${#MK[@]}" >> "$LOG/nav_extract.log"
        [ "$n" = "${#MK[@]}" ] || msg iw_nav_make "install: the ways of $((${#MK[@]} - n)) maps could not be made (see $LOG/nav_extract.log): the dolls walk there without them" "$((${#MK[@]} - n))"
    fi
    python3 -B "$OPT/py/brain/meshlist.py" "$VAR/nav/stages" >/dev/null 2>>"$LOG/nav_extract.log" || true
fi
# the doors, gates and trucks the scripts place, from the same files of the owner's disc (tools/nav/objects.py: some seconds)
if [ -d "$VAR/nav/stages" ] && [ -f "$OPT/py/tools/nav/objects.py" ] && [ -d "$NAVSRC/tools/mapaudit" ]; then
    OB=(); for d in "$VAR"/nav/stages/*/*/; do
        [ -f "$d/navmesh.bin" ] && [ -f "$d/stage.geom" ] && [ -f "$d/scenerio.gcx" ] && [ ! -f "$d/objects.tsv" ] || continue
        d=${d%/}; OB+=("$(basename "$(dirname "$d")")/$(basename "$d")")
    done
    if [ ${#OB[@]} -gt 0 ]; then
        NAV_WORK=$VAR/nav NAV_STOCK=/nonexistent NAV_CUSTOM=/nonexistent NAV_SMGO_TREE=/nonexistent MPO_PC_SRC=$NAVSRC \
            nice -n 15 python3 -I "$OPT/py/tools/nav/objects.py" "${OB[@]}" >> "$LOG/nav_extract.log" 2>&1 || true
        n=0; for k in "${OB[@]}"; do if [ -f "$VAR/nav/stages/$k/objects.tsv" ]; then n=$((n + 1)); fi; done
        echo "$(date -u +%FT%TZ) objects the scripts place: $n of ${#OB[@]} stages read" >> "$LOG/nav_extract.log"
    fi
fi
if [ -s "$FD" ]; then
    # navserve reads stage.geom (and navmesh.bin); a scenerio.gcx of another region's disc is kept when given, not needed
    miss=0; missg=0
    while IFS=$'\t' read -r dst fset fsrc sum; do
        [ -n "$sum" ] || continue
        [ -f "$VAR/nav/stages/$dst" ] && continue
        miss=$((miss + 1))
        if [ "$(basename "$dst")" = stage.geom ]; then missg=$((missg + 1)); fi
    done < "$FD"
    echo "$(date -u +%FT%TZ) custom stages' files that are a disc's own: $miss of $(grep -c . "$FD") missing ($missg stage.geom)" >> "$LOG/nav_extract.log"
    if [ "$missg" -gt 0 ]; then
        msg iw_nav_custom "install: $missg custom stages use a stock stage's geometry from a disc not given: their dolls walk without their maps" "$missg"
    fi
fi
for f in mpohost-agent mpohostctl mpodoll-manager mpolog; do ln -sfn "$OPT/$f" "$BIN/$f"; done
# the host program with this server's MAC (a prefix drawn once: locally administered, unicast; the project's notes)
install -d -m 0755 "$OPT/libexec"; install -m 0755 "$SRC/mpo-host-mac" "$OPT/libexec/mpo-host"
if [ ! -s "$ETC/mac_prefix" ]; then
    python3 -c 'import os; b = bytearray(os.urandom(5)); b[0] = (b[0] & 0xFC) | 2; print(":".join("%02x" % x for x in b))' \
        > "$ETC/mac_prefix"
    chmod 0644 "$ETC/mac_prefix"
fi

[ -f "$ETC/server.env" ] || install -m 0644 "$SRC/server.env.example" "$ETC/server.env"
# 23/12: the host bot does not play. A server installed before gets it once; the owner's
# choice after that stays. The same for dolls still at the first defaults (from level 5, AUTO 1 to 10): from 9, never under 6
[ -f "$ETC/.host_only_1" ] || { sed -i 's/^HOST_ONLY=0$/HOST_ONLY=1/' "$ETC/server.env"; touch "$ETC/.host_only_1"
    for d in "$ETC"/bot*.dolls.json; do [ -f "$d" ] && python3 -I - "$d" <<'EOF' || true
import json, os, sys
p = sys.argv[1]
c = json.load(open(p))
if (c.get("level"), c.get("auto"), c.get("auto_min"), c.get("auto_max")) == (5, True, 1, 10):
    c.update(level=9, auto_min=6)
    st = os.stat(p)
    with open(p + ".tmp", "w") as f:
        json.dump(c, f)
    os.chown(p + ".tmp", st.st_uid, st.st_gid)
    os.chmod(p + ".tmp", st.st_mode & 0o777)
    os.replace(p + ".tmp", p)
EOF
    done; }
[ -f "$ETC/blacklist" ] || printf '# MPO Host: every host'"'"'s blacklist, one name a line\n' > "$ETC/blacklist"
for e in "$ETC"/bot*.env; do [ -f "$e" ] && chmod 0600 "$e"; done
if [ -z "$ROOT" ]; then
    chown -R mpohost:mpohost "$VAR"
    chown -R mpohost:mpohost "$LOG"; chown root:mpohost "$LOG"; chmod 0770 "$LOG"
    for g in "$ETC"/bot*.game; do [ -f "$g" ] && chown root:mpohost "$g" && chmod 0640 "$g"; done
fi

msg is_units "== systemd units"
install -m 0644 "$SRC/mpohost@.service" "$UNITS/mpohost@.service"
install -m 0644 "$SRC/mpodoll@.service" "$UNITS/mpodoll@.service"
install -m 0644 "$SRC/mpodoll-manager.service" "$UNITS/mpodoll-manager.service"
cat > "$UNITS/mpohost.slice" <<'SLICE'
[Unit]
Description=MPO Host: the host bots (their games first when the processor is short)
Before=slices.target

[Slice]
CPUWeight=1000
SLICE
cat > "$UNITS/mpodoll.slice" <<'SLICE'
[Unit]
Description=MPO Host: the dolls (after the host bots when the processor is short)
Before=slices.target

[Slice]
CPUWeight=100
SLICE
# Ubuntu's needrestart restarts every service that still uses a replaced library, after the system's own nightly updates
# too: players would lose their room. Ours take the new library at their next start (the daily restart of an empty room)
if [ -d "$ROOT/etc/needrestart" ]; then
    mkdir -p "$ROOT/etc/needrestart/conf.d"
    printf '# MPO Host: its hosts and dolls are not restarted under their players\n$nrconf{override_rc}{qr(^mpo(host|doll))} = 0;\n' \
        > "$ROOT/etc/needrestart/conf.d/mpohost.conf"
fi
if [ -n "$ROOT" ]; then      # a test prefix: the units' paths into it
    sed -i -e "s|/opt/mpohost|$OPT|g" -e "s|/etc/mpohost|$ETC|g" -e "s|/var/lib/mpohost|$VAR|g" \
        -e "s|^User=.*||" -e "s|^Group=.*||" -e "s|^\[Service\]|[Service]\nEnvironment=MPOHOST_ROOT=$ROOT|" \
        "$UNITS"/mpohost@.service "$UNITS"/mpodoll@.service "$UNITS"/mpodoll-manager.service
fi

msg is_firewall "== firewall"
# the rules added here, for the day MPO Host is taken off the server (mpohostlib/firewall.py)
opened() { touch "$ETC/ports_opened"; grep -qx "$1" "$ETC/ports_opened" || echo "$1" >> "$ETC/ports_opened"; }
if [ -z "$ROOT" ]; then
    for e in "$ETC"/bot*.env; do
        [ -f "$e" ] || continue
        PORT=$(sed -n 's/^UDP_PORT=//p' "$e"); PORT=${PORT:-5730}
        if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
            case "$(ufw allow "$PORT/udp")" in *Skipping*) ;; *) opened "$PORT udp" ;; esac; msg is_fw_open "ufw: UDP $PORT open" ufw "$PORT"
        elif command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
            firewall-cmd -q --permanent --query-port="$PORT/udp" || opened "$PORT udp"
            firewall-cmd -q --permanent --add-port="$PORT/udp" && firewall-cmd -q --reload && msg is_fw_open "firewalld: UDP $PORT open" firewalld "$PORT"
        fi
    done
    if [ -f "$OPT/bin/mpo-test" ]; then
        # the test build's WebSocket debugger listens on every address (the project's notes): never reachable from outside
        if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
            case "$(ufw deny 47100:47199/tcp)" in *Skipping*) ;; *) opened "47100 tcp-deny" ;; esac; msg is_fw_debugger "ufw: TCP 47100-47199 (the test build's debugger) closed" ufw 47100-47199
        else
            msg iw_debugger "install: the test build's debugger ports (TCP 47100-47199) must be closed to the outside: no ufw here"
        fi
        grep -q 'report.ppsspp.org' /etc/hosts 2>/dev/null || echo '0.0.0.0 report.ppsspp.org' >> /etc/hosts
    fi
fi

"$SYSTEMCTL" daemon-reload >/dev/null 2>&1 || true
"$SYSTEMCTL" enable mpodoll-manager >/dev/null 2>&1 || true
"$SYSTEMCTL" restart mpodoll-manager >/dev/null 2>&1 || true
# the owner's saves (a save the game made on each disc he hosts): kept in /var/lib/mpohost/saves/incoming until the
# project's save code is there (it comes with the program's build), then made each disc's template (agent save-add,
# the project's notes): the host's save and the source of every doll's save
for sv in "${SAVES[@]+"${SAVES[@]}"}"; do
    [ -e "$sv" ] || { msg ie_save "install: no save $sv" "$sv"; exit 1; }
    install -d -m 0750 "$VAR/saves/incoming"
    cp -r "$sv" "$VAR/saves/incoming/$(basename "$sv")"
done
if [ -d "$VAR/saves/incoming" ]; then
    for sv in "$VAR"/saves/incoming/*; do
        [ -e "$sv" ] || continue
        out=$(MPOHOST_ROOT="${ROOT}" python3 - "$sv" "$OPT" <<'PYSAVE'
import base64, json, os, re, subprocess, sys
src, opt = sys.argv[1], sys.argv[2]
pat = re.compile(r"^(UL[A-Z]{2}\d{5})\d{3}$")
disc = None
if os.path.isdir(src):
    for d, dirs, files in os.walk(src):
        m = pat.match(os.path.basename(d).upper())
        if m and any(f.upper() == "PARAM.SFO" for f in files):
            disc = m.group(1)
            break
    req = {"disc": disc, "path": os.path.abspath(src)}
else:
    import tarfile, zipfile
    names = []
    try:
        names = zipfile.ZipFile(src).namelist()
    except zipfile.BadZipFile:
        try:
            names = tarfile.open(src).getnames()
        except tarfile.TarError:
            pass
    for n in names:
        for part in n.replace("\\", "/").split("/"):
            m = pat.match(part.upper())
            if m:
                disc = m.group(1)
                break
        if disc:
            break
    req = {"disc": disc, "archive": base64.b64encode(open(src, "rb").read()).decode()}
if not disc:
    print(json.dumps({"ok": False, "code": "save", "text": "no <DISC>NNN save folder in " + src}))
    sys.exit(0)
r = subprocess.run([sys.executable, os.path.join(opt, "mpohost-agent"), "save-add"], input=json.dumps(req),
                   capture_output=True, text=True)
print((r.stdout.strip().splitlines() or ['{"ok": false, "code": "save", "text": "no answer"}'])[-1])
PYSAVE
)
        if echo "$out" | grep -q '"ok": *true'; then
            d=$(echo "$out" | python3 -c 'import json,sys; print(json.load(sys.stdin)["save"]["disc"])')
            msg is_save "== your save of $d: the host's save and its dolls' saves are made from it" "$d"
            rm -rf "$sv"
        else
            t=$(echo "$out" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("text") or d.get("code"))' 2>/dev/null)
            msg iw_save "install: your save $(basename "$sv") is kept for later: $t" "$(basename "$sv")" "$t"
        fi
    done
fi
# saves made ready by an older version: made ready again from themselves (without records.py nothing can be made ready: @iw_units said it)
out=""
[ ! -f "$OPT/py/tools/units/records.py" ] || out=$(MPOHOST_ROOT="${ROOT}" python3 "$OPT/mpohost-agent" saves-refresh 2>>"$LOG/build.log" || true)
echo "$out" | python3 -c '
import json, sys
try:
    d = json.loads(sys.stdin.read().strip().splitlines()[-1])
except (ValueError, IndexError):
    d = {}
for x in d.get("refreshed") or []:
    print("ok\t" + x)
for x in d.get("failed") or []:
    print("no\t%s\t%s" % (x["disc"], x["why"].replace("\t", " ").replace("|", " ")))' | while IFS=$'\t' read -r r d t; do
    if [ "$r" = ok ]; then msg is_save_again "== your save of $d made ready again for this version" "$d"
    else msg iw_save_old "install: your save of $d could not be made ready again: $t; give it again" "$d" "$t"; fi
done
# the game's unique characters of each disc, read from it by the host program (about 5 s a disc; the project's notes): without
# the table no doll plays one
PROBE=$OPT/py/tools/units/probe_types.py
if [ "$PROG" = mpo-host ] && [ -f "$PROBE" ] && [ -f "$OPT/py/tools/units/records.py" ]; then
    AS=(); [ -n "$ROOT" ] || AS=(runuser -u mpohost --)
    install -d -m 0755 "$VAR/characters"; [ -n "$ROOT" ] || chown mpohost:mpohost "$VAR/characters"
    for d in "$VAR"/discs/*.iso; do
        [ -f "$d" ] || continue
        id=$(basename "$d" .iso); f=$VAR/characters/$id.json
        if [ -s "$f" ] && [ ! "$d" -nt "$f" ]; then continue; fi
        msg is_characters "== the unique characters of $id" "$id"
        (cd /tmp && timeout -k 10 120 "${AS[@]}" env MPO_HOST_BINARY="$OPT/bin/mpo-host" python3 -B "$PROBE" --disc "$id" --boot "$d" \
            --characters "$f") >>"$LOG/build.log" 2>&1 || true
        [ -s "$f" ] || msg iw_characters "install: the unique characters of $id could not be read ($LOG/build.log): no doll plays one" "$id"
    done
fi
# is everything on the server that a host and its dolls need, from this package or from an earlier one? A part missing ends
# the install with an error that names it. A package for tests (or MPOHOST_TEST_PARTS=1) is not looked at.
KIND=$(cat "$SRC/KIND" 2>/dev/null || true); [ -z "${MPOHOST_TEST_PARTS:-}" ] || KIND=test
MISS=()
{ [ -x "$OPT/bin/mpo-host" ] || [ -x "$OPT/bin/mpo-test" ]; } || { if [ "$CAN_BUILD" = 1 ]; then MISS+=(disc); else MISS+=(program); fi; }
{ [ -f "$OPT/private/mpo_cipher_table.inc" ] && [ -f "$OPT/private/mpo_lobby_keys" ]; } || MISS+=(cipher)
(cd "$OPT/py/tools/units" 2>/dev/null && python3 -B -c 'import records') >/dev/null 2>&1 || MISS+=(records)
ls "$VAR"/nav/stages/*/*/navmesh.bin >/dev/null 2>&1 || MISS+=(meshes)
[ -x "$OPT/bin/navserve" ] || MISS+=(navserve)
if [ ${#MISS[@]} -gt 0 ] && [ "$KIND" != test ]; then
    what=""; for m in "${MISS[@]}"; do case "$m" in
        disc) t="a disc image (install.sh --disc <image.iso>): the host program is built from it" ;;
        program) t="the host program or its source" ;; cipher) t="the lobby's keys" ;;
        records) t="the soldier records' code" ;; meshes) t="the stages' meshes" ;; navserve) t="navserve (g++ could not build it)" ;;
    esac; what="$what${what:+; }$t"; done
    L=$(IFS=,; echo "${MISS[*]}")
    msg ie_parts "install: not finished, a host cannot start here yet. Missing: $what" "$L"; exit 1
fi
for e in "$ETC"/bot*.env; do
    [ -f "$e" ] || continue
    n=$(basename "$e" .env); n=${n#bot}
    if "$SYSTEMCTL" is-active --quiet "mpohost@$n"; then
        msg is_restart "== restarting host $n (the new version)" "$n"; "$SYSTEMCTL" restart "mpohost@$n" || true
    fi
done
# the package this server was installed from, written once all of it is in (the program compares it with its own)
head -n 1 "$SRC/VERSION" > "$OPT/PACKAGE" 2>/dev/null || echo "build 1.00 source" > "$OPT/PACKAGE"
V=$(head -n 1 "$OPT/VERSION" | tr '|' ' ')
msg is_installed "== installed $V" "$V"
if [ "${MPOHOST_MARKS:-0}" != 1 ]; then
    echo "Next: a host with its SaveMGO account and game (MPO Host does all of it), or by hand:"
    echo "      echo '{\"game\":\"plus\",\"disc\":\"ULUS10290\",\"account\":\"ID\",\"password\":\"PW\"}' | mpohost-agent host-add"
    echo "      mpohostctl hosts ; mpohostctl -h 1 log"
fi
