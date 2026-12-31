#!/bin/sh
# Builds navserve (brain/native/navserve.cpp + the NAV library objects of nav/build.sh) into $1
# (default /opt/mpohost/dev/brain/bin). nav/build.sh first brings the NAV objects up to date (it compiles what is older
# than its source: objects from before a fix of the collision reader would answer without floors); NAVOBJ=DIR takes
# objects built elsewhere as they are.
# It runs on systems older than the one that links it, as mpo-host does (the project's notes): glibc 2.35 and up, with the
# C++ library inside.
# Heavy work on the shared machine: nice and the shared lock (the project's notes).
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
NAV=$(cd "$HERE/../../nav" && pwd)
OUT=${1:-/opt/mpohost/dev/brain/bin}
mkdir -p "$OUT"
[ -n "$NAVOBJ" ] || { sh "$NAV/build.sh"; NAVOBJ=/opt/mpohost/dev/nav/bin/obj; }
OBJS=$(ls "$NAVOBJ"/*.o | grep -v mpo_navtool.o)
flock /opt/mpohost/dev/heavy.lock nice -n 15 g++ -std=c++17 -O2 -Wall -ffile-prefix-map="$HERE"=native -ffile-prefix-map="$NAV"=nav -I"$NAV" -c "$HERE/navserve.cpp" -o "$OUT/navserve.o"
gcc -O2 -Wall -Wno-builtin-declaration-mismatch -c "$HERE/../../src/host/glibc235.c" -o "$OUT/glibc235.o"
flock /opt/mpohost/dev/heavy.lock nice -n 15 g++ -static-libstdc++ -static-libgcc -Wl,--as-needed -o "$OUT/navserve.new" "$OUT/navserve.o" "$OUT/glibc235.o" $OBJS
mv -f "$OUT/navserve.new" "$OUT/navserve"
echo "built $OUT/navserve"
