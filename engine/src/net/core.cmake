# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# The engine: network endpoint override.
# The HLE hooks need src/net/ppsspp-patches/0001-net-override-hooks.patch applied to ext/ppsspp;
# without it the stub keeps the same API and leaves stock PPSSPP networking untouched.
# No include dirs or definitions are added to Core (that would rebuild all of Core); callers
# include "<MPO_ROOT>/src/net/net_hooks.h" by path.
target_sources(Core PRIVATE
	${MPO_ROOT}/src/net/net_file.cpp
	${MPO_ROOT}/src/net/udp_binds.cpp
	${MPO_ROOT}/src/net/net_config.cpp
	${MPO_ROOT}/src/net/net_rewrite.cpp
	${MPO_ROOT}/src/net/portmap.cpp
	${MPO_ROOT}/src/net/wifi_scan.cpp)
if(EXISTS ${MPO_ROOT}/src/net/updater.cpp)          # (the custom maps' part as source)
	target_sources(Core PRIVATE ${MPO_ROOT}/src/net/updater.cpp)
endif()
if(EXISTS ${CMAKE_SOURCE_DIR}/Core/HLE/NetOverride.h)
	target_sources(Core PRIVATE ${MPO_ROOT}/src/net/net_hooks.cpp)
else()
	target_sources(Core PRIVATE ${MPO_ROOT}/src/net/net_hooks_stub.cpp)
	message(STATUS "MPO net: 0001-net-override-hooks.patch not applied, endpoint override disabled")
endif()
