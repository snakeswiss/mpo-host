#!/bin/sh
# Build mpo_navtool (the NAV library + Recast/Detour) into $1 (default /opt/mpohost/dev/nav/bin).
# Heavy work on the shared machine: nice and the shared lock (the project's notes).
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-/opt/mpohost/dev/nav/bin}
mkdir -p "$OUT/obj"
SRC="mpo_geom.cpp mpo_nav.cpp mpo_navdata.cpp mpo_navtool.cpp recast/Recast.cpp recast/RecastAlloc.cpp recast/RecastArea.cpp recast/RecastAssert.cpp
recast/RecastContour.cpp recast/RecastFilter.cpp recast/RecastLayers.cpp recast/RecastMesh.cpp recast/RecastMeshDetail.cpp
recast/RecastRasterization.cpp recast/RecastRegion.cpp recast/DetourAlloc.cpp recast/DetourAssert.cpp recast/DetourCommon.cpp
recast/DetourNavMesh.cpp recast/DetourNavMeshBuilder.cpp recast/DetourNavMeshQuery.cpp recast/DetourNode.cpp"
OBJS=""
for s in $SRC; do
    o="$OUT/obj/$(echo "$s" | tr / _ | sed 's/\.cpp$/.o/')"
    stale=0
    [ ! -f "$o" ] || [ "$HERE/$s" -nt "$o" ] && stale=1
    case "$s" in mpo_*) for h in mpo_nav.h mpo_geom.h mpo_navdata.h; do [ "$HERE/$h" -nt "$o" ] && stale=1; done ;; esac
    if [ $stale = 1 ]; then
        flock /opt/mpohost/dev/heavy.lock nice -n 15 g++ -std=c++17 -O2 -g -Wall -Wno-unused-function -ffile-prefix-map="$HERE"=nav -I"$HERE" -c "$HERE/$s" -o "$o"
    fi
    OBJS="$OBJS $o"
done
flock /opt/mpohost/dev/heavy.lock nice -n 15 g++ -o "$OUT/mpo_navtool.new" $OBJS
mv -f "$OUT/mpo_navtool.new" "$OUT/mpo_navtool"
echo "built $OUT/mpo_navtool"
