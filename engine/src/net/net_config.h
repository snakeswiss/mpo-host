// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Network endpoint configuration of the PC port (launcher edits mpo_net.ini).
#pragma once

#include <string>

namespace mponet {

struct Endpoint {
	std::string host;  // host name or dotted IPv4
	int port = 0;      // 0 = keep the port the game uses
};

// Router port mapping (portmap.h): on in the product (Settings row, default on); test builds map
// only when asked ([Client] PortMapping = 1), so test runs send nothing to the machine's router.
#ifdef MPO_PRODUCT
constexpr bool kPortMappingDefault = true;
#else
constexpr bool kPortMappingDefault = false;
#endif

struct Config {
	std::string preset = "SaveMGO";  // "SaveMGO", "Custom" or "Off" (no override at all)
	Endpoint gate;                   // TCP gate server (game script: mpogate0N.konamionline.com:5731)
	Endpoint stun;                   // UDP STUN (mpostun{us,eu,jp}.konamionline.com:3478)
	Endpoint web;                    // HTTP, replaces mpoweb.konamionline.com
	Endpoint info;                   // HTTP, replaces info.service.konamionline.com
	std::string updateUrl;           // read and kept, not used here
	std::string policySuffix;        // appended to paths containing "policy" (SaveMGO: "_savempo")
	bool forceHttp = true;           // https -> http for other hosts (ignored for Web/Info when webTls)
	bool webTls = false;             // the web server has TLS: game web traffic over https only, never http
	int webTlsPort = 443;            // port of the web server's TLS front end (WebPort is the plain one)
	bool skipInfraDns = true;        // resolve overridden hosts with the OS resolver only
	int logLevel = 1;                // 0 quiet, 1 one line per override, 2 verbose
	// [Client] (any preset): robustness of the PC client
	int udpPortOffset = -1;          // added to the game's UDP ports; -1 = MPO_INSTANCE N gives N-1
	bool udpBindAny = true;          // R6: game UDP sockets bound to 0.0.0.0 instead of the host IP
	bool portMapping = kPortMappingDefault;  // open the game's UDP port on the router while online
};

// Built-in presets.
Config Preset(const std::string &name);

// INI: [Network] Preset=, LogLevel=; [Custom] GateHost= GatePort= StunHost= StunPort= WebHost=
// WebPort= InfoHost= InfoPort= UpdateUrl= PolicySuffix= ForceHttp= WebTls= WebTlsPort=
// SkipInfraDns=;
// [Client] UdpPortOffset= UdpBindAny= PortMapping= (read with every
// preset).
// The effective config is the preset; with Preset=Custom the [Custom] keys override it.
// Missing file = SaveMGO preset. Returns false only on a parse error (out is still filled).
// Paths are UTF-8 (converted on Windows, see net_file.h).
bool Load(const std::string &path, Config *out);
bool Save(const std::string &path, const Config &custom, const std::string &preset);

}  // namespace mponet
