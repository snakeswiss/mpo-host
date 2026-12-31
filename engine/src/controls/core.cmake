# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# The engine controls, game side: the game's button configuration screen hands over to the program's
# controls screen and the game's configuration stays at its default.
# Recomp hooks registered by mpo_controls_init(); callers include
# "<MPO_ROOT>/src/controls/mpo_controls.h" by path.
target_sources(Core PRIVATE
	${MPO_ROOT}/src/controls/controls.cpp)
