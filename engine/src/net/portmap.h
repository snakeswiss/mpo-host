// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Router port mapping for the game's UDP port, so a player behind a home router can host without
// a manual port forward: UPnP IGD (AddPortMapping) first, NAT-PMP as the fallback. Only the game's
// UDP port (5730 + UdpPortOffset), only while the game has it bound (online), a short lease that is
// renewed, removed when the game leaves it, at exit, and at the next start after a crash (state
// file next to mpo_net.ini). Logs never name an address.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace mponet {
namespace portmap {

// Pure parts (unit tested).
struct Url {
	std::string host;
	uint16_t port = 80;
	std::string path = "/";
};
bool ParseHttpUrl(const std::string &url, Url *out);  // "http://host[:port][/path]" only

// SSDP answer (HTTP/1.1 200 OK to an M-SEARCH): its LOCATION header.
bool ParseSsdpAnswer(const std::string &msg, std::string *location);

// Device description: the WANIPConnection (v2 before v1) or else WANPPPConnection service and its
// control URL, made absolute with URLBase or the description's own URL.
struct Igd {
	std::string controlUrl;
	std::string serviceType;
};
bool FindIgdService(const std::string &xml, const std::string &descUrl, Igd *out);

using Args = std::vector<std::pair<std::string, std::string>>;
std::string SoapBody(const std::string &action, const std::string &serviceType, const Args &args);
std::string SoapRequest(const Url &control, const std::string &serviceType, const std::string &action,
	const std::string &body);
// A whole HTTP answer: its body (Content-Length or to the end; chunked is decoded).
std::string HttpBody(const std::string &resp);
int HttpStatus(const std::string &resp);
// SOAP answer: 0 = success (HTTP 200), else the UPnP errorCode, else the HTTP status, -1 = no answer.
int SoapResult(const std::string &resp);

// NAT-PMP (RFC 6886) UDP mapping request and its answer.
void NatPmpRequest(uint16_t internalPort, uint16_t externalPort, uint32_t lifetime, uint8_t out[12]);
bool NatPmpReply(const uint8_t *p, size_t n, uint16_t internalPort, int *result, uint16_t *externalPort,
	uint32_t *lifetime);

// Mapping recorded while it is open, read back at the next start to remove what a crash left.
struct Leftover {
	std::string kind;  // "upnp" or "natpmp"
	std::string controlUrl, serviceType;  // upnp
	std::string gateway;                  // natpmp (dotted IPv4)
	uint16_t port = 0;
};
std::string LeftoverText(const Leftover &l);
bool ParseLeftover(const std::string &text, Leftover *out);

}  // namespace portmap

// Runtime (net_hooks.cpp). Log lines go through the sink (no address in them).
using PortMapLog = void (*)(bool warn, const char *line);
void PortMapSetLog(PortMapLog sink);
// enabled = [Client] PortMapping; stateDir = folder of mpo_net.ini ("" = no state file). Also
// removes the mapping an earlier run left (crash), in the background.
void PortMapConfigure(bool enabled, const std::string &stateDir);
void PortMapGameBound(uint16_t hostPort);   // the game's UDP port is bound on the PC (online)
void PortMapGameClosed(uint16_t hostPort);  // that socket was closed (the mapping goes after a grace time)
void PortMapShutdown();                     // remove the mapping now (exit), at most about 3 s
// Test builds: the IGD description URL instead of the SSDP search, a NAT-PMP gateway address instead
// of the routing table ("none" = no UPnP / no NAT-PMP at all), shorter times. Empty / 0 = normal.
void PortMapTestOverride(const std::string &descUrl, const std::string &natPmpGateway, int leaseSeconds,
	int graceSeconds);
// State for tests and the overlay: 0 none, 1 UPnP, 2 NAT-PMP; the mapped port.
int PortMapState(uint16_t *port);

}  // namespace mponet
