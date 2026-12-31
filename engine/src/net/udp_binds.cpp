// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
#include "udp_binds.h"

#include <cstdlib>

namespace mponet {

void UdpBinds::OnBind(int sock, uint32_t *ipv4, uint16_t *port) {
	Bind b{*ipv4, *ipv4, *port, *port};
	if (pol_.exactPort && *port && *port != 1900) {
		*port = (uint16_t)pol_.exactPort;
	} else if (pol_.portOffset && *port) {
		int p = *port + pol_.portOffset;
		if (p > 0 && p < 65536) *port = (uint16_t)p;
	}
	const uint8_t *a = (const uint8_t *)ipv4;
	bool specific = *ipv4 != 0 && *ipv4 != 0xFFFFFFFFu && a[0] != 127 && (a[0] & 0xF0) != 0xE0;
	if (pol_.bindAny && specific) *ipv4 = 0;
	b.hostIp = *ipv4;
	b.hostPort = *port;
	binds_[sock] = b;
}

void UdpBinds::LocalName(int sock, uint32_t *ipv4, uint16_t *port) const {
	auto it = binds_.find(sock);
	if (it == binds_.end()) return;
	const Bind &b = it->second;
	if (*port == b.hostPort) *port = b.gamePort;
	if (*ipv4 == 0 && b.hostIp == 0) *ipv4 = b.gameIp;
}

void UdpBinds::OnClose(int sock) {
	binds_.erase(sock);
}

int InstancePortOffset(const char *env) {
	if (!env || !*env) return 0;
	int n = atoi(env);
	return n >= 2 && n <= 32 ? n - 1 : 0;
}

}  // namespace mponet
