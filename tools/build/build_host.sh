#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# MPO Host: build `mpo-host` (the host program: roles host and doll, the pacer, the brain channel) on the owner's Linux
# server from the engine's source (engine/), this repository's part of it (src/host) and the owner's OWN disc images.
# The game code is generated here from the discs and never leaves the machine; nothing of the games is in any package.
#
#   tools/build/build_host.sh --disc <ISO> [--disc <ISO> ...] [--mpo-src DIR]
#        [--ppsspp-src <PPSSPP source .zip | .tar.xz>] [--work DIR] [--out DIR] [--jobs N] [--nice N]
#        [--no-deps] [--no-check] [--lock FILE] [--overlay <src/host folder>]
#
# --mpo-src     the engine's source, a folder or an archive; default: engine/ next to this script or in the repository
# --disc        a disc image (ISO) of MPO or MPO+: ULUS10290 ULES01003 ULJM05261 ULUS10202 ULES00645 ULJM05193
#               (any of them, at least one)
# --ppsspp-src  PPSSPP's source archive at the pinned commit (offline); default: *ppsspp-source*.zip next to this script
#               if there is one, else cloned from GitHub
# --overlay     the host's own part (src/host); default: this repository's, or src/host next to this script
# --work        build tree, kept for updates (default /opt/mpohost/build)
# --out         where mpo-host, assets/, BUILD_INFO.txt and VERSION go (default <work>/out)
# --jobs        compile jobs (default: the cores, fewer when memory is short: 0.45 GB a job)
# --nice        niceness of every heavy step (default 15: running bots first)
# --no-deps     do not install packages (apt-get); stop if one is missing
# --no-check    skip the boot check (each disc to its title with RECOMP_MISS=abort)
# --lock FILE   run each heavy step under `flock FILE` (a machine shared with other builds)
#
# Progress for a program that drives this script (one line each, stdout): `@mh_build|<step>` (deps, source, overlay,
# engine, discs, analyze, codegen, compile, check, done), `@mh_build_pct|<0..100>`, `@mh_error|<one line>`,
# `@mh_space|<free MB>|<needed MB>`, `@mh_built|<VERSION line>`. Exit 0 = built; 1 = failed; 2 = bad arguments.
set -euo pipefail

ME=$(cd "$(dirname "$0")" && pwd)                # tools/build of the repository, or build/ of a host package
MPO_SRC="" PP_SRC="" WORK=/opt/mpohost/build OUT="" JOBS="" NICE=15 DEPS=1 CHECK=1 LOCK="" OVERLAY=""
DISCS=()
while [ $# -gt 0 ]; do
	case "$1" in
	--mpo-src) MPO_SRC=$2; shift 2 ;;
	--disc) DISCS+=("$2"); shift 2 ;;
	--ppsspp-src) PP_SRC=$2; shift 2 ;;
	--work) WORK=$2; shift 2 ;;
	--out) OUT=$2; shift 2 ;;
	--jobs) JOBS=$2; shift 2 ;;
	--nice) NICE=$2; shift 2 ;;
	--no-deps) DEPS=0; shift ;;
	--no-check) CHECK=0; shift ;;
	--lock) LOCK=$2; shift 2 ;;
	--overlay) OVERLAY=$2; shift 2 ;;
	-h|--help) sed -n '2,27p' "$0"; exit 0 ;;
	*) echo "build_host: unknown option $1 (--help)" >&2; exit 2 ;;
	esac
done
if [ -z "$MPO_SRC" ]; then
	for c in "$ME/engine" "$ME/../engine" "$ME/../../engine"; do
		[ -f "$c/SOURCE-MANIFEST.txt" ] && { MPO_SRC=$c; break; }
	done
fi
if [ -z "$PP_SRC" ]; then
	for c in "$ME"/*ppsspp-source*.zip "$ME"/../*ppsspp-source*.zip; do
		[ -f "$c" ] && { PP_SRC=$c; break; }
	done
fi
[ ${#DISCS[@]} -gt 0 ] || { echo "build_host: at least one --disc <image.iso> (--help)" >&2; exit 2; }
[ -n "$MPO_SRC" ] || { echo "build_host: no engine source: a host package carries it as build/engine (next to this script); else --mpo-src <folder or archive>" >&2; echo "@mh_error|no engine source next to build_host.sh (--mpo-src)"; exit 2; }
[ -n "$OVERLAY" ] && OVERLAY_ARGS=(--overlay "$OVERLAY") || OVERLAY_ARGS=()
mkdir -p "$WORK"
WORK=$(cd "$WORK" && pwd)
OUT=${OUT:-$WORK/out}
mkdir -p "$OUT" "$WORK/logs"
LOG=$WORK/logs/build_host.log
T0=$(date +%s)
step() { echo "@mh_build|$1"; echo "== $(date -u +%H:%M:%S) $1: $2" | tee -a "$LOG"; }
fail() { echo "@mh_error|$*"; echo "build_host: $*" | tee -a "$LOG" >&2; exit 1; }
pct() { echo "@mh_build_pct|$1"; }
heavy() {   # a heavy command: nice, and the shared machine's lock when asked
	if [ -n "$LOCK" ]; then flock "$LOCK" nice -n "$NICE" "$@"; else nice -n "$NICE" "$@"; fi
}
ALL_IDS="ULUS10290 ULES01003 ULJM05261 ULUS10202 ULES00645 ULJM05193"

# ---------------------------------------------------------------- deps
step deps "packages, cores, memory, disk"
PKGS="build-essential cmake ninja-build git python3 p7zip-full xz-utils unzip ccache libgl-dev libegl-dev libglew-dev
libx11-dev libcurl4-openssl-dev libpng-dev zlib1g-dev libfreetype-dev libfontconfig-dev"
missing=""
for p in $PKGS; do dpkg -s "$p" >/dev/null 2>&1 || missing="$missing $p"; done
if [ -n "$missing" ]; then
	if [ $DEPS = 1 ] && [ "$(id -u)" = 0 ]; then
		echo "installing:$missing" | tee -a "$LOG"
		# a freshly rented server runs its own updates in the first minutes and holds apt's lock: wait up to 10 min
		DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 update -q >> "$LOG" 2>&1
		# shellcheck disable=SC2086
		DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y -q $missing >> "$LOG" 2>&1 || fail "apt-get install$missing failed (see $LOG)"
	else
		fail "missing packages:$missing (apt-get install$missing)"
	fi
fi
CORES=$(nproc 2>/dev/null || echo 1)
MEM_MB=$(awk '/MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)
if [ -z "$JOBS" ]; then
	JOBS=$CORES
	byMem=$(( MEM_MB / 450 ))
	[ "$byMem" -lt "$JOBS" ] && JOBS=$byMem
	[ "$JOBS" -lt 1 ] && JOBS=1
fi
FREE_MB=$(df -Pm "$WORK" | awk 'NR == 2 {print $4}')
# measured (the project's notes): engine tree and build 1.0 GB, per disc 0.25 GB (files and analysis), code 0.2 GB,
# its objects 0.4 GB, margin 0.5 GB
NEED_MB=$(( 2100 + 250 * ${#DISCS[@]} ))
[ -d "$WORK/mpo/ext/ppsspp/build-headless" ] && NEED_MB=$(( NEED_MB / 3 ))
if [ "$FREE_MB" -lt "$NEED_MB" ]; then echo "@mh_space|$FREE_MB|$NEED_MB"; fail "not enough disk in $WORK: $FREE_MB MB free, $NEED_MB MB needed"; fi
echo "cores $CORES, memory available $MEM_MB MB, jobs $JOBS, disk free $FREE_MB MB" | tee -a "$LOG"
echo "engine: $MPO_SRC; PPSSPP: ${PP_SRC:-GitHub}; overlay: ${OVERLAY:-found by overlay_host.sh next to this script}" | tee -a "$LOG"
export CCACHE_DIR=${CCACHE_DIR:-$WORK/ccache} CCACHE_MAXSIZE=${CCACHE_MAXSIZE:-3G} CCACHE_BASEDIR=$WORK CCACHE_COMPILERCHECK=content
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-0}

# ---------------------------------------------------------------- discs: which ones (before any heavy step)
declare -A ISO
for d in "${DISCS[@]}"; do
	[ -f "$d" ] || fail "no disc image $d"
	id=$(7z e -so "$d" UMD_DATA.BIN 2>/dev/null | head -c 10 | tr -d '-')
	case " $ALL_IDS " in *" $id "*) ;; *) fail "$d: not an MPO or MPO+ disc image (UMD id '$id')" ;; esac
	ISO[$id]=$(cd "$(dirname "$d")" && pwd)/$(basename "$d")
done
IDS=""
for id in $ALL_IDS; do [ -n "${ISO[$id]:-}" ] && IDS="$IDS $id"; done
IDS=${IDS# }
echo "discs: $IDS" | tee -a "$LOG"

# ---------------------------------------------------------------- source
step source "the engine's source and PPSSPP at its pinned commit"
M=$WORK/mpo
srcsum() { if [ -d "$1" ]; then (cd "$1" && find . -type f ! -path './ext/*' ! -path './games/*' ! -path './work/*' ! -path './src/gen/*' ! -path './src/host/*' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16); else sha256sum < "$1" | cut -c1-16; fi; }
WANT_SRC=$(srcsum "$MPO_SRC")
if [ "$(cat "$WORK/source.stamp" 2>/dev/null)" != "$WANT_SRC" ]; then
	tmp=$WORK/source.new
	rm -rf "$tmp"; mkdir -p "$tmp"
	case "$MPO_SRC" in
	*.tar.xz|*.txz) tar -xJf "$MPO_SRC" -C "$tmp" ;;
	*.tar.gz|*.tgz) tar -xzf "$MPO_SRC" -C "$tmp" ;;
	*.zip) unzip -q "$MPO_SRC" -d "$tmp" ;;
	*) [ -d "$MPO_SRC" ] || fail "--mpo-src: a folder, .tar.xz, .tar.gz or .zip"
	   (cd "$MPO_SRC" && tar -cf - --exclude=./ext --exclude=./games --exclude=./work --exclude=./src/gen --exclude=./src/host .) | (mkdir -p "$tmp/src" && tar -xf - -C "$tmp/src") ;;
	esac
	top=$(find "$tmp" -mindepth 1 -maxdepth 2 -name SOURCE-MANIFEST.txt -printf '%h\n' | head -1)
	[ -n "$top" ] && [ -f "$top/src/runtime/ppsspp-patches/UPSTREAM_COMMIT" ] || fail "--mpo-src: no engine source in $MPO_SRC"
	mkdir -p "$M"
	# Only files whose content changed are written (their objects stay up to date); ext/, games/, work/, src/gen/ stay.
	(cd "$top" && find . -type f ! -path './ext/*' -print0) | while IFS= read -r -d '' f; do
		if ! cmp -s "$top/$f" "$M/$f" 2>/dev/null; then mkdir -p "$M/$(dirname "$f")"; cp -p "$top/$f" "$M/$f"; fi
	done
	# A file of an older source that this one does not have goes. The custom maps' part (src/savempo and the list's reader) stays
	# when this source brings none: the server keeps what it could do.
	brings=0; [ ! -f "$top/src/savempo/core.cmake" ] || brings=1
	(cd "$M" && find src tools -type f) | while IFS= read -r f; do
		case "$f" in src/gen/*|src/host/*|*/__pycache__/*) continue ;; src/savempo/*|src/net/updater.*) [ "$brings" = 1 ] || continue ;; esac
		if [ ! -e "$top/$f" ]; then rm -f "$M/$f"; fi
	done
	# the overlay's changes to the engine's own files went with them: laid on again below
	rm -rf "$M/src/host/.applied/mpo"
	rm -f "$M/src/host/.overlay.stamp"
	rm -rf "$tmp"
	echo "$WANT_SRC" > "$WORK/source.stamp"
fi
COMMIT=$(cat "$M/src/runtime/ppsspp-patches/UPSTREAM_COMMIT")
if [ ! -f "$M/ext/ppsspp/.mpo_patches.stamp" ]; then
	if [ -n "$PP_SRC" ]; then
		tmp=$WORK/ppsspp.new; rm -rf "$tmp"; mkdir -p "$tmp"
		case "$PP_SRC" in *.zip) unzip -q "$PP_SRC" -d "$tmp" ;; *) tar -xJf "$PP_SRC" -C "$tmp" ;; esac
		pp=$(find "$tmp" -mindepth 2 -maxdepth 4 -type d -path '*/ext/ppsspp' | head -1)
		[ -n "$pp" ] || fail "--ppsspp-src: no ext/ppsspp inside $PP_SRC"
		mkdir -p "$M/ext"; rm -rf "$M/ext/ppsspp"; mv "$pp" "$M/ext/ppsspp"; rm -rf "$tmp"
		(cd "$M" && sh tools/docs/use_ppsspp_source.sh) >> "$LOG" 2>&1 || fail "PPSSPP source archive: patches do not apply (see $LOG)"
		# The archive carries FFmpeg as sources only : PPSSPP's own script builds them.
		if [ ! -f "$M/ext/ppsspp/ffmpeg/linux/x86_64/lib/libavcodec.a" ]; then
			(cd "$M/ext/ppsspp/ffmpeg" && heavy sh linux_x86-64.sh) >> "$LOG" 2>&1 || fail "FFmpeg from the PPSSPP source archive failed (see $LOG)"
		fi
	else
		(cd "$M" && heavy tools/build/ci/checkout_ppsspp.sh /linux/x86_64/) >> "$LOG" 2>&1 || fail "PPSSPP $COMMIT from GitHub failed (see $LOG)"
	fi
fi
echo "PPSSPP $COMMIT, $(wc -l < "$M/ext/ppsspp/.mpo_patches.stamp") patch(es)" | tee -a "$LOG"
pct 5

# ---------------------------------------------------------------- overlay
step overlay "MPO Host overlay (src/host)"
"$ME/overlay_host.sh" "$M" "${OVERLAY_ARGS[@]+"${OVERLAY_ARGS[@]}"}" >> "$LOG" 2>&1 || fail "overlay does not apply (see $LOG)"

# ---------------------------------------------------------------- engine
step engine "PPSSPPHeadless with the engine and the overlay, no game code ($JOBS jobs)"
B=$M/ext/ppsspp/build-headless
# The same sources and disc set give the same mpo-host on any tree: the build maps the tree's path out of the objects
# (-ffile-prefix-map, SOURCE_DATE_EPOCH=0), and the program gets no RPATH.
# GLEW goes into the program: its shared library is in Ubuntu's `universe`, which some servers do not have (5.2).
build() {   # build() [gen dir]
	(cd "$M" && PPSSPP_TREE=$M/ext/ppsspp BUILD_DIR=$B NINJA_TARGETS=build.ninja \
		heavy tools/build/build_linux.sh "$JOBS" "${1:-}") >> "$LOG" 2>&1 || return 1
	cmake -DCMAKE_SKIP_BUILD_RPATH=ON -DGLEW_USE_STATIC_LIBS=ON "$B" >> "$LOG" 2>&1 || return 1
	heavy ninja -C "$B" -j "$JOBS" PPSSPPHeadless >> "$LOG" 2>&1
}
if [ ! -f "$B/Core/CMakeFiles/Core.dir/ELF/PrxDecrypter.cpp.o" ]; then
	build || fail "engine build failed: $(grep -m1 -E 'error|FAILED' "$LOG" | cut -c1-200)"
fi
pct 35

# ---------------------------------------------------------------- discs: files, decryption, analysis
step discs "files of each disc ($IDS)"
mkdir -p "$M/games"
for id in $IDS; do
	ln -sfn "${ISO[$id]}" "$M/games/$id.iso"
	sum=$(stat -c '%s %Y' "${ISO[$id]}")
	if [ "$(cat "$M/games/fs/$id.stamp" 2>/dev/null)" != "$sum" ]; then
		rm -rf "$M/games/fs/$id" "$M/work/recomp/$id"
		7z x -y -o"$M/games/fs/$id" "$M/games/$id.iso" PSP_GAME/PARAM.SFO PSP_GAME/SYSDIR/EBOOT.BIN \
			PSP_GAME/SYSDIR/BOOT.BIN "PSP_GAME/USRDIR/modules/*" "PSP_GAME/USRDIR/stage/*/*.prx" -r > /dev/null \
			|| fail "$id: cannot read the files of ${ISO[$id]}"
		echo "$sum" > "$M/games/fs/$id.stamp"
	fi
done
step analyze "the recompiler's analysis of each disc (about 6 min a disc)"
todo=""
for id in $IDS; do [ -f "$M/work/recomp/$id/analysis.pkl" ] || todo="$todo $id"; done
if [ -n "$todo" ]; then
	# shellcheck disable=SC2086
	(cd "$M/tools/recomp" && heavy sh decrypt/build.sh $todo) >> "$LOG" 2>&1 || fail "decrypting the disc's programs failed: $(tail -1 "$LOG" | cut -c1-160) (see $LOG)"
	n=0
	for id in $todo; do
		rc=0; (cd "$M/tools/recomp" && heavy python3 analyze.py "$id" --quiet) >> "$LOG" 2>&1 || rc=$?
		[ $rc != 137 ] || fail "$id: analysis stopped, not enough memory (it needs about 500 MB free)"
		[ $rc = 0 ] || fail "$id: analysis failed: $(tail -1 "$LOG" | cut -c1-160) (see $LOG)"
		n=$((n + 1)); pct $(( 35 + 15 * n / $(echo $todo | wc -w) ))
	done
fi

# ---------------------------------------------------------------- code generation
step codegen "MIPS to C++ for $IDS"
GEN=$M/src/gen/all
WANT_GEN="$IDS $(sha256sum "$M"/tools/recomp/*.py | sha256sum | cut -c1-16)"
if [ "$(cat "$GEN/.inputs" 2>/dev/null)" != "$WANT_GEN" ]; then
	rm -rf "$GEN.new"
	mkdir -p "$GEN.new"
	(cd "$M/tools/recomp" && heavy python3 codegen.py --set "$(echo $IDS | tr ' ' ,)" --exact-timing --ir-counters-all \
		--out "$GEN.new") >> "$LOG" 2>&1 || fail "code generation failed (see $LOG)"
	# Files that did not change keep their time (their objects stay up to date).
	mkdir -p "$GEN"
	for f in "$GEN.new"/*; do cmp -s "$f" "$GEN/$(basename "$f")" || cp "$f" "$GEN/"; done
	for f in "$GEN"/*.cpp; do [ -f "$GEN.new/$(basename "$f")" ] || rm -f "$f"; done
	rm -rf "$GEN.new"
	echo "$WANT_GEN" > "$GEN/.inputs"
fi
pct 55

# ---------------------------------------------------------------- compile
step compile "the program with the game code ($(ls "$GEN"/*.cpp | wc -l) generated files, $JOBS jobs)"
build "$GEN" || fail "build failed: $(grep -m1 -E 'error:|FAILED' "$LOG" | cut -c1-200)"
pct 95

# ---------------------------------------------------------------- output and check
mkdir -p "$OUT"
strip -o "$OUT/mpo-host.new" "$B/PPSSPPHeadless"
mv "$OUT/mpo-host.new" "$OUT/mpo-host"
rm -rf "$OUT/assets"; cp -r "$B/assets" "$OUT/assets"
SHA=$(sha256sum "$OUT/mpo-host" | cut -c1-64)
VERSION="build 1.00 ${SHA:0:12}"
if [ $CHECK = 1 ]; then
	step check "each disc to its title with RECOMP_MISS=abort"
	for id in $IDS; do
		log=$WORK/logs/check_$id.log
		rm -f "$log"
		RECOMP_MISS=abort RECOMP_LOG=$log heavy "$OUT/mpo-host" "$M/games/$id.iso" --cpu=recomp --graphics=null \
			--pace=0 --timeout-emulated=40 > "$WORK/logs/check_$id.out" 2>&1 || true
		line=$(grep -E 'misses' "$log" 2>/dev/null | tail -1 || true)
		echo "$id: $line" | tee -a "$LOG"
		echo "$line" | grep -q 'misses 0' || fail "$id: the program does not run the disc's code ($line; see $log)"
	done
fi
{
	echo "product: MPO Host mpo-host"
	echo "version: $VERSION"
	echo "sha256: $SHA"
	echo "date_utc: $(date -u +%Y-%m-%dT%H:%MZ)"
	echo "engine: $WANT_SRC"
	echo "custom_maps: $([ -f "$M/src/savempo/core.cmake" ] && echo 1 || echo 0)"
	echo "engine_commit: $COMMIT"
	echo "engine_patch_set: $(sha256sum < "$M/ext/ppsspp/.mpo_patches.stamp" | cut -c1-16) ($(wc -l < "$M/ext/ppsspp/.mpo_patches.stamp") patches)"
	echo "overlay: $(sha256sum < "$M/src/host/.overlay.stamp" | cut -c1-16)"
	echo "discs: $IDS"
	[ -f "$GEN/manifest.json" ] && echo "generated_code: $(cd "$GEN" && for n in $(ls | grep -E '\.cpp$|^index.txt$|^manifest.json$' | sort); do echo "$(sha256sum < "$n" | cut -c1-64)  $n"; done | sha256sum | cut -c1-16) ($(ls "$GEN"/*.cpp | wc -l) files)"
	echo "compiler: $(c++ --version | head -1)"
	echo "seconds: $(( $(date +%s) - T0 ))"
} > "$OUT/BUILD_INFO.txt"
echo "$VERSION" > "$OUT/VERSION"
pct 100
step done "$OUT/mpo-host ($VERSION, $(( ($(date +%s) - T0) / 60 )) min)"
echo "@mh_built|$VERSION"
