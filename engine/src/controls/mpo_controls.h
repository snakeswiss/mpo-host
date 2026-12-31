// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine controls, game side: the game's button configuration screen hands over to the program's
// controls screen, and the game's own button configuration stays at its default, which the PC
// bindings are made for. The state of the game's message editor (8.6).
#pragma once

// From Recomp::Init: registers the hooks. Test switch (not in product
// builds): MPO_GAME_KEYCONFIG=1 keeps the game's screen and configuration as on the original.
void mpo_controls_init();

namespace mpo_controls {

// True once for each opening of the game's button configuration screen. The frontend polls it
// (any thread) and shows the controls screen; the game closes its own screen by itself.
bool TakeOpenRequest();

// True while the game's message editor is open (MPO+ stage editmsg: the MESSAGE list and its
// letter grid). Any thread.
bool MessageEditorOpen();

struct Stats {
	bool tableFound = false;  // the game's button table was located (first pad update)
	int opens = 0;            // button configuration screens handed over
	int resets = 0;           // game configurations set back to the default
	int editorOpens = 0;      // message editor openings seen
};
Stats GetStats();

}  // namespace mpo_controls
