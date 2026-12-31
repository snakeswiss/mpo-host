// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: a held back message waits instead of counting as lost (--hold-slow-players; on for a host since
// 22/12, the owner's decision A44, off for a doll; the project's notes).
// The game's fault: on a channel without order, a confirmed message that the rate limiter holds back is put among the sent
// ones without being sent, and after 11 rounds (about 2 minutes) the game drops that player. It protects its own most important
// channel from this with a waiting time of 1000 in the channel's entry; the others have 0. This gives every open channel of that
// kind the same 1000. Data only, two bytes per channel, which the game sets back to 0 when it opens one: looked at every 100 ms.
#include "host_int.h"

#include <cstring>
#include <string>

#include "Core/ELF/ParamSFO.h"
#include "Core/MemMap.h"
#include "Core/System.h"

namespace mpohost {

namespace {

// The game's network manager: +0x00 state (6 = running), +0x5C the channel table.
constexpr struct {
	const char *disc;
	uint32_t mgr;
} kManagers[] = {
	{"ULUS10290", 0x089BE048}, {"ULES01003", 0x089C48C8}, {"ULJM05261", 0x089BE708},
	{"ULUS10202", 0x08A45E40}, {"ULES00645", 0x08A3B0C0}, {"ULJM05193", 0x08A45F00},
};
constexpr uint32_t kChannels = 1024, kEntry = 0x10;
constexpr uint16_t kWait = 1000;
constexpr int kEveryVblanks = 6;            // 100 ms

uint32_t Manager() {
	const std::string id = g_paramSFO.GetDiscID();
	for (const auto &m : kManagers)
		if (id == m.disc)
			return m.mgr;
	return 0;
}

}  // namespace

void HoldSlowVblank() {
	static int wait = 0;
	static bool looked = false, told = false;
	static uint32_t mgr = 0, table = 0;
	if ((looked && !mgr) || !PSP_IsInited() || ++wait < kEveryVblanks)
		return;
	wait = 0;
	if (!looked) {                      // one line at every start, on or off
		looked = true;
		mgr = opts().holdSlow ? Manager() : 0;
		Log(!opts().holdSlow ? (opts().role == 1 ? "slow players: the game's own rule (off)" : "slow players: the game's own rule (off, a doll is no host)")
		    : mgr ? "slow players: a message held back waits instead of counting as lost (on)"
		          : "slow players: off on this disc");
	}
	if (!mgr || !Memory::IsValidRange(mgr, 0x60) || Memory::ReadUnchecked_U32(mgr) != 6) {
		told = false;
		return;
	}
	const uint32_t ch = Memory::ReadUnchecked_U32(mgr + 0x5C);
	if ((ch & 3) != 0 || ch < 0x08800000 || !Memory::IsValidRange(ch, kChannels * kEntry))
		return;
	if (ch != table) {
		table = ch;
		told = false;
	}
	int n = 0;
	for (uint32_t e = ch; e < ch + kChannels * kEntry; e += kEntry) {
		if ((Memory::ReadUnchecked_U8(e + 0xA) & 0x83) == 0x81 && Memory::ReadUnchecked_U16(e + 4) == 0) {
			Memory::WriteUnchecked_U16(kWait, e + 4);
			n++;
		}
	}
	if (n && !told) {
		told = true;
		Log("slow players: %d channels", n);
	}
}

}  // namespace mpohost
