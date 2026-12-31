// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
#include "net_rewrite.h"
#include "net_resolve.h"

#include <cctype>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <thread>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <netdb.h>
#include <netinet/in.h>
#include <sys/socket.h>
#endif

namespace mponet {

namespace {

std::string lower(const std::string &s) {
	std::string r(s);
	for (char &ch : r) ch = (char)tolower((unsigned char)ch);
	return r;
}

bool startsWith(const std::string &s, const char *p) {
	return s.compare(0, std::char_traits<char>::length(p), p) == 0;
}

}  // namespace

Service ClassifyHost(const std::string &host) {
	std::string h = lower(host);
	if (startsWith(h, "mpogate")) return Service::Gate;
	if (startsWith(h, "mpostun")) return Service::Stun;
	if (h == "mpoweb.konamionline.com") return Service::Web;
	if (h == "info.service.konamionline.com") return Service::Info;
	return Service::None;
}

const Endpoint *EndpointFor(const Config &c, Service s) {
	switch (s) {
	case Service::Gate: return &c.gate;
	case Service::Stun: return &c.stun;
	case Service::Web: return &c.web;
	case Service::Info: return &c.info;
	default: return nullptr;
	}
}

const char *ServiceName(Service s) {
	switch (s) {
	case Service::Gate: return "gate";
	case Service::Stun: return "stun";
	case Service::Web: return "web";
	case Service::Info: return "info";
	default: return "none";
	}
}

int GamePort(Service s) {
	switch (s) {
	case Service::Gate: return 5731;
	case Service::Stun: return 3478;
	default: return 0;
	}
}

bool IsServerName(const Config &c, const std::string &host, Service *svc) {
	uint32_t ip;
	if (host.empty() || ParseDottedIpv4(host, &ip)) return false;
	Service s = ClassifyHost(host);
	if (s != Service::None) {
		*svc = s;
		return true;
	}
	std::string h = lower(host);
	const Config saveMgo = Preset("SaveMGO");
	for (const Config *k : {&c, &saveMgo}) {
		for (Service t : {Service::Gate, Service::Stun, Service::Web, Service::Info}) {
			const Endpoint *e = EndpointFor(*k, t);
			if (!e->host.empty() && lower(e->host) == h) {
				*svc = t;
				return true;
			}
		}
	}
	return false;
}

bool IsLanAdhocServer(const std::string &server) {
	size_t a = server.find_first_not_of(" \t\r\n");
	size_t b = server.find_last_not_of(" \t\r\n");
	if (a == std::string::npos) return false;
	std::string h = lower(server.substr(a, b - a + 1));
	if (h == "localhost") return true;
	uint32_t ip;  // network byte order
	if (!ParseDottedIpv4(h, &ip)) return false;
	const uint8_t *o = (const uint8_t *)&ip;
	return o[0] == 10 || o[0] == 127 || (o[0] == 172 && (o[1] & 0xF0) == 16) || (o[0] == 192 && o[1] == 168) ||
		(o[0] == 169 && o[1] == 254);
}

bool ApplyAdhocLanOnly(std::string *server, int *relayMode, int relayOff, std::string *serverListUrl,
	bool *builtInServer) {
	bool changed = false;
	if (builtInServer && *builtInServer) {
		*builtInServer = false;
		changed = true;
	}
	if (!IsLanAdhocServer(*server)) {
		*server = "localhost";
		changed = true;
	}
	if (*relayMode != relayOff) {
		*relayMode = relayOff;
		changed = true;
	}
	if (!serverListUrl->empty()) {
		serverListUrl->clear();
		changed = true;
	}
	return changed;
}

std::string RefusedHostName(Service s) {
	return std::string(ServiceName(s)) + ".mpo.invalid";
}

bool RefusalGate::OfferInstall(const Config &c) {
	if (!refused_) return true;
	waiting_ = c;
	return false;
}

void RefusalGate::Refuse(const Config &current) {
	if (refused_) return;
	refused_ = true;
	waiting_ = current;
}

bool RefusalGate::Lift(Config *next) {
	if (!refused_) return false;
	refused_ = false;
	*next = waiting_;
	return true;
}

bool RefusalGate::Lookup(const std::string &host, bool notFoundSupported, std::string *out) const {
	Service s = Service::None;
	if (!refused_ || !IsServerName(waiting_, host, &s)) return false;
	*out = notFoundSupported ? std::string() : RefusedHostName(s);
	return true;
}

bool OverrideHost(const Config &c, const std::string &host, std::string *out, Service *svc) {
	if (c.preset == "Off") return false;
	Service s = ClassifyHost(host);
	const Endpoint *e = EndpointFor(c, s);
	if (e && !e->host.empty()) {
		*out = e->host;
		*svc = s;
		return true;
	}
	std::string h = lower(host);
	for (Service t : {Service::Gate, Service::Stun, Service::Web, Service::Info}) {
		const Endpoint *te = EndpointFor(c, t);
		if (!te->host.empty() && lower(te->host) == h) {
			*out = host;
			*svc = t;
			return true;
		}
	}
	return false;
}

namespace {

struct ParsedUrl {
	std::string scheme, host, port, path;  // path keeps the query 
};

bool parseUrl(const std::string &url, ParsedUrl *u) {
	size_t sep = url.find("://");
	if (sep == std::string::npos) return false;
	u->scheme = lower(url.substr(0, sep));
	size_t hostStart = sep + 3;
	size_t pathStart = url.find('/', hostStart);
	if (pathStart == std::string::npos) pathStart = url.size();
	std::string hostPort = url.substr(hostStart, pathStart - hostStart);
	u->path = url.substr(pathStart);
	u->host = hostPort;
	u->port.clear();
	size_t colon = hostPort.rfind(':');
	if (colon != std::string::npos) {
		u->host = hostPort.substr(0, colon);
		u->port = hostPort.substr(colon + 1);
	}
	return !u->host.empty();
}

bool isConfiguredWebHost(const Config &c, const std::string &host) {
	std::string h = lower(host);
	return (!c.web.host.empty() && lower(c.web.host) == h) || (!c.info.host.empty() && lower(c.info.host) == h);
}

std::string joinUrl(const ParsedUrl &u) {
	return u.scheme + "://" + u.host + (u.port.empty() ? "" : ":" + u.port) + u.path;
}

}  // namespace

bool RewriteUrl(const Config &c, const std::string &url, std::string *out) {
	if (c.preset == "Off") return false;
	ParsedUrl u;
	if (!parseUrl(url, &u)) return false;
	Service s = ClassifyHost(u.host);
	const Endpoint *e = (s == Service::Web || s == Service::Info) ? EndpointFor(c, s) : nullptr;
	bool retail = e && !e->host.empty();
	bool policy = !c.policySuffix.empty() && u.path.find("policy") != std::string::npos;
	if (c.webTls && (retail || isConfiguredWebHost(c, u.host))) {
		// TLS server: https only, there is no plain-HTTP form of these URLs
		u.scheme = "https";
		if (retail) u.host = e->host;
		u.port = c.webTlsPort == 443 ? "" : std::to_string(c.webTlsPort);
		if (retail && policy) u.path += c.policySuffix;
		*out = joinUrl(u);
		return true;
	}
	bool changed = false;
	if (u.scheme == "https" && c.forceHttp) {
		u.scheme = "http";
		if (u.port == "443") u.port.clear();
		changed = true;
	}
	if (retail) {
		u.host = e->host;
		u.port = (e->port && !(u.scheme == "http" && e->port == 80) && !(u.scheme == "https" && e->port == 443))
			? std::to_string(e->port) : "";
		if (policy) u.path += c.policySuffix;
		changed = true;
	}
	if (!changed) return false;
	*out = joinUrl(u);
	return true;
}

bool IsWebServerUrl(const Config &c, const std::string &url) {
	ParsedUrl u;
	if (!parseUrl(url, &u)) return false;
	Service s = ClassifyHost(u.host);
	const Endpoint *e = (s == Service::Web || s == Service::Info) ? EndpointFor(c, s) : nullptr;
	return (e && !e->host.empty()) || isConfiguredWebHost(c, u.host);
}

bool UrlHostPath(const std::string &url, std::string *host, std::string *path) {
	ParsedUrl u;
	if (!parseUrl(url, &u)) return false;
	*host = lower(u.host);
	size_t q = u.path.find_first_of("?#");
	*path = q == std::string::npos ? u.path : u.path.substr(0, q);
	if (path->empty()) *path = "/";
	return true;
}

std::string HttpStatusLine(int code) {
	static const struct { int code; const char *text; } kReasons[] = {
		{200, "OK"}, {201, "Created"}, {204, "No Content"}, {301, "Moved Permanently"}, {302, "Found"},
		{303, "See Other"}, {304, "Not Modified"}, {307, "Temporary Redirect"}, {308, "Permanent Redirect"},
		{400, "Bad Request"}, {401, "Unauthorized"}, {403, "Forbidden"}, {404, "Not Found"},
		{405, "Method Not Allowed"}, {408, "Request Timeout"}, {413, "Payload Too Large"},
		{429, "Too Many Requests"}, {500, "Internal Server Error"}, {502, "Bad Gateway"},
		{503, "Service Unavailable"}, {504, "Gateway Timeout"},
	};
	const char *text = "Status";
	for (const auto &r : kReasons) {
		if (r.code == code) text = r.text;
	}
	return "HTTP/1.1 " + std::to_string(code) + " " + text;
}

void NormalizeResponseHeaders(std::vector<std::string> *headers, size_t bodySize) {
	std::vector<std::string> out;
	for (std::string h : *headers) {
		while (!h.empty() && (h.back() == '\r' || h.back() == '\n')) h.pop_back();
		std::string l = lower(h);
		if (h.empty() || startsWith(l, "transfer-encoding:") || startsWith(l, "content-length:")) continue;
		out.push_back(h);
	}
	out.push_back("Content-Length: " + std::to_string(bodySize));
	headers->swap(out);
}

}  // namespace mponet

// ---- R1: OS resolver with retries and a last-good cache (net_resolve.h)

namespace mponet {

bool ParseDottedIpv4(const std::string &s, uint32_t *ipv4) {
	unsigned a, b, c, d;
	char tail;
	if (sscanf(s.c_str(), "%u.%u.%u.%u%c", &a, &b, &c, &d, &tail) != 4) return false;
	if (a > 255 || b > 255 || c > 255 || d > 255) return false;
	uint8_t *p = (uint8_t *)ipv4;
	p[0] = (uint8_t)a;
	p[1] = (uint8_t)b;
	p[2] = (uint8_t)c;
	p[3] = (uint8_t)d;
	return true;
}

std::string Ipv4String(uint32_t ipv4) {
	const uint8_t *b = (const uint8_t *)&ipv4;
	char s[16];
	snprintf(s, sizeof(s), "%u.%u.%u.%u", b[0], b[1], b[2], b[3]);
	return s;
}

LookupStatus OsLookupIpv4(const std::string &host, uint32_t *ipv4, std::string *err) {
#ifdef _WIN32
	static bool wsaReady = [] { WSADATA d; return WSAStartup(MAKEWORD(2, 2), &d) == 0; }();
	if (!wsaReady) {
		if (err) *err = "WSAStartup failed";
		return LookupStatus::Failed;
	}
#endif
	addrinfo hints;
	memset(&hints, 0, sizeof(hints));
	hints.ai_family = AF_INET;  // the PSP side is IPv4 only
	hints.ai_socktype = SOCK_STREAM;
	addrinfo *res = nullptr;
	int r = getaddrinfo(host.c_str(), nullptr, &hints, &res);
	if (r != 0 || !res) {
		if (err) {
#ifdef _WIN32
			*err = "getaddrinfo error " + std::to_string(r);
#else
			*err = gai_strerror(r);
#endif
		}
		if (res) freeaddrinfo(res);
		// EAI_AGAIN: temporary (no answer from the DNS server yet). Anything else is final.
		return r == EAI_AGAIN ? LookupStatus::Temporary : LookupStatus::Failed;
	}
	*ipv4 = ((sockaddr_in *)res->ai_addr)->sin_addr.s_addr;
	freeaddrinfo(res);
	return LookupStatus::Ok;
}

namespace {
double steadyNow() {
	using namespace std::chrono;
	return duration<double>(steady_clock::now().time_since_epoch()).count();
}
void realSleep(int ms) {
	std::this_thread::sleep_for(std::chrono::milliseconds(ms));
}
}  // namespace

Resolver::Resolver(LookupFn fn, int tries, int backoffMs, double ttl)
	: fn_(fn), tries_(tries < 1 ? 1 : tries), backoffMs_(backoffMs), ttl_(ttl), now_(&steadyNow), sleep_(&realSleep) {}

void Resolver::SetClock(double (*nowSec)(), void (*sleepMs)(int)) {
	now_ = nowSec ? nowSec : &steadyNow;
	sleep_ = sleepMs ? sleepMs : &realSleep;
}

ResolveResult Resolver::Resolve(const std::string &host) {
	ResolveResult r;
	if (ParseDottedIpv4(host, &r.ipv4)) {
		r.ok = true;
		return r;
	}
	double now = now_();
	auto it = cache_.find(host);
	if (it != cache_.end() && now - it->second.when < ttl_) {
		r.ok = true;
		r.ipv4 = it->second.ipv4;
		r.fromCache = true;
		return r;
	}
	for (int i = 0; i < tries_; i++) {
		if (i) sleep_(backoffMs_ * i);
		r.attempts++;
		uint32_t ip = 0;
		LookupStatus st = fn_(host, &ip, &r.error);
		if (st == LookupStatus::Ok) {
			cache_[host] = Entry{ip, now_()};
			r.ok = true;
			r.ipv4 = ip;
			r.error.clear();
			return r;
		}
		if (st == LookupStatus::Failed) break;
	}
	if (it != cache_.end()) {
		r.ok = true;
		r.ipv4 = it->second.ipv4;
		r.fromCache = true;
		r.stale = true;
	}
	return r;
}

}  // namespace mponet
