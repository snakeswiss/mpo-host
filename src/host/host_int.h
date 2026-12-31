// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: state shared by mpo_host.cpp (options, start, pacer) and channel.cpp (the brain channel).
#pragma once
#include <cstdint>
#include <string>

namespace mpohost {

struct Options {
	uint32_t role = 2;                // Role: ROLE_DOLL unless --role=host
	std::string channel;              // segment name (/dev/shm/<name>), empty = no channel
	double waitAttachS = 0.0;         // --channel-wait: at the first tick, wait this long for a brain
	int timeoutMs = -1;               // --channel-timeout-ms (default by role)
	uint32_t dataKb = 256;            // --channel-data-kb
	uint32_t replyKb = 4096;          // --channel-reply-kb
	double pace = 1.0;                // --pace: x real time, 0 = as fast as possible
	double maxLagMs = 1000.0;         // --pace-max-lag-ms: further behind, the schedule starts again
	std::string keyboardFile;         // --keyboard: KEY=VALUE answers of the on-screen keyboards (keyboard.cpp)
	int instance = 0;                 // --instance (else MPO_INSTANCE): the network identity (identity.cpp)
	std::string mac;                  // --mac
	bool pcTexts = false;             // --pc-texts: the engine's wording in the game's texts
	int holdSlow = -1;                // --hold-slow-players[=0|1], else MPO_HOST_HOLD_SLOW, else on for a host, off for a doll (hold_slow.cpp)
	int recvLimit = -1;               // --recv-limit, else MPO_HOST_RECV_LIMIT, else 1000: bytes of waiting datagrams per poll, 0 = no limit
	std::string boxTest;              // --box-test=own|game|compare, else MPO_HOST_BOX_TEST, else own (box_test_hook.cpp)
	int udpPort = 0;                  // --udp-port
	std::string bindIp;               // --bind-ip: the instance's source address (empty = by role)
};

Options &opts();
void Log(const char *fmt, ...);

// channel.cpp
bool ChannelOpen();
void ChannelClose();
bool ChannelOn();
void ChannelEvent(uint32_t kind, const char *fmt, ...);
void ChannelServeRequest();          // a pending request, if any (emulator thread)
void ChannelVblank(uint64_t vblanks);
void ChannelPacerStats(float pace, float speed, float behindMs, uint32_t rebases);
bool ChannelPaceRequest(float *pace); // true once per new request from the brain
void ChannelTick();
void ChannelTickEnd();

// keyboard.cpp
bool KeyboardInit(const std::string &file);
// identity.cpp: after the configuration, before the boot; the check at every vblank end (does something once booted)
bool IdentityApply();
void IdentityCheck();

// box_test_hook.cpp: before the boot; the count of its answers at the end
void BoxTestInit(const std::string &how);
void BoxTestEnd();

// hold_slow.cpp: every vblank end, does something once the game runs and only when asked for
void HoldSlowVblank();

}  // namespace mpohost
