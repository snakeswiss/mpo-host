# SPDX-License-Identifier: GPL-2.0-or-later
# MPO Host: the host-only build's module in Core (roles, pacer, brain channel). Copied into the engine's tree as
# src/host/ by tools/build/overlay_host.sh; Core/CMakeLists.txt includes it (src/host/patches/ppsspp/0001).
target_sources(Core PRIVATE
	${MPO_ROOT}/src/host/mpo_host.cpp
	${MPO_ROOT}/src/host/channel.cpp
	${MPO_ROOT}/src/host/keyboard.cpp
	${MPO_ROOT}/src/host/hold_slow.cpp
	${MPO_ROOT}/src/host/box_test.cpp
	${MPO_ROOT}/src/host/box_test_hook.cpp
	${MPO_ROOT}/src/host/identity.cpp)
target_include_directories(Core PUBLIC ${MPO_ROOT}/src/host)

# One program for Ubuntu 22.04 (glibc 2.35), Debian 12 (2.36) and Ubuntu 24.04, whichever of them links it (the project's notes
# 5.2): libstdc++ goes into the program, glibc235.c gives the few names newer than 2.35, and only the libraries the program
# uses are recorded (the engine's script links with --no-as-needed: GLU, SM, ICE and more would have to be installed for
# nothing). An object, not a source of Core: compiled without built-ins and always linked in.
if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
	add_library(mpohost_glibc OBJECT ${MPO_ROOT}/src/host/glibc235.c)
	target_compile_options(mpohost_glibc PRIVATE -O2 -fno-builtin -fPIC)
	add_dependencies(Core mpohost_glibc)
	target_link_libraries(Core $<TARGET_OBJECTS:mpohost_glibc>)     # the plain signature, as Core uses everywhere
	target_link_options(Core INTERFACE -static-libstdc++ -Wl,--as-needed)
endif()
