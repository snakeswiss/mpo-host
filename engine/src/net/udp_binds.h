// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The game's UDP sockets on this machine: a port per instance, and the address they are bound to.
#pragma once

#include <cstdint>
#include <map>

namespace mponet {

struct BindPolicy {
	int portOffset = 0;   // added to every UDP port the game binds (several instances on one machine)
	bool bindAny = true;  // a bind to the PSP's own address (the host IP) becomes 0.0.0.0
	int exactPort = 0;    // the game's own port (any but SSDP's 1900) is this one, whatever its save asks for
};

class UdpBinds {
public:
	explicit UdpBinds(BindPolicy p = BindPolicy()) : pol_(p) {}
	const BindPolicy &policy() const { return pol_; }
	// sceNetInetBind of a UDP socket (ipv4 network order, port host order); changes the host side.
	void OnBind(int sock, uint32_t *ipv4, uint16_t *port);
	// getsockname: map the host address back to what the game bound.
	void LocalName(int sock, uint32_t *ipv4, uint16_t *port) const;
	void OnClose(int sock);

private:
	struct Bind {
		uint32_t gameIp, hostIp;
		uint16_t gamePort, hostPort;
	};
	BindPolicy pol_;
	std::map<int, Bind> binds_;
};

// MPO_INSTANCE=N (1..32, shared with src/game/fairness.cpp) -> UDP port offset N-1.
int InstancePortOffset(const char *env);

}  // namespace mponet
