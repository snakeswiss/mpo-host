// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: the game's test "is this box in the picture" in C++ (box_test.cpp).
#pragma once
#include "recomp_abi.h"

namespace mpohost {

struct BoxTestWrite {
	rc::u32 addr = 0, value = 0;       // the one word the function writes to memory (addr 0 = none): written by the caller
};

// The game's function at fb, called with *c: true = done, *c is what the game's function would leave. false = not done, *c unchanged:
// run the game's function.
bool BoxTestOwn(rc::Ctx *c, rc::u32 fb, BoxTestWrite *write);
bool BoxTestSameCode(rc::u32 fb);

}  // namespace mpohost
