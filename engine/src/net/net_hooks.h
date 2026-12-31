// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Installs the MPO endpoint override into PPSSPP's HLE network layer
// (needs src/net/ppsspp-patches/0001-net-override-hooks.patch applied to ext/ppsspp).
#pragma once

#include <string>

#include "net_config.h"
#include "wifi_scan.h"

namespace mponet {

// Call once before the game boots (after the launcher wrote mpo_net.ini).
// Preset "Off" uninstalls the hooks (stock PPSSPP behavior).
void Install(const Config &c);
bool InstallFromFile(const std::string &iniPath);
const Config &Active();

// M5: online play refused for this session (the frontend's verdict). While refused, every server
// name of the game (retail, configured or SaveMGO) fails to resolve like a missing DNS answer
// ("not found" without any lookup with PPSSPP patch 0004, else a reserved .invalid name), so no
// connection starts. Install / InstallFromFile (and the test-only MPO_NET_INI install) then only
// replace the waiting config; SetRefused(false), the next verdict, puts the last one in force.
void SetRefused(bool refused);
bool Refused();

// L6: ad hoc play stays on the local network: PPSSPP's ad hoc server only "localhost" or a private
// IPv4 (else "localhost"), relay mode AlwaysOff, no server list download (net_rewrite.h
// ApplyAdhocLanOnly). The product hardening calls it after every config load and every frame.
void ForceAdhocLanOnly();

// Access point scan of the game (RECRUIT > ACCESS POINT SCAN, AP SCOUT on MPO+): true = the Wi-Fi
// networks around the PC (the set of the day when the system gives none), false = always the set
// of the day. Launcher option "Access point scan", mpo.ini [Network] AccessPointScan.
inline void SetAccessPointScan(bool nearbyWifi) {
	SetApScanSource(nearbyWifi ? ApScanSource::Wifi : ApScanSource::DaySet);
}

// Counters for the logs.
struct Stats {
	int hostOverrides = 0;
	int urlRewrites = 0;
	int portRewrites = 0;
	int resolveFailures = 0;      // R1: configured server name not resolved
	int resolveStale = 0;         // R1: last good answer used after a failed lookup
	int udpBindRewrites = 0;      // R6/R7: game UDP binds changed (0.0.0.0, port offset)
	int refusedLookups = 0;       // M5: server names answered "not found" while refused
	int httpsRequests = 0;        // M6: game https requests sent through the TLS client
	int httpsFailures = 0;        // M6: of those, failed (TLS, connection, timeout); never retried as http
};
Stats GetStats();

}  // namespace mponet
