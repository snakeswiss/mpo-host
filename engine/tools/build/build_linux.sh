#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# Linux x86_64 build of PPSSPPHeadless with the engine's core, from the patched PPSSPP tree.
# Usage: tools/build/build_linux.sh [jobs] [gen dirs]
#   PPSSPP_TREE (default ext/ppsspp), BUILD_DIR (default $PPSSPP_TREE/build-linux),
#   NINJA_TARGETS (default PPSSPPHeadless; build.ninja: configure only)
set -eu

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
# GCC takes __DATE__ / __TIME__ from this (UTC); default 0 keeps rebuilds bit-identical.
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-0}"
JOBS=${1:-2}
GEN=${2:-${MPO_RECOMP_GEN_DIRS:-}}
SRC=${PPSSPP_TREE:-$ROOT/ext/ppsspp}
BUILD=${BUILD_DIR:-$SRC/build-linux}
"$ROOT/tools/build/prepare_ppsspp_tree.sh" "$SRC"

cmake -S "$SRC" -B "$BUILD" -G Ninja -U 'FFmpeg_*' -DMPO_PRODUCT=OFF \
	-DCMAKE_BUILD_TYPE=Release \
	-DHEADLESS=ON -DHEADLESS_CROSS=ON \
	-DCMAKE_CXX_STANDARD_LIBRARIES="-lGL -lEGL -lX11 -lpthread -ldl" \
	-DCMAKE_EXE_LINKER_FLAGS="-Wl,--no-as-needed" \
	-DMPO_FRONTEND_DIR="" \
	-DUSE_DISCORD=OFF \
	-DMPO_ROOT="$ROOT" \
	-DCMAKE_PROJECT_INCLUDE="$ROOT/tools/build/release-flags.cmake" \
	-DMPO_RECOMP_GEN_DIRS="$GEN"
# shellcheck disable=SC2086
nice -n 19 ninja -C "$BUILD" -j "$JOBS" ${NINJA_TARGETS:-PPSSPPHeadless}
