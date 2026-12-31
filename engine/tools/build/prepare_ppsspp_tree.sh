#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# Make a patched PPSSPP source tree for a build, without touching ext/ppsspp:
# a git worktree of ext/ppsspp at the pinned commit, submodules symlinked from ext/ppsspp,
# then the engine's patch (src/runtime/ppsspp-patches/*.patch).
# Usage: tools/build/prepare_ppsspp_tree.sh <dest dir> [--reset]
#   The applied set is recorded in <dest>/.mpo_patches.stamp (names + sha256). When a patch file
#   changed, every modified tracked file (not the submodule links) is restored and the whole set is
#   applied again; --reset forces that. A file that comes out with the same content keeps its
#   mtime, so ninja rebuilds only what really changed. <dest dir> = ext/ppsspp itself (the project's
#   tree, or a CI clone patched by ci/checkout_ppsspp.sh) is never reset, only checked.
set -eu

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
UP=$ROOT/ext/ppsspp
DEST=${1:?usage: prepare_ppsspp_tree.sh <dest dir> [--reset]}
COMMIT=$(cat "$ROOT/src/runtime/ppsspp-patches/UPSTREAM_COMMIT")

patch_list() {
	for p in "$ROOT"/src/runtime/ppsspp-patches/*.patch; do
		[ -f "$p" ] && echo "$p"
	done
}
# The files a patch creates: "--- /dev/null" (git and plain diffs), or a plain diff whose first
# hunk of the file starts at -0,0 with no "new file mode".
created_files() {
	awk '
		/^diff --git /{ nf = 0; next }
		/^new file mode/{ nf = 1; next }
		/^--- /{ dn = ($2 == "/dev/null"); next }
		/^\+\+\+ /{ f = $2; sub(/^b\//, "", f); first = 1
			if (dn || nf) { print f; first = 0 }
			nf = 0; next }
		/^@@ /{ if (first && $2 == "-0,0") print f; first = 0 }' "$1"
}
stamp_text() {
	for p in $(patch_list); do
		echo "$(basename "$p") $(sha256sum "$p" | cut -c1-16)"
	done
}

# git -C "$UP" would read a relative destination from inside ext/ppsspp: make it absolute first.
case "$DEST" in /*) ;; *) DEST=$(pwd)/$DEST ;; esac
if [ ! -e "$DEST/.git" ]; then
	git -C "$UP" worktree add --detach "$DEST" "$COMMIT"
fi
cd "$DEST"
DEST=$(pwd)
STAMP=$DEST/.mpo_patches.stamp
WANT=$(stamp_text)

if [ "$(pwd -P)" = "$(cd "$UP" && pwd -P)" ]; then
	if [ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "$WANT" ]; then
		echo "patches up to date in $DEST"
	else
		echo "WARNING: $DEST is ext/ppsspp itself: not resetting it; its patches may differ from the current set" >&2
	fi
	exit 0
fi

# Empty submodule dirs of the worktree become links to ext/ppsspp's checkouts.
for s in $(git -C "$UP" submodule status | grep -v '^-' | awk '{print $2}'); do
	if [ ! -L "$s" ] && rmdir "$s" 2>/dev/null; then
		ln -s "$UP/$s" "$s"
	fi
done

if [ "${2:-}" != "--reset" ] && [ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "$WANT" ]; then
	echo "patches up to date in $DEST"
	exit 0
fi

# Content and mtime of every file of the old set, to give unchanged files their mtime back.
mkdir -p "$ROOT/work/build"
KEEP=$(mktemp "$ROOT/work/build/prepare_keep.XXXXXX")
trap 'rm -f "$KEEP"' EXIT
{
	git diff --name-only --diff-filter=M
	for p in $(patch_list); do
		created_files "$p"
	done
} | sort -u | while read -r f; do
	if [ -f "$f" ]; then echo "$(sha256sum < "$f" | cut -c1-64) $(stat -c %Y "$f") $f"; fi
done > "$KEEP"

# Restore every modified tracked file (submodule links show as type changes, not M), and remove
# the untracked files the patches create (new files in a previous version of the set).
for f in $(git diff --name-only --diff-filter=M); do
	git checkout -- "$f"
done
for p in $(patch_list); do
	created_files "$p"
done | while read -r f; do
	if [ -f "$f" ] && ! git ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then
		rm -f -- "$f"
	fi
done
rm -f "$STAMP"
for p in $(patch_list); do
	if ! git apply "$p"; then
		echo "patch does not apply: $p" >&2
		exit 1
	fi
	echo "applied $(basename "$p")"
done
kept=0
while read -r sum mtime f; do
	if [ -f "$f" ] && [ "$(sha256sum < "$f" | cut -c1-64)" = "$sum" ]; then
		touch -d "@$mtime" "$f"
		kept=$((kept + 1))
	fi
done < "$KEEP"
echo "$kept patched files unchanged (mtime kept)"
echo "$WANT" > "$STAMP"
