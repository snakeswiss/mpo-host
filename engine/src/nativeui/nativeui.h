// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine native system dialogs, Core side. The dialogs themselves (PPSSPP's Core/Dialog, patch
// src/nativeui/ppsspp-patches/0001-native-dialogs.patch) describe each frame in a
// NativeDialogFrame instead of drawing it; this module adds the PC wording of the game's dialog
// text, the frame log and the headless switches.
#pragma once

#include <cstdint>
#include <string>

// From Recomp::Init. Reads MPO_NATIVEUI (1: native dialogs on),
// MPO_NATIVEUI_OSK (text typed for every on-screen keyboard), MPO_NATIVEUI_LOG (frame log file).
void mpo_nativeui_init();

namespace nativeui {

// Native dialogs and PC wording on or off. textHost: the product answers the on-screen keyboard
// itself. The wording filter and the frame log are installed by the first call. The product calls
// it before the first boot, so that mpo_nativeui_init registers the text hook.
void Enable(bool on, bool textHost);

// The PC wording of a game text shown in a system dialog, or the text itself when it has no
// PSP wording (table of the six discs, nativeui_wording.h).
std::string PcWording(const std::string &text);

// Number of table entries (tests, log).
int WordingEntries();

// Class (wording_pc.json) and language (en, fr, de, it, es, ja) of a game text with PSP wording,
// given as the game has it or in its PC wording. false for any other text.
bool WordingInfo(const std::string &text, std::string *cls, std::string *lang);

// Why the last save failed (0 none, 1 disk full, 2 the save folder cannot be written, 3 other),
// from the savedata module (SavedataTakeWriteFailure, tools/saves patch 0004) when the tree has
// it. Kept until the dialog that shows it closes. Any thread.
int SaveFailure();
// The player's message for a save failure in language 0-5 (en, fr, de, it, es, ja), with the
// save folder.
std::string SaveFailureText(int reason, int lang);

// The game's text field behind the keyboard (nativeui_keyboard.cpp), recorded when the game sets
// up its keyboard object, just before the keyboard opens. Mode: 0 to 3 names, codes and
// passwords (2 = password, a secret), 4 = digits only.
struct KeyboardFieldInfo {
	bool valid = false;
	int mode = -1;
	int minLength = 0;
	int maxLength = 0;
	int serial = 0;
};
bool KeyboardField(KeyboardFieldInfo *out);
// Characters a field of that mode keeps on that disc (upper case; the game turns lower case into
// upper case itself).
std::u32string FieldCharacters(int mode, const std::string &disc);
void RegisterKeyboardHook();

// Game text in PC wording, rewritten in guest memory when a stage archive is inflated
// (nativeui_text.cpp). The hook is registered by mpo_nativeui_init when native UI is wanted.
void RegisterTextHooks();
void SetTextPatch(bool on);
int TextsPatched();

// Face button glyphs in the game's script text (nativeui_buttons.cpp, acceptance B8.4): the texts
// that name a button by its glyph get the PC binding of the action. The labeler (the product's
// controls) gives the label without brackets in the game's text encoding (shorter forms may follow,
// each after a tab: the first that fits is used), or "" to keep the glyph.
// Button: 0 circle, 1 cross, 2 square, 3 triangle. Context: 0 menu script, 1 mission script.
// Lang: 0 en, 1 fr, 2 de, 3 it, 4 es. No labeler (headless): the texts stay as they are.
using ButtonLabeler = std::string (*)(int button, int context, int lang);
void SetButtonLabeler(ButtonLabeler labeler);
// Emulation thread: on what the game's zlib just inflated (guest range [lo, hi): the inflate hook
// gives the new output, the inflateEnd hook all of user memory) and, between two frames, after the
// labels changed (device of the last input, bindings, pad family). Return the texts rewritten.
int PatchButtonTexts(uint32_t lo = 0x08800000u, uint32_t hi = 0x0A000000u);
int RelabelButtonTexts();

// The game's lines that name START, SELECT or L / R in words (nativeui_prompts.cpp: the "press
// SELECT for help" lines of the menus and the pause map, the EDIT MESSAGE keyboard's "START : OK"
// lines) get the PC binding. The labeler gives a button's binding name in upper case (button 0
// START, 1 SELECT, 2 L, 3 R) for the text language (0 en, 1 fr, 2 de, 3 it, 4 es, 5 ja) and whether
// it is a key (else a pad button); "" keeps the game's line. Same threads as the button texts.
using PromptLabeler = std::string (*)(int button, int lang, bool *key);
void SetPromptLabeler(PromptLabeler labeler);
int PatchPrompts(uint32_t lo = 0x08800000u, uint32_t hi = 0x0A000000u);
int RelabelPrompts();
PromptLabeler CurrentPromptLabeler();

// The equip window's L / R labels (nativeui_items.cpp: "L:DROP", "R:TRANSPORT", "L/R:EQUIP" in the
// resident scripts): room made in the script's string data when the game inflates it (the
// inflateEnd hook, on user memory), then the bindings of L (lock-on) and R (first person) from the
// prompt labeler; rewritten in place when the labels change. Return the scripts rewritten.
int PatchItemLabels(uint32_t lo, uint32_t hi);
int RelabelItemLabels();

// Test builds: one line in the frame log (MPO_NATIVEUI_LOG); nothing otherwise (product logs show
// no INFO lines once the game runs).
void TestLog(const std::string &line);

}  // namespace nativeui
