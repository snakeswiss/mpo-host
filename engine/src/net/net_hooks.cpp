// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
#include "net_hooks.h"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <set>
#include <thread>

#include "Common/Log.h"
#include "Common/Net/SocketCompat.h"
#include "Core/Config.h"
#include "Core/ConfigValues.h"
#include "Core/CoreTiming.h"
#include "Core/ELF/ParamSFO.h"
#include "Core/HLE/NetOverride.h"
#include "Core/HLE/SocketManager.h"
#include "Core/System.h"
#include "../runtime/mpo_testenv.h"
// M6: TLS for the game's https requests needs patch 0005 and a PPSSPP build with HTTPS (naett).
#if defined(NET_OVERRIDE_HOOKS_V5) && !defined(HTTPS_NOT_AVAILABLE)
#define MPONET_TLS 1
#include "ext/naett-lib/naett.h"
#if defined(__linux__) && !defined(__ANDROID__)
extern "C" int naettCurlLoad(void);  // libcurl is dlopened (naett_curl.h)
#define MPONET_TLS_DLOPEN 1
#endif
#else
#define MPONET_TLS 0
#endif
#include "net_resolve.h"
#include "net_rewrite.h"
#include "udp_binds.h"
#include "portmap.h"
#ifdef NET_AP_SCAN
#include "wifi_scan.h"
#endif

// The host-only build (src/host/identity.cpp): the game's UDP port offset of this instance; -1 = this file's own rule.
int g_mpoHostUdpPortOffset = -1;
void MpoHostGamePort(int asked, int bound);      // src/host/identity.cpp: the log line

namespace mponet {

namespace {

constexpr int kPspSockStream = 1;  // PSP_NET_INET_SOCK_STREAM
constexpr int kPspSockDgram = 2;   // PSP_NET_INET_SOCK_DGRAM

struct State {
	std::mutex lock;
	Config cfg = Preset("SaveMGO");
	Stats stats;
	std::map<uint32_t, std::set<Service>> serviceIps;  // resolved ipv4 (network order) -> services
	UdpBinds udp;
	std::map<int, uint16_t> gamePortSocks;            // PSP UDP socket id -> host port mapped on the router
	std::string iniDir;                                // folder of mpo_net.ini (router mapping state file)
	RefusalGate refusal;                               // M5
	std::mutex resolveLock;
	Resolver resolver;
};
State &S() {
	static State *s = new State();
	return *s;
}

// Emulated seconds (thread-safe read), for timing logs at LogLevel 2.
double emuSeconds() {
	return CoreTiming::PeekGlobalTimeUs() / 1e6;
}

std::string ipStr(uint32_t ipv4) {
	return Ipv4String(ipv4);
}

#ifdef NET_OVERRIDE_HOOKS_V4
constexpr bool kNotFoundAnswer = true;   // patch 0004: an empty name = not found, no lookup
#else
constexpr bool kNotFoundAnswer = false;  // reserved .invalid names instead
#endif

bool resolveHost(const std::string &host, std::string *out, bool *osOnly) {
	State &st = S();
	Service s = Service::None;
	int logLevel;
	{
		std::lock_guard<std::mutex> lk(st.lock);
		if (st.refusal.Refused()) {
			// M5: no log line, the lookup just fails like a missing DNS answer
			if (!st.refusal.Lookup(host, kNotFoundAnswer, out)) return false;
			*osOnly = true;
			st.stats.refusedLookups++;
			return true;
		}
		if (!OverrideHost(st.cfg, host, out, &s)) return false;
		*osOnly = st.cfg.skipInfraDns;
		logLevel = st.cfg.logLevel;
		if (*out != host) {
			st.stats.hostOverrides++;
			if (logLevel >= 1)
				INFO_LOG(Log::sceNet, "mponet: %s host %s -> %s", ServiceName(s), host.c_str(), out->c_str());
		}
	}
	if (!*osOnly) return true;
	// R1: the configured name is resolved here (IPv4, retries, last good answer on failure) and
	// handed to PPSSPP as a dotted address.
	ResolveResult r;
	{
		std::lock_guard<std::mutex> lk(st.resolveLock);
		r = st.resolver.Resolve(*out);
	}
	std::lock_guard<std::mutex> lk(st.lock);
	if (!r.ok) {
		st.stats.resolveFailures++;
		WARN_LOG(Log::sceNet, "mponet: cannot resolve %s server %s: %s (%d tries)", ServiceName(s), out->c_str(),
			r.error.c_str(), r.attempts);
		return true;
	}
	if (r.stale) {
		st.stats.resolveStale++;
		WARN_LOG(Log::sceNet, "mponet: %s server %s not resolved now (%s), using the last answer %s", ServiceName(s),
			out->c_str(), r.error.c_str(), ipStr(r.ipv4).c_str());
	} else if (logLevel >= 2 && r.attempts) {
		INFO_LOG(Log::sceNet, "mponet: %s server %s = %s (%d lookups)", ServiceName(s), out->c_str(), ipStr(r.ipv4).c_str(),
			r.attempts);
	}
	*out = ipStr(r.ipv4);
	return true;
}

void hostResolved(const std::string &host, uint32_t ipv4) {
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	std::string dummy;
	Service s = Service::None;
	if (OverrideHost(st.cfg, host, &dummy, &s)) st.serviceIps[ipv4].insert(s);
}

bool isService(State &st, uint32_t ip, Service s) {
	auto it = st.serviceIps.find(ip);
	return it != st.serviceIps.end() && it->second.count(s);
}

void connectTo(int socket, int pspType, uint32_t *ipv4, uint16_t *port) {
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	if (pspType != kPspSockStream) return;
	if (st.cfg.gate.port && *port == GamePort(Service::Gate) && st.cfg.gate.port != *port && isService(st, *ipv4, Service::Gate)) {
		if (st.cfg.logLevel >= 1) INFO_LOG(Log::sceNet, "mponet: gate port %d -> %d", *port, st.cfg.gate.port);
		*port = (uint16_t)st.cfg.gate.port;
		st.stats.portRewrites++;
	}
	if (st.cfg.logLevel >= 2)
		INFO_LOG(Log::sceNet, "mponet: tcp connect sock %d to %s:%d t=%.3f", socket, ipStr(*ipv4).c_str(), *port, emuSeconds());
}

void sendTo(int socket, uint32_t *ipv4, uint16_t *port) {
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	if (st.cfg.logLevel >= 2)
		INFO_LOG(Log::sceNet, "mponet: udp send sock %d to %s:%d t=%.3f", socket, ipStr(*ipv4).c_str(), *port, emuSeconds());
	if (st.cfg.stun.port && *port == GamePort(Service::Stun) && st.cfg.stun.port != *port && isService(st, *ipv4, Service::Stun)) {
		*port = (uint16_t)st.cfg.stun.port;
		st.stats.portRewrites++;
	}
}

// The lobby's own messages are the business of the program the game is pointed at (hostnet): they pass as they are.
void beforeSend(int socket, uint8_t *data, uint32_t len) {
	(void)socket;
	(void)data;
	(void)len;
}

void afterSend(int socket, const uint8_t *data, int sent) {
	(void)data;
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	if (sent <= 0 && st.cfg.logLevel >= 1)
		WARN_LOG(Log::sceNet, "mponet: tcp send sock %d failed (%d) t=%.3f", socket, sent, emuSeconds());
}

void closed(int socket) {
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	st.udp.OnClose(socket);
	auto gp = st.gamePortSocks.find(socket);
	if (gp != st.gamePortSocks.end()) {
		PortMapGameClosed(gp->second);
		st.gamePortSocks.erase(gp);
	}
}

bool rewriteUrl(const std::string &url, std::string *out) {
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	// M5: URLs stay as the game wrote them; the lookup of their host fails in resolveHost
	if (st.refusal.Refused() || !RewriteUrl(st.cfg, url, out)) return false;
#ifndef NET_OVERRIDE_HOOKS_V5
	// M6: without the TLS hook (patch 0005) an https URL would go out as plain HTTP: refuse it
	if (st.cfg.webTls && IsWebServerUrl(st.cfg, url)) {
		std::string host, path;
		UrlHostPath(*out, &host, &path);
		WARN_LOG(Log::sceNet, "mponet: web TLS configured but PPSSPP lacks patch 0005: %s%s not sent", host.c_str(), path.c_str());
		*out = "https://" + RefusedHostName(Service::Web) + path;
	}
#endif
	st.stats.urlRewrites++;
	return true;
}

#ifdef NET_OVERRIDE_HOOKS_V5
// M6: the game's https requests through the system TLS stack (naett: WinHTTP, NSURLSession or
// libcurl), certificates checked against the system trust store like the frontend's updater.
// A failure is final: the game gets an error, there is no plain-HTTP retry.
constexpr size_t kHttpsBodyLimit = 4 << 20;

#if MPONET_TLS
bool tlsReady() {
	static std::once_flag once;
	static bool ready = false;
	std::call_once(once, [] {
#ifdef MPONET_TLS_DLOPEN
		ready = naettCurlLoad() != 0;
#else
		ready = true;
#endif
		if (ready) naettInit(nullptr);  // naett ignores a repeat of PPSSPP's own call
	});
	return ready;
}

// Owned by one request; leaked when the transfer outlives its deadline (naett may still use it).
struct HttpsCall {
	std::string body;      // naett reads the request body from here during the transfer
	std::string response;
	bool over = false;
};

int httpsWrite(const void *data, int bytes, void *user) {
	HttpsCall *call = (HttpsCall *)user;
	if (bytes <= 0) return 0;
	if (call->response.size() + (size_t)bytes > kHttpsBodyLimit) {
		call->over = true;
		return 0;  // taking less than given stops the transfer
	}
	call->response.append((const char *)data, (size_t)bytes);
	return bytes;
}

int listHeader(const char *name, const char *value, void *user) {
	((std::vector<std::string> *)user)->push_back(std::string(name) + ": " + value);
	return 1;
}
#endif

bool httpsRequest(const std::string &method, const std::string &url, const std::string &userAgent,
	const std::string &headers, const std::string &body, int timeoutMs, NetHttpsResponse *out) {
	State &st = S();
	std::string host, path;
	UrlHostPath(url, &host, &path);
	int logLevel;
	{
		std::lock_guard<std::mutex> lk(st.lock);
		std::string ignored;
		if (st.refusal.Refused() && st.refusal.Lookup(host, true, &ignored)) {
			out->status = -1;  // M5: fails like a missing DNS answer, nothing is sent
			return true;
		}
		logLevel = st.cfg.logLevel;
		st.stats.httpsRequests++;
	}
	auto fail = [&](const char *why) {
		{
			std::lock_guard<std::mutex> lk(st.lock);
			st.stats.httpsFailures++;
		}
		WARN_LOG(Log::sceNet, "mponet: https %s %s%s not completed (%s), no plain-HTTP retry", method.c_str(), host.c_str(),
			path.c_str(), why);
		out->status = -1;
		return true;
	};
#if MPONET_TLS
	if (!tlsReady()) return fail("no TLS library on this system");
	HttpsCall *call = new HttpsCall();
	call->body = body;
	std::vector<std::pair<std::string, std::string>> fields;
	size_t pos = 0;
	while (pos < headers.size()) {
		size_t end = headers.find("\r\n", pos);
		if (end == std::string::npos) end = headers.size();
		std::string line = headers.substr(pos, end - pos);
		pos = end + 2;
		size_t colon = line.find(':');
		if (colon == std::string::npos) continue;
		std::string name = line.substr(0, colon), value = line.substr(colon + 1);
		while (!value.empty() && value[0] == ' ') value.erase(0, 1);
		std::string l;
		for (char ch : name) l += (char)tolower((unsigned char)ch);
		// set by the TLS client itself
		if (l == "host" || l == "content-length" || l == "user-agent" || l == "connection") continue;
		fields.emplace_back(name, value);
	}
	std::vector<naettOption *> options;
	options.push_back(naettMethod(method.c_str()));
	options.push_back(naettUserAgent(userAgent.empty() ? "PSP" : userAgent.c_str()));
	options.push_back(naettTimeout(timeoutMs > 0 ? timeoutMs : 30000));
	for (const auto &f : fields) options.push_back(naettHeader(f.first.c_str(), f.second.c_str()));
	if (!call->body.empty()) options.push_back(naettBody(call->body.c_str(), (int)call->body.size()));
	options.push_back(naettBodyWriter(&httpsWrite, call));
	naettReq *req = naettRequestWithOptions(url.c_str(), (int)options.size(), (const naettOption **)options.data());
	naettRes *res = req ? naettMake(req) : nullptr;
	if (!res) {
		if (req) naettFree(req);
		delete call;
		return fail("request not created");
	}
	using clock = std::chrono::steady_clock;
	const auto deadline = clock::now() + std::chrono::milliseconds(std::min(std::max(timeoutMs, 5000), 120000) + 5000);
	while (!naettComplete(res)) {
		if (clock::now() > deadline) return fail("timeout");  // req, res and call stay allocated
		std::this_thread::sleep_for(std::chrono::milliseconds(2));
	}
	const int status = naettGetStatus(res);
	if (status <= 0 || call->over) {
		naettClose(res);
		naettFree(req);
		bool over = call->over;
		delete call;
		return fail(over ? "response too large" : "TLS or connection error");
	}
	std::vector<std::string> lines;
	naettListHeaders(res, &listHeader, &lines);
	std::reverse(lines.begin(), lines.end());  // naett keeps them newest first
	out->body.swap(call->response);
	NormalizeResponseHeaders(&lines, out->body.size());
	out->headers.swap(lines);
	out->status = status;
	out->statusLine = HttpStatusLine(status);
	naettClose(res);
	naettFree(req);
	delete call;
	if (logLevel >= 1)
		INFO_LOG(Log::sceNet, "mponet: https %s %s%s -> %d (%d bytes)", method.c_str(), host.c_str(), path.c_str(), status,
			(int)out->body.size());
	return true;
#else
	(void)userAgent;
	(void)headers;
	(void)body;
	(void)timeoutMs;
	(void)logLevel;
	return fail("this build has no TLS");
#endif
}
#endif

#ifdef NET_OVERRIDE_HOOKS_V3
void bindTo(int socket, int pspType, uint32_t *ipv4, uint16_t *port) {
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	if (pspType != kPspSockDgram) return;
	uint32_t ip0 = *ipv4;
	uint16_t port0 = *port;
	st.udp.OnBind(socket, ipv4, port);
	if (*ipv4 != ip0 || *port != port0) {
		st.stats.udpBindRewrites++;
		if (st.cfg.logLevel >= 1)
			INFO_LOG(Log::sceNet, "mponet: udp bind sock %d %s:%d -> %s:%d", socket, ipStr(ip0).c_str(), port0,
				ipStr(*ipv4).c_str(), *port);
	}
	// The game's own UDP port (P2P and its UDP check): opened on the router while bound. Port 0 is
	// a system port; 1900 is the game's SSDP search.
	if (port0 != 0 && port0 != 1900 && *port != 0) {
		MpoHostGamePort(port0, *port);
		st.gamePortSocks[socket] = *port;
		PortMapGameBound(*port);
	}
}

void localName(int socket, uint32_t *ipv4, uint16_t *port) {
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	st.udp.LocalName(socket, ipv4, port);
}

void received(int socket, const uint8_t *data, int ret, int hostErrno) {
	(void)data;
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	bool wouldBlock = ret < 0 && (hostErrno == EAGAIN || hostErrno == EWOULDBLOCK);
	if (ret == 0 || (ret < 0 && !wouldBlock)) {
		if (st.cfg.logLevel >= 1)
			INFO_LOG(Log::sceNet, "mponet: tcp sock %d %s by the server t=%.3f", socket, ret == 0 ? "closed" : "reset", emuSeconds());
	}
}
#endif

const NetOverrideHooks kHooks = {
	&resolveHost, &hostResolved, &connectTo, &sendTo, &beforeSend, &afterSend, &closed, &rewriteUrl,
#ifdef NET_OVERRIDE_HOOKS_V3
	&bindTo, &localName, &received,
#endif
#ifdef NET_OVERRIDE_HOOKS_V5
	&httpsRequest,
#endif
};

// Router mapping outcomes are few and the player's log keeps notices (products log notices and
// errors only), so every line is a notice.
void portMapLog(bool warn, const char *line) {
	(void)warn;
	NOTICE_LOG(Log::sceNet, "mponet: %s", line);
}

// Normal exit: the router mapping goes now (a crash leaves the state file for the next start).
void portMapAtExit() {
	PortMapSetLog(nullptr);  // the log may already be shut down
	PortMapShutdown();
}

void configurePortMap(const Config &c, const std::string &iniDir) {
	static std::once_flag once;
	std::call_once(once, [] {
		PortMapSetLog(&portMapLog);
		atexit(&portMapAtExit);
	});
#ifndef MPO_PRODUCT
	// Test switch: MPO_TEST_PORTMAP="desc=URL,natpmp=IPV4,lease=S,grace=S" (no SSDP / routing table).
	if (const char *t = mpo_test_env("MPO_TEST_PORTMAP")) {
		std::string desc, gw;
		int lease = 0, grace = 0;
		std::string all = t;
		size_t p = 0;
		while (p <= all.size()) {
			size_t comma = all.find(',', p);
			std::string kv = all.substr(p, comma == std::string::npos ? std::string::npos : comma - p);
			size_t eq = kv.find('=');
			if (eq != std::string::npos) {
				std::string k = kv.substr(0, eq), v = kv.substr(eq + 1);
				if (k == "desc") desc = v;
				else if (k == "natpmp") gw = v;
				else if (k == "lease") lease = atoi(v.c_str());
				else if (k == "grace") grace = atoi(v.c_str());
			}
			if (comma == std::string::npos) break;
			p = comma + 1;
		}
		PortMapTestOverride(desc, gw, lease, grace);
	}
#endif
	PortMapConfigure(c.portMapping, iniDir);
}

}  // namespace

void Install(const Config &c) {
	State &st = S();
	BindPolicy bp;
	bool hooks;
	std::string iniDir;
	{
		std::lock_guard<std::mutex> lk(st.lock);
		if (!st.refusal.OfferInstall(c)) return;  // M5: waits until SetRefused(false)
		st.cfg = c;
		st.serviceIps.clear();
		st.stats = Stats();
		// The host-only build: the instance's own UDP port first, for any instance number.
		bp.portOffset = g_mpoHostUdpPortOffset >= 0 ? g_mpoHostUdpPortOffset
			: c.udpPortOffset >= 0 ? c.udpPortOffset : InstancePortOffset(mpo_test_env("MPO_INSTANCE"));
		// That very port: the game takes the one its save holds, 65535 in many MPO EU saves, where an offset did nothing.
		bp.exactPort = g_mpoHostUdpPortOffset >= 0 ? 5730 + g_mpoHostUdpPortOffset : 0;
		bp.bindAny = c.udpBindAny;
		st.udp = UdpBinds(bp);
		hooks = c.preset != "Off";
		g_netOverride = hooks ? &kHooks : nullptr;  // under the lock, so SetRefused cannot interleave
		st.gamePortSocks.clear();
		iniDir = st.iniDir;
	}
	configurePortMap(c, iniDir);
	{
		std::lock_guard<std::mutex> lk(st.resolveLock);
		st.resolver.Clear();
	}
	INFO_LOG(Log::sceNet, "mponet: preset %s gate %s:%d stun %s:%d web %s:%d info %s:%d", c.preset.c_str(),
		c.gate.host.c_str(), c.gate.port, c.stun.host.c_str(), c.stun.port, c.web.host.c_str(), c.web.port,
		c.info.host.c_str(), c.info.port);
#ifdef NET_OVERRIDE_HOOKS_V3
	const char *v3 = "bind/recv hooks";
#else
	const char *v3 = "no bind/recv hooks (patch 0003 missing)";
#endif
	INFO_LOG(Log::sceNet, "mponet: client: UDP port offset %d, UDP bind any %d, %s, router port mapping %s",
		bp.portOffset, bp.bindAny ? 1 : 0, v3, c.portMapping ? "on" : "off");
}

bool InstallFromFile(const std::string &iniPath) {
	{
		State &st = S();
		std::lock_guard<std::mutex> lk(st.lock);
		size_t slash = iniPath.find_last_of("/\\");
		st.iniDir = slash == std::string::npos ? std::string(".") : iniPath.substr(0, slash);
	}
	Config c;
	bool ok = Load(iniPath, &c);
	Install(c);
	return ok;
}

const Config &Active() { return S().cfg; }

void SetRefused(bool refused) {
	State &st = S();
	Config next;
	{
		std::lock_guard<std::mutex> lk(st.lock);
		if (refused) {
			st.refusal.Refuse(st.cfg);
			st.serviceIps.clear();
			g_netOverride = &kHooks;  // lookups must reach resolveHost whatever the preset
			return;
		}
		if (!st.refusal.Lift(&next)) return;
	}
	Install(next);
}

bool Refused() {
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	return st.refusal.Refused();
}

void ForceAdhocLanOnly() {
#ifdef NET_ADHOC_GUARD
	// with the ad hoc guard the built-in ad hoc server goes too; test builds keep it with MPO_TEST_LAN=1
	bool *builtInServer = mpo_test_flag("MPO_TEST_LAN") ? nullptr : &g_Config.bEnableAdhocServer;
#else
	bool *builtInServer = nullptr;
#endif
	ApplyAdhocLanOnly(&g_Config.sProAdhocServer, &g_Config.iAdhocServerRelayMode,
		(int)AdhocServerRelayMode::AlwaysOff, &g_Config.sAdhocServerListUrl, builtInServer);
}

#ifdef NET_ADHOC_GUARD
// The PC game has no LAN modes: ad hoc init calls fail and the built-in ad hoc server does not
// start. Test builds keep ad hoc play with MPO_TEST_LAN=1; MPO_TEST_ADHOC_OFF=1 forces the guard.
namespace {
bool adhocAllowed() {
	return mpo_test_flag("MPO_TEST_LAN") && !mpo_test_flag("MPO_TEST_ADHOC_OFF");
}
const bool kAdhocGuardRegistered = (g_netAdhocAllowed = &adhocAllowed, true);
}  // namespace
#endif

#ifdef NET_AP_SCAN
// Access point scan of the game: entries from wifi_scan. Counts only in the log, never names or addresses.
namespace {
int apScan(NetApEntry *out, int max, int session) {
	// soldier codes in network names: MPO+ US and MPO+ EU only
	const std::string disc = g_paramSFO.GetDiscID();
	SetApGameCodes(disc == "ULUS10290" || disc == "ULES01003");
	ApScanOrigin origin = ApScanOrigin::None;
	std::vector<ApNetwork> found = ScanAccessPoints(session, &origin);
	int n = std::min((int)found.size(), max);
	for (int i = 0; i < n; i++) {
		const ApNetwork &a = found[i];
		NetApEntry &e = out[i];
		memset(&e, 0, sizeof(e));
		memcpy(e.bssid, a.bssid, 6);
		e.ssidLen = (uint8_t)std::min(a.ssid.size(), sizeof(e.ssid));
		memcpy(e.ssid, a.ssid.data(), e.ssidLen);
		e.signal = (uint8_t)a.signal;
		e.channel = (uint8_t)a.channel;
		e.secured = a.secured ? 1 : 0;
	}
	// one line per stay or change (the game scans again and again while its scan screen is open)
	static int lastSession = -1, lastCount = -1, lastOrigin = -1;
	if (session != lastSession || n != lastCount || (int)origin != lastOrigin) {
		static const char *const kOrigin[] = {"not ready", "wifi", "day set", "test"};
		INFO_LOG(Log::sceNet, "mponet: access point scan %d: %d entries (%s)", session, n, kOrigin[(int)origin]);
		lastSession = session;
		lastCount = n;
		lastOrigin = (int)origin;
	}
	return n;
}
const bool kApScanRegistered = (g_netApScan = &apScan, true);
}  // namespace
#endif

#ifdef NET_OVERRIDE_AUTO_INSTALL
#ifndef MPO_PRODUCT
// Patch 0002: __NetInit calls this on any CPU core when nothing was installed (headless tests).
namespace {
void AutoInstallFromEnv() {
	const char *ini = mpo_test_env("MPO_NET_INI");  // test switch, compiled out with MPO_PRODUCT
	if (ini && *ini) {
		bool ok = InstallFromFile(ini);
		INFO_LOG(Log::sceNet, "mponet: %s %s from MPO_NET_INI", ini, ok ? "installed" : "not loaded");
	}
}
const bool kAutoInstallRegistered = (g_netOverrideAutoInstall = &AutoInstallFromEnv, true);
}  // namespace
#endif  // MPO_PRODUCT
#endif

Stats GetStats() {
	State &st = S();
	std::lock_guard<std::mutex> lk(st.lock);
	return st.stats;
}

}  // namespace mponet
