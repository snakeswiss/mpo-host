// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
#include "net_config.h"

#include <cctype>
#include <cstdlib>
#include <cstdio>
#include <map>
#include <sstream>

#include "net_file.h"

namespace mponet {

Config Preset(const std::string &name) {
	Config c;
	c.preset = name;
	if (name == "Off") {
		c.forceHttp = false;
		c.skipInfraDns = false;
		return c;
	}
	// SaveMGO, and the starting point of Custom
	c.gate = {"mpo.savemgo.com", 5731};
	c.stun = {"stun.mgo2pc.com", 3478};
	c.web = {"mpo.savemgo.com", 80};
	c.info = {"mpo.savemgo.com", 80};
	c.updateUrl = "http://mgo2pc.com/files/mpo/";
	c.policySuffix = "_savempo";
	return c;
}

namespace {

std::string trim(const std::string &s) {
	size_t a = 0, b = s.size();
	while (a < b && isspace((unsigned char)s[a])) a++;
	while (b > a && isspace((unsigned char)s[b - 1])) b--;
	return s.substr(a, b - a);
}

bool toBool(const std::string &v) {
	return v == "1" || v == "true" || v == "True" || v == "yes";
}

}  // namespace

bool Load(const std::string &path, Config *out) {
	std::string text;
	bool exists = ReadFileUtf8(path, &text);
	std::istringstream f(text);
	std::map<std::string, std::string> kv;  // "section.key" -> value
	bool ok = true;
	if (exists) {
		std::string line, section;
		while (std::getline(f, line)) {
			line = trim(line);
			if (line.empty() || line[0] == ';' || line[0] == '#') continue;
			if (line[0] == '[') {
				size_t e = line.find(']');
				if (e == std::string::npos) { ok = false; continue; }
				section = trim(line.substr(1, e - 1));
				continue;
			}
			size_t eq = line.find('=');
			if (eq == std::string::npos) { ok = false; continue; }
			kv[section + "." + trim(line.substr(0, eq))] = trim(line.substr(eq + 1));
		}
	}
	auto get = [&](const char *k, std::string *v) {
		auto it = kv.find(k);
		if (it == kv.end()) return false;
		*v = it->second;
		return true;
	};
	std::string preset = "SaveMGO", v;
	get("Network.Preset", &preset);
	if (preset != "SaveMGO" && preset != "Custom" && preset != "Off") { ok = false; preset = "SaveMGO"; }
	*out = Preset(preset == "Custom" ? "SaveMGO" : preset);
	out->preset = preset;
	if (get("Network.LogLevel", &v)) out->logLevel = atoi(v.c_str());
	if (get("Client.UdpPortOffset", &v)) {
		int n = atoi(v.c_str());
		out->udpPortOffset = n >= -1 && n <= 1000 ? n : -1;
	}
	if (get("Client.UdpBindAny", &v)) out->udpBindAny = toBool(v);
	if (get("Client.PortMapping", &v)) out->portMapping = toBool(v);
	if (preset != "Custom") return ok;
	if (get("Custom.GateHost", &v)) out->gate.host = v;
	if (get("Custom.GatePort", &v)) out->gate.port = atoi(v.c_str());
	if (get("Custom.StunHost", &v)) out->stun.host = v;
	if (get("Custom.StunPort", &v)) out->stun.port = atoi(v.c_str());
	if (get("Custom.WebHost", &v)) out->web.host = v;
	if (get("Custom.WebPort", &v)) out->web.port = atoi(v.c_str());
	if (get("Custom.InfoHost", &v)) out->info.host = v;
	if (get("Custom.InfoPort", &v)) out->info.port = atoi(v.c_str());
	if (get("Custom.UpdateUrl", &v)) out->updateUrl = v;
	if (get("Custom.PolicySuffix", &v)) out->policySuffix = v;
	if (get("Custom.ForceHttp", &v)) out->forceHttp = toBool(v);
	if (get("Custom.WebTls", &v)) out->webTls = toBool(v);
	if (get("Custom.WebTlsPort", &v)) {
		int n = atoi(v.c_str());
		out->webTlsPort = n > 0 && n < 65536 ? n : 443;
	}
	if (get("Custom.SkipInfraDns", &v)) out->skipInfraDns = toBool(v);
	return ok;
}

bool Save(const std::string &path, const Config &c, const std::string &preset) {
	std::ostringstream f;
	f << "; network endpoints. Preset = SaveMGO | Custom | Off\n";
	f << "[Network]\nPreset = " << preset << "\nLogLevel = " << c.logLevel << "\n\n";
	f << "; used only when Preset = Custom (port 0 = keep the game's port)\n[Custom]\n";
	f << "GateHost = " << c.gate.host << "\nGatePort = " << c.gate.port << "\n";
	f << "StunHost = " << c.stun.host << "\nStunPort = " << c.stun.port << "\n";
	f << "WebHost = " << c.web.host << "\nWebPort = " << c.web.port << "\n";
	f << "InfoHost = " << c.info.host << "\nInfoPort = " << c.info.port << "\n";
	f << "UpdateUrl = " << c.updateUrl << "\nPolicySuffix = " << c.policySuffix << "\n";
	f << "ForceHttp = " << (c.forceHttp ? 1 : 0) << "\n";
	f << "; WebTls = 1 only when the web server serves HTTPS: then no plain HTTP at all for it\n";
	f << "WebTls = " << (c.webTls ? 1 : 0) << "\nWebTlsPort = " << c.webTlsPort << "\n";
	f << "SkipInfraDns = " << (c.skipInfraDns ? 1 : 0) << "\n\n";
	f << "; client robustness, any preset (UdpPortOffset -1 = automatic)\n[Client]\n";
	f << "UdpPortOffset = " << c.udpPortOffset << "\nUdpBindAny = " << (c.udpBindAny ? 1 : 0) << "\n";
	f << "; open the game's UDP port on the router (UPnP / NAT-PMP) while online\nPortMapping = " << (c.portMapping ? 1 : 0) << "\n";
	return WriteFileUtf8(path, f.str());
}

}  // namespace mponet
