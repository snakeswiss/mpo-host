# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# The engine: game features (frame interpolation, camera input, FOV, HUD scale); hooks registered by mpo_game_init().
target_sources(Core PRIVATE
	${MPO_ROOT}/src/game/mpo_game.cpp
	${MPO_ROOT}/src/game/interp.cpp
	${MPO_ROOT}/src/game/camera.cpp
	${MPO_ROOT}/src/game/fairness.cpp
	${MPO_ROOT}/src/game/display.cpp
	${MPO_ROOT}/src/game/fastload.cpp)
target_include_directories(Core PUBLIC ${MPO_ROOT}/src/game)
