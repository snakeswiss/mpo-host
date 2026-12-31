// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Hang watchdog of the recomp runtime. Included once, by
// recomp_runtime.cpp, which calls it from RunLoopUntil, the syscall path, rc::check and the fiber
// switch.
//
// Progress events: a frame submitted by the game (a display list or a frame buffer change), a disc
// or storage call, a movie call, a network call that succeeded, a module load. Three cases of a
// hang: no progress event for the limit of emulated time (or no frame for 4 limits while other
// events go on); a slice that does not return for the limit of host time; slices that return
// while the game clock stands for the limit of host time.
// One report per hang goes to the log and, when the frontend gave a folder, to a file there. A
// report holds thread names and states, code addresses, system call names and numeric results: no
// guest memory, no file path outside the disc, no host name or address.
#pragma once

#include <atomic>
#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <functional>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "Common/File/FileUtil.h"
#include "Common/File/Path.h"
#include "Common/Log.h"
#include "Core/Core.h"
#include "Core/CoreTiming.h"
#include "Core/HLE/HLE.h"
#include "Core/HLE/sceKernelThread.h"
#include "Core/HW/Display.h"
#include "Core/MIPS/MIPS.h"
#include "Core/MIPS/MIPSStackWalk.h"
#include "Core/MemMap.h"
#include "Core/System.h"
#include "mpo_testenv.h"
#include "recomp_abi.h"
#if defined(_WIN32) && !defined(MPO_PRODUCT)
#include "Common/CommonWindows.h"
#endif

namespace rchang {

struct Hooks {
	std::string (*describe)(uint32_t addr);  // "08812344 (mgp_main+00e344)"
	uint32_t (*funcEntry)(uint32_t pc);      // entry of the compiled function holding pc, 0: unknown
	void (*log)(const char *line);           // one line to the runtime's log
};

namespace {

enum Kind { kFrame, kDisc, kStorage, kMovie, kNet, kNetError, kModule, kKinds };
const char *const kLabel[kKinds] = {"frame", "disc read", "storage call", "movie call", "network call", "network error", "module load"};

// Last event of a kind. Written by the emulation thread, read by any thread.
struct Last {
	std::atomic<int64_t> us{-1};  // emulated time, -1: never
	std::atomic<const char *> name{nullptr};
	std::atomic<int32_t> a{0}, b{0};
};

enum Call : uint8_t { cUnknown, cNone, cOpen, cRead, cIo, cStorage, cMovie, cNet, cVblank, cGeList, cGeStall, cSetBuf };

struct Fd {
	bool disc = false;
	char path[72] = "";  // disc path, or the device of another file
};

Hooks g_hooks{};
Last g_last[kKinds];
Fd g_fd[64];
char g_module[40] = "";
std::vector<uint8_t> g_class;        // by (module << 9) | function
int64_t g_progressUs = 0;            // emulated time of the last progress event
int64_t g_frameUs = 0;               // emulated time of the last frame event
int64_t g_limitUs = 15000000;
int g_hostLimitMs = 15000;
int64_t g_hangStartUs = 0;
int64_t g_maxStallUs = 0;            // longest time without progress, for the shutdown line
uint8_t g_pending = cNone;           // class of the system call being made
int g_pendingFd = -1;
uint32_t g_pendingSize = 0;
const char *g_pendingName = nullptr;
Fd g_pendingOpen;

std::atomic<uint32_t> g_runSeq{0};   // odd: inside RunLoopUntil
std::atomic<int> g_state{0};         // 0 running, 1 no progress, 2 emulation thread not returning, 3 game clock standing
std::atomic<int> g_stallMs{0};
std::atomic<int64_t> g_nowUs{0};     // emulated time at the last slice
std::atomic<bool> g_wantReport{false};
std::atomic<bool> g_wantClockReport{false};
std::atomic<int64_t> g_frozenAtUs{0};  // game clock value that stands (state 3)
std::atomic<size_t> g_emuThread{0};
std::atomic<const char *> g_callName{nullptr};  // system call the emulation thread is in
std::atomic<uint32_t> g_callPc{0};
std::atomic<uint32_t> g_checkPc{0};

std::mutex g_mutex;                  // g_fd paths, g_module, g_threadName, g_dir, g_path
char g_threadName[40] = "";
std::string g_dir, g_path;

std::atomic<bool> g_quit{false};     // watchdog thread: detached, only atomics between its ticks
std::atomic<bool> g_watching{false};

#ifndef MPO_PRODUCT
int g_testHang = 0;                  // 1 guest, 2 host, 3 clock
bool g_testClockLogged = false, g_testClockReported = false;
bool g_testExit = false;             // MPO_TEST_HANG_EXIT=1: the process ends (code 86) after a hang report
int g_testIoSleepUs = 0;             // MPO_TEST_EMU_SLEEP_US=N: the emulation thread sleeps before each sceIo call
std::chrono::steady_clock::time_point g_testClockUntil{};
int64_t g_testHangUs = 0;
const char *g_testReports = nullptr;  // MPO_TEST_HANG_REPORT_AT=S[,S...]: reports on request
int64_t g_testReportUs = -1;
int64_t g_reportedUs = -1;           // emulated time of the last hang report
std::atomic<bool> g_hostReported{false};
// MPO_TEST_HANG_STATS=1: one line per emulated second (display flips, events of each kind).
bool g_stats = false;
int g_statSec = -1, g_statFlips = 0, g_statCalls[kKinds] = {};
// Pacing in the same line: slices, the longest slice and the longest gap between slices (host ms).
std::chrono::steady_clock::time_point g_sliceIn{}, g_sliceOut{};
int g_statSlices = 0;
double g_statInMs = 0.0, g_statOutMs = 0.0;
#endif

int64_t NowUs() {
	return (int64_t)CoreTiming::GetGlobalTimeUs();
}

void Progress(Kind k, const char *name, int a = 0, int b = 0) {
	const int64_t t = NowUs();
	g_last[k].us.store(t, std::memory_order_relaxed);
	g_last[k].name.store(name, std::memory_order_relaxed);
	g_last[k].a.store(a, std::memory_order_relaxed);
	g_last[k].b.store(b, std::memory_order_relaxed);
	if (k != kNetError)
		g_progressUs = t;
	if (k == kFrame)
		g_frameUs = t;
#ifndef MPO_PRODUCT
	g_statCalls[k]++;
#endif
}

bool Has(const char *n, const char *prefix) {
	return !strncmp(n, prefix, strlen(prefix));
}

// Status queries are no progress: a game polling a state forever is a hang.
bool IsQuery(const char *n) {
	return strstr(n, "Get") || strstr(n, "Poll") || strstr(n, "Select") || strstr(n, "Stat") || strstr(n, "Check");
}

Call Classify(const char *n) {
	if (!n)
		return cNone;
	if (Has(n, "sceIoOpen"))
		return cOpen;
	if (Has(n, "sceIoRead"))
		return cRead;
	if (Has(n, "sceIoLseek") || Has(n, "sceIoWrite") || Has(n, "sceIoDopen") || Has(n, "sceIoDread"))
		return cIo;
	if (Has(n, "sceUtilitySavedataInitStart") || Has(n, "sceUtilitySavedataShutdownStart"))
		return cStorage;
	if (Has(n, "sceDisplayWaitVblank"))
		return cVblank;
	if (Has(n, "sceGeListEnQueue"))
		return cGeList;
	if (Has(n, "sceGeListUpdateStallAddr"))
		return cGeStall;
	if (Has(n, "sceDisplaySetFrameBuf"))
		return cSetBuf;
	if (IsQuery(n))
		return cNone;
	if (Has(n, "scePsmfPlayer") || Has(n, "sceMpeg"))
		return cMovie;
	if (Has(n, "sceNet") || Has(n, "sceHttp") || Has(n, "sceSsl"))
		return cNet;
	return cNone;
}

void Line(std::string &out, const char *fmt, ...) {
	char buf[400];
	va_list args;
	va_start(args, fmt);
	vsnprintf(buf, sizeof(buf), fmt, args);
	va_end(args);
	out += buf;
	out += '\n';
}

// The last events, ages against the emulated clock of the last slice. Any thread.
void LastEvents(std::string &out) {
	const int64_t now = g_nowUs.load();
	for (int k = 0; k < kKinds; k++) {
		const int64_t t = g_last[k].us.load();
		if (t < 0) {
			Line(out, "last %s: none", kLabel[k]);
			continue;
		}
		const double age = now > t ? (now - t) / 1e6 : 0.0;
		const char *name = g_last[k].name.load();
		const int a = g_last[k].a.load(), b = g_last[k].b.load();
		std::lock_guard<std::mutex> lock(g_mutex);
		switch (k) {
		case kFrame:
			Line(out, "last frame: %.1f s ago", age);
			break;
		case kDisc:
		case kStorage:
			if (a >= 0 && a < 64)
				Line(out, "last %s: %s, %s, %d bytes, %.1f s ago", kLabel[k], name ? name : "?", g_fd[a].path[0] ? g_fd[a].path : "?", b, age);
			else
				Line(out, "last %s: %s, %.1f s ago", kLabel[k], name ? name : "?", age);
			break;
		case kNet:
		case kNetError:
			Line(out, "last %s: %s -> %08x, %.1f s ago", kLabel[k], name ? name : "?", (unsigned)a, age);
			break;
		case kModule:
			Line(out, "last module load: %s, %.1f s ago", g_module, age);
			break;
		default:
			Line(out, "last %s: %s, %.1f s ago", kLabel[k], name ? name : "?", age);
			break;
		}
	}
}

// Every guest thread that is not dormant. Emulation thread only (or emulation paused).
void Threads(std::string &out) {
	const std::vector<DebugThreadInfo> threads = GetThreadsInfo();
	int dormant = 0;
	for (const DebugThreadInfo &t : threads) {
		if (t.status & (THREADSTATUS_DORMANT | THREADSTATUS_DEAD)) {
			dormant++;
			continue;
		}
		std::string s = std::string(t.isCurrent ? "* " : "  ") + t.name + ": " + ThreadStatusToString(t.status);
		if (t.status & THREADSTATUS_WAIT) {
			char w[64];
			snprintf(w, sizeof(w), " (%s %d)", WaitTypeToString(t.waitType), (int)t.waitID);
			s += w;
		}
		const uint32_t entry = g_hooks.funcEntry(t.curPC);
		s += "; at " + g_hooks.describe(t.curPC);
		if (entry)
			s += " in function " + g_hooks.describe(entry);
		DebugInterface *dbg = t.isCurrent ? nullptr : KernelDebugThread(t.id);
		const uint32_t ra = t.isCurrent ? currentMIPS->r[MIPS_REG_RA] : (dbg ? dbg->GetRA() : 0);
		const uint32_t sp = t.isCurrent ? currentMIPS->r[MIPS_REG_SP] : (dbg ? dbg->GetRegValue(0, MIPS_REG_SP) : 0);
		if (Memory::IsValidAddress(sp)) {
			const auto frames = MIPSStackWalk::Walk(t.curPC, ra, sp, t.entrypoint, t.initialStack);
			for (size_t i = 1; i < frames.size() && i < 4; i++)
				s += std::string(i == 1 ? "; called from " : " <- ") + g_hooks.describe(frames[i].pc);
		}
		Line(out, "%s", s.c_str());
	}
	if (dormant)
		Line(out, "  (%d dormant threads not listed)", dormant);
}

// The report to the log and, when a folder is set, to a file. Returns the file path or "".
std::string Deliver(const std::string &text) {
	size_t from = 0;
	while (from < text.size()) {
		const size_t to = text.find('\n', from);
		const std::string line = text.substr(from, to == std::string::npos ? std::string::npos : to - from);
		g_hooks.log(line.c_str());
		WARN_LOG(Log::CPU, "recomp: %s", line.c_str());
		if (to == std::string::npos)
			break;
		from = to + 1;
	}
	std::string dir;
	{
		std::lock_guard<std::mutex> lock(g_mutex);
		dir = g_dir;
	}
	std::string path;
	if (!dir.empty()) {
		char name[64];
		const time_t now = time(nullptr);
		struct tm tmv {};
#ifdef _WIN32
		localtime_s(&tmv, &now);
#else
		localtime_r(&now, &tmv);
#endif
		strftime(name, sizeof(name), "hang-%Y%m%d-%H%M%S.txt", &tmv);
		const Path file = Path(dir) / name;
		if (FILE *f = File::OpenCFile(file, "w")) {
			fwrite(text.data(), 1, text.size(), f);
			fclose(f);
			path = file.ToString();
			g_hooks.log((std::string("hang report file: ") + name).c_str());
		}
	}
	std::lock_guard<std::mutex> lock(g_mutex);
	g_path = path;
	return path;
}

#ifndef MPO_PRODUCT
void TestExitAfterReport(const char *head) {
	if (g_testExit && !strncmp(head, "hang report", 11)) {
		g_hooks.log("hang test: the process ends after the report (MPO_TEST_HANG_EXIT)");
		fflush(nullptr);
		std::_Exit(86);
	}
}
#endif

// Emulation thread, or any thread while the emulation is paused.
std::string ReportFull(const char *head) {
	std::string text;
	Line(text, "%s (emulated time %.1f s)", head, NowUs() / 1e6);
	Line(text, "core state %d, %s", (int)coreState, __KernelGetCurThread() ? "threads:" : "no current thread, threads:");
	Threads(text);
	LastEvents(text);
	const std::string path = Deliver(text);
#ifndef MPO_PRODUCT
	TestExitAfterReport(head);
#endif
	return path;
}

#if defined(_WIN32) && !defined(MPO_PRODUCT)
void SampleEmuThread(std::string &out);
#endif

// Watchdog thread: the emulation thread is inside one system call or host loop.
void ReportShort(int ms) {
	std::string text;
	Line(text, "hang report: the emulation thread has not returned for %.1f s (host time)", ms / 1000.0);
	const char *call = g_callName.load();
	{
		std::lock_guard<std::mutex> lock(g_mutex);
		Line(text, "  guest thread %s; %s%s, called from %08x; last slice ended at %08x", g_threadName[0] ? g_threadName : "?",
			call ? "in system call " : "not in a system call", call ? call : "", g_callPc.load(), g_checkPc.load());
	}
	LastEvents(text);
#if defined(_WIN32) && !defined(MPO_PRODUCT)
	SampleEmuThread(text);
#endif
	Deliver(text);
#ifndef MPO_PRODUCT
	TestExitAfterReport("hang report");
#endif
}

#if defined(_WIN32) && !defined(MPO_PRODUCT)
// Test builds on Windows: where the emulation thread is, three samples: its instruction as
// program+offset and the words of its stack that point into the program (callers, roughly).
HANDLE g_emuHandle = nullptr;

void SampleEmuThread(std::string &out) {
	if (!g_emuHandle)
		return;
	const uintptr_t exe = (uintptr_t)GetModuleHandleW(nullptr);
	const IMAGE_NT_HEADERS *nt = (const IMAGE_NT_HEADERS *)(exe + ((const IMAGE_DOS_HEADER *)exe)->e_lfanew);
	const uintptr_t size = nt->OptionalHeader.SizeOfImage;
	for (int s = 0; s < 3; s++) {
		static uint64_t words[512];
		int n = 0;
		CONTEXT c{};
		c.ContextFlags = CONTEXT_CONTROL | CONTEXT_INTEGER;
		if (SuspendThread(g_emuHandle) == (DWORD)-1)
			return;
		// Nothing that takes a lock while the thread is stopped.
		const bool ok = GetThreadContext(g_emuHandle, &c) != 0;
		MEMORY_BASIC_INFORMATION mi;
		if (ok && VirtualQuery((void *)c.Rsp, &mi, sizeof(mi)) && mi.State == MEM_COMMIT && !(mi.Protect & (PAGE_NOACCESS | PAGE_GUARD))) {
			const uintptr_t end = (uintptr_t)mi.BaseAddress + mi.RegionSize;
			for (uintptr_t p = c.Rsp & ~(uintptr_t)7; p + 8 <= end && n < 512; p += 8)
				words[n++] = *(const uint64_t *)p;
		}
		ResumeThread(g_emuHandle);
		char buf[700];
		int len = snprintf(buf, sizeof(buf), "  emulation thread sample %d: at program+%llx (%p), sp %p; stack:", s + 1,
			(unsigned long long)(c.Rip - exe), (void *)c.Rip, (void *)c.Rsp);
		int hits = 0;
		for (int i = 0; i < n && hits < 28 && len < (int)sizeof(buf) - 16; i++) {
			if (words[i] - exe < size) {
				len += snprintf(buf + len, sizeof(buf) - len, " +%llx", (unsigned long long)(words[i] - exe));
				hits++;
			}
		}
		out += buf;
		out += '\n';
		Sleep(150);
	}
}
#endif

int PollState(double *seconds, char *path, int pathSize) {
	const int state = g_state.load();
	if (seconds)
		*seconds = state ? g_stallMs.load() / 1000.0 : 0.0;
	if (path && pathSize > 0) {
		std::lock_guard<std::mutex> lock(g_mutex);
		snprintf(path, pathSize, "%s", state ? g_path.c_str() : "");
	}
	return state ? 1 : 0;
}

void WatchdogMain() {
	uint32_t seq = g_runSeq.load();
	int ms = 0;
	uint32_t tickSeq = seq;              // third case: slices return, the game clock stands
	int64_t seenUs = g_nowUs.load();
	int frozenMs = 0;
#ifndef MPO_PRODUCT
	int polled = 0;
	int outside = 0;  // test builds: the core has run before and is not being run now
#endif
	while (!g_quit.load()) {
		std::this_thread::sleep_for(std::chrono::milliseconds(250));
#ifndef MPO_PRODUCT
		// What the frontend's poll returns, logged when it changes.
		double seconds = 0.0;
		char path[300];
		const int now = PollState(&seconds, path, sizeof(path));
		if (now != polled) {
			polled = now;
			char line[400];
			const char *file = path;
			for (const char *c = path; *c; c++) {
				if (*c == '/' || *c == '\\')
					file = c + 1;
			}
			snprintf(line, sizeof(line), "hang poll: %d, %.1f s, report file \"%s\"", now, seconds, file);
			g_hooks.log(line);
		}
#endif
		const uint32_t s = g_runSeq.load();
#ifndef MPO_PRODUCT
		if (s && !(s & 1) && s == seq) {
			outside += 250;
			if (outside == g_hostLimitMs) {
				char line[160];
				snprintf(line, sizeof(line), "hang watch: the core has not been run for %.1f s (core state %d, UI state %d)",
					outside / 1000.0, (int)coreState, (int)GetUIState());
				g_hooks.log(line);
			}
		} else {
			if (outside >= g_hostLimitMs) {
				char line[96];
				snprintf(line, sizeof(line), "hang watch: the core runs again after %.1f s", outside / 1000.0);
				g_hooks.log(line);
			}
			outside = 0;
		}
#endif
		const int64_t nowUs = g_nowUs.load();
		if (nowUs != seenUs) {
			frozenMs = 0;
			seenUs = nowUs;
		} else if (s != tickSeq) {
			frozenMs += 250;
			if (frozenMs >= g_hostLimitMs) {
				g_stallMs.store(frozenMs);
				int running = 0;
				if (g_state.compare_exchange_strong(running, 3)) {
					g_frozenAtUs.store(nowUs);
					g_wantClockReport.store(true);
				}
			}
		}
		tickSeq = s;
		if ((s & 1) && s == seq) {
			ms += 250;
		} else {
			ms = 0;
			seq = s;
		}
		if (ms < g_hostLimitMs)
			continue;
		g_stallMs.store(ms);
		if (g_state.exchange(2) != 2) {
			ReportShort(ms);
#ifndef MPO_PRODUCT
			g_hostReported.store(true);
#endif
		}
	}
	g_watching.store(false);
}

bool PrefixNoCase(const char *s, const char *prefix) {
	for (; *prefix; s++, prefix++) {
		if ((*s | 0x20) != *prefix)
			return false;
	}
	return true;
}

#ifndef MPO_PRODUCT
// MPO_TEST_HANG=guest@S: the thread making the next frame wait after S emulated seconds spins
// like a guest loop until 2 s after the report. host@S: the emulation thread sleeps inside the
// runtime until 1 s after the watchdog's report. clock@S: the slices return at once (the game
// clock stands) until 2 s after the report.
void TestHang(rc::Ctx *c, uint32_t nextPc) {
	const int kind = g_testHang;
	g_testHang = 0;
	char line[96];
	snprintf(line, sizeof(line), "hang test: %s at %.1f s", kind == 1 ? "a guest thread stops in its frame wait" : "the emulation thread stops in a system call", NowUs() / 1e6);
	g_hooks.log(line);
	if (kind == 1) {
		while (g_reportedUs < 0 || NowUs() < g_reportedUs + 2000000) {
			c->downcount -= 5000;
			if (c->downcount < 0)
				rc::check(c, nextPc);
		}
	} else {
		int after = 0;
		while (after < 20) {
			std::this_thread::sleep_for(std::chrono::milliseconds(50));
			if (g_hostReported.load())
				after++;
		}
	}
	g_hooks.log("hang test: the thread continues");
}
#endif

}  // namespace

void Init(const Hooks &hooks) {
	g_hooks = hooks;
	g_class.assign(256 << 9, cUnknown);
	g_progressUs = NowUs();
	g_frameUs = g_progressUs;
	g_state.store(0);
	for (Last &l : g_last)
		l.us.store(-1);
#ifndef MPO_PRODUCT
	if (const char *n = mpo_test_env("MPO_TEST_HANG_SECONDS")) {
		g_limitUs = (int64_t)(atof(n) * 1e6);
		g_hostLimitMs = (int)(atof(n) * 1000);
	}
	if (const char *t = mpo_test_env("MPO_TEST_HANG")) {
		g_testHang = !strncmp(t, "guest", 5) ? 1 : !strncmp(t, "host", 4) ? 2 : !strncmp(t, "clock", 5) ? 3 : 0;
		g_testClockLogged = g_testClockReported = false;
		const char *at = strchr(t, '@');
		g_testHangUs = at ? (int64_t)(atof(at + 1) * 1e6) : 0;
	}
	g_testExit = mpo_test_flag("MPO_TEST_HANG_EXIT");
	g_testIoSleepUs = 0;
	if (const char *t = mpo_test_env("MPO_TEST_EMU_SLEEP_US"))
		g_testIoSleepUs = atoi(t);
	g_testReports = mpo_test_env("MPO_TEST_HANG_REPORT_AT");
	g_testReportUs = g_testReports ? (int64_t)(atof(g_testReports) * 1e6) : -1;
	g_reportedUs = -1;
	g_hostReported.store(false);
	g_stats = mpo_test_flag("MPO_TEST_HANG_STATS");
	g_statSec = -1;
	if (const char *d = mpo_test_env("MPO_TEST_HANG_DIR")) {
		std::lock_guard<std::mutex> lock(g_mutex);
		g_dir = d;
	}
#endif
	if (!g_watching.exchange(true)) {
		g_quit.store(false);
		std::thread(WatchdogMain).detach();
	}
}

void Shutdown() {
	if (!g_watching.load())
		return;
	char line[96];
	snprintf(line, sizeof(line), "hang watchdog: longest time without progress %.2f s (limit %.0f s)", g_maxStallUs / 1e6, g_limitUs / 1e6);
	g_hooks.log(line);
	g_maxStallUs = 0;
	g_quit.store(true);
	for (int i = 0; i < 100 && g_watching.load(); i++)
		std::this_thread::sleep_for(std::chrono::milliseconds(10));
	g_state.store(0);
}

// RunLoopUntil, on entry.
void RunEnter() {
	g_runSeq.fetch_add(1);
	const size_t self = std::hash<std::thread::id>()(std::this_thread::get_id());
#if defined(_WIN32) && !defined(MPO_PRODUCT)
	if (g_emuThread.load() != self || !g_emuHandle) {
		if (g_emuHandle)
			CloseHandle(g_emuHandle);
		g_emuHandle = nullptr;
		DuplicateHandle(GetCurrentProcess(), GetCurrentThread(), GetCurrentProcess(), &g_emuHandle, 0, FALSE, DUPLICATE_SAME_ACCESS);
	}
#endif
	g_emuThread.store(self);
	const int64_t now = NowUs();
	g_nowUs.store(now);
	if (g_progressUs > now)
		g_progressUs = now;  // the clock went back (reset)
	if (g_frameUs > now)
		g_frameUs = now;
	const int64_t stall = now - g_progressUs;
	const int64_t frameStall = now - g_frameUs;
	const bool hung = stall >= g_limitUs || frameStall >= 4 * g_limitUs;
	if (stall > g_maxStallUs)
		g_maxStallUs = stall;
	const int state = g_state.load();
	if (state == 3) {
		if (now != g_frozenAtUs.load()) {
			g_state.store(0);
			g_hooks.log("hang ended: the game clock runs again");
			g_progressUs = now;
		}
	} else if (state == 2) {
		g_state.store(0);
		g_hooks.log("hang ended: the emulation thread returned");
		g_progressUs = now;
	} else if (state == 0 && hung) {
		g_state.store(1);
		g_stallMs.store((int)((stall >= g_limitUs ? stall : frameStall) / 1000));
		g_hangStartUs = stall >= g_limitUs ? g_progressUs : g_frameUs;
		char head[128];
		if (stall >= g_limitUs)
			snprintf(head, sizeof(head), "hang report: no frame and no disc, storage, movie or network activity for %.1f s", stall / 1e6);
		else
			snprintf(head, sizeof(head), "hang report: no frame for %.1f s (other activity goes on)", frameStall / 1e6);
		ReportFull(head);
#ifndef MPO_PRODUCT
		g_reportedUs = now;
#endif
	} else if (state == 1) {
		if (!hung) {
			g_state.store(0);
			char line[96];
			snprintf(line, sizeof(line), "hang ended after %.1f s", (now - g_hangStartUs) / 1e6);
			g_hooks.log(line);
		} else {
			g_stallMs.store((int)((stall >= g_limitUs ? stall : frameStall) / 1000));
		}
	}
	if (g_wantReport.exchange(false))
		ReportFull("state report on request");
	if (g_wantClockReport.exchange(false)) {
		char head[128];
		snprintf(head, sizeof(head), "hang report: the game clock has stood for %.1f s (host time) while the core is being run", g_stallMs.load() / 1000.0);
		ReportFull(head);
#ifndef MPO_PRODUCT
		g_testClockReported = true;
		g_testClockUntil = std::chrono::steady_clock::now() + std::chrono::seconds(2);
#endif
	}
#ifndef MPO_PRODUCT
	if (g_testReportUs >= 0 && now >= g_testReportUs) {
		g_testReports = strchr(g_testReports, ',');
		g_testReportUs = g_testReports ? (int64_t)(atof(++g_testReports) * 1e6) : -1;
		ReportFull("state report on request");
	}
	if (g_stats) {
		g_sliceIn = std::chrono::steady_clock::now();
		if (g_sliceOut != std::chrono::steady_clock::time_point{}) {
			const double out = std::chrono::duration<double, std::milli>(g_sliceIn - g_sliceOut).count();
			if (out > g_statOutMs)
				g_statOutMs = out;
		}
		g_statSlices++;
		const int sec = (int)(now / 1000000);
		if (sec != g_statSec) {
			const int flips = __DisplayGetFlipCount();
			if (g_statSec >= 0) {
				char line[260];
				const int n = snprintf(line, sizeof(line), "hang stats: t=%d flips=%d frame_calls=%d disc=%d storage=%d movie=%d net=%d net_errors=%d", g_statSec,
					flips - g_statFlips, g_statCalls[kFrame], g_statCalls[kDisc], g_statCalls[kStorage], g_statCalls[kMovie], g_statCalls[kNet], g_statCalls[kNetError]);
				snprintf(line + n, sizeof(line) - n, " slices=%d in_max_ms=%.0f out_max_ms=%.0f", g_statSlices, g_statInMs, g_statOutMs);
				g_hooks.log(line);
			}
			g_statSlices = 0;
			g_statInMs = g_statOutMs = 0.0;
			g_statSec = sec;
			g_statFlips = flips;
			memset(g_statCalls, 0, sizeof(g_statCalls));
		}
	}
#endif
}

// RunLoopUntil, before it returns.
void RunExit() {
	g_runSeq.fetch_add(1);
#ifndef MPO_PRODUCT
	if (g_stats) {
		g_sliceOut = std::chrono::steady_clock::now();
		const double in = std::chrono::duration<double, std::milli>(g_sliceOut - g_sliceIn).count();
		if (in > g_statInMs)
			g_statInMs = in;
	}
#endif
}

#ifndef MPO_PRODUCT
// RunLoopUntil, after RunEnter: true = return at once (MPO_TEST_HANG=clock@S).
bool TestClockStop() {
	if (g_testHang != 3 || NowUs() < g_testHangUs)
		return false;
	if (!g_testClockLogged) {
		g_testClockLogged = true;
		char line[96];
		snprintf(line, sizeof(line), "hang test: the slices return at once from %.1f s", NowUs() / 1e6);
		g_hooks.log(line);
	}
	if (g_testClockReported && std::chrono::steady_clock::now() >= g_testClockUntil) {
		g_testHang = 0;
		g_hooks.log("hang test: the core runs again");
		return false;
	}
	std::this_thread::sleep_for(std::chrono::milliseconds(5));
	return true;
}
#endif

// Before a system call of compiled code. op: the syscall instruction; nextPc: where the thread
// continues.
void Syscall(rc::Ctx *c, uint32_t op, uint32_t nextPc) {
	const uint32_t callno = (op >> 6) & 0xFFFFF;
	const uint32_t func = callno & 0xFFF, module = callno >> 12;
	const char *name = GetHLEFuncName((int)module, (int)func);
	uint8_t cls = cNone;
	if (func < 512 && module < 256) {
		uint8_t &slot = g_class[(module << 9) | func];
		if (slot == cUnknown)
			slot = Classify(name);
		cls = slot;
	}
	g_callName.store(name ? name : "?", std::memory_order_relaxed);
	g_callPc.store(nextPc, std::memory_order_relaxed);
#ifndef MPO_PRODUCT
	if (g_testIoSleepUs > 0 && name && Has(name, "sceIo"))
		std::this_thread::sleep_for(std::chrono::microseconds(g_testIoSleepUs));
	if (cls == cVblank && (g_testHang == 1 || g_testHang == 2) && NowUs() >= g_testHangUs)
		TestHang(c, nextPc);  // other threads make system calls meanwhile
#endif
	g_pending = cls;
	g_pendingName = name;
	if (cls == cNone)
		return;
	if (cls == cOpen) {
		g_pendingOpen = Fd();
		const char *p = Memory::IsValidAddress(c->r[4]) ? Memory::GetCharPointer(c->r[4]) : nullptr;
		if (p) {
			const bool disc = PrefixNoCase(p, "disc0:") || PrefixNoCase(p, "umd");
			g_pendingOpen.disc = disc;
			// Disc paths are game data; of any other file only the device is kept.
			size_t n = 0;
			if (disc) {
				while (n < sizeof(g_pendingOpen.path) - 1 && p[n])
					n++;
			} else {
				while (n < 15 && p[n] && p[n] != ':')
					n++;
				n = p[n] == ':' ? n + 1 : 0;
			}
			memcpy(g_pendingOpen.path, p, n);
			g_pendingOpen.path[n] = 0;
		}
	} else if (cls == cRead || cls == cIo) {
		g_pendingFd = (int)c->r[4];
		g_pendingSize = cls == cRead ? c->r[6] : 0;
	}
}

// After the system call returned. sameThread: the calling thread is still the current one, so
// v0 is its result (a call that made the thread wait gives no result yet: taken as success).
void SyscallDone(rc::Ctx *c, bool sameThread) {
	g_callName.store(nullptr, std::memory_order_relaxed);
	const uint8_t cls = g_pending;
	if (cls == cNone)
		return;
	g_pending = cNone;
	const int32_t result = sameThread ? (int32_t)c->r[2] : 0;
	switch (cls) {
	case cOpen:
		if (sameThread && result >= 0 && result < 64) {
			std::lock_guard<std::mutex> lock(g_mutex);
			g_fd[result] = g_pendingOpen;
		}
		if (result >= 0)
			Progress(g_pendingOpen.disc ? kDisc : kStorage, g_pendingName, sameThread && result < 64 ? result : -1, 0);
		break;
	case cRead:
	case cIo:
		// File numbers 0 to 2 are the console.
		if (result >= 0 && g_pendingFd > 2) {
			const bool disc = g_pendingFd < 64 && g_fd[g_pendingFd].disc;
			Progress(disc ? kDisc : kStorage, g_pendingName, g_pendingFd < 64 ? g_pendingFd : -1, (int)g_pendingSize);
		}
		break;
	case cStorage:
		Progress(kStorage, g_pendingName, -1, 0);
		break;
	case cMovie:
		Progress(kMovie, g_pendingName);
		break;
	case cNet:
		Progress(result >= 0 ? kNet : kNetError, g_pendingName, result);
		break;
	case cGeList:
	case cGeStall:
	case cSetBuf:
		if (result >= 0)
			Progress(kFrame, g_pendingName);
		break;
	default:
		break;
	}
}

// rc::check: where the running thread is.
inline void Check(uint32_t pc) {
	g_checkPc.store(pc, std::memory_order_relaxed);
}

// The fiber of another guest thread runs now.
void ThreadSwitch(int uid) {
	const char *name = uid ? __KernelGetThreadName(uid) : nullptr;
	std::lock_guard<std::mutex> lock(g_mutex);
	snprintf(g_threadName, sizeof(g_threadName), "%s", name ? name : "");
}

void ModuleLoaded(const char *name) {
	{
		std::lock_guard<std::mutex> lock(g_mutex);
		snprintf(g_module, sizeof(g_module), "%s", name);
	}
	Progress(kModule, nullptr);
}

int Poll(double *seconds, char *path, int pathSize) {
	return PollState(seconds, path, pathSize);
}

void SetReportDir(const char *dir) {
	std::lock_guard<std::mutex> lock(g_mutex);
	g_dir = dir ? dir : "";
}

// 1: written now (path filled); 2: the emulation thread writes it at its next slice.
int ReportNow(char *path, int pathSize) {
	const bool emuThread = g_emuThread.load() == std::hash<std::thread::id>()(std::this_thread::get_id());
	if (emuThread && !(g_runSeq.load() & 1)) {
		const std::string p = ReportFull("state report on request");
		if (path && pathSize > 0)
			snprintf(path, pathSize, "%s", p.c_str());
		return 1;
	}
	g_wantReport.store(true);
	if (path && pathSize > 0)
		path[0] = 0;
	return 2;
}

}  // namespace rchang
