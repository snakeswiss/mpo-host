// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Router port mapping for the game's UDP port (portmap.h). Own code: SSDP, HTTP/SOAP and NAT-PMP
// over plain sockets, all on one worker thread; the network hooks only set what is wanted.

#include "portmap.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <mutex>
#include <sstream>
#include <thread>

#include "net_file.h"

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include <iphlpapi.h>
typedef SOCKET PmSocket;
#define PM_INVALID INVALID_SOCKET
#define pm_close closesocket
#else
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>
typedef int PmSocket;
#define PM_INVALID (-1)
#define pm_close close
#endif

namespace mponet {
namespace portmap {

namespace {

std::string lower(std::string s) {
	for (char &c : s) c = (char)tolower((unsigned char)c);
	return s;
}

bool startsWithNoCase(const std::string &s, const char *prefix) {
	size_t n = strlen(prefix);
	return s.size() >= n && lower(s.substr(0, n)) == lower(prefix);
}

std::string trim(const std::string &s) {
	size_t a = s.find_first_not_of(" \t\r\n"), b = s.find_last_not_of(" \t\r\n");
	return a == std::string::npos ? std::string() : s.substr(a, b - a + 1);
}

// Text of the first <tag>...</tag> in [from, to) of xml (tag names compared without case, an
// optional namespace prefix is accepted). npos = not found.
size_t findTag(const std::string &lx, const std::string &tag, size_t from, size_t to, size_t *contentStart,
	size_t *contentEnd) {
	size_t p = from;
	while (p < to) {
		size_t lt = lx.find('<', p);
		if (lt == std::string::npos || lt >= to) return std::string::npos;
		size_t nameStart = lt + 1;
		if (nameStart < lx.size() && lx[nameStart] == '/') {
			p = nameStart;
			continue;
		}
		size_t gt = lx.find('>', nameStart);
		if (gt == std::string::npos || gt >= to) return std::string::npos;
		std::string name = lx.substr(nameStart, gt - nameStart);
		size_t sp = name.find_first_of(" \t\r\n/");
		if (sp != std::string::npos) name = name.substr(0, sp);
		size_t colon = name.find(':');
		if (colon != std::string::npos) name = name.substr(colon + 1);
		if (name == tag) {
			size_t close = lx.find("</", gt);
			while (close != std::string::npos && close < to) {
				size_t cgt = lx.find('>', close);
				if (cgt == std::string::npos) return std::string::npos;
				std::string cname = lx.substr(close + 2, cgt - close - 2);
				size_t ccolon = cname.find(':');
				if (ccolon != std::string::npos) cname = cname.substr(ccolon + 1);
				if (trim(cname) == tag) {
					*contentStart = gt + 1;
					*contentEnd = close;
					return lt;
				}
				close = lx.find("</", cgt);
			}
			return std::string::npos;
		}
		p = gt + 1;
	}
	return std::string::npos;
}

std::string baseOf(const Url &u) {
	return "http://" + u.host + ":" + std::to_string(u.port);
}

std::string resolveUrl(const std::string &ref, const std::string &base) {
	if (startsWithNoCase(ref, "http://")) return ref;
	Url b;
	if (!ParseHttpUrl(base, &b)) return std::string();
	if (!ref.empty() && ref[0] == '/') return baseOf(b) + ref;
	std::string dir = b.path.substr(0, b.path.rfind('/') + 1);
	return baseOf(b) + dir + ref;
}

void put16(uint8_t *p, uint16_t v) {
	p[0] = (uint8_t)(v >> 8);
	p[1] = (uint8_t)v;
}
void put32(uint8_t *p, uint32_t v) {
	p[0] = (uint8_t)(v >> 24);
	p[1] = (uint8_t)(v >> 16);
	p[2] = (uint8_t)(v >> 8);
	p[3] = (uint8_t)v;
}
uint16_t get16(const uint8_t *p) { return (uint16_t)(p[0] << 8 | p[1]); }
uint32_t get32(const uint8_t *p) { return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3]; }

}  // namespace

bool ParseHttpUrl(const std::string &url, Url *out) {
	if (!startsWithNoCase(url, "http://")) return false;
	std::string rest = url.substr(7);
	size_t slash = rest.find('/');
	std::string hostport = slash == std::string::npos ? rest : rest.substr(0, slash);
	Url u;
	u.path = slash == std::string::npos ? "/" : rest.substr(slash);
	size_t colon = hostport.rfind(':');
	if (colon != std::string::npos) {
		int p = atoi(hostport.c_str() + colon + 1);
		if (p <= 0 || p > 65535) return false;
		u.port = (uint16_t)p;
		hostport = hostport.substr(0, colon);
	}
	if (hostport.empty()) return false;
	u.host = hostport;
	*out = u;
	return true;
}

bool ParseSsdpAnswer(const std::string &msg, std::string *location) {
	std::istringstream in(msg);
	std::string line;
	if (!std::getline(in, line)) return false;
	if (!startsWithNoCase(line, "HTTP/1.") || line.find(" 200") == std::string::npos) return false;
	while (std::getline(in, line)) {
		size_t colon = line.find(':');
		if (colon == std::string::npos) continue;
		if (lower(trim(line.substr(0, colon))) == "location") {
			*location = trim(line.substr(colon + 1));
			return !location->empty();
		}
	}
	return false;
}

bool FindIgdService(const std::string &xml, const std::string &descUrl, Igd *out) {
	const std::string lx = lower(xml);
	size_t cs, ce;
	std::string base = descUrl;
	if (findTag(lx, "urlbase", 0, lx.size(), &cs, &ce) != std::string::npos) {
		std::string b = trim(xml.substr(cs, ce - cs));
		if (!b.empty()) base = b;
	}
	static const char *const kWanted[] = {
		"urn:schemas-upnp-org:service:wanipconnection:2",
		"urn:schemas-upnp-org:service:wanipconnection:1",
		"urn:schemas-upnp-org:service:wanpppconnection:1",
	};
	for (const char *want : kWanted) {
		size_t p = 0;
		while (true) {
			size_t ss, se;
			size_t at = findTag(lx, "service", p, lx.size(), &ss, &se);
			if (at == std::string::npos) break;
			p = se;
			size_t ts, te, us, ue;
			if (findTag(lx, "servicetype", ss, se, &ts, &te) == std::string::npos) continue;
			if (trim(lx.substr(ts, te - ts)) != want) continue;
			if (findTag(lx, "controlurl", ss, se, &us, &ue) == std::string::npos) continue;
			std::string control = resolveUrl(trim(xml.substr(us, ue - us)), base);
			Url check;
			if (control.empty() || !ParseHttpUrl(control, &check)) continue;
			out->controlUrl = control;
			out->serviceType = trim(xml.substr(ts, te - ts));
			return true;
		}
	}
	return false;
}

std::string SoapBody(const std::string &action, const std::string &serviceType, const Args &args) {
	std::string b = "<?xml version=\"1.0\"?>\r\n<s:Envelope xmlns:s=\"http://schemas.xmlsoap.org/soap/envelope/\" "
		"s:encodingStyle=\"http://schemas.xmlsoap.org/soap/encoding/\"><s:Body><u:" + action + " xmlns:u=\"" +
		serviceType + "\">";
	for (const auto &a : args) b += "<" + a.first + ">" + a.second + "</" + a.first + ">";
	b += "</u:" + action + "></s:Body></s:Envelope>\r\n";
	return b;
}

std::string SoapRequest(const Url &control, const std::string &serviceType, const std::string &action,
	const std::string &body) {
	return "POST " + control.path + " HTTP/1.1\r\nHost: " + control.host + ":" + std::to_string(control.port) +
		"\r\nContent-Type: text/xml; charset=\"utf-8\"\r\nSOAPAction: \"" + serviceType + "#" + action +
		"\"\r\nContent-Length: " + std::to_string(body.size()) + "\r\nConnection: close\r\n\r\n" + body;
}

int HttpStatus(const std::string &resp) {
	if (!startsWithNoCase(resp, "HTTP/1.")) return -1;
	size_t sp = resp.find(' ');
	return sp == std::string::npos ? -1 : atoi(resp.c_str() + sp + 1);
}

std::string HttpBody(const std::string &resp) {
	size_t end = resp.find("\r\n\r\n");
	if (end == std::string::npos) return std::string();
	const std::string head = lower(resp.substr(0, end));
	std::string body = resp.substr(end + 4);
	if (head.find("transfer-encoding: chunked") != std::string::npos) {
		std::string out;
		size_t p = 0;
		while (p < body.size()) {
			size_t eol = body.find("\r\n", p);
			if (eol == std::string::npos) break;
			unsigned long n = strtoul(body.substr(p, eol - p).c_str(), nullptr, 16);
			if (n == 0) break;
			if (eol + 2 + n > body.size()) {
				out += body.substr(eol + 2);
				break;
			}
			out += body.substr(eol + 2, n);
			p = eol + 2 + n + 2;
		}
		return out;
	}
	size_t cl = head.find("content-length:");
	if (cl != std::string::npos) {
		size_t n = (size_t)atol(head.c_str() + cl + 15);
		if (n < body.size()) body.resize(n);
	}
	return body;
}

int SoapResult(const std::string &resp) {
	int status = HttpStatus(resp);
	if (status < 0) return -1;
	if (status == 200) return 0;
	const std::string body = HttpBody(resp), lb = lower(body);
	size_t cs, ce;
	if (findTag(lb, "errorcode", 0, lb.size(), &cs, &ce) != std::string::npos) {
		int code = atoi(trim(body.substr(cs, ce - cs)).c_str());
		if (code > 0) return code;
	}
	return status;
}

void NatPmpRequest(uint16_t internalPort, uint16_t externalPort, uint32_t lifetime, uint8_t out[12]) {
	out[0] = 0;  // version
	out[1] = 1;  // map UDP
	out[2] = out[3] = 0;
	put16(out + 4, internalPort);
	put16(out + 6, externalPort);
	put32(out + 8, lifetime);
}

bool NatPmpReply(const uint8_t *p, size_t n, uint16_t internalPort, int *result, uint16_t *externalPort,
	uint32_t *lifetime) {
	if (n < 16 || p[0] != 0 || p[1] != 129) return false;
	if (get16(p + 8) != internalPort) return false;
	*result = get16(p + 2);
	*externalPort = get16(p + 10);
	*lifetime = get32(p + 12);
	return true;
}

std::string LeftoverText(const Leftover &l) {
	std::string s = "kind=" + l.kind + "\nport=" + std::to_string(l.port) + "\n";
	if (l.kind == "upnp") s += "control=" + l.controlUrl + "\nservice=" + l.serviceType + "\n";
	else s += "gateway=" + l.gateway + "\n";
	return s;
}

bool ParseLeftover(const std::string &text, Leftover *out) {
	Leftover l;
	std::istringstream in(text);
	std::string line;
	while (std::getline(in, line)) {
		size_t eq = line.find('=');
		if (eq == std::string::npos) continue;
		std::string k = trim(line.substr(0, eq)), v = trim(line.substr(eq + 1));
		if (k == "kind") l.kind = v;
		else if (k == "port") l.port = (uint16_t)atoi(v.c_str());
		else if (k == "control") l.controlUrl = v;
		else if (k == "service") l.serviceType = v;
		else if (k == "gateway") l.gateway = v;
	}
	if (l.port == 0) return false;
	Url u;
	if (l.kind == "upnp" && ParseHttpUrl(l.controlUrl, &u) && !l.serviceType.empty()) {
		*out = l;
		return true;
	}
	in_addr a;
	if (l.kind == "natpmp" && inet_pton(AF_INET, l.gateway.c_str(), &a) == 1) {
		*out = l;
		return true;
	}
	return false;
}

}  // namespace portmap

// ---- runtime ------------------------------------------------------------------------------------

namespace {

using namespace portmap;

constexpr const char *kStateFile = "portmap.state";
constexpr const char *kDescription = "SaveMGO MPO";

double wallNow() {
	using namespace std::chrono;
	return duration<double>(steady_clock::now().time_since_epoch()).count();
}

// What the router offers (searched once when the option is on, before the game goes online, so the
// mapping is in place before the game's own UDP check; searched again when it stops answering).
struct Router {
	bool igd = false;
	Igd service;
	std::string gateway;  // NAT-PMP
	bool natPmp = false;
};

// Heap state, never freed (the worker can outlive static destruction at exit).
struct Runtime {
	std::mutex lock;
	std::condition_variable cv;
	std::atomic<PortMapLog> log{nullptr};  // read without the lock (lines are written with it held)
	bool enabled = false;
	bool configured = false;
	std::string stateDir;
	bool threadStarted = false;
	bool stop = false;
	bool busy = false;
	// what the game wants
	uint16_t gamePort = 0;
	bool bound = false;
	double closedAt = 0;
	bool offLogged = false;
	// what is mapped
	int kind = 0;  // 1 UPnP, 2 NAT-PMP
	Leftover current;
	bool permanent = false;
	double renewAt = 0;
	double nextTry = 0;
	uint16_t failedPort = 0;
	// the router, searched once the option is on
	bool probed = false;
	Router found;
	// crash leftover to remove
	bool leftoverPending = false;
	Leftover leftover;
	// test overrides
	std::string testDesc, testGateway;
	int lease = 600;
	double grace = 60;
};

Runtime &R() {
	static Runtime *r = new Runtime();
	return *r;
}

void logLine(bool warn, const char *fmt, ...) {
	PortMapLog sink = R().log.load();
	if (!sink) return;
	char buf[256];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(buf, sizeof(buf), fmt, ap);
	va_end(ap);
	sink(warn, buf);
}

void netInit() {
#ifdef _WIN32
	static std::once_flag once;
	std::call_once(once, [] {
		WSADATA d;
		WSAStartup(MAKEWORD(2, 2), &d);
	});
#endif
}

void setNonBlocking(PmSocket s, bool on) {
#ifdef _WIN32
	u_long v = on ? 1 : 0;
	ioctlsocket(s, FIONBIO, &v);
#else
	int f = fcntl(s, F_GETFL, 0);
	fcntl(s, F_SETFL, on ? (f | O_NONBLOCK) : (f & ~O_NONBLOCK));
#endif
}

// Waits until s is readable (or writable); false on timeout.
bool waitFor(PmSocket s, bool write, int ms) {
#ifdef _WIN32
	fd_set set;
	FD_ZERO(&set);
	FD_SET(s, &set);
	timeval tv{ms / 1000, (ms % 1000) * 1000};
	int r = select(0, write ? nullptr : &set, write ? &set : nullptr, nullptr, &tv);
	return r > 0;
#else
	pollfd p{s, (short)(write ? POLLOUT : POLLIN), 0};
	return poll(&p, 1, ms) > 0;
#endif
}

bool resolve4(const std::string &host, sockaddr_in *out) {
	memset(out, 0, sizeof(*out));
	out->sin_family = AF_INET;
	if (inet_pton(AF_INET, host.c_str(), &out->sin_addr) == 1) return true;
	addrinfo hints{}, *res = nullptr;
	hints.ai_family = AF_INET;
	if (getaddrinfo(host.c_str(), nullptr, &hints, &res) != 0 || !res) return false;
	out->sin_addr = ((sockaddr_in *)res->ai_addr)->sin_addr;
	freeaddrinfo(res);
	return true;
}

// One HTTP exchange (request sent as is, answer read to the end), at most about timeoutMs.
// localIp = the PC's address on the way to the server (for AddPortMapping), dotted.
bool httpExchange(const Url &u, const std::string &request, std::string *answer, std::string *localIp,
	int timeoutMs = 3000) {
	sockaddr_in sa;
	if (!resolve4(u.host, &sa)) return false;
	sa.sin_port = htons(u.port);
	PmSocket s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
	if (s == PM_INVALID) return false;
	setNonBlocking(s, true);
	const double deadline = wallNow() + timeoutMs / 1000.0;
	auto left = [&]() { return std::max(1, (int)((deadline - wallNow()) * 1000)); };
	connect(s, (sockaddr *)&sa, sizeof(sa));
	bool ok = waitFor(s, true, left());
	if (ok) {
		int err = 0;
		socklen_t len = sizeof(err);
		getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&err, &len);
		ok = err == 0;
	}
	if (ok && localIp) {
		sockaddr_in me{};
		socklen_t ml = sizeof(me);
		char buf[INET_ADDRSTRLEN] = {};
		ok = getsockname(s, (sockaddr *)&me, &ml) == 0 && inet_ntop(AF_INET, &me.sin_addr, buf, sizeof(buf));
		*localIp = buf;
	}
	size_t sent = 0;
	while (ok && sent < request.size()) {
		if (!waitFor(s, true, left())) {
			ok = false;
			break;
		}
#ifdef MSG_NOSIGNAL
		int n = send(s, request.data() + sent, (int)(request.size() - sent), MSG_NOSIGNAL);
#else
		int n = send(s, request.data() + sent, (int)(request.size() - sent), 0);
#endif
		if (n <= 0) {
			ok = false;
			break;
		}
		sent += n;
	}
	answer->clear();
	while (ok && wallNow() < deadline && answer->size() < (1 << 16)) {
		if (!waitFor(s, false, left())) break;
		char buf[4096];
		int n = recv(s, buf, sizeof(buf), 0);
		if (n <= 0) break;
		answer->append(buf, n);
	}
	pm_close(s);
	return ok && !answer->empty();
}

bool httpGet(const std::string &url, std::string *body) {
	Url u;
	if (!ParseHttpUrl(url, &u)) return false;
	std::string ans;
	std::string req = "GET " + u.path + " HTTP/1.1\r\nHost: " + u.host + ":" + std::to_string(u.port) +
		"\r\nConnection: close\r\n\r\n";
	if (!httpExchange(u, req, &ans, nullptr) || HttpStatus(ans) != 200) return false;
	*body = HttpBody(ans);
	return true;
}

int soapCall(const std::string &controlUrl, const std::string &service, const std::string &action, const Args &args,
	std::string *localIp = nullptr) {
	Url u;
	if (!ParseHttpUrl(controlUrl, &u)) return -1;
	std::string ans;
	if (!httpExchange(u, SoapRequest(u, service, action, SoapBody(action, service, args)), &ans, localIp)) return -1;
	return SoapResult(ans);
}

// SSDP search for an IGD; description URLs in answer order, at most about timeoutMs.
std::vector<std::string> ssdpSearch(int timeoutMs, bool firstOnly) {
	std::vector<std::string> found;
	PmSocket s = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
	if (s == PM_INVALID) return found;
	int ttl = 2;
	setsockopt(s, IPPROTO_IP, IP_MULTICAST_TTL, (const char *)&ttl, sizeof(ttl));
	sockaddr_in any{};
	any.sin_family = AF_INET;
	bind(s, (sockaddr *)&any, sizeof(any));
	sockaddr_in to{};
	to.sin_family = AF_INET;
	to.sin_port = htons(1900);
	inet_pton(AF_INET, "239.255.255.250", &to.sin_addr);
	static const char *const kSt[] = {
		"urn:schemas-upnp-org:device:InternetGatewayDevice:1",
		"urn:schemas-upnp-org:service:WANIPConnection:1",
		"urn:schemas-upnp-org:service:WANPPPConnection:1",
		"urn:schemas-upnp-org:device:InternetGatewayDevice:2",
	};
	for (const char *st : kSt) {
		std::string m = std::string("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\nST: ") +
			st + "\r\n\r\n";
		sendto(s, m.data(), (int)m.size(), 0, (sockaddr *)&to, sizeof(to));
	}
	const double deadline = wallNow() + timeoutMs / 1000.0;
	while (wallNow() < deadline) {
		if (!waitFor(s, false, std::max(1, (int)((deadline - wallNow()) * 1000)))) break;
		char buf[2048];
		int n = recvfrom(s, buf, sizeof(buf) - 1, 0, nullptr, nullptr);
		if (n <= 0) continue;
		std::string loc;
		if (ParseSsdpAnswer(std::string(buf, n), &loc) && std::find(found.begin(), found.end(), loc) == found.end()) {
			found.push_back(loc);
			if (firstOnly) break;
		}
	}
	pm_close(s);
	return found;
}

// Default IPv4 gateway (for NAT-PMP), dotted; "" when unknown.
std::string defaultGateway() {
#ifdef _WIN32
	MIB_IPFORWARDROW row{};
	in_addr dst;
	inet_pton(AF_INET, "8.8.8.8", &dst);
	if (GetBestRoute(dst.s_addr, 0, &row) != NO_ERROR || row.dwForwardNextHop == 0) return std::string();
	in_addr gw;
	gw.s_addr = row.dwForwardNextHop;
	char buf[INET_ADDRSTRLEN] = {};
	inet_ntop(AF_INET, &gw, buf, sizeof(buf));
	return buf;
#elif defined(__linux__)
	std::ifstream f("/proc/net/route");
	std::string line;
	std::getline(f, line);
	while (std::getline(f, line)) {
		char iface[64];
		unsigned long dest = 1, gw = 0, flags = 0;
		if (sscanf(line.c_str(), "%63s %lx %lx %lx", iface, &dest, &gw, &flags) == 4 && dest == 0 && gw != 0) {
			in_addr a;
			a.s_addr = (uint32_t)gw;  // the kernel writes it in network order
			char buf[INET_ADDRSTRLEN] = {};
			inet_ntop(AF_INET, &a, buf, sizeof(buf));
			return buf;
		}
	}
	return std::string();
#else
	return std::string();
#endif
}

// NAT-PMP mapping (lifetime 0 = remove). result = the NAT-PMP result code, -1 = no answer.
int natPmp(const std::string &gateway, uint16_t port, uint32_t lifetime, uint32_t *granted) {
	sockaddr_in gw;
	if (!resolve4(gateway, &gw)) return -1;
	gw.sin_port = htons(5351);
	PmSocket s = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
	if (s == PM_INVALID) return -1;
	uint8_t req[12];
	NatPmpRequest(port, lifetime ? port : 0, lifetime, req);
	int result = -1;
	for (int wait = 250; wait <= 1000 && result < 0; wait *= 2) {
		sendto(s, (const char *)req, sizeof(req), 0, (sockaddr *)&gw, sizeof(gw));
		const double deadline = wallNow() + wait / 1000.0;
		while (result < 0 && wallNow() < deadline) {
			if (!waitFor(s, false, std::max(1, (int)((deadline - wallNow()) * 1000)))) break;
			uint8_t buf[64];
			sockaddr_in from{};
			socklen_t fl = sizeof(from);
			int n = recvfrom(s, (char *)buf, sizeof(buf), 0, (sockaddr *)&from, &fl);
			if (n <= 0 || from.sin_addr.s_addr != gw.sin_addr.s_addr) continue;
			int r;
			uint16_t ext;
			uint32_t life;
			if (NatPmpReply(buf, (size_t)n, port, &r, &ext, &life)) {
				result = r;
				if (granted) *granted = life;
			}
		}
	}
	pm_close(s);
	return result;
}

// NAT-PMP external address request (no mapping): true when the gateway speaks NAT-PMP.
bool natPmpProbe(const std::string &gateway) {
	sockaddr_in gw;
	if (!resolve4(gateway, &gw)) return false;
	gw.sin_port = htons(5351);
	PmSocket s = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
	if (s == PM_INVALID) return false;
	const uint8_t req[2] = {0, 0};
	bool ok = false;
	for (int wait = 250; wait <= 500 && !ok; wait *= 2) {
		sendto(s, (const char *)req, 2, 0, (sockaddr *)&gw, sizeof(gw));
		if (!waitFor(s, false, wait)) continue;
		uint8_t buf[32];
		sockaddr_in from{};
		socklen_t fl = sizeof(from);
		int n = recvfrom(s, (char *)buf, sizeof(buf), 0, (sockaddr *)&from, &fl);
		ok = n >= 12 && from.sin_addr.s_addr == gw.sin_addr.s_addr && buf[0] == 0 && buf[1] == 128 && buf[2] == 0 && buf[3] == 0;
	}
	pm_close(s);
	return ok;
}

std::string statePath(const Runtime &r) {
	if (r.stateDir.empty()) return std::string();
	std::string d = r.stateDir;
	if (d.back() != '/' && d.back() != '\\') d += '/';
	return d + kStateFile;
}

void writeState(const std::string &path, const Leftover &l) {
	if (!path.empty()) WriteFileUtf8(path, LeftoverText(l));
}

void removeState(const std::string &path) {
	if (!path.empty()) RemoveAllUtf8(path);
}

bool removeMapping(const Leftover &l) {
	if (l.kind == "upnp")
		return soapCall(l.controlUrl, l.serviceType, "DeletePortMapping",
			{{"NewRemoteHost", ""}, {"NewExternalPort", std::to_string(l.port)}, {"NewProtocol", "UDP"}}) == 0;
	if (l.kind == "natpmp") return natPmp(l.gateway, l.port, 0, nullptr) == 0;
	return false;
}

struct MapResult {
	int kind = 0;
	Leftover l;
	bool permanent = false;
	int lease = 0;
	bool noAnswer = false;  // the known router did not answer: search again
	std::string why;
};

Router discover(const std::string &testDesc, const std::string &testGateway) {
	Router f;
	std::vector<std::string> descs;
	if (testDesc == "none") {
		// test switch: no UPnP search at all
	} else if (!testDesc.empty()) {
		descs.push_back(testDesc);
	} else {
		descs = ssdpSearch(1500, true);
	}
	for (int round = 0; round < 2 && !f.igd; round++) {
		for (const std::string &d : descs) {
			std::string xml;
			if (httpGet(d, &xml) && FindIgdService(xml, d, &f.service)) {
				f.igd = true;
				break;
			}
		}
		if (f.igd || !testDesc.empty() || descs.empty()) break;
		// the first answer was not a usable gateway: listen for all of them once
		std::vector<std::string> more = ssdpSearch(2000, false), rest;
		for (const std::string &d : more)
			if (std::find(descs.begin(), descs.end(), d) == descs.end()) rest.push_back(d);
		descs = rest;
	}
	if (!f.igd) {
		f.gateway = testGateway == "none" ? std::string() : !testGateway.empty() ? testGateway : defaultGateway();
		f.natPmp = !f.gateway.empty() && natPmpProbe(f.gateway);
	}
	return f;
}

MapResult mapPort(uint16_t port, int lease, const Router &f) {
	MapResult m;
	if (f.igd) {
		const Igd &igd = f.service;
		std::string localIp;
		// The PC's own address on the way to the router: the mapping's internal client.
		soapCall(igd.controlUrl, igd.serviceType, "GetExternalIPAddress", {}, &localIp);
		if (localIp.empty()) {
			m.noAnswer = true;
			m.why = "the UPnP router did not answer";
			return m;
		}
		auto add = [&](int leaseSeconds) {
			return soapCall(igd.controlUrl, igd.serviceType, "AddPortMapping",
				{{"NewRemoteHost", ""}, {"NewExternalPort", std::to_string(port)}, {"NewProtocol", "UDP"},
				 {"NewInternalPort", std::to_string(port)}, {"NewInternalClient", localIp}, {"NewEnabled", "1"},
				 {"NewPortMappingDescription", kDescription}, {"NewLeaseDuration", std::to_string(leaseSeconds)}});
		};
		int r = add(lease);
		if (r == 725) {  // OnlyPermanentLeasesSupported
			r = add(0);
			m.permanent = r == 0;
		}
		if (r == 0) {
			m.kind = 1;
			m.lease = m.permanent ? 0 : lease;
			m.l.kind = "upnp";
			m.l.controlUrl = igd.controlUrl;
			m.l.serviceType = igd.serviceType;
			m.l.port = port;
			return m;
		}
		m.noAnswer = r < 0;
		char why[96];
		snprintf(why, sizeof(why), r > 0 ? "the router refused it (UPnP error %d)" : "the UPnP router did not answer", r);
		m.why = why;
		return m;
	}
	if (f.natPmp) {
		uint32_t granted = 0;
		int r = natPmp(f.gateway, port, (uint32_t)lease, &granted);
		if (r == 0) {
			m.kind = 2;
			m.lease = (int)granted;
			m.l.kind = "natpmp";
			m.l.gateway = f.gateway;
			m.l.port = port;
			return m;
		}
		m.noAnswer = r < 0;
		char why[96];
		snprintf(why, sizeof(why), r > 0 ? "the router refused it (NAT-PMP result %d)" : "the NAT-PMP router did not answer", r);
		m.why = why;
		return m;
	}
	m.noAnswer = true;
	m.why = "no router answered (UPnP or NAT-PMP)";
	return m;
}

void worker() {
	Runtime &r = R();
	std::unique_lock<std::mutex> lk(r.lock);
	while (!r.stop) {
		r.cv.wait_for(lk, std::chrono::milliseconds(500));
		if (r.stop) break;
		const double now = wallNow();
		if (r.leftoverPending) {
			Leftover lo = r.leftover;
			r.leftoverPending = false;
			const std::string path = statePath(r);
			r.busy = true;
			lk.unlock();
			bool removed = removeMapping(lo);
			removeState(path);
			if (removed) logLine(false, "router: removed the port mapping an earlier run left (UDP %u)", lo.port);
			lk.lock();
			r.busy = false;
			r.cv.notify_all();
			continue;
		}
		if (r.enabled && !r.probed) {
			// Before the game goes online: which router is there (no mapping yet).
			const std::string testDesc = r.testDesc, testGateway = r.testGateway;
			r.busy = true;
			lk.unlock();
			Router f = discover(testDesc, testGateway);
			lk.lock();
			r.found = f;
			r.probed = true;
			r.busy = false;
			r.cv.notify_all();
			continue;
		}
		const bool want = r.enabled && r.gamePort != 0 && (r.bound || now - r.closedAt < r.grace);
		if (want && (r.kind == 0 || r.current.port != r.gamePort) && now >= r.nextTry) {
			const uint16_t port = r.gamePort;
			Leftover old = r.current;
			const int oldKind = r.kind;
			const int lease = r.lease;
			const std::string testDesc = r.testDesc, testGateway = r.testGateway, path = statePath(r);
			Router f = r.found;
			r.busy = true;
			lk.unlock();
			if (oldKind) removeMapping(old);  // the game moved to another port
			if (!f.igd && !f.natPmp) f = discover(testDesc, testGateway);
			MapResult m = mapPort(port, lease, f);
			if (!m.kind && m.noAnswer) {  // the router changed or restarted: search again once
				f = discover(testDesc, testGateway);
				m = mapPort(port, lease, f);
			}
			if (m.kind) {
				writeState(path, m.l);
				if (m.permanent) logLine(false, "router: game port UDP %u opened (UPnP; the router keeps it until the game leaves it)", port);
				else logLine(false, "router: game port UDP %u opened (%s, lease %d s)", port, m.kind == 1 ? "UPnP" : "NAT-PMP", m.lease);
			} else if (oldKind) {
				removeState(path);
			}
			lk.lock();
			r.busy = false;
			r.found = f;
			r.kind = m.kind;
			r.current = m.l;
			r.permanent = m.permanent;
			if (m.kind) {
				const int life = m.lease > 0 ? m.lease : 0;
				r.renewAt = life ? now + std::max(2, life / 2) : 0;
				r.failedPort = 0;
			} else {
				r.nextTry = now + 120;  // not again for every rebind
				if (r.failedPort != port) logLine(true, "router: game port UDP %u not opened: %s", port, m.why.c_str());
				r.failedPort = port;
			}
			r.cv.notify_all();
			continue;
		}
		if (want && r.kind && r.renewAt && now >= r.renewAt) {
			Leftover cur = r.current;
			const int lease = r.lease;
			r.busy = true;
			lk.unlock();
			bool ok;
			uint32_t granted = (uint32_t)lease;
			if (cur.kind == "upnp") {
				std::string localIp;
				soapCall(cur.controlUrl, cur.serviceType, "GetExternalIPAddress", {}, &localIp);
				ok = !localIp.empty() && soapCall(cur.controlUrl, cur.serviceType, "AddPortMapping",
					{{"NewRemoteHost", ""}, {"NewExternalPort", std::to_string(cur.port)}, {"NewProtocol", "UDP"},
					 {"NewInternalPort", std::to_string(cur.port)}, {"NewInternalClient", localIp}, {"NewEnabled", "1"},
					 {"NewPortMappingDescription", kDescription}, {"NewLeaseDuration", std::to_string(lease)}}) == 0;
			} else {
				ok = natPmp(cur.gateway, cur.port, (uint32_t)lease, &granted) == 0;
			}
			lk.lock();
			r.busy = false;
			r.renewAt = wallNow() + (ok ? std::max(2, (int)granted / 2) : 30);
			if (!ok) logLine(true, "router: renewing the game port UDP %u failed, trying again", cur.port);
			r.cv.notify_all();
			continue;
		}
		if (!want && r.kind) {
			Leftover cur = r.current;
			const std::string path = statePath(r);
			r.kind = 0;
			r.busy = true;
			lk.unlock();
			removeMapping(cur);
			removeState(path);
			logLine(false, "router: game port UDP %u closed", cur.port);
			lk.lock();
			r.busy = false;
			r.cv.notify_all();
		}
	}
}

void startWorker(Runtime &r) {  // lock held
	if (r.threadStarted) return;
	r.threadStarted = true;
	netInit();
	std::thread(&worker).detach();
}

}  // namespace

void PortMapSetLog(PortMapLog sink) {
	R().log.store(sink);
}

void PortMapConfigure(bool enabled, const std::string &stateDir) {
	Runtime &r = R();
	std::lock_guard<std::mutex> lk(r.lock);
	r.enabled = enabled;
	r.offLogged = false;
	if (enabled) {
		startWorker(r);
		r.cv.notify_all();
	}
	if (r.configured && r.stateDir == stateDir) return;
	r.configured = true;
	r.stateDir = stateDir;
	const std::string path = statePath(r);
	std::string text;
	Leftover lo;
	if (!path.empty() && ReadFileUtf8(path, &text) && ParseLeftover(text, &lo) && r.kind == 0) {
		r.leftover = lo;
		r.leftoverPending = true;
		startWorker(r);
		r.cv.notify_all();
	}
}

void PortMapGameBound(uint16_t hostPort) {
	Runtime &r = R();
	std::lock_guard<std::mutex> lk(r.lock);
	if (!r.enabled) {
		if (!r.offLogged) {
			r.offLogged = true;
			logLine(false, "router: automatic opening of the game port is off");
		}
		return;
	}
	if (r.gamePort != hostPort) r.nextTry = 0;
	r.gamePort = hostPort;
	r.bound = true;
	startWorker(r);
	r.cv.notify_all();
}

void PortMapGameClosed(uint16_t hostPort) {
	Runtime &r = R();
	std::lock_guard<std::mutex> lk(r.lock);
	if (hostPort != r.gamePort || !r.bound) return;
	r.bound = false;
	r.closedAt = wallNow();
	r.cv.notify_all();
}

void PortMapShutdown() {
	Runtime &r = R();
	Leftover cur;
	std::string path;
	{
		std::unique_lock<std::mutex> lk(r.lock);
		r.stop = true;
		r.cv.notify_all();
		r.cv.wait_for(lk, std::chrono::seconds(4), [&] { return !r.busy; });
		if (r.kind == 0) return;
		cur = r.current;
		path = statePath(r);
		r.kind = 0;
	}
	if (removeMapping(cur)) removeState(path);  // else the next start removes it
}

void PortMapTestOverride(const std::string &descUrl, const std::string &natPmpGateway, int leaseSeconds,
	int graceSeconds) {
	Runtime &r = R();
	std::lock_guard<std::mutex> lk(r.lock);
	r.testDesc = descUrl;
	r.testGateway = natPmpGateway;
	r.probed = false;
	r.found = Router();
	r.lease = leaseSeconds > 0 ? leaseSeconds : 600;
	r.grace = graceSeconds > 0 ? graceSeconds : 60;
}

int PortMapState(uint16_t *port) {
	Runtime &r = R();
	std::lock_guard<std::mutex> lk(r.lock);
	if (port) *port = r.kind ? r.current.port : 0;
	return r.kind;
}

}  // namespace mponet
