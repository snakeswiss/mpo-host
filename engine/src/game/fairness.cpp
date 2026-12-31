// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: frame-rate fairness test switches (all off unless their env variable is set).
//   MPO_CWFPS=30|60   CWCheat "30/60 FPS v2" writes, replayed every logic tick (design (b)).
//   MPO_TRACE_FILE    per-tick CSV: emulated us, tick, MPO_TRACE values.
//   MPO_TRACE         "name=type@addr;name=type@[ptr]+off;..." (u8 s8 u16 s16 u32 s32 f32).
//   MPO_TRACE_DUMP    "addr:len;[ptr]+off:len;...": raw bytes per tick into MPO_TRACE_FILE.bin.
//   MPO_TRACE_ACTORS=1  actor spawns / removals per tick into MPO_TRACE_FILE.actors.csv.
//   MPO_INSTANCE=N    PPSSPP instance id on every core (adhoc on one machine: 127.0.0.N, MAC from N).
//   MPO_STAGE_JUMP="from:to[,from:to]"  SetStage(name) redirect (stage jump for tests).
//   MPO_POKE="type@loc=value[@from-to|@at];..."  test-only write at every tick end, after the
//                     trace line (e.g. keep the player's life full while measuring reload times);
//                     "@from-to" limits it to that emulated time window (seconds), "@at" writes
//                     once at the first tick at or after `at` where the location resolves.
//   MPO_TRACE_NET=1   count calls of the game's packet send function per tick (MPO+ US): column "sends".
//   MPO_TRACE_ACTOR_FIELDS="fn:off:len[;...]"  bytes of every actor with that update function
//                     (hex fn, '*' = any) per tick into MPO_TRACE_FILE.fields.csv (us,tick,node,fn,off,hex).
//
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <unordered_map>
#include <vector>

#include "mpo_game.h"
#include "mpo_game_internal.h"
#include "mpo_testenv.h"

#include "Core/CoreTiming.h"
#include "Core/Instance.h"
#include "Core/MemMap.h"
#include "Core/System.h"
#include "Core/ELF/ParamSFO.h"

namespace mpo {
namespace fairness {

using rc::u32;

namespace {

// Frame-rate variables per disc.
// actors: 8 rings (one per priority) of 0x90 bytes from ActorAdd; node +0 next, +4 update function.
struct RateVars {
	const char *disc;
	u32 interval, step, mode, invN, n, gravity, tick, actors;
};

const RateVars kRateVars[] = {
	{"ULUS10290", 0x0897723c, 0x08976ff4, 0x08977004, 0x08977008, 0x0897700c, 0x08977010, 0x089a5770, 0x089a5830},
	{"ULES01003", 0x0897e71c, 0x0897e4d4, 0x0897e4e4, 0x0897e4e8, 0x0897e4ec, 0x0897e4f0, 0x089abfe0, 0x089ac0a0},
	{"ULJM05261", 0x089772fc, 0x089770b4, 0x089770c4, 0x089770c8, 0x089770cc, 0x089770d0, 0x089a5e20, 0x089a5ee0},
	{"ULUS10202", 0x089f5210, 0x089f4fd8, 0x089f4fe4, 0x089f4fe8, 0x089f4fec, 0x089f4ff0, 0x08a18e60, 0x08a18f20},
	{"ULES00645", 0x089fde60, 0x089fdc1c, 0x089fdc28, 0x089fdc2c, 0x089fdc30, 0x089fdc34, 0x08a22d10, 0x08a22dd0},
	{"ULJM05193", 0x089f52d0, 0x089f5098, 0x089f50a4, 0x089f50a8, 0x089f50ac, 0x089f50b0, 0x08a18f20, 0x08a18fe0},
};

const RateVars *g_vars = nullptr;
bool g_resolved = false;
int g_cwFps = 0;

enum Type { T_U8, T_S8, T_U16, T_S16, T_U32, T_S32, T_F32 };

struct Probe {
	std::string name;
	Type type = T_U32;
	bool indirect = false;
	u32 addr = 0;   // address, or pointer address when indirect
	u32 off = 0;
	u32 len = 0;    // dumps only
};

std::vector<Probe> g_trace, g_dump;
struct Poke {
	Probe p;
	double value = 0.0;
	double from = -1.0, to = -1.0;  // emulated seconds; from < 0: every tick
	bool once = false, done = false;
};
std::vector<Poke> g_pokes;
FILE *g_csv = nullptr;
FILE *g_bin = nullptr;
FILE *g_actors = nullptr;
FILE *g_fields = nullptr;
struct FieldSpec {
	u32 fn;      // 0 = any
	u32 off, len;
};
std::vector<FieldSpec> g_fieldSpecs;
std::unordered_map<u32, u32> g_prevActors, g_curActors;  // node -> update function

inline bool valid(u32 a, u32 n) { return Memory::IsValidRange(phys(a), n); }
inline const uint8_t *ptr(u32 a) { return Memory::GetPointerUnchecked(phys(a)); }
inline uint8_t *wptr(u32 a) { return Memory::GetPointerWriteUnchecked(phys(a)); }

u32 rd32(u32 a) {
	u32 v = 0;
	if (valid(a, 4))
		memcpy(&v, ptr(a), 4);
	return v;
}

void wr32(u32 a, u32 v) {
	if (valid(a, 4))
		memcpy(wptr(a), &v, 4);
}

void wrf(u32 a, float f) {
	u32 v;
	memcpy(&v, &f, 4);
	wr32(a, v);
}

// "type@addr" or "type@[ptr]+off" (numbers in hex with 0x or decimal).
bool ParseLoc(const std::string &s, Probe *p) {
	size_t i = 0;
	if (s[0] == '[') {
		const size_t close = s.find(']');
		if (close == std::string::npos)
			return false;
		p->indirect = true;
		p->addr = (u32)strtoul(s.substr(1, close - 1).c_str(), nullptr, 0);
		i = close + 1;
		if (i < s.size() && s[i] == '+')
			p->off = (u32)strtoul(s.c_str() + i + 1, nullptr, 0);
		return true;
	}
	p->addr = (u32)strtoul(s.c_str(), nullptr, 0);
	return true;
}

std::vector<std::string> Split(const char *s, char sep) {
	std::vector<std::string> out;
	std::string cur;
	for (; s && *s; s++) {
		if (*s == sep) {
			if (!cur.empty())
				out.push_back(cur);
			cur.clear();
		} else if (*s != ' ') {
			cur += *s;
		}
	}
	if (!cur.empty())
		out.push_back(cur);
	return out;
}

void ParseTrace(const char *spec) {
	static const char *names[] = {"u8", "s8", "u16", "s16", "u32", "s32", "f32"};
	for (const std::string &item : Split(spec, ';')) {
		const size_t eq = item.find('='), at = item.find('@');
		if (eq == std::string::npos || at == std::string::npos || at < eq)
			continue;
		Probe p;
		p.name = item.substr(0, eq);
		const std::string type = item.substr(eq + 1, at - eq - 1);
		for (int t = 0; t < 7; t++) {
			if (type == names[t])
				p.type = (Type)t;
		}
		if (ParseLoc(item.substr(at + 1), &p))
			g_trace.push_back(p);
	}
}

void ParseDump(const char *spec) {
	for (const std::string &item : Split(spec, ';')) {
		const size_t colon = item.rfind(':');
		if (colon == std::string::npos)
			continue;
		Probe p;
		p.name = item;
		p.len = (u32)strtoul(item.c_str() + colon + 1, nullptr, 0);
		if (p.len && p.len <= 0x100000 && ParseLoc(item.substr(0, colon), &p))
			g_dump.push_back(p);
	}
}

u32 Resolve(const Probe &p);

void ParsePokes(const char *spec) {
	static const char *names[] = {"u8", "s8", "u16", "s16", "u32", "s32", "f32"};
	for (const std::string &item : Split(spec, ';')) {
		const size_t at = item.find('@'), eq = item.find('=', at == std::string::npos ? 0 : at);
		if (at == std::string::npos || eq == std::string::npos)
			continue;
		Poke pk;
		const std::string type = item.substr(0, at);
		for (int t = 0; t < 7; t++) {
			if (type == names[t])
				pk.p.type = (Type)t;
		}
		if (!ParseLoc(item.substr(at + 1, eq - at - 1), &pk.p))
			continue;
		pk.value = atof(item.c_str() + eq + 1);
		const size_t when = item.find('@', eq);
		if (when != std::string::npos) {
			const std::string w = item.substr(when + 1);
			const size_t dash = w.find('-');
			pk.from = atof(w.c_str());
			if (dash != std::string::npos) {
				pk.to = atof(w.c_str() + dash + 1);
			} else {
				pk.once = true;
			}
		}
		g_pokes.push_back(pk);
	}
}

void ApplyPokes(double t) {
	for (Poke &pk : g_pokes) {
		if (pk.done || (pk.from >= 0.0 && t < pk.from) || (pk.to >= 0.0 && t > pk.to))
			continue;
		const u32 a = Resolve(pk.p);
		if (!a || !valid(a, 4))
			continue;
		if (pk.once) {
			pk.done = true;
			glog("fairness: poke 0x%08x = %g at %.3f s", a, pk.value, t);
		}
		const double v = pk.value;
		switch (pk.p.type) {
		case T_U8: case T_S8: *wptr(a) = (uint8_t)(int)v; break;
		case T_U16: case T_S16: { uint16_t x = (uint16_t)(int)v; memcpy(wptr(a), &x, 2); break; }
		case T_U32: case T_S32: wr32(a, (u32)(int64_t)v); break;
		case T_F32: wrf(a, (float)v); break;
		}
	}
}

u32 Resolve(const Probe &p) {
	if (!p.indirect)
		return p.addr;
	const u32 base = rd32(p.addr);
	return base ? base + p.off : 0;
}

void WriteValue(FILE *f, const Probe &p) {
	const u32 a = Resolve(p);
	const u32 size = p.type <= T_S8 ? 1 : (p.type <= T_S16 ? 2 : 4);
	if (!a || !valid(a, size)) {
		fputs(",", f);
		return;
	}
	const uint8_t *q = ptr(a);
	switch (p.type) {
	case T_U8: fprintf(f, ",%u", q[0]); break;
	case T_S8: fprintf(f, ",%d", (int8_t)q[0]); break;
	case T_U16: { uint16_t v; memcpy(&v, q, 2); fprintf(f, ",%u", v); break; }
	case T_S16: { int16_t v; memcpy(&v, q, 2); fprintf(f, ",%d", v); break; }
	case T_U32: { uint32_t v; memcpy(&v, q, 4); fprintf(f, ",%u", v); break; }
	case T_S32: { int32_t v; memcpy(&v, q, 4); fprintf(f, ",%d", v); break; }
	case T_F32: { float v; memcpy(&v, q, 4); fprintf(f, ",%.6g", v); break; }
	}
}

// Spawns ('+') and removals ('-') of GV actors since the last tick: node, update function, ring.
void TraceActors(const RateVars &v, uint64_t us, u32 tick) {
	g_curActors.clear();
	std::unordered_map<u32, int> ringOf;
	for (u32 i = 0; i < 8; i++) {
		const u32 head = v.actors + i * 0x90;
		u32 n = rd32(head);
		for (int k = 0; k < 4096 && n != head && valid(n, 8); k++) {
			g_curActors[n] = rd32(n + 4);
			ringOf[n] = (int)i;
			n = rd32(n);
		}
	}
	for (const auto &a : g_curActors) {
		auto it = g_prevActors.find(a.first);
		if (it == g_prevActors.end() || it->second != a.second) {
			if (it != g_prevActors.end())
				fprintf(g_actors, "%llu,%u,-,%08x,%08x,\n", (unsigned long long)us, tick, it->first, it->second);
			fprintf(g_actors, "%llu,%u,+,%08x,%08x,%d\n", (unsigned long long)us, tick, a.first, a.second, ringOf[a.first]);
		}
	}
	for (const auto &a : g_prevActors) {
		if (!g_curActors.count(a.first))
			fprintf(g_actors, "%llu,%u,-,%08x,%08x,\n", (unsigned long long)us, tick, a.first, a.second);
	}
	fflush(g_actors);
	if (g_fields) {
		for (const auto &a : g_curActors) {
			for (const FieldSpec &f : g_fieldSpecs) {
				if ((f.fn && f.fn != a.second) || !valid(a.first + f.off, f.len))
					continue;
				fprintf(g_fields, "%llu,%u,%08x,%08x,%x,", (unsigned long long)us, tick, a.first, a.second, f.off);
				for (u32 k = 0; k < f.len; k++)
					fprintf(g_fields, "%02x", ptr(a.first + f.off)[k]);
				fputc('\n', g_fields);
			}
		}
		fflush(g_fields);
	}
	g_prevActors.swap(g_curActors);
}

void Resolve() {
	if (g_resolved)
		return;
	g_resolved = true;
	const std::string disc = g_paramSFO.GetDiscID();
	for (const RateVars &v : kRateVars) {
		if (disc == v.disc)
			g_vars = &v;
	}
	glog("fairness: disc %s%s, cwfps %d, %zu trace values, %zu dump ranges", disc.c_str(),
		g_vars ? "" : " (no rate table)", g_cwFps, g_trace.size(), g_dump.size());
}

// Game packet send (MPO+ US 0x08864c44: sceNetAdhocPdpSend or sceNetInetSendto), counted per tick.
bool g_traceNet = false;
u32 g_sends = 0, g_sendBytes = 0;

void NetSendHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	g_sends++;
	g_sendBytes += c->r[6];
	original(c, fb);
}

// SetStage(a0 unused, a1 stage name): copies the name into the stage request. Redirect for tests.
std::vector<std::pair<std::string, std::string>> g_jumps;
const u32 kJumpBuf = 0x08803E00;  // free user RAM below mgp_main (CWCheat caves use 0x088034xx..)

void SetStageHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const u32 name = c->r[5];
	if (valid(name, 1)) {
		std::string cur;
		for (u32 i = 0; i < 63 && valid(name + i, 1) && ptr(name)[i]; i++)
			cur += (char)ptr(name)[i];
		std::string to;
		for (const auto &j : g_jumps) {
			if (j.first == cur || j.first == "*")
				to = j.second;
		}
		glog("fairness: SetStage(%s)%s%s", cur.c_str(), to.empty() ? "" : " -> ", to.c_str());
		if (!to.empty() && to.size() < 60 && valid(kJumpBuf, 64)) {
			memcpy(wptr(kJumpBuf), to.c_str(), to.size() + 1);
			c->r[5] = kJumpBuf;
		}
	}
	original(c, fb);
}

// MPO_INSTANCE=N: PPSSPP instance id N before the emulator starts, on every CPU core (the network
// identity, hence the game's random pictures, must not depend on the core).
struct InstanceId {
	InstanceId() {
		if (const char *s = mpo_test_env("MPO_INSTANCE")) {
			const int id = atoi(s);
			if (id >= 1 && id <= 32)
				PPSSPP_ID = (uint8_t)id;
		}
	}
} g_instanceId;

}  // namespace

void on_tick() {
	if (!g_cwFps && !g_csv && !g_bin && !g_actors && g_pokes.empty())
		return;
	Resolve();
	if (!g_vars)
		return;
	const RateVars &v = *g_vars;
	if (g_cwFps && valid(v.interval, 4)) {
		// CWCheat: E0060003 (u16 interval == 3) then six 32-bit writes.
		uint16_t interval;
		memcpy(&interval, ptr(v.interval), 2);
		if (interval == 3) {
			const bool f60 = g_cwFps == 60;
			wr32(v.interval, f60 ? 1 : 2);
			wr32(v.step, f60 ? 5 : 10);
			wr32(v.mode, f60 ? 0 : 1);
			wrf(v.invN, f60 ? 1.0f : 0.5f);
			wrf(v.n, f60 ? 1.0f : 2.0f);
			wr32(v.gravity, f60 ? 0x40AE38E4 : 0x422E38E4);
		}
	}
	const uint64_t us = CoreTiming::GetGlobalTimeUs();
	const u32 tick = rd32(v.tick);
	if (g_csv) {
		fprintf(g_csv, "%llu,%u,%u", (unsigned long long)us, tick, rd32(v.interval));
		for (const Probe &p : g_trace)
			WriteValue(g_csv, p);
		if (g_traceNet) {
			fprintf(g_csv, ",%u,%u", g_sends, g_sendBytes);
			g_sends = g_sendBytes = 0;
		}
		fputc('\n', g_csv);
		fflush(g_csv);
	}
	if (g_actors || g_fields)
		TraceActors(v, us, tick);
	if (g_bin) {
		fwrite(&us, 8, 1, g_bin);
		fwrite(&tick, 4, 1, g_bin);
		for (const Probe &p : g_dump) {
			const u32 a = Resolve(p);
			fwrite(&a, 4, 1, g_bin);
			if (a && valid(a, p.len)) {
				fwrite(ptr(a), 1, p.len, g_bin);
			} else {
				static const uint8_t zero[256] = {};
				for (u32 k = 0; k < p.len; k += 256)
					fwrite(zero, 1, std::min<u32>(256, p.len - k), g_bin);
			}
		}
		fflush(g_bin);
	}
	ApplyPokes(us / 1e6);
}

void init() {
	if (const char *s = mpo_test_env("MPO_CWFPS"))
		g_cwFps = atoi(s) == 60 ? 60 : (atoi(s) == 30 ? 30 : 0);
	if (PPSSPP_ID > 1)
		glog("fairness: PPSSPP instance id %d", (int)PPSSPP_ID);
	if (const char *s = mpo_test_env("MPO_STAGE_JUMP")) {
		for (const std::string &item : Split(s, ',')) {
			const size_t colon = item.find(':');
			if (colon != std::string::npos)
				g_jumps.push_back({item.substr(0, colon), item.substr(colon + 1)});
		}
		rc::HookDef d;
		d.name = "SetStage";
		d.module = "mgp_main";
		d.pattern = "f0 ff bd 27 ?? ?? 04 3c 00 00 b0 af";
		d.offset = 0;
		d.fn = SetStageHook;
		rc::add_hook(d);
	}
	if (const char *pk = mpo_test_env("MPO_POKE"))
		ParsePokes(pk);
	const char *file = mpo_test_env("MPO_TRACE_FILE");
	if (!file || !*file)
		return;
	ParseTrace(mpo_test_env("MPO_TRACE"));
	if (mpo_test_env("MPO_TRACE_NET")) {
		g_traceNet = true;
		rc::HookDef d;
		d.name = "NetSend";
		d.module = "mgp_main";
		d.pattern = "?? ?? 02 3c ?? ?? 4d 24 a4 00 a3 8d e0 ff bd 27 10 00 bf af 21 48 00 00 21 50 00 00 80 00 07 24 "
			"21 40 a0 03 21 58 80 00 a0 00 8e 24 21 10 a0 00";
		d.fn = NetSendHook;
		rc::add_hook(d);
	}
	ParseDump(mpo_test_env("MPO_TRACE_DUMP"));
	if (const char *fs = mpo_test_env("MPO_TRACE_ACTOR_FIELDS")) {
		for (const std::string &item : Split(fs, ';')) {
			FieldSpec f{};
			char fn[16] = {};
			if (sscanf(item.c_str(), "%15[^:]:%i:%i", fn, (int *)&f.off, (int *)&f.len) == 3 && f.len && f.len <= 0x400) {
				f.fn = fn[0] == '*' ? 0 : (u32)strtoul(fn, nullptr, 16);
				g_fieldSpecs.push_back(f);
			}
		}
		if (!g_fieldSpecs.empty()) {
			g_fields = fopen((std::string(file) + ".fields.csv").c_str(), "w");
			if (g_fields)
				fputs("us,tick,node,fn,off,hex\n", g_fields);
		}
	}
	if (mpo_test_env("MPO_TRACE_ACTORS") || g_fields) {
		g_actors = fopen((std::string(file) + ".actors.csv").c_str(), "w");
		if (g_actors)
			fputs("us,tick,ev,node,fn,ring\n", g_actors);
	}
	g_csv = fopen(file, "w");
	if (g_csv) {
		fputs("us,tick,interval", g_csv);
		for (const Probe &p : g_trace)
			fprintf(g_csv, ",%s", p.name.c_str());
		if (g_traceNet)
			fputs(",sends,send_bytes", g_csv);
		fputc('\n', g_csv);
	}
	if (!g_dump.empty()) {
		g_bin = fopen((std::string(file) + ".bin").c_str(), "wb");
		// header: count, then per range: length and name (64 bytes)
		if (g_bin) {
			const u32 count = (u32)g_dump.size();
			fwrite(&count, 4, 1, g_bin);
			for (const Probe &p : g_dump) {
				char name[64] = {};
				snprintf(name, sizeof(name), "%s", p.name.c_str());
				fwrite(&p.len, 4, 1, g_bin);
				fwrite(name, 1, 64, g_bin);
			}
		}
	}
}

}  // namespace fairness
}  // namespace mpo
