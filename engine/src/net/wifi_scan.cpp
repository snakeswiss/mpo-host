// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
#include "wifi_scan.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <map>
#include <mutex>
#include <thread>

#include "../runtime/mpo_testenv.h"

#ifdef _WIN32
#include <windows.h>
#include <wlanapi.h>
#endif

namespace mponet {

namespace {

uint64_t mix(uint64_t *s) {
	*s += 0x9E3779B97F4A7C15ull;
	uint64_t z = *s;
	z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull;
	z = (z ^ (z >> 27)) * 0x94D049BB133111EBull;
	return z ^ (z >> 31);
}

bool strongerFirst(const ApNetwork &a, const ApNetwork &b) {
	return a.signal > b.signal;
}

// `count` generated entries, the same for the same seed.
std::vector<ApNetwork> generatedSet(uint64_t seed, const char *prefix, int count) {
	std::vector<ApNetwork> v;
	count = std::max(0, std::min(count, kApScanMax));
	for (int i = 0; i < count; i++) {
		ApNetwork n;
		uint64_t r = mix(&seed);
		n.bssid[0] = 0x02;  // locally administered, unicast: no real device has it
		for (int k = 1; k < 6; k++) n.bssid[k] = (uint8_t)(r >> (8 * k));
		n.ssid = std::string(prefix) + std::to_string(i + 1);
		n.signal = kApGeneratedSignal;
		n.channel = 1 + (int)((r >> 56) % 11);
		n.secured = true;
		v.push_back(n);
	}
	return v;
}

bool hexByte(const char *p, uint8_t *out) {
	unsigned v = 0;
	for (int i = 0; i < 2; i++) {
		char c = p[i];
		v <<= 4;
		if (c >= '0' && c <= '9') v |= (unsigned)(c - '0');
		else if (c >= 'a' && c <= 'f') v |= (unsigned)(c - 'a' + 10);
		else if (c >= 'A' && c <= 'F') v |= (unsigned)(c - 'A' + 10);
		else return false;
	}
	*out = (uint8_t)v;
	return true;
}

enum class SystemScan { Ok, Unavailable };

#if defined(_WIN32)
// wlanapi.dll is loaded at run time: no import, so the program also starts where the WLAN service is absent.
SystemScan systemScan(std::vector<ApNetwork> *out) {
	HMODULE dll = LoadLibraryA("wlanapi.dll");
	if (!dll) return SystemScan::Unavailable;
	typedef DWORD (WINAPI *OpenFn)(DWORD, PVOID, PDWORD, PHANDLE);
	typedef DWORD (WINAPI *CloseFn)(HANDLE, PVOID);
	typedef DWORD (WINAPI *EnumFn)(HANDLE, PVOID, PWLAN_INTERFACE_INFO_LIST *);
	typedef DWORD (WINAPI *BssFn)(HANDLE, const GUID *, const DOT11_SSID *, DOT11_BSS_TYPE, BOOL, PVOID, PWLAN_BSS_LIST *);
	typedef DWORD (WINAPI *ScanFn)(HANDLE, const GUID *, const DOT11_SSID *, const WLAN_RAW_DATA *, PVOID);
	typedef VOID (WINAPI *FreeFn)(PVOID);
	OpenFn open = (OpenFn)(void *)GetProcAddress(dll, "WlanOpenHandle");
	CloseFn close = (CloseFn)(void *)GetProcAddress(dll, "WlanCloseHandle");
	EnumFn enumIf = (EnumFn)(void *)GetProcAddress(dll, "WlanEnumInterfaces");
	BssFn bssList = (BssFn)(void *)GetProcAddress(dll, "WlanGetNetworkBssList");
	ScanFn scan = (ScanFn)(void *)GetProcAddress(dll, "WlanScan");
	FreeFn freeMem = (FreeFn)(void *)GetProcAddress(dll, "WlanFreeMemory");
	SystemScan result = SystemScan::Unavailable;
	HANDLE h = nullptr;
	DWORD version = 0;
	if (open && close && enumIf && bssList && freeMem && open(2, nullptr, &version, &h) == ERROR_SUCCESS) {
		PWLAN_INTERFACE_INFO_LIST ifs = nullptr;
		if (enumIf(h, nullptr, &ifs) == ERROR_SUCCESS && ifs) {
			for (DWORD i = 0; i < ifs->dwNumberOfItems; i++) {
				const GUID *guid = &ifs->InterfaceInfo[i].InterfaceGuid;
				PWLAN_BSS_LIST list = nullptr;
				// a refusal (location access off) fails here: the interface then does not count
				if (bssList(h, guid, nullptr, dot11_BSS_type_any, FALSE, nullptr, &list) != ERROR_SUCCESS || !list) continue;
				result = SystemScan::Ok;
				for (DWORD k = 0; k < list->dwNumberOfItems; k++) {
					const WLAN_BSS_ENTRY &e = list->wlanBssEntries[k];
					ApNetwork n;
					memcpy(n.bssid, e.dot11Bssid, 6);
					n.ssid.assign((const char *)e.dot11Ssid.ucSSID, std::min<ULONG>(e.dot11Ssid.uSSIDLength, 32));
					n.signal = (int)e.uLinkQuality;
					n.channel = ApChannelFromMhz((int)(e.ulChCenterFrequency / 1000));
					n.secured = (e.usCapabilityInformation & 0x10) != 0;
					out->push_back(n);
				}
				freeMem(list);
				if (scan) scan(h, guid, nullptr, nullptr, nullptr);  // asks for a fresh list for the next call
			}
			freeMem(ifs);
		}
		close(h, nullptr);
	}
	FreeLibrary(dll);
	return result;
}
#elif defined(__linux__) && !defined(__ANDROID__)
// NetworkManager through its own command line tool: no library, no root.
bool readCommand(const char *cmd, std::vector<std::string> *lines) {
	FILE *f = popen(cmd, "r");
	if (!f) return false;
	char buf[512];
	std::string cur;
	while (fgets(buf, sizeof(buf), f)) {
		cur += buf;
		if (!cur.empty() && cur.back() == '\n') {
			cur.pop_back();
			lines->push_back(cur);
			cur.clear();
		}
	}
	if (!cur.empty()) lines->push_back(cur);
	return pclose(f) == 0;
}

SystemScan systemScan(std::vector<ApNetwork> *out) {
	std::vector<std::string> lines;
	if (!readCommand("LC_ALL=C nmcli -t -f TYPE,STATE device status 2>/dev/null", &lines)) return SystemScan::Unavailable;
	bool wifi = false;
	for (const std::string &l : lines) {
		if (l.compare(0, 5, "wifi:") == 0 && l.find("unavailable") == std::string::npos && l.find("unmanaged") == std::string::npos)
			wifi = true;
	}
	if (!wifi) return SystemScan::Unavailable;
	lines.clear();
	if (!readCommand("LC_ALL=C nmcli -t -f BSSID,FREQ,SIGNAL,SECURITY,SSID device wifi list 2>/dev/null", &lines))
		return SystemScan::Unavailable;
	for (const std::string &l : lines) {
		ApNetwork n;
		if (ApParseNmcliLine(l, &n)) out->push_back(n);
	}
	return SystemScan::Ok;
}
#else
SystemScan systemScan(std::vector<ApNetwork> *) {
	return SystemScan::Unavailable;
}
#endif

struct Cache {
	std::mutex lock;
	bool running = false;
	bool have = false;
	bool available = false;
	std::vector<ApNetwork> list;
	std::chrono::steady_clock::time_point when;
};
Cache &cache() {
	static Cache *c = new Cache();  // never freed: the worker may outlive static destruction
	return *c;
}

// Whether the running disc reads soldier codes from network names (SetApGameCodes).
std::atomic<bool> g_gameCodes{false};

// Stand-ins already made in this session (memory only).
struct Known {
	std::mutex lock;
	std::map<std::array<uint8_t, 6>, ApAlias> alias;
};
Known &known() {
	static Known *k = new Known();  // never freed: the worker may outlive static destruction
	return *k;
}

// Real addresses and names end here: what leaves this step is what the game may get.
void forGameAll(std::vector<ApNetwork> *list) {
	Known &k = known();
	std::lock_guard<std::mutex> lk(k.lock);
	for (ApNetwork &n : *list) {
		if (ApIsGameCode(n.ssid, n.bssid)) continue;
		std::array<uint8_t, 6> real;
		memcpy(real.data(), n.bssid, 6);
		auto it = k.alias.find(real);
		if (it == k.alias.end()) it = k.alias.emplace(real, ApAliasOf(n.bssid)).first;  // same as ApForGame, cached
		memcpy(n.bssid, it->second.bssid, 6);
		n.ssid = it->second.name;
	}
}

#ifndef MPO_PRODUCT
bool (*g_testSystemScan)(std::vector<ApNetwork> *out) = nullptr;  // under cache().lock
#endif

void worker() {
	Cache &c = cache();
	std::vector<ApNetwork> list;
#ifndef MPO_PRODUCT
	bool (*testScan)(std::vector<ApNetwork> *) = nullptr;
	{
		std::lock_guard<std::mutex> lk(c.lock);
		testScan = g_testSystemScan;
	}
	SystemScan r = testScan ? (testScan(&list) ? SystemScan::Ok : SystemScan::Unavailable) : systemScan(&list);
#else
	SystemScan r = systemScan(&list);
#endif
	ApFilterForGame(&list);
	forGameAll(&list);
	std::lock_guard<std::mutex> lk(c.lock);
	c.list.swap(list);
	c.available = r == SystemScan::Ok;
	c.have = true;
	c.running = false;
	c.when = std::chrono::steady_clock::now();
}

// One system scan in the background, unless one runs already. Caller holds c.lock.
void startScan(Cache &c) {
	if (c.running) return;
	c.running = true;
	std::thread(worker).detach();
}

std::atomic<int> g_source{(int)ApScanSource::Wifi};

// Test switch MPO_TEST_APSCAN (compiled out with MPO_PRODUCT):
//   "N"            N fixed entries, one per stay like real networks
//   "N:all"        the N entries at every scan (the game's own handling of a full list)
//   "N:sP"         the strongest entry at P percent instead of 90 (the others lower by the same amount)
//   "day:YYYYMMDD" the day set of that date
//   "net:NAME@AABBCCDDEEFF[,...]"  networks with these names and addresses, signal 90, 85, ...
//   "raw:NAME@AABBCCDDEEFF[,...]"  the same, handed to the game unchanged and whole at every scan
//                                  (checks of the game's own reading)
//   "@FILE"        one of the above from the first line of FILE, read at each scan
// Except for the day set, test entries go through the same step as real networks (forGameAll).
#ifndef MPO_PRODUCT
std::string testSpec() {
	const char *env = mpo_test_env("MPO_TEST_APSCAN");
	std::string spec = env ? env : "";
	if (spec.size() > 1 && spec[0] == '@') {
		char line[64] = "0";
		if (FILE *f = fopen(spec.c_str() + 1, "r")) {
			if (!fgets(line, sizeof(line), f)) line[0] = 0;
			fclose(f);
		}
		spec = line;
		while (!spec.empty() && (spec.back() == '\n' || spec.back() == '\r' || spec.back() == ' ')) spec.pop_back();
		if (spec.empty()) spec = "0";
	}
	return spec;
}

// True when the test switch is set; *all = report the whole list at every scan.
bool testScan(std::vector<ApNetwork> *result, bool *all) {
	const std::string test = testSpec();
	if (test.empty()) return false;
	*all = false;
	if (test.compare(0, 4, "day:") == 0) {
		int d = atoi(test.c_str() + 4);
		*result = ApDaySet(d / 10000, d / 100 % 100, d % 100);
		return true;
	}
	const bool raw = test.compare(0, 4, "raw:") == 0;
	if (raw || test.compare(0, 4, "net:") == 0) {
		result->clear();
		size_t pos = 4;
		while (pos < test.size() && (int)result->size() < kApScanMax) {
			size_t end = test.find(',', pos);
			if (end == std::string::npos) end = test.size();
			std::string item = test.substr(pos, end - pos);
			size_t at = item.rfind('@');
			ApNetwork n;
			if (at != std::string::npos && item.size() - at - 1 == 12) {
				bool ok = true;
				for (int k = 0; k < 6; k++) ok = ok && hexByte(item.c_str() + at + 1 + 2 * k, &n.bssid[k]);
				n.ssid = item.substr(0, std::min<size_t>(at, 32));
				n.signal = 90 - 5 * (int)result->size();
				n.channel = 6;
				if (ok) result->push_back(n);
			}
			pos = end + 1;
		}
		if (raw) {
			*all = true;
			return true;
		}
	} else {
		*result = ApTestSet(atoi(test.c_str()));
		size_t s = test.find(":s");
		if (s != std::string::npos) {
			int drop = 90 - atoi(test.c_str() + s + 2);
			for (ApNetwork &n : *result) n.signal = std::max(1, std::min(n.signal - drop, 100));
		}
		*all = test.find(":all") != std::string::npos;
	}
	forGameAll(result);
	return true;
}
#else
bool testScan(std::vector<ApNetwork> *, bool *) {
	return false;
}
#endif

std::vector<ApNetwork> todaysSet() {
	time_t now = time(nullptr);
	struct tm utc;
#ifdef _WIN32
	gmtime_s(&utc, &now);
#else
	gmtime_r(&now, &utc);
#endif
	return ApDaySet(utc.tm_year + 1900, utc.tm_mon + 1, utc.tm_mday);
}

}  // namespace

void SetApScanSource(ApScanSource s) {
	g_source = (int)s;
	if (s == ApScanSource::Wifi) {  // at launch or on an option change: the first visit finds a list
		Cache &c = cache();
		std::lock_guard<std::mutex> lk(c.lock);
		startScan(c);
	}
}

void SetApGameCodes(bool on) {
	g_gameCodes = on;
}

std::vector<ApNetwork> ApVisitPicker::Pick(const std::vector<ApNetwork> &list, int visit) {
	if (!haveVisit_ || visit != visit_) {
		haveVisit_ = true;
		visit_ = visit;
		haveChoice_ = false;
	}
	auto same = [](const uint8_t *a, const std::array<uint8_t, 6> &b) { return memcmp(a, b.data(), 6) == 0; };
	const ApNetwork *found = nullptr;
	if (haveChoice_) {
		for (const ApNetwork &n : list) {
			if (same(n.bssid, choice_)) {
				found = &n;
				break;
			}
		}
	}
	if (!found) {
		const ApNetwork *first = nullptr;  // the strongest network the game can use
		for (const ApNetwork &n : list) {
			if (n.signal < kApMinSignal) continue;
			if (!first) first = &n;
			bool had = false;
			for (const auto &h : hadTurn_) had = had || same(n.bssid, h);
			if (!had) {
				found = &n;
				break;
			}
		}
		if (!found && first) {
			hadTurn_.clear();  // every network in range had its turn: the round starts again
			found = first;
		}
	}
	if (!found) return {};
	if (!haveChoice_ || !same(found->bssid, choice_)) {
		memcpy(choice_.data(), found->bssid, 6);
		haveChoice_ = true;
		hadTurn_.push_back(choice_);
	}
	return {*found};
}

void ApSha256(const uint8_t *data, size_t len, uint8_t out[32]) {
	static const uint32_t K[64] = {
		0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
		0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
		0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
		0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
		0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
		0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
		0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
		0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
	};
	uint32_t s[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
	auto ror = [](uint32_t x, int c) { return (x >> c) | (x << (32 - c)); };
	auto block = [&](const uint8_t *p) {
		uint32_t w[64];
		for (int i = 0; i < 16; i++)
			w[i] = (uint32_t)p[4 * i] << 24 | (uint32_t)p[4 * i + 1] << 16 | (uint32_t)p[4 * i + 2] << 8 | p[4 * i + 3];
		for (int i = 16; i < 64; i++) {
			uint32_t s0 = ror(w[i - 15], 7) ^ ror(w[i - 15], 18) ^ (w[i - 15] >> 3);
			uint32_t s1 = ror(w[i - 2], 17) ^ ror(w[i - 2], 19) ^ (w[i - 2] >> 10);
			w[i] = w[i - 16] + s0 + w[i - 7] + s1;
		}
		uint32_t a = s[0], b = s[1], c = s[2], d = s[3], e = s[4], f = s[5], g = s[6], h = s[7];
		for (int i = 0; i < 64; i++) {
			uint32_t t1 = h + (ror(e, 6) ^ ror(e, 11) ^ ror(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
			uint32_t t2 = (ror(a, 2) ^ ror(a, 13) ^ ror(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
			h = g;
			g = f;
			f = e;
			e = d + t1;
			d = c;
			c = b;
			b = a;
			a = t1 + t2;
		}
		s[0] += a;
		s[1] += b;
		s[2] += c;
		s[3] += d;
		s[4] += e;
		s[5] += f;
		s[6] += g;
		s[7] += h;
	};
	size_t done = 0;
	for (; done + 64 <= len; done += 64) block(data + done);
	uint8_t tail[128] = {};
	size_t rem = len - done;
	if (rem) memcpy(tail, data + done, rem);
	tail[rem] = 0x80;
	size_t total = rem + 9 <= 64 ? 64 : 128;
	uint64_t bits = (uint64_t)len * 8;
	for (int k = 0; k < 8; k++) tail[total - 1 - k] = (uint8_t)(bits >> (8 * k));
	block(tail);
	if (total == 128) block(tail + 64);
	for (int k = 0; k < 8; k++) {
		out[4 * k] = (uint8_t)(s[k] >> 24);
		out[4 * k + 1] = (uint8_t)(s[k] >> 16);
		out[4 * k + 2] = (uint8_t)(s[k] >> 8);
		out[4 * k + 3] = (uint8_t)s[k];
	}
}

namespace {

uint16_t crc16(const uint8_t *p, size_t n) {
	static const uint16_t t[16] = {0x0000, 0xcc01, 0xd801, 0x1400, 0xf001, 0x3c00, 0x2800, 0xe401,
		0xa001, 0x6c00, 0x7800, 0xb401, 0x5000, 0x9c01, 0x8801, 0x4400};
	uint16_t c = 0;
	for (size_t i = 0; i < n; i++) {
		c = (uint16_t)((c >> 4) ^ t[c & 0xf] ^ t[p[i] & 0xf]);
		c = (uint16_t)((c >> 4) ^ t[c & 0xf] ^ t[p[i] >> 4]);
	}
	return c;
}

const char kCodeChars[] = "Q5N7AFULSVYJKXZM3DEP2H6TGR4W9CB8";

// Two code characters read with the character set turned by `rot`.
uint32_t codePair(const char *p, uint32_t rot) {
	uint32_t v = 0;
	for (int i = 0; i < 2; i++) {
		for (uint32_t k = 0; k < 32; k++) {
			if (kCodeChars[(rot + k) % 32] == p[i]) {
				v += k << (5 * i);
				break;
			}
		}
	}
	return v;
}

// The game's own reading of a code: true and the 12 values when the code is valid for this address.
bool readGameCode(const std::string &ssid, const uint8_t bssid[6], uint32_t f[12]) {
	if (ssid.find('\0') != std::string::npos) return false;
	size_t cut = ssid.find('_');
	if (cut == std::string::npos || cut > 9 || ssid.size() - cut - 1 != 20) return false;
	const char *code = ssid.c_str() + cut + 1;
	for (int i = 0; i < 20; i++) {
		if (!code[i] || !strchr(kCodeChars, code[i])) return false;
	}
	const uint32_t h = crc16(bssid, 6);
	uint32_t w[10];
	w[0] = codePair(code, h);
	for (int i = 1; i < 10; i++) w[i] = codePair(code + 2 * i, h + w[0] + (uint32_t)i);
	uint8_t c[12], b[12];
	for (int i = 0; i < 12; i++) {
		int bit = 8 * i;
		uint32_t lo = w[bit / 10] >> (bit % 10);
		uint32_t hi = bit / 10 + 1 < 10 ? w[bit / 10 + 1] << (10 - bit % 10) : 0;
		c[i] = (uint8_t)(lo | hi);
	}
	b[0] = (uint8_t)(c[0] ^ c[11] ^ c[10]);
	for (int i = 1; i < 12; i++) b[i] = (uint8_t)(c[i] ^ c[i - 1]);
	const uint32_t embedded = b[2] | b[3] << 8;
	if (embedded != h) return false;
	const uint32_t v1 = b[4] | b[5] << 8 | b[6] << 16 | (uint32_t)b[7] << 24;
	const uint32_t v0 = b[8] | b[9] << 8 | b[10] << 16 | (uint32_t)b[11] << 24;
	const uint32_t v[12] = {b[4], (v1 >> 8) & 0x7f, (v1 >> 15) & 0x7f, (v1 >> 22) & 0x7f, v1 >> 29,
		v0 & 0x7f, (v0 >> 7) & 0x1f, (v0 >> 12) & 0xf, (v0 >> 16) & 3, (v0 >> 18) & 0xff, v0 >> 26,
		(w[9] >> 6) & 0xf};
	memcpy(f, v, sizeof(v));
	uint8_t block[64] = {};
	memcpy(block, ssid.data(), cut);
	block[12] = (uint8_t)embedded;
	block[13] = (uint8_t)(embedded >> 8);
	for (int i = 0; i < 12; i++) {
		for (int k = 0; k < 4; k++) block[16 + 4 * i + k] = (uint8_t)(f[i] >> (8 * k));
	}
	return crc16(block, sizeof(block)) == (uint32_t)(b[0] | b[1] << 8);
}

// The game checks the soldier it builds from a code and does not go on when that check fails.
// Two code values can break its limits: value 1 (life) and value 3 (stamina); the game clamps
// the others or reads them from its own tables. A code outside the limits is treated as an
// ordinary network. Codes for named characters are handed over as on the PSP.
bool gameCodeInLimits(const uint32_t f[12]) {
	return f[1] <= 50 && f[3] <= 99;
}

}  // namespace

bool ApIsGameCode(const std::string &ssid, const uint8_t bssid[6]) {
	if (!g_gameCodes.load()) return false;
	uint32_t f[12];
	return readGameCode(ssid, bssid, f) && gameCodeInLimits(f);
}

ApNetwork ApForGame(const ApNetwork &real) {
	if (ApIsGameCode(real.ssid, real.bssid)) return real;
	ApNetwork n = real;
	ApAlias a = ApAliasOf(real.bssid);
	memcpy(n.bssid, a.bssid, 6);
	n.ssid = a.name;
	return n;
}

ApAlias ApAliasOf(const uint8_t realBssid[6]) {
	static const char kLabel[] = "SaveMGO MPO access point alias v1";
	uint8_t buf[sizeof(kLabel) - 1 + 6];
	uint8_t h[32];
	memcpy(buf, kLabel, sizeof(kLabel) - 1);
	memcpy(buf + sizeof(kLabel) - 1, realBssid, 6);
	ApSha256(buf, sizeof(buf), h);
	for (int i = 0; i < kApAliasRounds; i++) {
		uint8_t round[32 + 6];
		memcpy(round, h, 32);
		memcpy(round + 32, realBssid, 6);
		ApSha256(round, sizeof(round), h);
	}
	ApAlias a;
	memcpy(a.bssid, h, 6);
	a.bssid[0] = (uint8_t)((a.bssid[0] & 0xFC) | 0x02);  // locally administered, unicast
	snprintf(a.name, sizeof(a.name), "AP-%02X%02X%02X", h[6], h[7], h[8]);
	return a;
}

std::vector<ApNetwork> ApDaySet(int year, int month, int day) {
	uint64_t seed = 0x4D504F4441590000ull ^ ((uint64_t)year * 10000 + (uint64_t)month * 100 + (uint64_t)day);
	return generatedSet(seed, "AP-", kApDaySetSize);
}

#ifndef MPO_PRODUCT
void ApSetSystemScanForTest(bool (*scan)(std::vector<ApNetwork> *out)) {
	Cache &c = cache();
	std::lock_guard<std::mutex> lk(c.lock);
	g_testSystemScan = scan;
	c.have = false;
	c.list.clear();
}

std::vector<ApNetwork> ApTestSet(int count) {
	std::vector<ApNetwork> v = generatedSet(0x5445535453455400ull, "TEST-", count);
	for (size_t i = 0; i < v.size(); i++) v[i].signal = 90 - 5 * (int)i;
	return v;
}
#endif

int ApChannelFromMhz(int mhz) {
	if (mhz == 2484) return 14;
	if (mhz >= 2412 && mhz <= 2472 && (mhz - 2412) % 5 == 0) return (mhz - 2412) / 5 + 1;
	return 0;
}

void ApFilterForGame(std::vector<ApNetwork> *list) {
	std::vector<ApNetwork> out;
	for (ApNetwork n : *list) {
		if (n.channel < 1 || n.channel > 14) continue;
		n.signal = std::max(0, std::min(n.signal, 100));
		if (n.ssid.size() > 32) n.ssid.resize(32);
		bool known = false;
		for (ApNetwork &o : out) {
			if (memcmp(o.bssid, n.bssid, 6) == 0) {
				if (n.signal > o.signal) o = n;
				known = true;
			}
		}
		if (!known) out.push_back(n);
	}
	std::stable_sort(out.begin(), out.end(), strongerFirst);
	if ((int)out.size() > kApScanMax) out.resize(kApScanMax);
	list->swap(out);
}

bool ApParseNmcliLine(const std::string &line, ApNetwork *out) {
	// terse output: fields separated by ':', a ':' or '\' inside a value is escaped with '\'
	std::vector<std::string> f(1);
	for (size_t i = 0; i < line.size(); i++) {
		char c = line[i];
		if (c == '\\' && i + 1 < line.size()) {
			f.back() += line[++i];
		} else if (c == ':' && f.size() < 5) {
			f.emplace_back();
		} else {
			f.back() += c;
		}
	}
	if (f.size() != 5 || f[0].size() != 17) return false;
	for (int i = 0; i < 6; i++) {
		if (!hexByte(f[0].c_str() + 3 * i, &out->bssid[i]) || (i < 5 && f[0][3 * i + 2] != ':')) return false;
	}
	out->channel = ApChannelFromMhz(atoi(f[1].c_str()));
	out->signal = atoi(f[2].c_str());
	out->secured = !f[3].empty() && f[3] != "--";
	out->ssid = f[4].substr(0, 32);
	return true;
}

std::vector<ApNetwork> ScanAccessPoints(int visit, ApScanOrigin *origin) {
	ApScanOrigin o = ApScanOrigin::None;
	std::vector<ApNetwork> list;
	bool all = false;
	if (testScan(&list, &all)) {
		o = ApScanOrigin::Test;
	} else if (g_source == (int)ApScanSource::DaySet) {
		o = ApScanOrigin::DaySet;
		list = todaysSet();
	} else {
		using clock = std::chrono::steady_clock;
		Cache &c = cache();
		std::unique_lock<std::mutex> lk(c.lock);
		// Called on the emulation thread: never waits. A stale list is refreshed in the background and
		// the list at hand is used; before the first result there is none (the game scans again).
		if (!c.have || clock::now() - c.when > std::chrono::seconds(3)) startScan(c);
		if (c.have && c.available) {
			o = ApScanOrigin::Wifi;
			list = c.list;
		} else if (c.have) {
			o = ApScanOrigin::DaySet;
			lk.unlock();
			list = todaysSet();
		}
	}
	if (origin) *origin = o;
	if (all || (o == ApScanOrigin::Wifi && !kApWifiOnePerStay)) return list;
	static std::mutex pickLock;
	static ApVisitPicker picker;
	std::lock_guard<std::mutex> lk(pickLock);
	return picker.Pick(list, visit);
}

}  // namespace mponet
