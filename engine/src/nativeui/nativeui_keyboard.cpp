// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The game's text field behind each system keyboard (nativeui.h KeyboardField). Every stage
// module that opens the keyboard links the same helper object; its init receives the field's
// mode, maximum and minimum length. A hook on that init records them. Facts

#include <mutex>

#include "Common/Log.h"
#include "recomp_hooks.h"

#include "nativeui.h"

namespace nativeui {

namespace {

// Init of the keyboard helper object, the same code in every stage module of the six discs
// (a0 object, a2 mode, t1 maximum length, t2 minimum length).
const char *const kFieldInitPattern =
	"f0 ff bd 27 21 10 a0 00 00 00 b0 af 21 80 80 00 21 28 e0 00 04 00 b1 af b4 04 84 24 21 88 00 01 "
	"08 00 bf af 2c 0a 02 ae 38 0a 06 ae b4 09 09 ae";

std::mutex g_mutex;
KeyboardFieldInfo g_field;

void FieldInitHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	{
		std::lock_guard<std::mutex> guard(g_mutex);
		g_field.valid = true;
		g_field.mode = (int)c->r[6];
		g_field.maxLength = (int)c->r[9];
		g_field.minLength = (int)c->r[10];
		g_field.serial++;
	}
	INFO_LOG(Log::sceUtility, "nativeui: text field mode %d, %d to %d characters", (int)c->r[6], (int)c->r[10], (int)c->r[9]);
	original(c, fb);
}

}  // namespace

void RegisterKeyboardHook() {
	static bool registered = false;
	if (registered)
		return;
	registered = true;
	rc::HookDef h;
	h.name = "nativeui_field";
	h.module = "mgp_stage";
	h.pattern = kFieldInitPattern;
	h.fn = FieldInitHook;
	rc::add_hook(h);
}

bool KeyboardField(KeyboardFieldInfo *out) {
	std::lock_guard<std::mutex> guard(g_mutex);
	*out = g_field;
	return g_field.valid;
}

std::u32string FieldCharacters(int mode, const std::string &disc) {
	// Measured: the mode tables of the keyboard helper (tools/nativeui/osk_inventory.py). The US
	// and Japanese programs store ASCII only; the European ones store Latin-1 with the OE ligature.
	if (mode == 4)
		return U"0123456789";
	if (mode < 0 || mode > 3)
		return U"";
	const bool eu = disc.rfind("ULES", 0) == 0;
	std::u32string s = U"ABCDEFGHIJKLMNOPQRSTUVWXYZ";
	if (eu)
		s += U"ÀÁÂÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÖÙÚÛÜßŒ";
	s += U"0123456789 !\"#$&'()=";
	if (disc == "ULUS10202" || disc == "ULJM05193")
		s += U"~";
	s += U"@[;:],./?_^+-";
	if (eu)
		s += U"¿";
	return s;
}

}  // namespace nativeui
