# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# Included after project() through -DCMAKE_PROJECT_INCLUDE=<this file> (tools/build/build_linux.sh).
# Programs must not carry build machine paths: __FILE__ (PPSSPP's log and
# assert macros) and debug info get paths relative to the MPO tree, PPSSPP's own tree as ppsspp/.
# GCC and Clang use the last matching -ffile-prefix-map, so the PPSSPP tree comes second.
# The generated game code targets (mpo_gen_*) are left alone: they embed no path (checked with
# strings), and keeping their command line unchanged keeps their objects and ccache entries valid.
if(CMAKE_CURRENT_SOURCE_DIR STREQUAL CMAKE_SOURCE_DIR AND NOT MSVC AND NOT MPO_RELEASE_FLAGS_DONE)
	set(MPO_RELEASE_FLAGS_DONE ON)
	get_filename_component(_mpo_tree "${CMAKE_CURRENT_LIST_DIR}/../.." ABSOLUTE)
	set(_mpo_not_gen "$<BOOL:$<FILTER:$<TARGET_PROPERTY:NAME>,EXCLUDE,^mpo_gen_>>")
	set(_mpo_c_cxx "$<COMPILE_LANGUAGE:C,CXX>")
	add_compile_options(
		"$<$<AND:${_mpo_c_cxx},${_mpo_not_gen}>:-ffile-prefix-map=${_mpo_tree}/=>"
		"$<$<AND:${_mpo_c_cxx},${_mpo_not_gen}>:-ffile-prefix-map=${CMAKE_SOURCE_DIR}/=ppsspp/>")
	message(STATUS "MPO: source paths in binaries relative (-ffile-prefix-map), generated code excluded")
endif()
