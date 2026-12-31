#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# MPO Host: put the host's own part (this repository's src/host) on an engine tree whose ext/ppsspp already carries the
# engine's patch (tools/build/ci/checkout_ppsspp.sh).
#   tools/build/overlay_host.sh <engine tree> [--check] [--overlay <src/host folder>]
#   --overlay: where the overlay is (default: this repository's src/host; in a host package: build/src/host)
# - src/host/*.h, *.cpp, *.c, core.cmake -> <tree>/src/host/ (a file is written only when its content changed,
#   so ninja rebuilds only what changed)
# - src/host/patches/mpo/*.patch to <tree>, src/host/patches/ppsspp/*.patch to <tree>/ext/ppsspp (sorted)
# - the applied set is recorded in <tree>/src/host/.overlay.stamp with a copy of each patch in
#   <tree>/src/host/.applied/: when the set changes, the old patches are reversed first, then the new set is
#   applied, and a file that comes out with the same content keeps its time (no needless rebuild).
# --check: exit 0 when the tree carries the current overlay, 1 otherwise (nothing written).
set -euo pipefail

ME=$(cd "$(dirname "$0")" && pwd)
TREE=${1:?usage: overlay_host.sh <engine tree> [--check] [--overlay <src/host folder>]}
shift
CHECK=0
SRC=""
while [ $# -gt 0 ]; do
	case "$1" in
	--check) CHECK=1; shift ;;
	--overlay) SRC=$2; shift 2 ;;
	*) echo "overlay_host: unknown option $1" >&2; exit 2 ;;
	esac
done
if [ -z "$SRC" ]; then
	for d in "$ME/../../src/host" "$ME/src/host" "$ME/../src/host"; do
		[ -f "$d/mpo_host.cpp" ] && { SRC=$d; break; }
	done
fi
[ -n "$SRC" ] && [ -f "$SRC/mpo_host.cpp" ] || { echo "overlay_host: no overlay (src/host with mpo_host.cpp): --overlay <folder>" >&2; exit 2; }
SRC=$(cd "$SRC" && pwd)
TREE=$(cd "$TREE" && pwd)
PP=$TREE/ext/ppsspp

[ -f "$TREE/src/game/mpo_game.cpp" ] || { echo "overlay_host: $TREE is not an engine tree (no src/game/mpo_game.cpp)" >&2; exit 2; }
[ -f "$PP/.mpo_patches.stamp" ] || { echo "overlay_host: $PP has no patch set (run tools/build/ci/checkout_ppsspp.sh in $TREE)" >&2; exit 2; }

DEST=$TREE/src/host
STAMP=$DEST/.overlay.stamp
APPLIED=$DEST/.applied

stamp_text() {
	for f in "$SRC"/*.h "$SRC"/*.cpp "$SRC"/*.c "$SRC"/core.cmake "$SRC"/patches/mpo/*.patch "$SRC"/patches/ppsspp/*.patch; do
		[ -f "$f" ] && echo "${f#"$SRC"/} $(sha256sum < "$f" | cut -c1-16)"
	done
}
WANT=$(stamp_text)

if [ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "$WANT" ]; then
	echo "overlay up to date in $TREE"
	exit 0
fi
if [ $CHECK = 1 ]; then
	echo "overlay not applied (or not current) in $TREE"
	exit 1
fi

# Files a patch touches (b/ side), relative to its tree.
touched() { sed -n 's#^+++ b/##p' "$1"; }

mkdir -p "$DEST"
KEEP=$(mktemp)
trap 'rm -f "$KEEP"' EXIT
# Content and time of every file the old and new sets touch, to give unchanged files their time back.
{
	for p in "$APPLIED"/mpo/*.patch "$SRC"/patches/mpo/*.patch; do
		[ -f "$p" ] && touched "$p" | sed "s#^#$TREE/#"
	done
	for p in "$APPLIED"/ppsspp/*.patch "$SRC"/patches/ppsspp/*.patch; do
		[ -f "$p" ] && touched "$p" | sed "s#^#$PP/#"
	done
} | sort -u | while read -r f; do
	[ -f "$f" ] && echo "$(sha256sum < "$f" | cut -c1-64) $(stat -c %Y "$f") $f"
done > "$KEEP"

# Reverse the set applied before (newest first).
if [ -d "$APPLIED" ]; then
	for p in $(ls -r "$APPLIED"/ppsspp/*.patch 2>/dev/null); do
		git -C "$PP" apply -R --whitespace=nowarn "$p" || { echo "overlay_host: cannot reverse $p in $PP (tree changed by hand?)" >&2; exit 1; }
		echo "reversed ppsspp/$(basename "$p")"
	done
	for p in $(ls -r "$APPLIED"/mpo/*.patch 2>/dev/null); do
		(cd "$TREE" && git apply -R --whitespace=nowarn "$p") || { echo "overlay_host: cannot reverse $p in $TREE" >&2; exit 1; }
		echo "reversed mpo/$(basename "$p")"
	done
	rm -rf "$APPLIED"
fi
rm -f "$STAMP"

# Our sources (written only when changed).
for f in "$SRC"/*.h "$SRC"/*.cpp "$SRC"/*.c "$SRC"/core.cmake; do
	[ -f "$f" ] || continue
	t=$DEST/$(basename "$f")
	cmp -s "$f" "$t" 2>/dev/null || cp "$f" "$t"
done

# The patches, then a copy of each for the next reversal.
mkdir -p "$APPLIED/mpo" "$APPLIED/ppsspp"
for p in "$SRC"/patches/mpo/*.patch; do
	[ -f "$p" ] || continue
	(cd "$TREE" && git apply --whitespace=nowarn "$p") || { echo "overlay_host: patch does not apply: $p" >&2; exit 1; }
	cp "$p" "$APPLIED/mpo/"
	echo "applied mpo/$(basename "$p")"
done
for p in "$SRC"/patches/ppsspp/*.patch; do
	[ -f "$p" ] || continue
	git -C "$PP" apply --whitespace=nowarn "$p" || { echo "overlay_host: patch does not apply: $p" >&2; exit 1; }
	cp "$p" "$APPLIED/ppsspp/"
	echo "applied ppsspp/$(basename "$p")"
done

kept=0
while read -r sum mtime f; do
	if [ -f "$f" ] && [ "$(sha256sum < "$f" | cut -c1-64)" = "$sum" ]; then
		touch -d "@$mtime" "$f"
		kept=$((kept + 1))
	fi
done < "$KEEP"
echo "$WANT" > "$STAMP"
echo "overlay applied to $TREE ($kept patched files unchanged, time kept)"
