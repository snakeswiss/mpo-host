#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# Builds work/recomp/tools/decrypt_prx and decrypts every ~SCE/~PSP module of the given discs into
# work/recomp/<DISC>/decrypted/.   build.sh ULUS10290 [...]
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
S=$ROOT/ext/ppsspp
B=$S/build-headless
T=$ROOT/work/recomp/tools
mkdir -p "$T"
INC="-I$S -I$S/ext -I$S/Common -I$B/Core -I$B/include"
nice -n 19 g++ -std=gnu++17 -O1 $INC -c "$HERE/decrypt_prx.cpp" -o "$T/decrypt_prx.o"
g++ -o "$T/decrypt_prx" "$T/decrypt_prx.o" "$B/Core/CMakeFiles/Core.dir/ELF/PrxDecrypter.cpp.o" "$B/lib/libkirk.a" -lz
for d in "$@"; do
	out=$ROOT/work/recomp/$d/decrypted
	mkdir -p "$out"
	for f in "$ROOT/games/fs/$d/PSP_GAME/USRDIR/modules/"*.prx; do
		if [ "$(head -c 4 "$f")" = "~SCE" ] || [ "$(head -c 4 "$f")" = "~PSP" ]; then
			"$T/decrypt_prx" "$f" "$out/$(basename "$f")"
		fi
	done
done
