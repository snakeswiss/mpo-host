// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Host / URL / port mapping from the Konami endpoints in the game scripts to the configured ones.
// Pure functions, no PPSSPP dependency (unit tested by src/net/tests/net_test.cpp).
#pragma once

#include <string>
#include <vector>

#include "net_config.h"

namespace mponet {

enum class Service { None, Gate, Stun, Web, Info };

// Gate: "mpogate*" (retail mpogate01/02/03.konamionline.com),
// Stun: "mpostun*", Web: mpoweb.konamionline.com, Info: info.service.konamionline.com.
Service ClassifyHost(const std::string &host);
const Endpoint *EndpointFor(const Config &c, Service s);
const char *ServiceName(Service s);

// Port the retail scripts use for the service (-g option), 0 for HTTP.
int GamePort(Service s);

// True when `host` is a Konami name with a configured replacement, or is itself one of the
// configured hosts (so the caller can skip the PPSSPP infra-DNS lookup for it).
bool OverrideHost(const Config &c, const std::string &host, std::string *out, Service *svc);

// sceHttp URL rewrite: https -> http (forceHttp),
// Web/Info host -> configured host[:port], policySuffix appended when the path holds "policy".
// With webTls the Web/Info URLs (retail or configured host) always become https://host[:webTlsPort].
bool RewriteUrl(const Config &c, const std::string &url, std::string *out);

// True when the URL goes to the configured web or info server (retail name or configured host).
bool IsWebServerUrl(const Config &c, const std::string &url);

// Host (lower case, no port) and path without query or fragment, for logs and checks.
bool UrlHostPath(const std::string &url, std::string *host, std::string *path);

// HTTPS responses handed to the game: "HTTP/1.1 <code> <reason>" and the header lines with
// Transfer-Encoding removed and Content-Length set to the body the game reads.
std::string HttpStatusLine(int code);
void NormalizeResponseHeaders(std::vector<std::string> *headers, size_t bodySize);

// L6: PPSSPP's ad hoc server stays on the local network. LAN = "localhost" or a
// dotted IPv4 that PPSSPP counts as private (10/8, 172.16/12, 192.168/16, 127/8, 169.254/16; its
// proAdhoc.cpp isPrivateIP); socom.cc, any other name and public addresses are not.
bool IsLanAdhocServer(const std::string &server);

// L6: the LAN-only ad hoc policy on PPSSPP's settings: a non-LAN server becomes "localhost", the relay
// mode becomes `relayOff` (AdhocServerRelayMode::AlwaysOff), the server list URL is emptied (PPSSPP
// then uses its built-in list, nothing downloaded). With `builtInServer`, PPSSPP's built-in ad hoc
// server is turned off too (the PC game has no LAN modes). Writes only what differs; true when it
// changed one.
bool ApplyAdhocLanOnly(std::string *server, int *relayMode, int relayOff, std::string *serverListUrl,
	bool *builtInServer = nullptr);

// M5: online play refused by the frontend for this session.
// A server name is a retail name (ClassifyHost) or a host of `c` or of the SaveMGO preset; IP
// addresses never count.
bool IsServerName(const Config &c, const std::string &host, Service *svc);

// Name for a refused lookup when PPSSPP lacks patch 0004 (no "not found" answer): a name under the
// reserved top-level domain "invalid" (RFC 6761), which never resolves. A hosts-file entry could
// still map it, so the product needs 0004.
std::string RefusedHostName(Service s);

// The refusal and the config waiting behind it. While refused, installs only replace the waiting
// config; lifting it (the frontend's next verdict) hands that config back.
class RefusalGate {
public:
	bool Refused() const { return refused_; }
	// false while refused (c now waits), true otherwise (install c now).
	bool OfferInstall(const Config &c);
	// `current` waits behind the refusal; no change when already refused.
	void Refuse(const Config &current);
	// false when not refused; else *next = the config to put in force.
	bool Lift(Config *next);
	// While refused: false = not a server name (leave the lookup alone); true = hand *out to PPSSPP,
	// "" (not found, patch 0004) or RefusedHostName().
	bool Lookup(const std::string &host, bool notFoundSupported, std::string *out) const;
	const Config &Waiting() const { return waiting_; }

private:
	bool refused_ = false;
	Config waiting_;
};

}  // namespace mponet
