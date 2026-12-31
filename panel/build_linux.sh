#!/bin/bash
# Builds MPO Host for Linux (x86_64 or arm64, the machine's own), natively:
#   Dear ImGui 1.91.5 (GLFW + OpenGL 3), GLFW 3.4 (X11), libssh2 1.11.1 and OpenSSL 3.0.15 (static),
#   miniaudio and stb (third_party/). The fonts, the logo and the icon are built into the program.
# The four are fetched once into $DEPS/src (default: panel/deps, never committed) and built into
# $DEPS/linux (OpenSSL out of its source tree, so the Windows build can share the sources).
#   bash panel/build_linux.sh  -> $OUT/MPO-Host, $OUT/MPO_Host_build-1.00_linux-<arch>.tar.gz
# (MPO-Host, as the Windows program's "MPO Host.exe": the server's game program is mpo-host)
#   DEPS_ONLY=1 bash panel/build_linux.sh   (the libraries only)
# OUT defaults to panel/build-linux. JOBS=1 or 2 on a small machine. SERVER_PKG=<folder>: the server package, as server.tar.gz.
# Needs: gcc and g++ (C++17), cmake, make, perl, git, python3, the X11 headers (Debian, Ubuntu:
# libx11-dev libxrandr-dev libxinerama-dev libxcursor-dev libxi-dev libxext-dev).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${OUT:-$HERE/build-linux}
DEPS=${DEPS:-$HERE/deps}
JOBS=${JOBS:-$(nproc)}
CC=${CC:-gcc}
CXX=${CXX:-g++}
ARCH=$(uname -m)
for t in "$CC" "$CXX" cmake make perl git python3 strip; do command -v "$t" >/dev/null || { echo "build_linux.sh: $t is missing"; exit 1; }; done
S=$DEPS/src B=$DEPS/build-linux P=$DEPS/linux-2      # (-2: libraries without this machine's paths)
mkdir -p "$S" "$B" "$P"

# no path of the building machine in what is shipped: the compiler writes these folders as nothing, OpenSSL gets a neutral prefix
MAP="-ffile-prefix-map=$S/= -ffile-prefix-map=$HERE/=panel/ -ffile-prefix-map=$OUT/="
clean() { local d; for d in "$HERE" "$DEPS" "$OUT"; do if grep -aqF -- "$d/" "$1"; then echo "$1 holds this machine's path $d"; exit 1; fi; done; }
fetch() {   # repository, tag, folder
    [ -d "$3" ] || git -c advice.detachedHead=false clone -q --depth 1 --branch "$2" "$1" "$3"
}
fetch https://github.com/ocornut/imgui.git v1.91.5 "$S/imgui"
fetch https://github.com/glfw/glfw.git 3.4 "$S/glfw"
fetch https://github.com/openssl/openssl.git openssl-3.0.15 "$S/openssl"
fetch https://github.com/libssh2/libssh2.git libssh2-1.11.1 "$S/libssh2"

# OpenSSL: libcrypto and libssl only, no shared libraries, built out of its tree
if [ ! -f "$P/lib/libcrypto.a" ]; then
    echo "== OpenSSL (linux)"
    rm -rf "$B/openssl" && mkdir -p "$B/openssl"
    (cd "$B/openssl" && "$S/openssl/Configure" no-shared no-tests no-legacy no-engine no-module no-dso no-ui-console \
        --prefix=/usr/local --openssldir=/usr/local/ssl --libdir=lib >/dev/null && make -j"$JOBS" build_libs >/dev/null &&
        make install_dev DESTDIR="$B/openssl/stage" >/dev/null && cp -r stage/usr/local/include stage/usr/local/lib "$P/")
    rm -rf "$B/openssl"
fi

# libssh2 with the OpenSSL back end
if [ ! -f "$P/lib/libssh2.a" ]; then
    echo "== libssh2 (linux)"
    cmake -S "$S/libssh2" -B "$B/libssh2" -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_FLAGS="$MAP" -DCMAKE_INSTALL_PREFIX="$P" -DCMAKE_INSTALL_LIBDIR=lib \
        -DBUILD_SHARED_LIBS=OFF -DBUILD_STATIC_LIBS=ON -DCRYPTO_BACKEND=OpenSSL -DOPENSSL_ROOT_DIR="$P" -DOPENSSL_USE_STATIC_LIBS=TRUE \
        -DENABLE_ZLIB_COMPRESSION=OFF -DBUILD_EXAMPLES=OFF -DBUILD_TESTING=OFF >/dev/null
    cmake --build "$B/libssh2" -j "$JOBS" >/dev/null
    cmake --install "$B/libssh2" >/dev/null
    rm -rf "$B/libssh2"
fi

# GLFW for X11 (on a Wayland desktop through XWayland)
if [ ! -f "$P/lib/libglfw3.a" ]; then
    echo "== GLFW (linux)"
    cmake -S "$S/glfw" -B "$B/glfw" -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_FLAGS="$MAP" -DCMAKE_INSTALL_PREFIX="$P" -DCMAKE_INSTALL_LIBDIR=lib \
        -DBUILD_SHARED_LIBS=OFF -DGLFW_BUILD_EXAMPLES=OFF -DGLFW_BUILD_TESTS=OFF -DGLFW_BUILD_DOCS=OFF \
        -DGLFW_BUILD_X11=ON -DGLFW_BUILD_WAYLAND=OFF >/dev/null
    cmake --build "$B/glfw" -j "$JOBS" >/dev/null
    cmake --install "$B/glfw" >/dev/null
    rm -rf "$B/glfw"
fi
[ "${DEPS_ONLY:-0}" = 1 ] && { echo "deps ready in $P"; exit 0; }
mkdir -p "$OUT/obj" "$OUT/gen"
if [ "$(cat "$OUT/obj/flags" 2>/dev/null)" != "$MAP" ]; then rm -f "$OUT"/obj/*.o; echo "$MAP" > "$OUT/obj/flags"; fi     # (objects made with other paths)

# Dear ImGui, with one change: lines may wrap after any Japanese character (imgui_wrap.py)
I=$OUT/imgui
mkdir -p "$I"
cp "$S"/imgui/*.h "$S"/imgui/*.cpp "$S"/imgui/backends/imgui_impl_glfw.* "$S"/imgui/backends/imgui_impl_opengl3.* \
   "$S"/imgui/backends/imgui_impl_opengl3_loader.h "$I/"
python3 "$HERE/imgui_wrap.py" "$I/imgui_draw.cpp"

# the strings of the 11 languages; the fonts, the logo and the icon (res/app.rc) in a source file
python3 "$HERE/i18n/gen_i18n.py" "$OUT/gen/i18n_table.inc"
python3 "$HERE/res/embed.py" "$OUT/gen/resources.cpp"

IMCFG="-DIMGUI_USER_CONFIG=\"imgui_user.h\" -I$HERE/src"
CXXFLAGS="-O2 -std=c++17 -pthread $MAP $IMCFG -I$OUT/gen -I$HERE/src -I$I -I$P/include -I$HERE/third_party/miniaudio -I$HERE/third_party/stb -Wall -Wno-unused-function"
echo "== MPO-Host"
objs=()
# again only when the source, a header of src/ or a table that this source includes is newer than its object (no header includes a table)
stale() {
    [ -f "$2" ] && [ ! "$1" -nt "$2" ] && [ -z "$(find "$HERE/src" -name '*.h' -newer "$2" -print -quit)" ] || return 0
    local t; for t in $(grep -oE '^#include "[A-Za-z0-9_]+\.inc"' "$1" | cut -d'"' -f2); do
        [ -z "$(find "$HERE/src" "$OUT/gen" -name "$t" -newer "$2" -print -quit)" ] || return 0; done
    return 1
}
for f in "$I"/imgui.cpp "$I"/imgui_draw.cpp "$I"/imgui_tables.cpp "$I"/imgui_widgets.cpp "$I"/imgui_impl_glfw.cpp "$I"/imgui_impl_opengl3.cpp; do
    o=$OUT/obj/$(basename "${f%.cpp}").o
    [ -f "$o" ] || $CXX -O2 -std=c++17 $MAP -DGLFW_INCLUDE_NONE $IMCFG -I"$I" -I"$P/include" -c "$f" -o "$o"
    objs+=("$o")
done
# (main_win.cpp and *_win.cpp are Windows': nothing in them here)
for f in "$HERE"/src/*.cpp "$OUT/gen/resources.cpp"; do
    o=$OUT/obj/$(basename "${f%.cpp}").o
    if stale "$f" "$o"; then
        $CXX $CXXFLAGS -c "$f" -o "$o"
    fi
    objs+=("$o")
done
rm -f "$OUT/mpo-host"                     # (the name before 15/12)
$CXX -O2 -pthread -o "$OUT/MPO-Host" "${objs[@]}" -L"$P/lib" -lglfw3 -lssh2 -lssl -lcrypto -ldl -lm -lrt -static-libgcc -static-libstdc++
strip "$OUT/MPO-Host"
clean "$OUT/MPO-Host"
ls -la "$OUT/MPO-Host"

# the folder to unpack anywhere: the program, its icon, the guides, the licenses
VER=$(sed -n 's/^#define MPOHOST_VERSION "build \([^"]*\)".*/\1/p' "$HERE/src/version.h")
D="$OUT/package/MPO Host"
rm -rf "$OUT/package"
mkdir -p "$D/licenses"
cp "$OUT/MPO-Host" "$D/"
python3 "$HERE/res/embed.py" --icon 256 "$D/MPO-Host.png"
cp "$HERE/guide/README.txt" "$D/"; cp "$HERE/i18n/guide_fr.txt" "$D/LISEZMOI.txt"      # the guide, English and French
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
cp "$S/glfw/LICENSE.md" "$D/licenses/GLFW-zlib.txt"
cp "$S/libssh2/COPYING" "$D/licenses/libssh2-BSD.txt"
cp "$S/openssl/LICENSE.txt" "$D/licenses/OpenSSL-Apache2.txt"
cp "$HERE/third_party/miniaudio/LICENSE" "$D/licenses/miniaudio-MIT0.txt"
cp "$HERE/third_party/stb/LICENSE" "$D/licenses/stb-MIT.txt"
tar -C "$OUT/package" --owner=0 --group=0 -czf "$OUT/MPO_Host_build-${VER}_linux-$ARCH.tar.gz" "MPO Host"
rm -rf "$OUT/package"
ls -la "$OUT/MPO_Host_build-${VER}_linux-$ARCH.tar.gz"
