#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# Clone PPSSPP at the pinned commit into ext/ppsspp, check out its submodules (FFmpeg only
# partially: the prebuilt libraries for the given paths),
# then apply the engine's patch. Run from the engine's folder.
#   tools/build/ci/checkout_ppsspp.sh /linux/x86_64/
set -euo pipefail

export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

COMMIT=$(cat src/runtime/ppsspp-patches/UPSTREAM_COMMIT)
DEST=ext/ppsspp
mkdir -p ext
if [ ! -d "$DEST/.git" ]; then
	git init -q "$DEST"
	git -C "$DEST" remote add origin https://github.com/hrydgard/ppsspp.git
fi
git -C "$DEST" fetch -q --depth 1 origin "$COMMIT"
git -C "$DEST" checkout -q FETCH_HEAD

cd "$DEST"
others=$(git config -f .gitmodules --get-regexp '^submodule\..*\.path$' | awk '$2 != "ffmpeg" && $2 != "pspautotests" && $2 != "frametests" && $2 != "ext/oboe" {print $2}')
# shellcheck disable=SC2086
git submodule update --init --recursive --depth 1 --jobs 8 -- $others

sha=$(git rev-parse HEAD:ffmpeg)
url=$(git config -f .gitmodules submodule.ffmpeg.url)
rm -rf ffmpeg
git init -q ffmpeg
git -C ffmpeg remote add origin "$url"
git -C ffmpeg sparse-checkout set --no-cone '/*.h' '/lib*/**/*.h' "$@"
git -C ffmpeg fetch -q --depth 1 --filter=blob:none origin "$sha"
git -C ffmpeg checkout -q FETCH_HEAD
cd ../..

: > "$DEST/.mpo_patches.stamp"
for p in src/runtime/ppsspp-patches/*.patch; do
	[ -f "$p" ] || continue
	git -C "$DEST" apply --whitespace=nowarn "$PWD/$p"
	echo "applied $p"
	echo "$(basename "$p") $(sha256sum "$p" | cut -c1-16)" >> "$DEST/.mpo_patches.stamp"
done
