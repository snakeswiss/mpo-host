// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: the brain channel (channel_layout.h, the project's notes). One shared-memory segment per instance:
// at the end of each logic tick the game copies the ranges the brain declared, publishes the tick and waits
// (at most the role's timeout) for the brain's answer, serving its read and screenshot requests meanwhile;
// then it puts the brain's pad into sceCtrl (the path a real pad takes) and its mouse counts into the game
// layer's mouse input (src/game/camera.cpp). The channel only reads guest memory: it never writes game state.
#include "channel_layout.h"
#include "host_int.h"

#include <algorithm>
#include <cerrno>
#include <climits>
#include <cmath>
#include <csignal>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <linux/futex.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <unistd.h>

#include <png.h>

#include "Core/CoreParameter.h"
#include "Core/ELF/ParamSFO.h"
#include "Core/CoreTiming.h"
#include "Core/HLE/sceCtrl.h"
#include "Core/MemMap.h"
#include "Core/Screenshot.h"
#include "Core/System.h"
#include "GPU/GPU.h"
#include "GPU/GPUCommon.h"
#include "GPU/Common/GPUDebugInterface.h"
#include "mpo_game.h"

namespace mpohost {

namespace {

uint8_t *g_seg = nullptr;
size_t g_segSize = 0;
std::string g_path;
uint32_t g_dataOff = 0, g_dataSize = 0, g_rbufOff = 0, g_rbufSize = 0;
int g_timeoutMs = 0;

uint64_t g_tick = 0;
uint64_t g_vblanks = 0;
uint64_t g_emuUs = 0;              // emulated time at the last vblank or tick (events)
uint64_t g_inputVblank = 0;       // vblank count when the pad was last applied
bool g_inputFresh = false;        // a brain answered this tick: count a missed sample at FrameSync's end
uint32_t g_brainPid = 0;          // the brain the game knows of
uint32_t g_lastButtons = 0;
float g_lastSticks[4] = {0, 0, 0, 0};
double g_mouseApplied[2] = {0, 0};
uint32_t g_paceSeqSeen = 0;

template <typename T> T *at(uint32_t off) { return reinterpret_cast<T *>(g_seg + off); }
uint32_t load32(uint32_t off) { return __atomic_load_n(at<uint32_t>(off), __ATOMIC_ACQUIRE); }
void store32(uint32_t off, uint32_t v) { __atomic_store_n(at<uint32_t>(off), v, __ATOMIC_RELEASE); }
void store64(uint32_t off, uint64_t v) { __atomic_store_n(at<uint64_t>(off), v, __ATOMIC_RELEASE); }
uint64_t load64(uint32_t off) { return __atomic_load_n(at<uint64_t>(off), __ATOMIC_ACQUIRE); }
float loadf(uint32_t off) { float f; uint32_t v = load32(off); memcpy(&f, &v, 4); return f; }
void storef(uint32_t off, float f) { uint32_t v; memcpy(&v, &f, 4); store32(off, v); }
double loadd(uint32_t off) { double d; uint64_t v = load64(off); memcpy(&d, &v, 8); return d; }

// Shared (not private) futexes: the brain is another process.
void futexWake(uint32_t off) {
	syscall(SYS_futex, at<uint32_t>(off), FUTEX_WAKE, INT_MAX, nullptr, nullptr, 0);
}
void futexWait(uint32_t off, uint32_t expected, int64_t timeoutUs) {
	if (timeoutUs <= 0)
		return;
	struct timespec ts;
	ts.tv_sec = (time_t)(timeoutUs / 1000000);
	ts.tv_nsec = (long)(timeoutUs % 1000000) * 1000;
	syscall(SYS_futex, at<uint32_t>(off), FUTEX_WAIT, expected, &ts, nullptr, 0);
}
int64_t nowUs() {
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (int64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}

bool brainAlive(uint32_t pid) {
	return pid != 0 && (kill((pid_t)pid, 0) == 0 || errno != ESRCH);
}

// The pad as the brain left it: buttons (only the bits the channel set are ever cleared), sticks, mouse.
void releasePad() {
	if (g_lastButtons)
		__CtrlUpdateButtons(0, g_lastButtons);
	g_lastButtons = 0;
	if (g_lastSticks[0] || g_lastSticks[1])
		__CtrlSetAnalogXY(CTRL_STICK_LEFT, 0.0f, 0.0f);
	if (g_lastSticks[2] || g_lastSticks[3])
		__CtrlSetAnalogXY(CTRL_STICK_RIGHT, 0.0f, 0.0f);
	memset(g_lastSticks, 0, sizeof g_lastSticks);
}

void applyInput() {
	const uint32_t buttons = load32(OFF_IN_BUTTONS) & CTRL_MASK_USER;
	if (buttons != g_lastButtons) {
		__CtrlUpdateButtons(buttons, g_lastButtons & ~buttons);
		g_lastButtons = buttons;
	}
	const float s[4] = {loadf(OFF_IN_LX), loadf(OFF_IN_LY), loadf(OFF_IN_RX), loadf(OFF_IN_RY)};
	if (s[0] != g_lastSticks[0] || s[1] != g_lastSticks[1])
		__CtrlSetAnalogXY(CTRL_STICK_LEFT, std::isfinite(s[0]) ? s[0] : 0.0f, std::isfinite(s[1]) ? s[1] : 0.0f);
	if (s[2] != g_lastSticks[2] || s[3] != g_lastSticks[3])
		__CtrlSetAnalogXY(CTRL_STICK_RIGHT, std::isfinite(s[2]) ? s[2] : 0.0f, std::isfinite(s[3]) ? s[3] : 0.0f);
	memcpy(g_lastSticks, s, sizeof s);
	const double mx = loadd(OFF_IN_MOUSE_DX), my = loadd(OFF_IN_MOUSE_DY);
	const double dx = mx - g_mouseApplied[0], dy = my - g_mouseApplied[1];
	if ((dx != 0.0 || dy != 0.0) && std::isfinite(dx) && std::isfinite(dy))
		mpo::input_add_mouse((float)dx, (float)dy);
	g_mouseApplied[0] = mx;
	g_mouseApplied[1] = my;
	g_inputVblank = g_vblanks;
}

// The brain the segment names now against the one the game knew: attach, detach, gone.
void checkBrain() {
	const uint32_t pid = load32(OFF_BRAIN_PID);
	if (pid == g_brainPid)
		return;
	if (g_brainPid != 0) {
		releasePad();
		ChannelEvent(EV_BRAIN_DETACHED, "pid %u", g_brainPid);
		Log("brain %u detached", g_brainPid);
	}
	g_brainPid = pid;
	if (pid != 0) {
		g_mouseApplied[0] = loadd(OFF_IN_MOUSE_DX);
		g_mouseApplied[1] = loadd(OFF_IN_MOUSE_DY);
		ChannelEvent(EV_BRAIN_ATTACHED, "pid %u", pid);
		Log("brain %u attached", pid);
	}
}

void brainGone(uint32_t pid) {
	// Only clear the name if it is still this brain's (a new one may have attached meanwhile).
	__atomic_compare_exchange_n(at<uint32_t>(OFF_BRAIN_PID), &pid, 0u, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
	releasePad();
	g_brainPid = load32(OFF_BRAIN_PID);
	ChannelEvent(EV_BRAIN_GONE, "pid %u", pid);
	Log("brain %u gone: pad released, the game goes on without it", pid);
}

// The ranges table is a seqlock: the brain makes RANGES_SEQ odd while it rewrites the table and even after. An odd or
// moved seq is reported in RANGES_USED as odd, and the brain reads those ranges itself (brain/channel.py).
void copyRanges() {
	const uint32_t seq = load32(OFF_RANGES_SEQ);
	if (seq & 1) {
		store32(OFF_RANGES_BAD, 0);
		store32(OFF_RANGES_USED, seq);
		return;
	}
	uint32_t n = load32(OFF_RANGES_COUNT);
	if (n > kMaxRanges)
		n = kMaxRanges;
	uint8_t *data = g_seg + g_dataOff;
	uint32_t bad = 0;
	for (uint32_t i = 0; i < n; i++) {
		uint32_t *e = at<uint32_t>(OFF_RANGES + i * kRangeEntry);
		const uint32_t kind = e[0], addr = e[1], off = e[2], size = e[3], dataOff = e[4];
		if (size == 0 || dataOff > g_dataSize || size > g_dataSize - dataOff) {
			e[5] = 1;
			bad++;
			continue;
		}
		uint32_t a = addr;
		bool ok = true;
		if (kind == 1) {
			ok = Memory::IsValidRange(addr, 4);
			a = ok ? Memory::ReadUnchecked_U32(addr) + off : 0;
		}
		ok = ok && Memory::IsValidRange(a, size);
		if (ok)
			memcpy(data + dataOff, Memory::GetPointerUnchecked(a), size);
		else
			memset(data + dataOff, 0, size);
		e[5] = ok ? 0 : 1;
		bad += ok ? 0 : 1;
	}
	store32(OFF_RANGES_BAD, bad);
	store32(OFF_RANGES_USED, load32(OFF_RANGES_SEQ) == seq ? seq : (seq | 1));
}

// PNG of the displayed frame into the reply buffer (software graphics only).
struct PngOut {
	uint8_t *dst;
	size_t cap, len;
	bool overflow;
};

int32_t screenshot(uint32_t *len) {
	if (!gpu || PSP_CoreParameter().gpuCore != GPUCORE_SOFTWARE)
		return REP_NO_PICTURE;
	GPUDebugBuffer buf;
	if (!gpu->GetCurrentFramebuffer(buf, GPU_DBG_FRAMEBUF_DISPLAY, 1))
		return REP_NO_PICTURE;
	u8 *flip = nullptr;
	u32 w = (u32)-1, h = (u32)-1;
	const u8 *rgb = ConvertBufferToScreenshot(buf, false, flip, w, h);
	if (!rgb) {
		delete[] flip;
		return REP_NO_PICTURE;
	}
	PngOut out{g_seg + g_rbufOff, g_rbufSize, 0, false};
	png_structp png = png_create_write_struct(PNG_LIBPNG_VER_STRING, nullptr, nullptr, nullptr);
	png_infop info = png ? png_create_info_struct(png) : nullptr;
	int32_t status = REP_OK;
	if (!png || !info || setjmp(png_jmpbuf(png))) {
		status = REP_NO_PICTURE;
	} else {
		png_set_write_fn(png, &out, [](png_structp p, png_bytep data, png_size_t n) {
			PngOut *o = (PngOut *)png_get_io_ptr(p);
			if (o->len + n > o->cap) {
				o->overflow = true;
				return;
			}
			memcpy(o->dst + o->len, data, n);
			o->len += n;
		}, [](png_structp) {});
		png_set_compression_level(png, 1);
		png_set_IHDR(png, info, w, h, 8, PNG_COLOR_TYPE_RGB, PNG_INTERLACE_NONE, PNG_COMPRESSION_TYPE_DEFAULT,
		             PNG_FILTER_TYPE_DEFAULT);
		png_write_info(png, info);
		for (u32 y = 0; y < h; y++)
			png_write_row(png, (png_bytep)(rgb + (size_t)y * w * 3));
		png_write_end(png, nullptr);
		if (out.overflow)
			status = REP_TOO_BIG;
	}
	if (png)
		png_destroy_write_struct(&png, info ? &info : nullptr);
	delete[] flip;
	*len = status == REP_OK ? (uint32_t)out.len : 0;
	return status;
}

}  // namespace

bool ChannelOn() { return g_seg != nullptr; }

void ChannelEvent(uint32_t kind, const char *fmt, ...) {
	if (!g_seg)
		return;
	const uint32_t n = load32(OFF_EV_HEAD);
	uint8_t *e = g_seg + OFF_EVENTS + (n % kEventSlots) * kEventEntry;
	char text[kEventText];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(text, sizeof text, fmt, ap);
	va_end(ap);
	const uint64_t us = g_emuUs;
	memcpy(e + 0, &n, 4);
	memcpy(e + 4, &kind, 4);
	memcpy(e + 8, &us, 8);
	memcpy(e + 16, text, kEventText);
	store32(OFF_EV_HEAD, n + 1);
}

bool ChannelOpen() {
	const Options &o = opts();
	if (o.channel.empty())
		return true;
	g_path = "/dev/shm/" + o.channel;
	g_dataOff = kHeaderSize;
	g_dataSize = o.dataKb * 1024;
	g_rbufOff = g_dataOff + g_dataSize;
	g_rbufSize = o.replyKb * 1024;
	g_segSize = (size_t)g_rbufOff + g_rbufSize;
	g_timeoutMs = o.timeoutMs >= 0 ? o.timeoutMs : (o.role == ROLE_HOST ? 100 : 2000);
	// A new segment every start: a brain still mapping the old one sees FLAG_EXITING or a new game pid.
	unlink(g_path.c_str());
	const int fd = open(g_path.c_str(), O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
	if (fd < 0) {
		Log("channel %s: %s", g_path.c_str(), strerror(errno));
		return false;
	}
	if (ftruncate(fd, (off_t)g_segSize) != 0) {
		Log("channel %s: size %zu: %s", g_path.c_str(), g_segSize, strerror(errno));
		close(fd);
		unlink(g_path.c_str());
		return false;
	}
	void *p = mmap(nullptr, g_segSize, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	close(fd);
	if (p == MAP_FAILED) {
		Log("channel %s: map: %s", g_path.c_str(), strerror(errno));
		unlink(g_path.c_str());
		return false;
	}
	g_seg = (uint8_t *)p;
	store32(OFF_VERSION, kVersion);
	store32(OFF_HEADER_SIZE, kHeaderSize);
	store32(OFF_TOTAL_SIZE, (uint32_t)g_segSize);
	store32(OFF_ROLE, o.role);
	store32(OFF_GAME_PID, (uint32_t)getpid());
	store32(OFF_DATA_OFF, g_dataOff);
	store32(OFF_DATA_SIZE, g_dataSize);
	store32(OFF_RBUF_OFF, g_rbufOff);
	store32(OFF_RBUF_SIZE, g_rbufSize);
	store32(OFF_TIMEOUT_MS, (uint32_t)g_timeoutMs);
	storef(OFF_PACE_REQ, (float)o.pace);
	storef(OFF_ST_PACE, (float)o.pace);
	// The magic last: a brain that sees it sees every field above.
	memcpy(g_seg + OFF_MAGIC, kMagic, sizeof kMagic);
	__atomic_thread_fence(__ATOMIC_RELEASE);
	Log("channel %s: %u KB data, %u KB replies, brain timeout %d ms", g_path.c_str(), o.dataKb, o.replyKb, g_timeoutMs);
	return true;
}

void ChannelClose() {
	if (!g_seg)
		return;
	ChannelEvent(EV_EXIT, "exit");
	__atomic_or_fetch(at<uint32_t>(OFF_FLAGS), (uint32_t)FLAG_EXITING, __ATOMIC_ACQ_REL);
	// Wake a brain waiting for a tick or a reply: it sees FLAG_EXITING.
	store32(OFF_TICK_SEQ, load32(OFF_TICK_SEQ) + 1);
	futexWake(OFF_TICK_SEQ);
	futexWake(OFF_REP_SEQ);
	unlink(g_path.c_str());
	munmap(g_seg, g_segSize);
	g_seg = nullptr;
}

void ChannelServeRequest() {
	if (!g_seg)
		return;
	const uint32_t req = load32(OFF_REQ_SEQ);
	if (req == load32(OFF_REP_SEQ))
		return;
	const uint32_t kind = load32(OFF_REQ_KIND), addr = load32(OFF_REQ_ADDR), size = load32(OFF_REQ_SIZE);
	int32_t status = REP_OK;
	uint32_t len = 0;
	switch (kind) {
	case REQ_PING:
		break;
	case REQ_READ:
		if (size > g_rbufSize || !Memory::IsValidRange(addr, size)) {
			status = REP_BAD_RANGE;
		} else {
			memcpy(g_seg + g_rbufOff, Memory::GetPointerUnchecked(addr), size);
			len = size;
		}
		break;
	case REQ_SCREENSHOT:
		status = screenshot(&len);
		break;
	default:
		status = REP_UNKNOWN;
		break;
	}
	store32(OFF_REP_STATUS, (uint32_t)status);
	store32(OFF_REP_LEN, len);
	store32(OFF_REP_SEQ, req);
	futexWake(OFF_REP_SEQ);
	store64(OFF_ST_REQS, load64(OFF_ST_REQS) + 1);
}

void ChannelVblank(uint64_t vblanks) {
	g_vblanks = vblanks;
	if (!g_seg)
		return;
	g_emuUs = CoreTiming::GetGlobalTimeUs();
	store64(OFF_VBLANKS, vblanks);
	if (!(load32(OFF_FLAGS) & FLAG_BOOTED) && PSP_IsInited()) {
		const std::string id = g_paramSFO.GetDiscID();
		char buf[16] = {};
		strncpy(buf, id.c_str(), sizeof buf - 1);
		memcpy(g_seg + OFF_DISC_ID, buf, sizeof buf);
		uint32_t f = FLAG_BOOTED;
		if (gpu && PSP_CoreParameter().gpuCore == GPUCORE_SOFTWARE)
			f |= FLAG_PICTURES;
		__atomic_or_fetch(at<uint32_t>(OFF_FLAGS), f, __ATOMIC_ACQ_REL);
		ChannelEvent(EV_BOOTED, "%s", buf);
		Log("booted %s (%s)", buf, (f & FLAG_PICTURES) ? "pictures" : "no pictures");
	}
	ChannelServeRequest();
}

void ChannelPacerStats(float pace, float speed, float behindMs, uint32_t rebases) {
	if (!g_seg)
		return;
	storef(OFF_ST_PACE, pace);
	storef(OFF_ST_SPEED, speed);
	storef(OFF_ST_BEHIND_MS, behindMs);
	store32(OFF_ST_REBASES, rebases);
}

bool ChannelPaceRequest(float *pace) {
	if (!g_seg)
		return false;
	const uint32_t seq = load32(OFF_PACE_SEQ);
	if (seq == g_paceSeqSeen)
		return false;
	g_paceSeqSeen = seq;
	*pace = loadf(OFF_PACE_REQ);
	return true;
}

void ChannelTick() {
	if (!g_seg)
		return;
	g_tick++;
	const uint32_t seq = (uint32_t)g_tick;
	copyRanges();
	store64(OFF_TICK, g_tick);
	g_emuUs = CoreTiming::GetGlobalTimeUs();
	store64(OFF_TICK_US, g_emuUs);
	store32(OFF_TICK_SEQ, seq);
	futexWake(OFF_TICK_SEQ);

	const int64_t t0 = nowUs();
	checkBrain();
	if (g_brainPid == 0 && g_tick == 1 && opts().waitAttachS > 0) {
		Log("waiting up to %.0f s for a brain", opts().waitAttachS);
		const int64_t end = t0 + (int64_t)(opts().waitAttachS * 1e6);
		while (load32(OFF_BRAIN_PID) == 0 && nowUs() < end) {
			const uint32_t ev = load32(OFF_BRAIN_EV);
			if (load32(OFF_BRAIN_PID) != 0)
				break;
			futexWait(OFF_BRAIN_EV, ev, std::min<int64_t>(100000, end - nowUs()));
		}
		checkBrain();
	}
	g_inputFresh = false;
	if (g_brainPid == 0)
		return;

	// Wait for the brain's answer for this tick, serving its requests meanwhile.
	const int64_t deadline = t0 + (int64_t)g_timeoutMs * 1000;
	bool answered = false;
	for (;;) {
		const uint32_t ev = load32(OFF_BRAIN_EV);
		ChannelServeRequest();
		if (load32(OFF_BRAIN_DONE) == seq) {
			answered = true;
			break;
		}
		if (load32(OFF_BRAIN_PID) != g_brainPid)
			break;
		const int64_t left = deadline - nowUs();
		if (left <= 0)
			break;
		if (load32(OFF_REQ_SEQ) != load32(OFF_REP_SEQ))
			continue;
		futexWait(OFF_BRAIN_EV, ev, std::min<int64_t>(left, 100000));
		if (!brainAlive(g_brainPid)) {
			brainGone(g_brainPid);
			return;
		}
	}
	const int64_t waited = nowUs() - t0;
	store32(OFF_ST_WAIT_US_LAST, (uint32_t)waited);
	if ((uint32_t)waited > load32(OFF_ST_WAIT_US_MAX))
		store32(OFF_ST_WAIT_US_MAX, (uint32_t)waited);
	store64(OFF_ST_WAIT_US_SUM, load64(OFF_ST_WAIT_US_SUM) + (uint64_t)waited);
	store64(OFF_ST_TICKS_WAITED, load64(OFF_ST_TICKS_WAITED) + 1);
	checkBrain();
	if (g_brainPid == 0)
		return;
	if (!answered) {
		const uint32_t late = load32(OFF_ST_BRAIN_LATE) + 1;
		store32(OFF_ST_BRAIN_LATE, late);
		if (late <= 10 || late % 100 == 0) {
			ChannelEvent(EV_BRAIN_LATE, "tick %llu (%u late)", (unsigned long long)g_tick, late);
			Log("tick %llu went on without the brain (%u ticks so far)", (unsigned long long)g_tick, late);
		}
		if (!brainAlive(g_brainPid)) {
			brainGone(g_brainPid);
			return;
		}
	}
	applyInput();
	g_inputFresh = answered;
}

void ChannelTickEnd() {
	// No vblank end between the pad and the next tick: the game reads the sample before (one tick later).
	if (g_seg && g_inputFresh && g_inputVblank == g_vblanks)
		store32(OFF_ST_PAD_LATE, load32(OFF_ST_PAD_LATE) + 1);
	g_inputFresh = false;
}

}  // namespace mpohost
