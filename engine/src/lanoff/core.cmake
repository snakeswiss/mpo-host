# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# The engine: no LAN modes (title menu, MATCH list, soldier command list, load filter), recomp hooks
# registered by mpo_lanoff_init(). No include directories or definitions are added to Core;
# callers include "<MPO_ROOT>/src/lanoff/lanoff.h" by path.
target_sources(Core PRIVATE
	${MPO_ROOT}/src/lanoff/lanoff.cpp)
