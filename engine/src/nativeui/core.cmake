# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
# The engine: native system dialogs, Core side (PC wording of the game's dialog and stage text, frame
# log, headless switches). Needs src/nativeui/ppsspp-patches/0001-native-dialogs.patch (NativeDialog
# in Core/Dialog/PSPDialog.h). mpo_nativeui_init() is called from Recomp::Init. No include
# directories or definitions are added to Core; callers include "<MPO_ROOT>/src/nativeui/nativeui.h"
# by path. nativeui_text.cpp includes the runtime's recomp_hooks.h (src/runtime, on Core's path).
target_sources(Core PRIVATE
	${MPO_ROOT}/src/nativeui/nativeui.cpp
	${MPO_ROOT}/src/nativeui/nativeui_buttons.cpp
	${MPO_ROOT}/src/nativeui/nativeui_items.cpp
	${MPO_ROOT}/src/nativeui/nativeui_keyboard.cpp
	${MPO_ROOT}/src/nativeui/nativeui_prompts.cpp
	${MPO_ROOT}/src/nativeui/nativeui_text.cpp
	${MPO_ROOT}/src/nativeui/nativeui_wording.cpp)
# With the savedata write failure reason (tools/saves/ppsspp-patches/0004, SavedataTakeWriteFailure
# in Core/Dialog/SavedataParam.h) the game's save messages after a failed save say why it failed.
file(STRINGS ${CMAKE_CURRENT_SOURCE_DIR}/Dialog/SavedataParam.h MPO_NATIVEUI_SAVE_FAILURE_LINES REGEX "SavedataTakeWriteFailure")
if(MPO_NATIVEUI_SAVE_FAILURE_LINES)
	set_property(SOURCE ${MPO_ROOT}/src/nativeui/nativeui.cpp APPEND PROPERTY COMPILE_DEFINITIONS NATIVEUI_HAVE_SAVE_FAILURE=1)
endif()
