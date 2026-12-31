// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: one network identity per instance, for any instance number a server uses (the project's notes). The engine takes
// MPO_INSTANCE=N only for 1..32 (PPSSPP id, hence the MAC) and offsets the game's UDP port only for 2..32; a server
// with several bots and their dolls runs instances well above 32, which then all had PPSSPP id 1, a random MAC at every
// start and the game's port 5730. Here, for N in 1..255 (--instance=N or MPO_INSTANCE=N):
//   PPSSPP id N; MAC as PPSSPP gives an id (every byte N, the first with its two low bits cleared); UDP port 5730+N-1;
// --mac= and --udp-port= set them by hand. The source address (--bind-ip=, default 127.1.0.N for a doll, none for the
// host, whose game real players reach on the machine's own address): the game's UDP port and its TCP connections to
// loopback leave from it (src/host/patches/ppsspp/0005), so each doll shows its own IP to the host's game, whose P2P
// receive loop matches a new peer on the IP alone until it knows the port (HOSTNET.md 13.20-13.21). Before the boot the
// identity is logged, and the instance refuses to start when another mpo-host holds the same MAC, UDP port or source
// address (a lock per value in /dev/shm), or the address:port is already bound or is not an address of this machine.
#include "channel_layout.h"
#include "host_int.h"

#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <netinet/in.h>
#include <string>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

#include "Core/Config.h"
#include "Core/Instance.h"
#include "Core/System.h"

// src/net/net_hooks.cpp: the UDP port offset of the game's sockets, -1 = the engine's own rule.
extern int g_mpoHostUdpPortOffset;
// Core/HLE/sceNetInet.cpp (src/host/patches/ppsspp/0005): the instance's source address, network order, 0 = none.
extern uint32_t g_mpoHostSourceIp;

namespace mpohost {

namespace {

constexpr int kGamePort = 5730;      // the game's UDP port before any offset (the project's notes)
int g_lockFds[3] = {-1, -1, -1};
uint8_t g_wantMac[6];
bool g_check = false;                // the MAC the game reads is checked once the game runs

bool ParseMacBytes(const std::string &s, uint8_t out[6]) {
	unsigned v[6];
	char tail;
	if (sscanf(s.c_str(), "%2x:%2x:%2x:%2x:%2x:%2x%c", &v[0], &v[1], &v[2], &v[3], &v[4], &v[5], &tail) != 6)
		return false;
	for (int i = 0; i < 6; i++)
		out[i] = (uint8_t)v[i];
	return true;
}

bool ParseMac(const std::string &s, uint8_t out[6]) {
	return ParseMacBytes(s, out) && !(out[0] & 1);         // a unicast address
}

std::string MacText(const uint8_t m[6]) {
	char b[18];
	snprintf(b, sizeof b, "%02x:%02x:%02x:%02x:%02x:%02x", m[0], m[1], m[2], m[3], m[4], m[5]);
	return b;
}

// A lock file open to every user of the machine: one account may run a port that another one ran before, and the file
// stays when the program ends (removing it would let two programs lock two files of one name). An existing file is
// opened without O_CREAT, which Linux refuses in a sticky directory for another user's file (fs.protected_regular). A
// file that this account cannot write is opened to read: flock needs no more.
int OpenLock(const char *path) {
	for (int i = 0; i < 3; i++) {
		int fd = open(path, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
		if (fd < 0 && errno == EACCES)
			fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
		if (fd >= 0 || errno != ENOENT)
			return fd;
		fd = open(path, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0666);
		if (fd >= 0) {
			if (fchmod(fd, 0666) != 0)                     // the umask took bits away from the mode above
				Log("identity: %s: mode not set (%s)", path, strerror(errno));
			return fd;
		}
		if (errno != EEXIST)
			return fd;
	}
	return -1;
}

// A lock held while this process lives: false when another process holds it (its pid in *who) or the file cannot open.
bool HoldLock(int slot, const std::string &path, std::string *who) {
	const int fd = OpenLock(path.c_str());
	if (fd < 0) {
		*who = path + ": " + strerror(errno);
		return false;
	}
	if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
		char b[32] = {};
		const ssize_t n = pread(fd, b, sizeof b - 1, 0);
		*who = "used by another mpo-host" + (n > 0 ? ", pid " + std::string(b, strcspn(b, "\n")) : std::string());
		close(fd);
		return false;
	}
	char b[32];
	const int n = snprintf(b, sizeof b, "%d\n", (int)getpid());
	if (ftruncate(fd, 0) == 0 && pwrite(fd, b, n, 0) == n) {
	}
	g_lockFds[slot] = fd;
	return true;
}

// Can the game bind its UDP port on this address (network order, 0 = any)? 0, else the bind's errno: EADDRINUSE (an
// mpo-test, or a program without our locks), EADDRNOTAVAIL (not an address of this machine).
int BindProbe(uint32_t ip, int port) {
	const int s = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	if (s < 0)
		return 0;
	sockaddr_in a{};
	a.sin_family = AF_INET;
	a.sin_addr.s_addr = ip;
	a.sin_port = htons((uint16_t)port);
	const int err = bind(s, (sockaddr *)&a, sizeof a) == 0 ? 0 : errno;
	close(s);
	return err == EADDRINUSE || err == EADDRNOTAVAIL ? err : 0;
}

std::string IpText(uint32_t ip) {
	const uint8_t *b = (const uint8_t *)&ip;
	char t[16];
	snprintf(t, sizeof t, "%u.%u.%u.%u", b[0], b[1], b[2], b[3]);
	return t;
}

bool ParseIp(const std::string &s, uint32_t *ip) {
	unsigned v[4];
	char tail;
	if (sscanf(s.c_str(), "%u.%u.%u.%u%c", &v[0], &v[1], &v[2], &v[3], &tail) != 4 || v[0] > 255 || v[1] > 255 ||
	    v[2] > 255 || v[3] > 255)
		return false;
	uint8_t *b = (uint8_t *)ip;
	for (int i = 0; i < 4; i++)
		b[i] = (uint8_t)v[i];
	return true;
}

}  // namespace

bool IdentityApply() {
	Options &o = opts();
	int n = o.instance;
	if (n <= 0) {
		const char *e = getenv("MPO_INSTANCE");
		n = e && *e ? atoi(e) : 0;
	}
	if (n != 0 && (n < 1 || n > 255)) {
		Log("identity: instance %d: outside 1..255 (give --mac= and --udp-port= for it)", n);
		if (o.mac.empty() || o.udpPort <= 0)
			return false;
		n = 0;
	}
	uint8_t mac[6];
	if (!o.mac.empty()) {
		if (!ParseMac(o.mac, mac)) {
			Log("identity: --mac=%s: six hex bytes a:b:c:d:e:f, a unicast address", o.mac.c_str());
			return false;
		}
		PPSSPP_ID = 1;                                    // sceNet takes the configured MAC for id 1 only
		g_Config.sMACAddress = MacText(mac);
	} else if (n > 0) {
		PPSSPP_ID = (uint8_t)n;
		memset(mac, n, 6);
		mac[0] &= 0xfc;                                   // as sceWlanGetEtherAddr does for an id above 1
		if (n == 1)
			g_Config.sMACAddress = MacText(mac);           // id 1 reads the configured MAC: the same rule
	} else {
		if (!o.bindIp.empty()) {
			Log("identity: --bind-ip= needs an instance number (--instance=N or MPO_INSTANCE=N) or --mac= and --udp-port=");
			return false;
		}
		Log("identity: no instance number (--instance=N or MPO_INSTANCE=N): PPSSPP id %d, a random MAC, the engine's UDP port",
		    (int)PPSSPP_ID);
		return true;
	}
	if (n == 0 && o.udpPort <= 0) {
		Log("identity: --mac= without an instance number needs --udp-port=");
		return false;
	}
	const int port = o.udpPort > 0 ? o.udpPort : kGamePort + n - 1;
	if (port < 1024 || port > 65535) {
		Log("identity: UDP port %d out of range", port);
		return false;
	}
	g_mpoHostUdpPortOffset = port - kGamePort;
	// The source address: --bind-ip=, else 127.1.0.N for a doll with an instance number, none for the host.
	uint32_t src = 0;
	if (!o.bindIp.empty()) {
		if (!ParseIp(o.bindIp, &src) || (src != 0 && (((const uint8_t *)&src)[0] == 0 || ((const uint8_t *)&src)[0] >= 224))) {
			Log("identity: --bind-ip=%s: an IPv4 address A.B.C.D of this machine (0.0.0.0 = none)", o.bindIp.c_str());
			return false;
		}
	} else if (o.role != ROLE_HOST && n > 0) {
		const uint8_t b[4] = {127, 1, 0, (uint8_t)n};
		memcpy(&src, b, 4);
	}
	std::string who;
	const std::string m = MacText(mac);
	if (!HoldLock(0, "/dev/shm/mpo-host-udp-" + std::to_string(port) + ".lock", &who)) {
		Log("identity: UDP port %d: %s: refused", port, who.c_str());
		return false;
	}
	std::string mfile = m;
	for (char &c : mfile)
		if (c == ':')
			c = '-';
	if (!HoldLock(1, "/dev/shm/mpo-host-mac-" + mfile + ".lock", &who)) {
		Log("identity: MAC %s: %s: refused", m.c_str(), who.c_str());
		return false;
	}
	const std::string srcText = src ? IpText(src) : "any";
	if (src && !HoldLock(2, "/dev/shm/mpo-host-ip-" + srcText + ".lock", &who)) {
		Log("identity: source address %s: %s: refused", srcText.c_str(), who.c_str());
		return false;
	}
	const int err = BindProbe(src, port);
	if (err == EADDRINUSE) {
		Log("identity: UDP %s:%d is already bound by another program: refused", srcText.c_str(), port);
		return false;
	}
	if (err == EADDRNOTAVAIL) {
		Log("identity: source address %s is not an address of this machine: refused", srcText.c_str());
		return false;
	}
	g_mpoHostSourceIp = src;
	Log("identity: instance %d, PPSSPP id %d, MAC %s, UDP port %d, source IP %s", n, (int)PPSSPP_ID, m.c_str(), port,
	    srcText.c_str());
	ChannelEvent(EV_IDENTITY, "inst %d mac %s udp %d src %s", n, m.c_str(), port, srcText.c_str());
	memcpy(g_wantMac, mac, 6);
	g_check = true;
	return true;
}

// Once the game runs: the MAC it reads now (as sceWlanGetEtherAddr gives it: PPSSPP id above 1, every byte the id; id 1,
// the configured MAC), against the one set before the boot. A difference means something set the id or the
// configuration again after the start (a per-game configuration, a reload).
void IdentityCheck() {
	if (!g_check || !PSP_IsInited())
		return;
	g_check = false;
	uint8_t now[6] = {};
	bool ok = true;
	if (PPSSPP_ID > 1) {
		memset(now, PPSSPP_ID, 6);
		now[0] &= 0xfc;
	} else {
		ok = ParseMacBytes(g_Config.sMACAddress, now);
	}
	if (ok && memcmp(now, g_wantMac, 6) == 0) {
		Log("identity: checked at boot: the game reads MAC %s (PPSSPP id %d)", MacText(now).c_str(), (int)PPSSPP_ID);
		return;
	}
	Log("identity: WARNING: at boot the game reads MAC %s (PPSSPP id %d), not %s as set before the boot",
	    ok ? MacText(now).c_str() : g_Config.sMACAddress.c_str(), (int)PPSSPP_ID, MacText(g_wantMac).c_str());
	ChannelEvent(EV_IDENTITY, "MAC changed after the start");
}

}  // namespace mpohost

// src/net/net_hooks.cpp (src/host/patches/mpo/0005): the game bound its own UDP port. It asks for the one in its save; a line when that
// is not the game's usual one, once for each.
void MpoHostGamePort(int asked, int bound) {
	static int told = 0;
	if (asked == 5730 || asked == told)
		return;
	told = asked;
	mpohost::Log("identity: the game's save asks for UDP port %d, it gets %d", asked, bound);
}
