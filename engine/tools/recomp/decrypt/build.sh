#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# Builds work/recomp/tools/decrypt_prx and decrypts every ~SCE/~PSP module of the given discs into
# work/recomp/<DISC>/decrypted/.   build.sh ULUS10290 [...]
# The main program is the plain BOOT.BIN. A PSN copy has zeros there: it is taken from EBOOT.BIN, the same program encrypted.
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
	sys=$ROOT/games/fs/$d/PSP_GAME/SYSDIR
	if [ "$(head -c 4 "$sys/BOOT.BIN" 2>/dev/null | od -An -tx1 | tr -d ' \n')" != 7f454c46 ]; then
		case "$(head -c 4 "$sys/EBOOT.BIN" | od -An -tx1 | tr -d ' \n')" in
		7f454c46) cp "$sys/EBOOT.BIN" "$sys/BOOT.BIN.new" ;;
		*) "$T/decrypt_prx" "$sys/EBOOT.BIN" "$sys/BOOT.BIN.new" ;;
		esac
		mv "$sys/BOOT.BIN.new" "$sys/BOOT.BIN"
		echo "$d: main program taken from EBOOT.BIN"
	fi
	echo "$d: main program $(sha256sum < "$sys/BOOT.BIN" | cut -c1-16)"
	for f in "$ROOT/games/fs/$d/PSP_GAME/USRDIR/modules/"*.prx; do
		if [ "$(head -c 4 "$f")" = "~SCE" ] || [ "$(head -c 4 "$f")" = "~PSP" ]; then
			"$T/decrypt_prx" "$f" "$out/$(basename "$f")"
		fi
	done
done
