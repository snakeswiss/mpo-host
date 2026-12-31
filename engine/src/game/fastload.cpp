// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: fast loading, offline only (GAP 17). While a game thread waits for a file
// read (and half a second after), with nothing heard, no movie and no system dialog, the emulator
// runs ahead of real time (PPSSPP's fast-forward flag, which PPSSPP itself refuses while a network
// connection is up). Never after the game has started one of its network libraries since boot.
// Emulated time and the game logic are the same as without it: only the host's waiting is skipped.
#include <algorithm>
#include <vector>

#include "mpo_game.h"
#include "mpo_game_internal.h"
#include "fastload.h"
#include "fastload_rule.h"
#include "mpo_testenv.h"

#include "Common/TimeUtil.h"
#include "Core/CoreParameter.h"
#include "Core/CoreTiming.h"
#include "Core/MemMap.h"
#include "Core/System.h"
#include "Core/HLE/sceAudio.h"
#include "Core/HLE/sceKernelThread.h"
#include "Core/HLE/sceMpeg.h"

// Core/HLE/sceNet.cpp, sceNetInet.cpp, sceNetAdhoc.cpp, sceUtility.cpp
extern bool g_netInited;
extern bool g_netApctlInited;
extern bool netInetInited;
extern bool netAdhocInited;
extern bool netAdhocctlInited;
extern bool currentDialogActive;
bool IsNetworkConnected();

namespace mpo {
namespace fastload {

namespace {

fastload_rule::State g_state;
bool g_ours = false;   // the fast-forward flag is set by us (the player's own key is left alone)

// Up to 1024 samples of a buffer the game handed to the audio hardware: any above the noise floor.
bool Loud(u32 addr, u32 samples, bool stereo) {
	const u32 n = std::min<u32>(samples * (stereo ? 2 : 1), 1024);
	if (!addr || !n || !Memory::IsValidRange(addr, n * 2))
		return false;
	const s16 *p = (const s16 *)Memory::GetPointerUnchecked(addr);
	for (u32 i = 0; i < n; i++) {
		if (p[i] > 8 || p[i] < -8)
			return true;
	}
	return false;
}

bool Audible() {
	for (const AudioChannel &c : g_audioChans) {
		if (c.sampleAddress && (c.leftVolume || c.rightVolume) &&
			Loud(c.sampleAddress, c.remainingSamples, c.format != PSP_AUDIO_FORMAT_MONO))
			return true;
	}
	const AudioSRCChannel &s = g_audioSRC;
	for (int i = 0; i < s.bufferCount && i < 2; i++) {
		if ((s.leftVolume || s.rightVolume) &&
			Loud(s.buffers[i].address, s.buffers[i].samples, s.format != PSP_AUDIO_FORMAT_MONO))
			return true;
	}
	return false;
}

bool FileWait() {
	for (const DebugThreadInfo &t : GetThreadsInfo()) {
		const bool io = t.waitType == WAITTYPE_IO || t.waitType == WAITTYPE_ASYNCIO || t.waitType == WAITTYPE_UMD;
		if ((t.status & THREADSTATUS_WAIT) && io)
			return true;
	}
	return false;
}

}  // namespace

void on_tick() {
	fastload_rule::Inputs in;
	in.enabled = settings().fastLoading;
	// MPO+ online goes through sceNetAdhocctl (the SaveMGO lobby): any of the libraries counts.
	in.network = g_netInited || g_netApctlInited || netInetInited || netAdhocInited || netAdhocctlInited ||
		IsNetworkConnected();
	if (in.enabled && !g_state.networkSeen && !in.network) {
		in.movie = !__MpegGetContexts().empty();
		in.dialog = currentDialogActive;
		in.audible = Audible();
		in.fileWait = FileWait();
	}
	// MPO_FASTLOAD_LOG=1 (tests): every change of the inputs.
	static const bool log = mpo_test_env("MPO_FASTLOAD_LOG") != nullptr;
	static int last = -1;
	const int now = in.network | in.movie << 1 | in.dialog << 2 | in.audible << 3 | in.fileWait << 4;
	if (log && now != last)
		glog("fastload: inputs t %.3f network %d movie %d dialog %d audible %d file wait %d",
			CoreTiming::GetGlobalTimeUs() / 1e6, (int)in.network, (int)in.movie, (int)in.dialog, (int)in.audible,
			(int)in.fileWait);
	last = now;
	const bool was = g_state.on;
	const bool on = fastload_rule::Update(g_state, in);
	if (on != was)
		glog("fastload: %s t %.3f wall %.3f (network %d movie %d dialog %d audible %d file wait %d)", on ? "on" : "off",
			CoreTiming::GetGlobalTimeUs() / 1e6, time_now_d(), (int)g_state.networkSeen, (int)in.movie, (int)in.dialog,
			(int)in.audible, (int)in.fileWait);
	if (on && !PSP_CoreParameter().fastForward) {
		PSP_CoreParameter().fastForward = true;
		g_ours = true;
	} else if (!on && g_ours) {
		PSP_CoreParameter().fastForward = false;
		g_ours = false;
	}
}

bool active() {
	return g_state.on;
}

}  // namespace fastload
}  // namespace mpo
