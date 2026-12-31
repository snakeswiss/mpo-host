// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: frame interpolation. Game logic keeps its native tick (20 Hz in game); the display list
// of the tick on screen is replayed at the intermediate vblanks with matrices interpolated between
// the previous tick and that one.
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <unordered_map>
#include <vector>

#include "mpo_game.h"
#include "mpo_game_internal.h"
#include "interp_math.h"
#include "mpo_testenv.h"

#include "Core/Core.h"
#include "Core/CoreTiming.h"
#include "Core/CoreParameter.h"
#include "Core/System.h"
#include "Core/MemMap.h"
#include "Core/HLE/sceDisplay.h"
#include "Core/HLE/sceIo.h"
#include "GPU/GPU.h"
#include "GPU/GPUCommon.h"
#include "GPU/ge_constants.h"

// GPU/GPUCommon.cpp: called when the GE reaches FINISH of a list.
extern void (*g_mpoListFinishedHook)(u32 startpc);

namespace mpo {
namespace interp {

using rc::u32;
using rc::u8;
using interp_math::CamMotion;
using interp_math::CmdWalk;
using interp_math::LerpView;
using interp_math::ScaleCut;
using interp_math::ViewCut;

namespace {

// Display list layout of MPO / MPO+ (measured on MPO+ US): two list buffers of 0xC0000 bytes,
// one per tick, called from a small kick list.
const u32 kListBufferSize = 0xC0000;
const int kMaxKickWords = 128;

struct MatRec {
	u32 dataAddr = 0;   // first data word in the display list
	u32 key = 0;        // matrix kind / bone index and source pointer
	u16 ord = 0;        // occurrence of the key in its tick
	u8 cmd = 0;         // data command: 0x3B world, 0x3D view, 0x3F proj, 0x41 texgen, 0x2B bone
	u8 n = 0;           // data words
	u32 words[16];
};

struct TickRec {
	std::vector<MatRec> mats;
	u32 lo = 0xFFFFFFFF;
	u32 hi = 0;
	float mouseTurn = 0.0f;   // degrees the mouse turned the view in this tick and the three before
	bool viewSwitch = false;  // first person went on or off in this tick or the one before
};

// Memory the list read outside its own buffer (vertices, indices), as it was when the GE ran it.
struct Range {
	u32 addr = 0;
	u32 size = 0;
	u32 offset = 0;  // into Capture::bytes
};

struct Capture {
	CmdWalk walk;            // command stream of the list when the GE finished it
	bool complete = false;   // every range the list read outside its buffer is in bytes
	bool valid = false;
	u32 kick = 0;
	uint64_t tick = 0;
	std::vector<Range> ranges;
	std::vector<u8> bytes;
};

struct Pair {
	const MatRec *cur;
	const MatRec *prev;
	bool camera = false;   // view matrix of a camera: interpolated as a turn around the looked-at point
	float orbit = 0.0f;    // its distance to that point
	float turnDeg = 0.0f;  // its turn in this tick
};

struct Snapshot {
	bool valid = false;
	bool replayed = false;
	u32 kick = 0;
	std::vector<u8> kickBytes;
	u32 buf = 0;
	std::vector<u8> bufBytes;
	u32 fb = 0;  // framebuffer the list draws into, VRAM offset
	TickRec cur;
	TickRec prevRec;
	std::vector<Pair> pairs;   // matrices to interpolate, built when the snapshot goes on screen
	Capture data;
	std::vector<u8> fbOriginal;
	u32 fbAddr = 0;
	bool turning = false;            // a camera turns in this period
	bool clearsScanned = false;
	std::vector<u32> colourClears;   // CLEARMODE commands of the shown framebuffer that clear colour
};

bool g_enabled = false;   // hooks installed
bool g_log = false;
TickRec g_cur;
std::unordered_map<u32, u16> g_ord;
std::vector<TickRec> g_hist;
// The last two snapshots: the display switches to a list's framebuffer one tick after its
// snapshot, and by the first vblank of that tick the next FrameSync has usually made a newer one.
Snapshot g_pending[2], g_active;
std::vector<u8> g_live, g_liveKick, g_liveData;
Capture g_capture;   // the last kick list the GE finished
u32 g_bufSize = kListBufferSize;
u32 g_lastShown = 0xFFFFFFFF;
int g_inPeriod = 0;
int g_lastPeriodLen = 0;
uint64_t g_vblanks = 0;

// MPO_INTERP_DUMP=file, MPO_INTERP_DUMP_AT=emulated seconds: matrix pairs of 3 display periods.
const char *g_dumpPath = nullptr;
double g_dumpAt = 0.0;
int g_dumped = 0;

struct Stats {
	uint64_t ticks = 0, mats = 0, snapshots = 0, periods = 0, replays = 0, replayFails = 0, matched = 0, skippedJumps = 0;
	uint64_t pairs = 0, captures = 0, captureBytes = 0;
	uint64_t cuts = 0, keptPictures = 0, unsafe = 0;
} g_stats;

inline uint8_t *ptr(u32 a) { return Memory::GetPointerWriteUnchecked(phys(a)); }
inline u32 rd(u32 a) { u32 v; memcpy(&v, ptr(a), 4); return v; }
inline void wr(u32 a, u32 v) { memcpy(ptr(a), &v, 4); }

inline float dec24(u32 w) {
	u32 bits = (w & 0x00FFFFFF) << 8;
	float f;
	memcpy(&f, &bits, 4);
	return f;
}

inline u32 enc24(u32 cmd, float f) {
	u32 bits;
	memcpy(&bits, &f, 4);
	return (cmd << 24) | (bits >> 8);
}


u32 mix(u32 a, u32 b) {
	u32 h = a * 0x9E3779B1u;
	h ^= b + 0x7F4A7C15u + (h << 6) + (h >> 2);
	return h;
}

bool IsData(u8 cmd) {
	return cmd == 0x3B || cmd == 0x3D || cmd == 0x3F || cmd == 0x41 || cmd == 0x2B;
}

void Record(u32 w0, u32 w1, u32 key) {
	w0 = phys(w0);
	w1 = phys(w1);
	if (w1 <= w0 || w1 - w0 > 0x100 || !Memory::IsValidRange(w0, w1 - w0))
		return;
	MatRec r;
	for (u32 a = w0; a < w1; a += 4) {
		const u32 w = rd(a);
		const u8 cmd = (u8)(w >> 24);
		if (r.n == 0) {
			if (!IsData(cmd))
				continue;
			r.dataAddr = a;
			r.cmd = cmd;
		} else if (cmd != r.cmd || r.n >= 16) {
			break;
		}
		r.words[r.n++] = w;
	}
	if (r.n == 0)
		return;
	r.key = key;
	r.ord = g_ord[key]++;
	g_cur.lo = std::min(g_cur.lo, w0);
	g_cur.hi = std::max(g_cur.hi, w1);
	g_cur.mats.push_back(r);
	g_stats.mats++;
}

// Hooks installed and a frame rate above the native 20 (settings().fps can change at run time).
bool Live() {
	return g_enabled && settings().fps > 20;
}

// sceGupSetMatrix(context a0, type a1, matrix a2): the context's +8 is the list write pointer.
void GupSetMatrixHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const u32 ctx = c->r[4], type = c->r[5], src = c->r[6];
	const bool ok = Live() && Memory::IsValidRange(phys(ctx), 12);
	const u32 w0 = ok ? rd(ctx + 8) : 0;
	original(c, fb);
	if (ok)
		Record(w0, rd(ctx + 8), mix(type, src));
}

// sceGuBoneMatrix(index a0, matrix a1) reads the current context from a global: lui v0 / lw a3.
u32 BoneContextGlobal(u32 fb) {
	static u32 cachedFb = 0, cached = 0;
	if (fb == cachedFb)
		return cached;
	const u32 lui = rd(fb + 4), lw = rd(fb + 8);
	u32 g = 0;
	if ((lui >> 16) == 0x3C02 && (lw >> 16) == 0x8C47)
		g = (lui << 16) + (u32)(int32_t)(int16_t)(lw & 0xFFFF);
	cachedFb = fb;
	cached = g;
	return g;
}

void GuBoneMatrixHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const u32 index = c->r[4], src = c->r[5];
	const u32 g = Live() ? BoneContextGlobal(fb) : 0;
	u32 ctx = g && Memory::IsValidRange(phys(g), 4) ? rd(g) : 0;
	const bool ok = ctx && Memory::IsValidRange(phys(ctx), 12);
	const u32 w0 = ok ? rd(ctx + 8) : 0;
	original(c, fb);
	if (ok)
		Record(w0, rd(ctx + 8), mix(0x100 + index, src));
}

// Walks the kick list: framebuffer, CALL targets, end.
bool ParseKick(u32 kick, u32 *fbOut, u32 *minCall, u32 *maxCall, u32 *lenOut) {
	u32 base = 0, fbLo = 0, fbHi = 0;
	bool haveFb = false, finished = false;
	*minCall = 0xFFFFFFFF;
	*maxCall = 0;
	for (int i = 0; i < kMaxKickWords; i++) {
		const u32 a = kick + 4 * i;
		if (!Memory::IsValidAddress(a))
			return false;
		const u32 w = rd(a);
		const u8 cmd = (u8)(w >> 24);
		switch (cmd) {
		case GE_CMD_BASE:
			base = (w & 0x000F0000) << 8;
			break;
		case GE_CMD_CALL: {
			const u32 t = (base | (w & 0x00FFFFFF)) & 0x0FFFFFFC;
			*minCall = std::min(*minCall, t);
			*maxCall = std::max(*maxCall, t);
			break;
		}
		case GE_CMD_FRAMEBUFPTR:
			fbLo = w & 0x00FFFFFF;
			haveFb = true;
			break;
		case GE_CMD_FRAMEBUFWIDTH:
			fbHi = (w & 0x00FF0000) << 8;
			break;
		case GE_CMD_FINISH:
			finished = true;
			break;
		case GE_CMD_END:
			if (finished) {
				*fbOut = (fbHi | fbLo) & 0x001FFFFF;
				*lenOut = 4 * (i + 1);
				return haveFb && *minCall != 0xFFFFFFFF;
			}
			break;
		case GE_CMD_JUMP:
		case GE_CMD_RET:
			return false;
		default:
			break;
		}
	}
	return false;
}

const TickRec *FindRecIn(u32 lo, u32 hi, int *index) {
	for (int i = (int)g_hist.size() - 1; i >= 0; i--) {
		const TickRec &r = g_hist[i];
		if (!r.mats.empty() && r.lo >= lo && r.hi <= hi) {
			*index = i;
			return &r;
		}
	}
	return nullptr;
}

// A camera cut or a teleport between the two ticks: draw the newer matrix as is. Rows of the 3x3
// part (scaled models allowed) must not turn by more than ~60 degrees, the translation must not
// move by more than a quarter of its length plus 2000 units.
bool BigJump(const MatRec &a, const MatRec &b) {
	if (a.n != 12)
		return false;
	for (int r = 0; r < 3; r++) {
		float dot = 0.0f, la = 0.0f, lb = 0.0f;
		for (int k = 0; k < 3; k++) {
			const float x = dec24(a.words[r * 3 + k]), y = dec24(b.words[r * 3 + k]);
			dot += x * y;
			la += x * x;
			lb += y * y;
		}
		if (la > 0.0f && lb > 0.0f && dot < 0.5f * sqrtf(la * lb))
			return true;
	}
	float d2 = 0.0f, ta = 0.0f, tb = 0.0f;
	for (int k = 9; k < 12; k++) {
		const float x = dec24(a.words[k]), y = dec24(b.words[k]);
		d2 += (x - y) * (x - y);
		ta += x * x;
		tb += y * y;
	}
	const float lim = 0.25f * sqrtf(fmaxf(ta, tb)) + 2000.0f;
	return d2 > lim * lim;
}

// View matrix words as floats (3x3 rows, then the translation).
void Floats(const MatRec &m, float *f) {
	for (int i = 0; i < m.n && i < 16; i++)
		f[i] = dec24(m.words[i]);
}

bool CameraMotion(const MatRec &cur, const MatRec &prev, CamMotion *out) {
	float a[16], b[16];
	Floats(prev, a);
	Floats(cur, b);
	return interp_math::CameraMotion(b, a, out);
}

// The game draws only what the camera of the tick sees, so a view turned back from it can leave
// pixels undrawn at the screen edge. Faster turns are interpolated over their last g_turnLerp
// degrees only (6.7 degrees behind at most at 60 fps), and while a camera turns the replay keeps
// the colour of the tick's own picture where nothing is drawn (KeepPicture).
float g_turnLerp = 10.0f;    // degrees per tick; test switch MPO_INTERP_TURNLERP

// The view matrix a fraction alpha of the way from prev to cur: the turn at constant speed, the
// looked-at point on a straight line, the eye at its distance from that point.
void LerpCamera(const Pair &pr, float alpha, float *out) {
	float a[16], b[16];
	Floats(*pr.prev, a);
	Floats(*pr.cur, b);
	LerpView(a, b, pr.orbit, pr.turnDeg, g_turnLerp, alpha, out);
}

// Camera cuts (switch to first person, camera change, scope): nothing is interpolated in that
// period. A cut = first person goes on or off, or the eye travels more than g_eyeCut units, or the
// view turns g_freeTurn degrees more than the mouse asked in the last ticks (the game's camera
// follows the mouse with a delay), or the projection scale changes by more than g_projCut.
float g_eyeCut = 500.0f;     // test switch MPO_INTERP_EYECUT
float g_freeTurn = 20.0f;    // test switch MPO_INTERP_FREETURN
float g_projCut = 0.04f;     // test switch MPO_INTERP_PROJCUT
const float kMaxTurn = 150.0f;
bool g_oldView = false;      // test switch MPO_INTERP_OLDVIEW: view matrices as before (comparison runs)
bool g_keepClear = false;    // test switch MPO_INTERP_COLOURCLEAR: the replay clears colour as the game does
const float kTurningDeg = 1.0f;
int g_camLogLines = 0;

bool ProjectionCut(const MatRec &cur, const MatRec &prev) {
	bool cut = false;
	for (int i = 0; i <= 5; i += 5) {
		const float a = dec24(prev.words[i]), b = dec24(cur.words[i]);
		const float d = fabsf(b - a), m = fmaxf(fabsf(a), fabsf(b));
		const bool c = ScaleCut(a, b, g_projCut);
		if (g_log && d > 0.005f * m && g_camLogLines++ < 4000)
			glog("interp: projection t %.3f word %d %.4f -> %.4f%s", CoreTiming::GetGlobalTimeUs() / 1000000.0, i, a, b,
				c ? " cut" : "");
		cut = cut || c;
	}
	return cut;
}

// Squared distance used to pair matrices that share a key: translation for 4x3, all words else.
float MatDist2(const MatRec &a, const MatRec &b) {
	const int from = a.n == 12 ? 9 : 0;
	float d2 = 0.0f;
	for (int i = from; i < a.n; i++) {
		const float d = dec24(a.words[i]) - dec24(b.words[i]);
		d2 += d * d;
	}
	return d2;
}

enum PairState : u8 { PAIR_NONE, PAIR_SHAPE, PAIR_JUMP, PAIR_SAME, PAIR_LERP };

// Pairs every matrix of the tick on screen with the same matrix one tick earlier: same key (matrix
// kind or bone index, source pointer); a key used several times (shared source buffer) or whose
// count changed (culling) pairs with the nearest matrix of that key.
void BuildPairs(Snapshot &s, std::vector<u8> *states) {
	std::unordered_map<u32, std::vector<const MatRec *>> prevByKey;
	for (const MatRec &r : s.prevRec.mats)
		prevByKey[r.key].push_back(&r);
	std::unordered_map<u32, int> curCount;
	for (const MatRec &r : s.cur.mats)
		curCount[r.key]++;
	s.pairs.clear();
	s.turning = false;
	bool cut = s.cur.viewSwitch;
	if (cut && g_log && g_camLogLines++ < 4000)
		glog("interp: view switch t %.3f", CoreTiming::GetGlobalTimeUs() / 1000000.0);
	const float mouseTurn = s.cur.mouseTurn;
	for (const MatRec &r : s.cur.mats) {
		u8 st = PAIR_NONE;
		auto it = prevByKey.find(r.key);
		if (it != prevByKey.end()) {
			const std::vector<const MatRec *> &v = it->second;
			const MatRec *p = nullptr;
			if (v.size() == 1 && curCount[r.key] == 1) {
				p = v[0];
			} else {
				float best = 1e30f;
				for (const MatRec *q : v) {
					if (q->n != r.n || q->cmd != r.cmd)
						continue;
					const float d = MatDist2(*q, r);
					if (d < best) {
						best = d;
						p = q;
					}
				}
			}
			CamMotion cm;
			if (!p || p->n != r.n || p->cmd != r.cmd) {
				st = PAIR_SHAPE;
			} else if (memcmp(p->words, r.words, 4 * r.n) == 0) {
				st = PAIR_SAME;
			} else if (!g_oldView && r.cmd == 0x3D && r.n == 12 && CameraMotion(r, *p, &cm)) {
				const bool viewCut = ViewCut(cm, mouseTurn, {g_eyeCut, g_freeTurn, kMaxTurn});
				if (g_log && (cm.turnDeg > 2.0f || cm.eyeStep > 150.0f) && g_camLogLines++ < 4000)
					glog("interp: camera t %.3f turn %.1f mouse %.1f eye %.0f travel %.0f orbit %.0f before %s now %s%s",
						CoreTiming::GetGlobalTimeUs() / 1000000.0, cm.turnDeg, mouseTurn, cm.eyeStep, cm.travel, cm.orbit,
						BigJump(r, *p) ? "jump" : "lerp", viewCut ? "cut" : "lerp", s.cur.viewSwitch ? " switch" : "");
				if (viewCut) {
					st = PAIR_JUMP;
					g_stats.skippedJumps++;
					cut = true;
				} else {
					st = PAIR_LERP;
					s.pairs.push_back({&r, p, true, cm.orbit, cm.turnDeg});
					s.turning = s.turning || cm.turnDeg >= kTurningDeg;
				}
			} else if (BigJump(r, *p)) {
				st = PAIR_JUMP;
				g_stats.skippedJumps++;
			} else {
				st = PAIR_LERP;
				s.pairs.push_back({&r, p});
				if (!g_oldView && r.cmd == 0x3F && r.n == 16 && ProjectionCut(r, *p))
					cut = true;
			}
		}
		if (states)
			states->push_back(st);
	}
	if (cut) {
		s.pairs.clear();
		s.turning = false;
		g_stats.cuts++;
		if (states) {
			for (u8 &st : *states) {
				if (st == PAIR_LERP)
					st = PAIR_JUMP;
			}
		}
	}
	g_stats.pairs += s.pairs.size();
}

int VertexSize(u32 vt) {
	static const u8 tcSize[4] = {0, 2, 4, 8}, tcAlign[4] = {1, 1, 2, 4};
	static const u8 colSize[8] = {0, 0, 0, 0, 2, 2, 2, 4}, colAlign[8] = {1, 1, 1, 1, 2, 2, 2, 4};
	static const u8 vecSize[4] = {0, 3, 6, 12}, vecAlign[4] = {1, 1, 2, 4};
	static const u8 wSize[4] = {0, 1, 2, 4};
	int size = 0, biggest = 1;
	auto add = [&](int sz, int al) {
		if (!sz)
			return;
		size = (size + al - 1) & ~(al - 1);
		size += sz;
		biggest = std::max(biggest, al);
	};
	const int wt = (vt >> 9) & 3;
	if (wt)
		add(wSize[wt] * (((vt >> 14) & 7) + 1), wSize[wt]);
	add(tcSize[vt & 3], tcAlign[vt & 3]);
	add(colSize[(vt >> 2) & 7], colAlign[(vt >> 2) & 7]);
	add(vecSize[(vt >> 5) & 3], vecAlign[(vt >> 5) & 3]);
	add(vecSize[(vt >> 7) & 3], vecAlign[(vt >> 7) & 3]);
	size = (size + biggest - 1) & ~(biggest - 1);
	return size * (((vt >> 18) & 7) + 1);
}

// Walks a list like the GE (BASE, OFFSET, ORIGIN, CALL / RET / JUMP, SIGNAL + END, FINISH + END) and
// collects the vertex and index ranges its primitives read.
void WalkDataRanges(u32 start, std::vector<std::pair<u32, u32>> &out) {
	u32 pc = phys(start), base = 0, offset = 0, vaddr = 0, iaddr = 0, vtype = 0;
	u32 stack[32][2];
	int sp = 0;
	bool finish = false, signal = false;
	for (int ops = 0; ops < 1000000; ops++) {
		if (!Memory::IsValidRange(pc, 4))
			return;
		const u32 w = rd(pc), d = w & 0x00FFFFFF, cmd = w >> 24;
		const u32 rel = ((((base & 0x000F0000) << 8) | d) + offset) & 0x0FFFFFFF;
		switch (cmd) {
		case GE_CMD_BASE: base = d; break;
		case GE_CMD_OFFSETADDR: offset = d << 8; break;
		case GE_CMD_ORIGIN: offset = pc; break;
		case GE_CMD_CALL:
			if (sp >= 32)
				return;
			stack[sp][0] = pc + 4;
			stack[sp][1] = offset;
			sp++;
			pc = rel & ~3u;
			continue;
		case GE_CMD_JUMP:
			pc = rel & ~3u;
			continue;
		case GE_CMD_RET:
			if (!sp)
				return;
			sp--;
			pc = stack[sp][0];
			offset = stack[sp][1];
			continue;
		case GE_CMD_SIGNAL: signal = true; break;
		case GE_CMD_FINISH: finish = true; break;
		case GE_CMD_END:
			if (finish || !signal)
				return;
			signal = false;
			break;
		case GE_CMD_VADDR: vaddr = rel; break;
		case GE_CMD_IADDR: iaddr = rel; break;
		case GE_CMD_VERTEXTYPE: vtype = d; break;
		case GE_CMD_PRIM:
		case GE_CMD_BEZIER:
		case GE_CMD_SPLINE: {
			const u32 count = cmd == GE_CMD_PRIM ? (d & 0xFFFF) : (d & 0xFF) * ((d >> 8) & 0xFF);
			const u32 vs = (u32)VertexSize(vtype);
			const u32 it = (vtype >> 11) & 3;
			if (!count || !vs)
				break;
			if (it) {
				const u32 isz = it == 1 ? 1 : (it == 2 ? 2 : 4);
				if (!Memory::IsValidRange(iaddr, count * isz))
					break;
				const u8 *ip = ptr(iaddr);
				u32 lo = 0xFFFFFFFF, hi = 0;
				for (u32 i = 0; i < count; i++) {
					u32 x;
					if (isz == 1)
						x = ip[i];
					else if (isz == 2)
						x = ip[2 * i] | (ip[2 * i + 1] << 8);
					else
						memcpy(&x, ip + 4 * i, 4);
					lo = std::min(lo, x);
					hi = std::max(hi, x);
				}
				out.push_back({iaddr, count * isz});
				out.push_back({vaddr + lo * vs, (hi - lo + 1) * vs});
				if (cmd == GE_CMD_PRIM)
					iaddr += count * isz;
			} else {
				out.push_back({vaddr, count * vs});
				if (cmd == GE_CMD_PRIM)
					vaddr += count * vs;
			}
			break;
		}
		default:
			break;
		}
		pc += 4;
	}
}

// The CLEARMODE commands of a list that clear the colour of framebuffer fb (VRAM offset), inside the
// replayed bytes only (list buffer and kick list), walked like the GE.
void FindColourClears(const Snapshot &s, std::vector<u32> &out) {
	u32 pc = s.kick, base = 0, offset = 0, fbLo = 0, fbHi = 0;
	u32 stack[32][2];
	int sp = 0;
	bool finish = false, signal = false;
	auto inside = [&](u32 a) {
		return (a >= s.buf && a < s.buf + s.bufBytes.size()) || (a >= s.kick && a < s.kick + s.kickBytes.size());
	};
	for (int ops = 0; ops < 1000000; ops++) {
		if (!Memory::IsValidRange(pc, 4))
			return;
		const u32 w = rd(pc), d = w & 0x00FFFFFF, cmd = w >> 24;
		const u32 rel = ((((base & 0x000F0000) << 8) | d) + offset) & 0x0FFFFFFF;
		switch (cmd) {
		case GE_CMD_BASE: base = d; break;
		case GE_CMD_OFFSETADDR: offset = d << 8; break;
		case GE_CMD_ORIGIN: offset = pc; break;
		case GE_CMD_CALL:
			if (sp >= 32)
				return;
			stack[sp][0] = pc + 4;
			stack[sp][1] = offset;
			sp++;
			pc = rel & ~3u;
			continue;
		case GE_CMD_JUMP:
			pc = rel & ~3u;
			continue;
		case GE_CMD_RET:
			if (!sp)
				return;
			sp--;
			pc = stack[sp][0];
			offset = stack[sp][1];
			continue;
		case GE_CMD_SIGNAL: signal = true; break;
		case GE_CMD_FINISH: finish = true; break;
		case GE_CMD_END:
			if (finish || !signal)
				return;
			signal = false;
			break;
		case GE_CMD_FRAMEBUFPTR: fbLo = d; break;
		case GE_CMD_FRAMEBUFWIDTH: fbHi = (d & 0x00FF0000) << 8; break;
		case GE_CMD_CLEARMODE:
			if ((d & 1) && (d & 0x100) && ((fbHi | fbLo) & 0x001FFFFF) == s.fb && inside(pc))
				out.push_back(pc);
			break;
		default:
			break;
		}
		pc += 4;
	}
}

// While a camera turns, the replay keeps the colour of the picture under it where it draws nothing
// (the tick's own picture: depth, alpha and stencil are still cleared).
void KeepPicture(Snapshot &s) {
	if (!s.clearsScanned) {
		s.clearsScanned = true;
		FindColourClears(s, s.colourClears);
		if (g_log && g_camLogLines++ < 4000)
			glog("interp: colour clears of the shown framebuffer t %.3f: %d", CoreTiming::GetGlobalTimeUs() / 1000000.0,
				(int)s.colourClears.size());
	}
	for (u32 a : s.colourClears)
		wr(a, rd(a) & ~0x100u);
	if (!s.colourClears.empty())
		g_stats.keptPictures++;
}

struct GuestMem {
	bool valid(u32 a) const { return Memory::IsValidRange(a, 4); }
	u32 read(u32 a) const { return rd(a); }
};

CmdWalk WalkCommands(u32 start) {
	return interp_math::WalkCommands(phys(start), GuestMem());
}

// GE finished a list (GPUCommon FINISH): for our kick lists, keep the data its draws read outside
// the list buffer (CPU-built vertices are rewritten by the next ticks before the replays).
void OnListFinished(u32 startpc) {
	if (!Live())
		return;
	u32 fb, minCall, maxCall, len;
	if (!ParseKick(phys(startpc), &fb, &minCall, &maxCall, &len))
		return;
	std::vector<std::pair<u32, u32>> raw;
	WalkDataRanges(startpc, raw);
	const u32 skipLo = minCall, skipHi = minCall + g_bufSize;
	std::sort(raw.begin(), raw.end());
	Capture &c = g_capture;
	c.valid = false;
	c.complete = true;
	c.ranges.clear();
	c.bytes.clear();
	for (const auto &r : raw) {
		u32 a = phys(r.first), e = a + r.second;
		if (r.second == 0 || (a >= skipLo && e <= skipHi))
			continue;
		if (r.second > 0x100000) {
			c.complete = false;
			continue;
		}
		if (!c.ranges.empty()) {
			Range &last = c.ranges.back();
			if (a <= last.addr + last.size + 64) {
				last.size = std::max(last.size, e - last.addr);
				continue;
			}
		}
		c.ranges.push_back({a, r.second, 0});
	}
	u32 total = 0;
	for (Range &r : c.ranges) {
		if (!Memory::IsValidRange(r.addr, r.size)) {
			r.size = 0;
			c.complete = false;
		}
		r.offset = total;
		total += r.size;
	}
	if (total > 0x800000)
		return;
	c.bytes.resize(total);
	for (const Range &r : c.ranges) {
		if (r.size)
			memcpy(c.bytes.data() + r.offset, ptr(r.addr), r.size);
	}
	c.kick = phys(startpc);
	c.tick = g_stats.ticks;
	c.walk = WalkCommands(startpc);
	c.valid = true;
	g_stats.captures++;
	g_stats.captureBytes += total;
}

void SwapData(const Capture &c, bool in) {
	if (in)
		g_liveData.resize(c.bytes.size());
	for (const Range &r : c.ranges) {
		if (!r.size)
			continue;
		if (in) {
			memcpy(g_liveData.data() + r.offset, ptr(r.addr), r.size);
			memcpy(ptr(r.addr), c.bytes.data() + r.offset, r.size);
		} else {
			memcpy(ptr(r.addr), g_liveData.data() + r.offset, r.size);
		}
	}
}

bool SoftwareGpu() {
	return PSP_CoreParameter().gpuCore == GPUCORE_SOFTWARE;
}

void Replay(float alpha, u32 topaddr, int stride, int fmt) {
	Snapshot &s = g_active;
	if (!gpu || !gpu->CanReplayList())
		return;
	if (!s.replayed && SoftwareGpu()) {
		const u32 bpp = fmt == GE_FORMAT_8888 ? 4 : 2;
		const u32 size = (u32)stride * 272 * bpp;
		if (!Memory::IsValidRange(phys(topaddr), size))
			return;
		s.fbAddr = phys(topaddr);
		s.fbOriginal.assign(ptr(s.fbAddr), ptr(s.fbAddr) + size);
	}
	const u32 size = (u32)s.bufBytes.size();
	// File reads run on the IO thread straight into memory: none may land while the replay swaps it.
	__IoWaitForAsync();
	g_live.assign(ptr(s.buf), ptr(s.buf) + size);
	g_liveKick.assign(ptr(s.kick), ptr(s.kick) + s.kickBytes.size());
	memcpy(ptr(s.buf), s.bufBytes.data(), size);
	memcpy(ptr(s.kick), s.kickBytes.data(), s.kickBytes.size());
	if (s.data.valid)
		SwapData(s.data, true);
	// Only the stream the GE ran is replayed: at a stage load the memory a list called or read
	// may already hold other data (the replay would draw garbage or never end).
	const CmdWalk now = WalkCommands(s.kick);
	if (!s.data.valid || !s.data.complete || !now.ended || now.ops != s.data.walk.ops || now.hash != s.data.walk.hash) {
		if (s.data.valid)
			SwapData(s.data, false);
		memcpy(ptr(s.buf), g_live.data(), size);
		memcpy(ptr(s.kick), g_liveKick.data(), g_liveKick.size());
		g_stats.unsafe++;
		return;
	}

	if (alpha < 1.0f) {
		for (const Pair &pr : s.pairs) {
			const MatRec &r = *pr.cur, &p = *pr.prev;
			if (pr.camera) {
				float m[12];
				LerpCamera(pr, alpha, m);
				for (int i = 0; i < 12; i++)
					wr(r.dataAddr + 4 * i, enc24(r.cmd, m[i]));
				continue;
			}
			for (int i = 0; i < r.n; i++) {
				const float a = dec24(p.words[i]), b = dec24(r.words[i]);
				wr(r.dataAddr + 4 * i, enc24(r.cmd, a + (b - a) * alpha));
			}
		}
		g_stats.matched += s.pairs.size();
		if (s.turning && !g_keepClear)
			KeepPicture(s);
	}
	const bool ok = gpu->ReplayList(s.kick);
	if (s.data.valid)
		SwapData(s.data, false);
	memcpy(ptr(s.buf), g_live.data(), size);
	memcpy(ptr(s.kick), g_liveKick.data(), g_liveKick.size());
	s.replayed = true;
	if (ok)
		g_stats.replays++;
	else
		g_stats.replayFails++;
}

// The tick on screen is over (or its last vblank): put back the original image.
void EndPeriod() {
	Snapshot &s = g_active;
	if (!s.valid || !s.replayed)
		return;
	if (SoftwareGpu()) {
		if (!s.fbOriginal.empty())
			memcpy(ptr(s.fbAddr), s.fbOriginal.data(), s.fbOriginal.size());
	} else {
		Replay(1.0f, s.fbAddr, 512, GE_FORMAT_565);
	}
	s.replayed = false;
}

void DumpActive() {
	FILE *f = fopen(g_dumpPath, "a");
	if (!f)
		return;
	Snapshot &s = g_active;
	std::vector<u8> states;
	BuildPairs(s, &states);
	fprintf(f, "period t=%.4f fb=%06x buf=%08x kick=%08x cur=%zu prev=%zu pairs=%zu data=%zu ranges %zu bytes\n",
		CoreTiming::GetGlobalTimeUs() / 1e6, s.fb, s.buf, s.kick, s.cur.mats.size(), s.prevRec.mats.size(),
		s.pairs.size(), s.data.ranges.size(), s.data.bytes.size());
	static const char *names[] = {"none", "shape", "jump", "same", "lerp"};
	for (size_t k = 0; k < s.cur.mats.size(); k++) {
		const MatRec &r = s.cur.mats[k];
		const MatRec *p = nullptr;
		for (const Pair &pr : s.pairs) {
			if (pr.cur == &r)
				p = pr.prev;
		}
		fprintf(f, "%02x %08x %3u %2u %08x %s cur", r.cmd, r.key, r.ord, r.n, r.dataAddr, names[states[k]]);
		for (int i = 0; i < r.n; i++)
			fprintf(f, " %.4g", dec24(r.words[i]));
		if (p) {
			fprintf(f, " prev");
			for (int i = 0; i < p->n; i++)
				fprintf(f, " %.4g", dec24(p->words[i]));
		}
		fprintf(f, "\n");
	}
	for (const Range &r : s.data.ranges)
		fprintf(f, "data %08x %u\n", r.addr, r.size);
	fclose(f);
}

bool g_frameReady = true;

void OnVblank(u32 topaddr, int stride, int fmt) {
	g_vblanks++;
	g_frameReady = settings().fps != 30 || (g_vblanks & 1) == 0;
	if (!Live()) {
		// Back to the native rate: put the original image back and forget the periods.
		EndPeriod();
		g_active = Snapshot();
		g_lastShown = 0xFFFFFFFF;
		g_inPeriod = 0;
		return;
	}
	const u32 shown = topaddr & 0x001FFFFF;
	if (shown != g_lastShown) {
		EndPeriod();
		if (g_inPeriod > 0)
			g_lastPeriodLen = g_inPeriod;
		g_inPeriod = 0;
		g_lastShown = shown;
		g_active.valid = false;
		Snapshot *match = nullptr;
		for (Snapshot &p : g_pending) {
			if (p.valid && p.fb == shown)
				match = &p;   // the newer one wins
		}
		if (match) {
			g_active = std::move(*match);
			*match = Snapshot();
			g_active.valid = true;
			g_active.replayed = false;
			g_stats.periods++;
			if (g_dumpPath && g_dumped < 3 && CoreTiming::GetGlobalTimeUs() >= g_dumpAt * 1e6) {
				DumpActive();
				g_dumped++;
			} else {
				BuildPairs(g_active, nullptr);
			}
		}
	}
	const int j = g_inPeriod++;
	if (g_log && (g_vblanks % 600) == 0) {
		glog("interp: ticks %llu mats %llu snapshots %llu periods %llu pairs %llu jumps %llu cuts %llu kept %llu unsafe %llu replays %llu fails %llu lerped %llu captures %llu (%llu KB) period %d",
			(unsigned long long)g_stats.ticks, (unsigned long long)g_stats.mats, (unsigned long long)g_stats.snapshots,
			(unsigned long long)g_stats.periods, (unsigned long long)g_stats.pairs, (unsigned long long)g_stats.skippedJumps,
			(unsigned long long)g_stats.cuts, (unsigned long long)g_stats.keptPictures, (unsigned long long)g_stats.unsafe,
			(unsigned long long)g_stats.replays, (unsigned long long)g_stats.replayFails, (unsigned long long)g_stats.matched,
			(unsigned long long)g_stats.captures, (unsigned long long)(g_stats.captureBytes / 1024), g_lastPeriodLen);
	}
	if (!g_active.valid)
		return;
	const int period = g_lastPeriodLen;
	if (period < 2 || period > 6)
		return;
	if (j >= period - 1) {
		EndPeriod();
		return;
	}
	if (!g_frameReady)
		return;
	Replay((float)(j + 1) / (float)period, topaddr, stride, fmt);
}

}  // namespace

void on_frame_sync() {
	if (!g_enabled)
		return;
	if (!Live()) {
		// Native rate: no capture; start from empty history when the rate goes up again.
		g_hist.clear();
		g_cur = TickRec();
		g_ord.clear();
		g_pending[0] = Snapshot();
		g_pending[1] = Snapshot();
		g_capture = Capture();
		return;
	}
	g_stats.ticks++;
	{
		// Mouse turn of the last four ticks, first person switch of the last two.
		static float turns[4];
		static bool fp[3];
		turns[g_stats.ticks & 3] = camera::tick_turn_deg();
		g_cur.mouseTurn = turns[0] + turns[1] + turns[2] + turns[3];
		fp[2] = fp[1];
		fp[1] = fp[0];
		fp[0] = camera::tick_first_person();
		g_cur.viewSwitch = fp[0] != fp[1] || fp[1] != fp[2];
	}
	g_hist.push_back(std::move(g_cur));
	if (g_hist.size() > 4)
		g_hist.erase(g_hist.begin());
	g_cur = TickRec();
	g_ord.clear();

	// The list the GE drew at the start of this tick (built during the previous tick).
	const u32 kick = gpu ? gpu->LastEnqueuedList() : 0;
	u32 fb = 0, minCall = 0, maxCall = 0, kickLen = 0;
	if (!kick || !ParseKick(kick, &fb, &minCall, &maxCall, &kickLen))
		return;
	// The two list buffers alternate per tick; their distance is the buffer size (0xC0000 on MPO+ US).
	static u32 otherBuf = 0;
	if (otherBuf && otherBuf != minCall) {
		const u32 gap = otherBuf > minCall ? otherBuf - minCall : minCall - otherBuf;
		if (gap >= 0x10000 && gap <= 0x200000)
			g_bufSize = gap;
	}
	otherBuf = minCall;
	const u32 bufSize = g_bufSize;
	const u32 hi = minCall + bufSize;
	if (maxCall >= hi || !Memory::IsValidRange(minCall, bufSize))
		return;
	int ci = -1;
	const TickRec *cur = FindRecIn(minCall, hi, &ci);
	if (!cur || ci <= 0)
		return;
	const TickRec &prev = g_hist[ci - 1];
	if (prev.mats.empty())
		return;
	Snapshot s;
	s.kick = phys(kick);
	s.kickBytes.assign(ptr(s.kick), ptr(s.kick) + kickLen);
	s.buf = minCall;
	s.bufBytes.assign(ptr(minCall), ptr(minCall) + bufSize);
	s.fb = fb;
	s.cur = *cur;
	s.prevRec = prev;
	// The GE ran this kick list during the tick that just ended.
	if (g_capture.valid && g_capture.kick == s.kick && g_capture.tick + 1 == g_stats.ticks) {
		s.data = std::move(g_capture);
		g_capture = Capture();
	}
	s.valid = true;
	g_pending[0] = std::move(g_pending[1]);
	g_pending[1] = std::move(s);
	g_stats.snapshots++;
}

bool frame_ready() {
	return g_frameReady;
}

void init() {
	if (settings().fps <= 20 && !settings().liveFps)
		return;
	g_enabled = true;
	g_log = mpo_test_env("MPO_INTERP_LOG") != nullptr;
	g_dumpPath = mpo_test_env("MPO_INTERP_DUMP");
	if (const char *at = mpo_test_env("MPO_INTERP_DUMP_AT"))
		g_dumpAt = atof(at);
	if (const char *e = mpo_test_env("MPO_INTERP_EYECUT"))
		g_eyeCut = (float)atof(e);
	if (const char *e = mpo_test_env("MPO_INTERP_PROJCUT"))
		g_projCut = (float)atof(e);
	if (const char *e = mpo_test_env("MPO_INTERP_FREETURN"))
		g_freeTurn = (float)atof(e);
	if (const char *e = mpo_test_env("MPO_INTERP_TURNLERP"))
		g_turnLerp = (float)atof(e);
	g_oldView = mpo_test_env("MPO_INTERP_OLDVIEW") != nullptr;
	g_keepClear = mpo_test_env("MPO_INTERP_COLOURCLEAR") != nullptr;
	hook("GupSetMatrix", GupSetMatrixHook);
	hook("GuBoneMatrix", GuBoneMatrixHook);
	__DisplaySetVblankHook(OnVblank);
	g_mpoListFinishedHook = OnListFinished;
}

}  // namespace interp
}  // namespace mpo
