#!/bin/bash
# Builds "MPO Host.exe" (Windows x64, one file) on Linux with mingw-w64:
#   Dear ImGui 1.91.5 (Win32 + Direct3D 11), libssh2 1.11.1 and OpenSSL 3.0.15 (static), stb (third_party/).
# The sources are fetched once into $DEPS/src (default: panel/deps, never committed; shared with
# build_linux.sh) and the libraries built into $DEPS/win64.
#   bash panel/build.sh                 -> $OUT/MPO Host.exe, $OUT/MPO_Host_build-1.00_windows.zip
#   DEPS_ONLY=1 bash panel/build.sh     (the libraries only)
# OUT defaults to panel/build. JOBS=1 or 2 on a small machine. SERVER_PKG=<folder>: the server package, as server.tar.gz.
# Needs: x86_64-w64-mingw32-gcc/g++/windres (GCC 13 or later), perl, make, git, python3, zip.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${OUT:-$HERE/build}
DEPS=${DEPS:-$HERE/deps}
JOBS=${JOBS:-$(nproc)}
T=x86_64-w64-mingw32
CC=$T-gcc CXX=$T-g++ AR=$T-ar WINDRES=$T-windres STRIP=$T-strip
for t in "$CC" "$CXX" "$WINDRES" perl make git python3; do command -v "$t" >/dev/null || { echo "build.sh: $t is missing"; exit 1; }; done
S=$DEPS/src B=$DEPS/build-win64 W=$DEPS/win64-2      # (-2: libraries without this machine's paths)
mkdir -p "$S" "$B" "$W/lib" "$W/include"

# no path of the building machine in what is shipped: the compiler writes these folders as nothing, OpenSSL gets a neutral prefix
MAP="-ffile-prefix-map=$S/= -ffile-prefix-map=$HERE/=panel/ -ffile-prefix-map=$OUT/="
clean() { local d; for d in "$HERE" "$DEPS" "$OUT"; do if grep -aqF -- "$d/" "$1"; then echo "$1 holds this machine's path $d"; exit 1; fi; done; }
fetch() {   # repository, tag, folder
    [ -d "$3" ] || git -c advice.detachedHead=false clone -q --depth 1 --branch "$2" "$1" "$3"
}
fetch https://github.com/ocornut/imgui.git v1.91.5 "$S/imgui"
fetch https://github.com/openssl/openssl.git openssl-3.0.15 "$S/openssl"
fetch https://github.com/libssh2/libssh2.git libssh2-1.11.1 "$S/libssh2"

# OpenSSL: libcrypto and libssl only, no DLLs, built out of its tree
if [ ! -f "$W/lib/libcrypto.a" ]; then
    echo "== OpenSSL (win64)"
    rm -rf "$B/openssl" && mkdir -p "$B/openssl"
    (cd "$B/openssl" && "$S/openssl/Configure" mingw64 no-shared no-tests no-legacy no-engine no-module no-dso no-ui-console \
        --cross-compile-prefix=$T- --prefix=/usr/local --openssldir=/usr/local/ssl --libdir=lib >/dev/null && make -j"$JOBS" build_libs >/dev/null &&
        make install_dev DESTDIR="$B/openssl/stage" >/dev/null && cp -r stage/usr/local/include stage/usr/local/lib "$W/")
    rm -rf "$B/openssl"
fi

# libssh2: its sources with the OpenSSL back end (crypto.c includes openssl.c)
if [ ! -f "$W/lib/libssh2.a" ]; then
    echo "== libssh2 (win64)"
    L=$S/libssh2 O=$B/libssh2
    mkdir -p "$O"
    for f in "$L"/src/*.c; do
        case $(basename "$f") in openssl.c|wincng.c|mbedtls.c|libgcrypt.c|os400qc3.c) continue ;; esac
        $CC -O2 $MAP -DLIBSSH2_OPENSSL -DLIBSSH2_LIBRARY -I"$L/include" -I"$W/include" -c "$f" -o "$O/$(basename "${f%.c}").o"
    done
    rm -f "$W/lib/libssh2.a"; $AR rcs "$W/lib/libssh2.a" "$O"/*.o
    cp "$L"/include/libssh2*.h "$W/include/"
    rm -rf "$O"
fi
[ "${DEPS_ONLY:-0}" = 1 ] && { echo "deps ready in $W"; exit 0; }
mkdir -p "$OUT/obj" "$OUT/gen"
if [ "$(cat "$OUT/obj/flags" 2>/dev/null)" != "$MAP" ]; then rm -f "$OUT"/obj/*.o; echo "$MAP" > "$OUT/obj/flags"; fi     # (objects made with other paths)

# Dear ImGui, with one change: lines may wrap after any Japanese character (imgui_wrap.py)
I=$OUT/imgui
mkdir -p "$I"
cp "$S"/imgui/*.h "$S"/imgui/*.cpp "$S"/imgui/backends/imgui_impl_win32.* "$S"/imgui/backends/imgui_impl_dx11.* "$I/"
python3 "$HERE/imgui_wrap.py" "$I/imgui_draw.cpp"

# the strings of the 11 languages
python3 "$HERE/i18n/gen_i18n.py" "$OUT/gen/i18n_table.inc"

IMCFG="-DIMGUI_USER_CONFIG=\"imgui_user.h\" -I$HERE/src"
CXXFLAGS="-O2 -std=c++17 $MAP -DNOMINMAX -DUNICODE -D_UNICODE -D__USE_MINGW_ANSI_STDIO=1 $IMCFG -I$OUT/gen -I$HERE/src -I$I -I$W/include -I$HERE/third_party/stb -Wall -Wno-unused-function"
echo "== MPO Host.exe"
objs=()
# again only when the source, a header of src/ or a table that this source includes is newer than its object (no header includes a table)
stale() {
    [ -f "$2" ] && [ ! "$1" -nt "$2" ] && [ -z "$(find "$HERE/src" -name '*.h' -newer "$2" -print -quit)" ] || return 0
    local t; for t in $(grep -oE '^#include "[A-Za-z0-9_]+\.inc"' "$1" | cut -d'"' -f2); do
        [ -z "$(find "$HERE/src" "$OUT/gen" -name "$t" -newer "$2" -print -quit)" ] || return 0; done
    return 1
}
for f in "$I"/imgui.cpp "$I"/imgui_draw.cpp "$I"/imgui_tables.cpp "$I"/imgui_widgets.cpp "$I"/imgui_impl_win32.cpp "$I"/imgui_impl_dx11.cpp; do
    o=$OUT/obj/$(basename "${f%.cpp}").o
    [ -f "$o" ] || $CXX -O2 -std=c++17 $MAP -DNOMINMAX -DUNICODE -D_UNICODE $IMCFG -I"$I" -c "$f" -o "$o"
    objs+=("$o")
done
# (*_posix.cpp and main_glfw.cpp are the Linux build's: nothing in them for Windows)
for f in "$HERE"/src/*.cpp; do
    o=$OUT/obj/$(basename "${f%.cpp}").o
    if stale "$f" "$o"; then
        $CXX $CXXFLAGS -c "$f" -o "$o"
    fi
    objs+=("$o")
done
(cd "$HERE/res" && $WINDRES -O coff app.rc -o "$OUT/obj/app.res.o")
$CXX -O2 -static -static-libgcc -static-libstdc++ -municode -mwindows -o "$OUT/MPO Host.exe" "${objs[@]}" "$OUT/obj/app.res.o" \
    -L"$W/lib" -lssh2 -lssl -lcrypto -ld3d11 -ldxgi -ld3dcompiler_47 -ldwmapi -lwindowscodecs -limm32 -lws2_32 -lcrypt32 -lbcrypt \
    -lole32 -loleaut32 -lshell32 -luuid -luser32 -lgdi32 -ladvapi32 -lwinmm
$STRIP "$OUT/MPO Host.exe"
clean "$OUT/MPO Host.exe"
ls -la "$OUT/MPO Host.exe"

# the folder to unzip anywhere: the program, the guides, the licenses
VER=$(sed -n 's/^#define MPOHOST_VERSION "build \([^"]*\)".*/\1/p' "$HERE/src/version.h")
D="$OUT/package/MPO Host"
rm -rf "$OUT/package"
mkdir -p "$D/licenses"
cp "$OUT/MPO Host.exe" "$D/"
sed 's/$/\r/' "$HERE/guide/README.txt" > "$D/README.txt"; sed 's/$/\r/' "$HERE/i18n/guide_fr.txt" > "$D/LISEZMOI.txt"      # the guide, English and French
# the server package (host/make_package.sh's folder: install.sh and the host's scripts), when given: SERVER and QUICK
# SETUP send it from server.tar.gz next to the program (one archive: its files' modes are kept on Windows too)
if [ -n "${SERVER_PKG:-}" ]; then
    [ -f "$SERVER_PKG/install.sh" ] || { echo "SERVER_PKG: no install.sh in $SERVER_PKG"; exit 1; }
    tar -C "$SERVER_PKG" --owner=0 --group=0 --sort=name --exclude=__pycache__ -czf "$D/server.tar.gz" .
    head -n 1 "$SERVER_PKG/VERSION" > "$D/server.version"      # (the program compares it with the server's)
fi
cp "$HERE/../LICENSE" "$D/licenses/MPO-Host-GPL2.txt"
cp "$HERE/fonts/OFL-BarlowCondensed.txt" "$D/licenses/BarlowCondensed-OFL.txt"
cp "$HERE/fonts/OFL-MPLUS1p.txt" "$D/licenses/MPLUS1p-OFL.txt"
cp "$HERE/fonts/OFL-FiraSans.txt" "$D/licenses/Fira-OFL.txt"           # Fira Mono, Fira Sans Condensed
cp "$S/imgui/LICENSE.txt" "$D/licenses/DearImGui-MIT.txt"
cp "$S/libssh2/COPYING" "$D/licenses/libssh2-BSD.txt"
cp "$S/openssl/LICENSE.txt" "$D/licenses/OpenSSL-Apache2.txt"
cp "$HERE/third_party/stb/LICENSE" "$D/licenses/stb-MIT.txt"
rm -f "$OUT/MPO_Host_build-${VER}_windows.zip"
if command -v zip >/dev/null; then (cd "$OUT/package" && zip -qr "$OUT/MPO_Host_build-${VER}_windows.zip" "MPO Host")
else python3 -c "import shutil,sys; shutil.make_archive(sys.argv[1], 'zip', sys.argv[2], 'MPO Host')" "$OUT/MPO_Host_build-${VER}_windows" "$OUT/package"; fi
rm -rf "$OUT/package"
ls -la "$OUT/MPO_Host_build-${VER}_windows.zip"
