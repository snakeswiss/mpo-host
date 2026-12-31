// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// R1: server names resolved by the host OS to IPv4, with retries on
// temporary failures and a last-good cache used when the resolver fails later (DNS outage, flaky
// Wi-Fi). Pure code apart from the OS lookup, unit tested by src/net/tests/net_test.cpp.
#pragma once

#include <cstdint>
#include <map>
#include <string>

namespace mponet {

// Dotted IPv4 to network byte order. False for anything else.
bool ParseDottedIpv4(const std::string &s, uint32_t *ipv4);
std::string Ipv4String(uint32_t ipv4);

enum class LookupStatus { Ok, Temporary, Failed };
// One lookup: IPv4 only (AF_INET), first address. err gets the resolver message on failure.
using LookupFn = LookupStatus (*)(const std::string &host, uint32_t *ipv4, std::string *err);
LookupStatus OsLookupIpv4(const std::string &host, uint32_t *ipv4, std::string *err);

struct ResolveResult {
	bool ok = false;
	uint32_t ipv4 = 0;     // network byte order
	int attempts = 0;      // lookups made (0 = dotted input or fresh cache)
	bool fromCache = false;
	bool stale = false;    // cache entry older than the TTL, used because the lookup failed
	std::string error;
};

class Resolver {
public:
	// tries: lookups per Resolve on Temporary results; ttl: seconds a cached answer is used without a
	// new lookup. sleepMs / nowSec are test seams (null = real sleep / steady clock).
	explicit Resolver(LookupFn fn = &OsLookupIpv4, int tries = 3, int backoffMs = 200, double ttl = 300.0);
	ResolveResult Resolve(const std::string &host);
	void SetClock(double (*nowSec)(), void (*sleepMs)(int));
	void Clear() { cache_.clear(); }

private:
	struct Entry {
		uint32_t ipv4;
		double when;
	};
	LookupFn fn_;
	int tries_;
	int backoffMs_;
	double ttl_;
	double (*now_)();
	void (*sleep_)(int);
	std::map<std::string, Entry> cache_;
};

}  // namespace mponet
