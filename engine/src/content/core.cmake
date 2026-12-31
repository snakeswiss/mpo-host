# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# The engine: text/voice language combinations (voice overlay block device, EU language index).
target_sources(Core PRIVATE
	${MPO_ROOT}/src/content/iso.cpp
	${MPO_ROOT}/src/content/formats.cpp
	${MPO_ROOT}/src/content/overlay_build.cpp
	${MPO_ROOT}/src/content/overlay_device.cpp
	${MPO_ROOT}/src/content/api.cpp
	${MPO_ROOT}/src/content/lang.cpp
	${MPO_ROOT}/src/content/saves.cpp
	${MPO_ROOT}/src/content/save_convert.cpp)
target_include_directories(Core PUBLIC ${MPO_ROOT}/src/content)
