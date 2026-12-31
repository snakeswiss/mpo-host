// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: options, roles and the real-time pacer of the host-only build (the project's notes).
//
// Pacer: headless PPSSPP runs the game as fast as the processor allows. At each vblank end (every 1/59.94 s of
// emulated time, whatever the game does, loads included) the pacer sleeps until the wall clock has caught up
// with the emulated clock at the chosen pace (1.0 = real time, as a PSP). Further behind than --pace-max-lag-ms,
// it starts its schedule again from now (no burst to catch up) and counts a rebase.
#include "mpo_host.h"
#include "channel_layout.h"
#include "host_int.h"

#include <cerrno>
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <unistd.h>

#include "Core/CoreTiming.h"
#include "../nativeui/nativeui.h"

// Set by mpohost::Start, called at the end of every vblank (src/host/patches/ppsspp: Core/HW/Display.cpp).
extern void (*g_mpoHostVblankEnd)();
// WebSocket debugger: loopback only, no registration with report.ppsspp.org (Core/WebServer.cpp,
// Common/Net/HTTPServer.cpp patched).
extern bool g_httpListenLoopbackOnly;
extern bool g_webServerNoRegister;
// The game's UDP polls (Core/HLE/sceNetInet.cpp, src/host/patches/ppsspp/0006): bytes per poll, and polls cut short.
extern int g_mpoHostRecvLimit;
extern uint32_t g_mpoHostRecvHeld;

namespace mpohost {

namespace {

Options g_opts;
bool g_started = false;

struct Pacer {
	double pace = 1.0;
	bool scheduled = false;
	int64_t t0Wall = 0;          // us, CLOCK_MONOTONIC
	uint64_t t0Emu = 0;          // us, emulated
	float behindMs = 0.0f;
	uint32_t rebases = 0;
	uint64_t vblanks = 0;
	int64_t winWall = 0;         // measured speed over a window of vblanks
	uint64_t winEmu = 0;
	uint64_t winVblanks = 0;
	float speed = 0.0f;
} g_pacer;

int64_t monoUs() {
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (int64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}

void sleepUntil(int64_t us) {
	struct timespec ts;
	ts.tv_sec = (time_t)(us / 1000000);
	ts.tv_nsec = (long)(us % 1000000) * 1000;
	while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, nullptr) == EINTR) {
	}
}

void rebase(int64_t wall, uint64_t emu) {
	g_pacer.t0Wall = wall;
	g_pacer.t0Emu = emu;
	g_pacer.scheduled = true;
}

void pace() {
	Pacer &p = g_pacer;
	p.vblanks++;
	const int64_t wall = monoUs();
	const uint64_t emu = CoreTiming::GetGlobalTimeUs();
	float req;
	if (ChannelPaceRequest(&req) && std::isfinite(req) && req >= 0.0f && req != (float)p.pace) {
		p.pace = req;
		rebase(wall, emu);
		ChannelEvent(EV_PACE, "%.2f", req);
		Log("pace %.2f", req);
	}
	if (p.winVblanks == 0) {
		p.winWall = wall;
		p.winEmu = emu;
	}
	if (++p.winVblanks >= 120) {
		if (wall > p.winWall)
			p.speed = (float)((double)(emu - p.winEmu) / (double)(wall - p.winWall));
		p.winVblanks = 0;
	}
	if (p.pace > 0.0) {
		if (!p.scheduled)
			rebase(wall, emu);
		const int64_t due = p.t0Wall + (int64_t)((double)(emu - p.t0Emu) / p.pace);
		if (due > wall) {
			sleepUntil(due);
			p.behindMs = 0.0f;
		} else {
			p.behindMs = (float)(wall - due) / 1000.0f;
			if (p.behindMs > g_opts.maxLagMs) {
				p.rebases++;
				// the first ten, every hundredth, and every long one (a standstill of the program or the machine)
				if (p.rebases <= 10 || p.rebases % 100 == 0 || p.behindMs >= 2000.0f) {
					ChannelEvent(EV_REBASE, "%.0f ms behind", p.behindMs);
					Log("pacer: %.0f ms behind real time, schedule started again (%u)", p.behindMs, p.rebases);
				}
				rebase(wall, emu);
			}
		}
	} else {
		p.behindMs = 0.0f;
	}
	if ((p.vblanks & 15) == 0)
		ChannelPacerStats((float)p.pace, p.speed, p.behindMs, p.rebases);
}

// One line a minute at most when polls were cut short (after a standstill of the program: datagrams had piled up).
void recvHeld() {
	static uint32_t told = 0;
	static int64_t at = 0;
	if (g_mpoHostRecvHeld == told)
		return;
	const int64_t now = monoUs();
	if (at && now - at < 60 * 1000000LL)
		return;
	Log("datagrams: %u polls cut short with more waiting (%u before)", g_mpoHostRecvHeld, told);
	told = g_mpoHostRecvHeld;
	at = now;
}

void vblankEnd() {
	pace();
	recvHeld();
	HoldSlowVblank();
	ChannelVblank(g_pacer.vblanks);
	IdentityCheck();
}

bool takeValue(const char *arg, const char *name, const char **value) {
	const size_t n = strlen(name);
	if (strncmp(arg, name, n) != 0 || arg[n] != '=')
		return false;
	*value = arg + n + 1;
	return true;
}

bool number(const char *s, double lo, double hi, double *out) {
	char *end = nullptr;
	const double v = strtod(s, &end);
	if (!*s || *end || !std::isfinite(v) || v < lo || v > hi)
		return false;
	*out = v;
	return true;
}

}  // namespace

Options &opts() { return g_opts; }

void Log(const char *fmt, ...) {
	char buf[512];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(buf, sizeof buf, fmt, ap);
	va_end(ap);
	fprintf(stderr, "mpo-host: %s\n", buf);
	fflush(stderr);
}

int ParseArg(const char *arg) {
	const char *v = nullptr;
	double d = 0.0;
	if (takeValue(arg, "--role", &v)) {
		if (!strcmp(v, "host"))
			g_opts.role = ROLE_HOST;
		else if (!strcmp(v, "doll"))
			g_opts.role = ROLE_DOLL;
		else
			return fprintf(stderr, "--role: host or doll\n"), -1;
		return 1;
	}
	if (takeValue(arg, "--channel", &v)) {
		const size_t n = strlen(v);
		bool ok = n > 0 && n < 200;
		for (size_t i = 0; ok && i < n; i++)
			ok = (v[i] >= 'a' && v[i] <= 'z') || (v[i] >= 'A' && v[i] <= 'Z') || (v[i] >= '0' && v[i] <= '9') ||
			     v[i] == '-' || v[i] == '_' || v[i] == '.';
		if (!ok || v[0] == '.')
			return fprintf(stderr, "--channel: a name of letters, digits, '-', '_' or '.' (the file /dev/shm/<name>)\n"), -1;
		g_opts.channel = v;
		return 1;
	}
	if (takeValue(arg, "--channel-wait", &v)) {
		if (!number(v, 0, 3600, &d))
			return fprintf(stderr, "--channel-wait: seconds, 0 to 3600\n"), -1;
		g_opts.waitAttachS = d;
		return 1;
	}
	if (takeValue(arg, "--channel-timeout-ms", &v)) {
		if (!number(v, 0, 600000, &d))
			return fprintf(stderr, "--channel-timeout-ms: 0 to 600000\n"), -1;
		g_opts.timeoutMs = (int)d;
		return 1;
	}
	if (takeValue(arg, "--channel-data-kb", &v)) {
		if (!number(v, 4, 65536, &d))
			return fprintf(stderr, "--channel-data-kb: 4 to 65536\n"), -1;
		g_opts.dataKb = (uint32_t)d;
		return 1;
	}
	if (takeValue(arg, "--channel-reply-kb", &v)) {
		if (!number(v, 4, 65536, &d))
			return fprintf(stderr, "--channel-reply-kb: 4 to 65536\n"), -1;
		g_opts.replyKb = (uint32_t)d;
		return 1;
	}
	if (takeValue(arg, "--pace", &v)) {
		if (!number(v, 0, 100, &d))
			return fprintf(stderr, "--pace: x real time, 0 (as fast as possible) to 100\n"), -1;
		g_opts.pace = d;
		return 1;
	}
	if (takeValue(arg, "--instance", &v)) {
		if (!number(v, 1, 255, &d))
			return fprintf(stderr, "--instance: 1 to 255\n"), -1;
		g_opts.instance = (int)d;
		return 1;
	}
	if (takeValue(arg, "--mac", &v)) {
		g_opts.mac = v;
		return 1;
	}
	if (takeValue(arg, "--udp-port", &v)) {
		if (!number(v, 1024, 65535, &d))
			return fprintf(stderr, "--udp-port: 1024 to 65535\n"), -1;
		g_opts.udpPort = (int)d;
		return 1;
	}
	if (takeValue(arg, "--bind-ip", &v)) {
		g_opts.bindIp = v;
		return 1;
	}
	if (takeValue(arg, "--keyboard", &v)) {
		g_opts.keyboardFile = v;
		return 1;
	}
	if (takeValue(arg, "--recv-limit", &v)) {
		if (!number(v, 0, 65536, &d))
			return fprintf(stderr, "--recv-limit: 0 (no limit) to 65536 bytes\n"), -1;
		g_opts.recvLimit = (int)d;
		return 1;
	}
	if (takeValue(arg, "--box-test", &v)) {
		if (strcmp(v, "own") && strcmp(v, "game") && strcmp(v, "compare"))
			return fprintf(stderr, "--box-test: own, game or compare\n"), -1;
		g_opts.boxTest = v;
		return 1;
	}
	if (!strcmp(arg, "--hold-slow-players")) {
		g_opts.holdSlow = 1;
		return 1;
	}
	if (takeValue(arg, "--hold-slow-players", &v)) {
		if (strcmp(v, "0") && strcmp(v, "1"))
			return fprintf(stderr, "--hold-slow-players: 0 or 1\n"), -1;
		g_opts.holdSlow = *v == '1';
		return 1;
	}
	if (!strcmp(arg, "--pc-texts")) {
		g_opts.pcTexts = true;
		return 1;
	}
	if (takeValue(arg, "--pace-max-lag-ms", &v)) {
		if (!number(v, 50, 600000, &d))
			return fprintf(stderr, "--pace-max-lag-ms: 50 to 600000\n"), -1;
		g_opts.maxLagMs = d;
		return 1;
	}
	return 0;
}

void PrintUsage() {
	fprintf(stderr,
	        "mpo-host (MPO Host build):\n"
	        "  --role=host|doll      what this instance is (default doll); sets the brain timeout's default\n"
	        "  --channel=NAME        brain channel: shared memory /dev/shm/NAME (brain/channel.py)\n"
	        "  --channel-wait=S      at the first tick, wait up to S seconds for a brain to attach (default 0)\n"
	        "  --channel-timeout-ms=MS  longest wait for the brain at a tick (default host 100, doll 2000)\n"
	        "  --channel-data-kb=KB  area for the ranges copied every tick (default 256)\n"
	        "  --channel-reply-kb=KB area for read and screenshot replies (default 4096)\n"
	        "  --pace=X              x real time (default 1.0); 0 = as fast as possible\n"
	        "  --pace-max-lag-ms=MS  further behind real time, the pacer starts its schedule again (default 1000)\n"
	        "  --keyboard=FILE       the on-screen keyboards' answers, KEY=VALUE lines (default HOST_KEYBOARD_FILE;\n"
	        "                        the keys are also read from the environment):\n"
	        "                        HOST_ACCOUNT_ID, HOST_ACCOUNT_PASSWORD, HOST_ROOM_NAME, HOST_ROOM_COMMENT,\n"
	        "                        HOST_ROOM_PASSWORD, HOST_DISPLAY_NAME (other fields: MPO_NATIVEUI_OSK)\n"
	        "  --pc-texts            the engine's wording in the game's texts (off: it searches all of user memory after every\n"
	        "                        picture the game unpacks, seconds of standstill in a match on a loaded server)\n"
	        "  --recv-limit=BYTES    waiting datagrams the game gets per poll of its UDP port, the rest one poll later\n"
	        "                        (default MPO_HOST_RECV_LIMIT, else 1000; 0 = no limit; the project's notes)\n"
	        "  --box-test=own        the game's test \"is this box in the picture\" in our own code with the same bits (default); game =\n"
	        "                        the game's code; compare = both, every difference logged (also MPO_HOST_BOX_TEST)\n"
	        "  --hold-slow-players=1 a message to a slow player that the game holds back waits instead of counting as lost, for which the\n"
	        "                        game drops him after 2 minutes. Default on for --role=host, off for a doll; 0 = the game's own\n"
	        "                        rule (also MPO_HOST_HOLD_SLOW=0 or 1)\n"
	        "  --instance=N          network identity 1..255 (default MPO_INSTANCE): PPSSPP id N, its MAC, UDP port 5730+N-1;\n"
	        "                        refused when another mpo-host holds that MAC or port\n"
	        "  --mac=aa:bb:cc:dd:ee:ff, --udp-port=P   the MAC and the game's UDP port by hand\n"
	        "  --bind-ip=A.B.C.D     the source address of the game's UDP port and of its TCP connections to loopback\n"
	        "                        (default: doll 127.1.0.N, host none; 0.0.0.0 = none); refused when taken\n"
	        "  The WebSocket debugger (--debugger=PORT, for probes) listens on 127.0.0.1 only.\n");
}

bool Start() {
	if (g_started)
		return true;
	g_started = true;
	g_httpListenLoopbackOnly = true;
	g_webServerNoRegister = true;
	g_pacer.pace = g_opts.pace;
	if (!ChannelOpen())
		return false;
	if (!KeyboardInit(g_opts.keyboardFile))
		return false;
	g_mpoHostVblankEnd = &vblankEnd;
	// Before the boot: the engine's own start (mpo_nativeui_init) turns its text patch on, and again at every boot.
	nativeui::KeepGameTexts(!g_opts.pcTexts);
	if (g_opts.recvLimit < 0) {
		const char *e = getenv("MPO_HOST_RECV_LIMIT");
		g_opts.recvLimit = e && *e ? atoi(e) : 1000;
	}
	if (g_opts.holdSlow < 0) {          // the option, else the environment, else by role: only a host holds messages back for others
		const char *e = getenv("MPO_HOST_HOLD_SLOW");
		g_opts.holdSlow = e && (!strcmp(e, "0") || !strcmp(e, "1")) ? *e == '1' : g_opts.role == ROLE_HOST;
	}
	if (g_opts.boxTest.empty()) {
		const char *e = getenv("MPO_HOST_BOX_TEST");
		g_opts.boxTest = e && (!strcmp(e, "game") || !strcmp(e, "compare")) ? e : "own";
	}
	BoxTestInit(g_opts.boxTest);
	g_mpoHostRecvLimit = g_opts.recvLimit > 0 ? g_opts.recvLimit : 0;
	if (g_mpoHostRecvLimit)
		Log("datagrams: at most %d bytes per poll and the one that passes it (on)", g_mpoHostRecvLimit);
	else
		Log("datagrams: every waiting one, up to the game's own 16 per poll (off)");
	Log("role %s, pace %.2f%s%s, %s texts", g_opts.role == ROLE_HOST ? "host" : "doll", g_opts.pace,
	    g_opts.channel.empty() ? ", no channel" : ", channel ", g_opts.channel.c_str(), g_opts.pcTexts ? "PC" : "the game's own");
	ChannelEvent(EV_STARTED, "%s pace %.2f", g_opts.role == ROLE_HOST ? "host" : "doll", g_opts.pace);
	atexit(Stop);
	return true;
}

bool BeforeBoot() { return IdentityApply(); }

void Stop() {
	g_mpoHostVblankEnd = nullptr;
	BoxTestEnd();
	ChannelClose();
}

void OnFrameSync() { ChannelTick(); }
void OnFrameSyncEnd() { ChannelTickEnd(); }
void OnVblankEnd() { vblankEnd(); }

}  // namespace mpohost
