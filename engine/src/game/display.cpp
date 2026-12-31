// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: HUD scale. Which 2D draws are HUD elements and toward which corner they scale,
// the main view for the field of view, and the game's object
// culling following the view (5.8: guest bytes of revived objects are put back after drawing).
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <unordered_map>
#include <vector>

#include "mpo_game_internal.h"
#include "mpo_testenv.h"

#include "Core/CoreTiming.h"
#include "Core/MemMap.h"
#include "GPU/Common/MpoDisplay.h"

namespace mpo {
namespace display {
namespace {

using rc::u32;
using rc::u64;

// culling region a little wider than the picture
constexpr float kCullMargin = 0.97f;

bool Ok(u32 a, u32 n) { return Memory::IsValidRange(phys(a), n); }
u32 Rd(u32 a) { u32 v = 0; if (Ok(a, 4)) memcpy(&v, Memory::GetPointerUnchecked(phys(a)), 4); return v; }

// FIXED: screen-space UI that is not scaled (layouts, bands, fades): the field of view leaves it.
enum Origin : uint8_t { NONE, TOP_LEFT, TOP_RIGHT, BOTTOM_LEFT, BOTTOM_RIGHT, CENTRE, PER_DRAW, FIXED };

// Layout files (fingerprint of the first 0x200 bytes, tools/display/la2find.py) and their corner.
struct LayoutKey { u32 hash; Origin origin; };
const LayoutKey kLayouts[] = {
	{0x61ba8fb1, TOP_RIGHT}, {0x54148179, TOP_RIGHT},      // lay_radar (MPO+, MPO)
	{0x09b1c734, BOTTOM_LEFT}, {0x98461fd5, BOTTOM_LEFT},  // lay_life_stmn (US / JP, EU)
	{0xd721cf67, BOTTOM_RIGHT},                            // lay_wpnwin
	{0x1d59ac93, BOTTOM_LEFT},                             // lay_itemwin
	{0x5e36b671, TOP_LEFT},                                // lay_alt_timer_v
	{0x2088c798, CENTRE}, {0xe1b6b1db, CENTRE},            // lay_fulton2 (MPO+), lay_fulton (MPO)
};

// Code signatures (masked call site, as in the phase 1 logger).
struct SigKey { u32 sig; Origin origin; };
const SigKey kRegisterSigs[] = {
	{0xd506a72d, PER_DRAW},
	{0x00170905, FIXED}, {0xd73f1681, FIXED},                // dialogue and objective band
	{0xe2e131ca, FIXED}, {0x7fb63dca, FIXED}, {0x406278f2, FIXED},  // fades   // shared text object: unit name, weapon name
};
const SigKey kDrawSigs[] = {
	{0x343462be, TOP_RIGHT}, {0x7bde1d7e, TOP_RIGHT},     // Surround Indicator circles
	{0x0bba7cc3, TOP_RIGHT}, {0xc7f6e723, TOP_RIGHT},     // Surround Indicator enemy marks
};

std::unordered_map<u32, Origin> g_objects;    // 2D object -> origin
std::unordered_map<u32, Origin> g_drawSites;  // return address -> origin (cache)
// test switch MPO_HUD_SCALE_AT="t:scale,...": live changes at emulated times (seconds)
struct Change { double t; float scale; };
Change g_changes[16];
int g_numChanges = 0, g_nextChange = 0;
// test switch MPO_HUD_COUNT=1: draw calls, and calls past the early return, per period of one scale
bool g_count = false;
unsigned long long g_calls = 0, g_passed = 0;
float g_periodScale = 1.0f;
double g_periodStart = 0.0;
Origin g_layout = NONE;
int g_layoutDepth = 0;
Origin g_current = NONE;
int g_interpDepth = 0;

u32 MaskWord(u32 w) {
	const u32 op = w >> 26, rs = (w >> 21) & 31;
	if (op == 2 || op == 3)
		return op << 26;
	if (op == 0x0F)
		return w & 0xFFFF0000;
	const bool mem = (op >= 0x20 && op <= 0x26) || (op >= 0x28 && op <= 0x2B) || op == 0x2E || op == 0x30 ||
		op == 0x31 || op == 0x32 || op == 0x35 || op == 0x36 || op == 0x38 || op == 0x39 || op == 0x3A ||
		op == 0x3D || op == 0x3E;
	if ((op == 0x09 || op == 0x0D || mem) && rs != 29)
		return w & 0xFFFF0000;
	return w;
}

u32 Fnv(u32 h, u32 w) {
	for (int i = 0; i < 4; i++) {
		h ^= (w >> (8 * i)) & 0xFF;
		h *= 16777619u;
	}
	return h;
}

u32 CallSig(u32 ra) {
	u32 h = 2166136261u;
	for (u32 a = ra - 32; a < ra + 16; a += 4)
		h = Fnv(h, MaskWord(Rd(a)));
	return h;
}

Origin FromSig(const SigKey *t, size_t n, u32 sig) {
	for (size_t i = 0; i < n; i++) {
		if (t[i].sig == sig)
			return t[i].origin;
	}
	return NONE;
}

int VertexLayout(u32 vt, int *posOff, int *posSize) {
	const int tc = vt & 3, col = (vt >> 2) & 7, nrm = (vt >> 5) & 3, pos = (vt >> 7) & 3;
	const int wt = (vt >> 9) & 3, nw = ((vt >> 14) & 7) + 1, morph = ((vt >> 18) & 7) + 1;
	static const int sz[4] = {0, 1, 2, 4};
	int size = 0, maxal = 1;
	auto add = [&](int csz, int n) {
		size = (size + csz - 1) / csz * csz;
		const int at = size;
		size += csz * n;
		if (csz > maxal)
			maxal = csz;
		return at;
	};
	if (wt) add(sz[wt], nw);
	if (tc) add(sz[tc], 2);
	if (col) add(col == 7 ? 4 : 2, 1);
	if (nrm) add(sz[nrm], 3);
	const int ps = pos == 0 ? 1 : sz[pos];
	*posOff = add(ps, 3);
	*posSize = ps;
	size = (size + maxal - 1) / maxal * maxal;
	return size * morph;
}

// Vertex range and screen box of a through-mode draw (guest memory read only).
bool Measure(u32 vt, int count, u32 inds, u32 verts, u32 *bytes, float b[4]) {
	if (count <= 0 || count > 8192)
		return false;
	int po, ps;
	const int vs = VertexLayout(vt, &po, &ps);
	const int idx = (vt >> 11) & 3;
	const int isz = idx == 1 ? 1 : (idx == 2 ? 2 : 4);
	u32 nv = (u32)count;
	if (idx) {
		if (!inds || !Ok(inds, count * isz))
			return false;
		nv = 0;
		for (int i = 0; i < count; i++) {
			const uint8_t *p = Memory::GetPointerUnchecked(phys(inds + i * isz));
			const u32 k = isz == 1 ? p[0] : (isz == 2 ? (u32)(p[0] | (p[1] << 8)) : Rd(inds + i * 4));
			if (k + 1 > nv)
				nv = k + 1;
		}
	}
	if (!Ok(verts, nv * vs))
		return false;
	*bytes = nv * vs;
	b[0] = b[1] = 1e9f;
	b[2] = b[3] = -1e9f;
	for (u32 k = 0; k < nv; k++) {
		const uint8_t *p = Memory::GetPointerUnchecked(phys(verts + k * vs + po));
		float x, y;
		if (ps == 4) {
			memcpy(&x, p, 4);
			memcpy(&y, p + 4, 4);
		} else if (ps == 2) {
			int16_t sx, sy;
			memcpy(&sx, p, 2);
			memcpy(&sy, p + 2, 2);
			x = sx;
			y = sy;
		} else {
			x = (int8_t)p[0];
			y = (int8_t)p[1];
		}
		b[0] = fminf(b[0], x);
		b[1] = fminf(b[1], y);
		b[2] = fmaxf(b[2], x);
		b[3] = fmaxf(b[3], y);
	}
	return true;
}

MpoDisplay::Place PlaceOf(Origin o, const float b[4]) {
	MpoDisplay::Place p{0.0f, 0.0f, false, false};
	if (o == FIXED) {
		p.fixed = true;
		return p;
	}
	// a full-screen draw (dimming, fade) is never scaled, whatever element it belongs to
	if (o == NONE || (b[2] - b[0] >= 479.0f && b[3] - b[1] >= 271.0f))
		return p;
	if (o == PER_DRAW) {
		const float cx = (b[0] + b[2]) * 0.5f, cy = (b[1] + b[3]) * 0.5f;
		o = cx < 240.0f ? (cy < 136.0f ? TOP_LEFT : BOTTOM_LEFT) : (cy < 136.0f ? TOP_RIGHT : BOTTOM_RIGHT);
	}
	p.hud = true;
	p.ox = (o == TOP_RIGHT || o == BOTTOM_RIGHT) ? 480.0f : (o == CENTRE ? 240.0f : 0.0f);
	p.oy = (o == BOTTOM_LEFT || o == BOTTOM_RIGHT) ? 272.0f : (o == CENTRE ? 136.0f : 0.0f);
	return p;
}

void OnDraw(rc::Ctx *c, u32 vt, int count, u32 inds, u32 verts) {
	if (g_count)
		g_calls++;
	if (!MpoDisplay::Active())
		return;
	if (g_count)
		g_passed++;
	if (!(vt & 0x800000))
		return;
	u32 bytes;
	float b[4];
	if (!Measure(vt, count, inds, verts, &bytes, b))
		return;
	Origin o = g_current;
	if (!g_interpDepth) {
		const u32 ra = c->r[31];
		auto it = g_drawSites.find(ra);
		if (it == g_drawSites.end())
			it = g_drawSites.emplace(ra, FromSig(kDrawSigs, sizeof(kDrawSigs) / sizeof(kDrawSigs[0]), CallSig(ra))).first;
		o = it->second;
	}
	// every through-mode draw is tagged, so a stale tag on reused list memory is always replaced
	MpoDisplay::Tag(phys(verts), bytes, PlaceOf(o, b));
}

// sceGuDrawArray(prim a0, vtype a1, count a2, indices a3, vertices t0)
void DrawArrayHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	OnDraw(c, c->r[5], (int)c->r[6], c->r[7], c->r[8]);
	original(c, fb);
}

// sceGuDrawArrayN(prim a0, vtype a1, count a2, n a3, indices t0, vertices t1)
void DrawArrayNHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	OnDraw(c, c->r[5], (int)(c->r[6] * c->r[7]), c->r[8], c->r[9]);
	original(c, fb);
}

// Layout create (owner a0, layout data a1, ...): the layout file decides the corner.
void LayoutHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const u32 data = c->r[5];
	u32 h = 2166136261u;
	for (u32 a = data; a < data + 0x200 && Ok(a, 4); a += 4)
		h = Fnv(h, Rd(a));
	// every layout is screen-space UI: a known one scales toward its corner, the others stay fixed
	Origin o = FIXED;
	for (const LayoutKey &k : kLayouts) {
		if (k.hash == h)
			o = k.origin;
	}
	const Origin saved = g_layout;
	g_layout = o;
	g_layoutDepth++;
	original(c, fb);
	g_layoutDepth--;
	g_layout = saved;
}

// 2D object register (object a0, group a1).
void RegisterHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const u32 obj = c->r[4], ra = c->r[31];
	original(c, fb);
	Origin o = g_layoutDepth ? g_layout : FromSig(kRegisterSigs, sizeof(kRegisterSigs) / sizeof(kRegisterSigs[0]), CallSig(ra));
	if (o != NONE)
		g_objects[obj] = o;
	else
		g_objects.erase(obj);
}

void UnregisterHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	g_objects.erase(c->r[4]);
	original(c, fb);
}

// 2D packet interpreter (object a0, packet list a1): its draws belong to the object.
void InterpHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	if (!MpoDisplay::Active()) {
		original(c, fb);
		return;
	}
	auto it = g_objects.find(c->r[4]);
	const Origin saved = g_current;
	g_current = it == g_objects.end() ? NONE : it->second;
	g_interpDepth++;
	original(c, fb);
	g_interpDepth--;
	g_current = saved;
}

// main screen (the address DG_SetCamera loads first), found once
u32 g_mainScreen = 0;

// The game's visibility culling follows the picture shown, and game logic still sees the stock
// result. The objects pass of the main screen calls the cull test once per
// object (box at obj + 0xC0, a2 = 0) and once per part of a partly visible object (box at the part,
// code stored at box - 8, a2 = its depth). The test runs twice: with the clip x row (and y with the
// field of view) of VFPU matrices 7 and 6 scaled to the picture shown, then on the stock state, which
// it leaves as the stock game does. Only when the stock result is "outside" (2) and the wider one is
// not, the caller gets the wider result: the object or part is drawn. After the main screen's DG
// render, every byte those revived objects and parts got is put back to its stock value: game logic
// (stage code reads obj + 0x6E bit 1 to remove unseen actors) never sees the wider culling.
struct Revived {
	u32 addr;
	u32 bytes;
	size_t at;   // offset in g_saved
};
std::vector<Revived> g_revived;   // objects: header and parts
std::vector<Revived> g_extra;     // their parts' work buffers
std::vector<uint8_t> g_saved;
std::vector<u32> g_revivedParts;   // part code addresses (stock value 2)
bool g_inPass = false;
u64 g_reviveCount[2] = {0, 0};

// an object (its code goes back to "outside") or, with extra, its parts' work buffer
void Store(u32 addr, u32 bytes, bool extra) {
	if (!bytes || !Ok(addr, bytes))
		return;
	const size_t at = g_saved.size();
	g_saved.resize(at + bytes);
	memcpy(&g_saved[at], Memory::GetPointerUnchecked(phys(addr)), bytes);
	(extra ? g_extra : g_revived).push_back({addr, bytes, at});
}

void Save(u32 addr, u32 bytes) {
	Store(addr, bytes, false);
}

void SaveExtra(u32 addr, u32 bytes) {
	Store(addr, bytes, true);
}

void PutBack() {
	const uint16_t two = 2;
	// parts of objects the stock culling keeps: "outside"
	for (u32 a : g_revivedParts) {
		if (Ok(a, 2))
			memcpy(Memory::GetPointerWriteUnchecked(phys(a)), &two, 2);
	}
	// revived objects: last saved first, so the first copy of an object revived twice wins
	for (auto it = g_extra.rbegin(); it != g_extra.rend(); ++it)
		memcpy(Memory::GetPointerWriteUnchecked(phys(it->addr)), &g_saved[it->at], it->bytes);
	for (auto it = g_revived.rbegin(); it != g_revived.rend(); ++it)
		memcpy(Memory::GetPointerWriteUnchecked(phys(it->addr)), &g_saved[it->at], it->bytes);
	// and their code, which the stock pass sets to "outside"
	for (const Revived &r : g_revived)
		memcpy(Memory::GetPointerWriteUnchecked(phys(r.addr + 0x6E)), &two, 2);
	g_revivedParts.clear();
	g_revived.clear();
	g_extra.clear();
	g_saved.clear();
}

// DG objects pass (screen in a0): the main screen's tests are widened
void ObjectsPassHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const bool wide = MpoDisplay::AppliedSqueeze() != 1.0f || MpoDisplay::AppliedZoom() != 1.0f;
	if (!wide || !g_mainScreen || c->r[4] != g_mainScreen) {
		original(c, fb);
		return;
	}
	g_inPass = true;
	original(c, fb);
	g_inPass = false;
}

// DG render (screen in a0): after the main screen's drawing, the revived bytes go back
void RenderHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	const u32 scr = c->r[4];
	original(c, fb);
	if (scr == g_mainScreen && (!g_revived.empty() || !g_revivedParts.empty()))
		PutBack();
}

// Cull test (box a0, a1, depth a2 or 0): result in v0, 2 = outside
void CullTestHook(rc::Ctx *c, u32 fb, rc::GuestFn original) {
	if (!g_inPass) {
		original(c, fb);
		return;
	}
	const float zoom = MpoDisplay::AppliedZoom();
	const float kx = MpoDisplay::AppliedSqueeze() * zoom * kCullMargin, ky = zoom * kCullMargin;
	const rc::Ctx entry = *c;
	const u32 box = c->r[4], depth = c->r[6];
	u32 depthIn = 0;
	if (depth && Ok(depth, 4))
		depthIn = Rd(depth);
	// v[m * 16 + column * 4 + row]: rows 0 and 1 of matrices 7 and 6 are the clip x and y rows
	for (int m = 6; m <= 7; m++) {
		for (int col = 0; col < 4; col++) {
			c->v[m * 16 + col * 4] *= kx;
			c->v[m * 16 + col * 4 + 1] *= ky;
		}
	}
	original(c, fb);
	const u32 wideResult = c->r[2];
	if (depth && Ok(depth, 4))
		memcpy(Memory::GetPointerWriteUnchecked(phys(depth)), &depthIn, 4);
	*c = entry;
	original(c, fb);
	if (c->r[2] != 2 || wideResult == 2)
		return;
	c->r[2] = wideResult;
	if (depth) {
		g_revivedParts.push_back(box - 8);
		g_reviveCount[1]++;
		return;
	}
	// a whole object: its header and parts (lh obj + 0x68 parts of 0xC0 bytes from obj + 0x100), and
	// the work buffer of its parts (obj + 0xAC, 0x40 bytes per part of its model obj + 0xA4)
	const u32 obj = box - 0xC0;
	if (!Ok(obj, 0x100))
		return;
	const int16_t parts = (int16_t)(Rd(obj + 0x68) & 0xFFFF);
	Save(obj, 0x100 + (parts > 0 && parts <= 128 ? (u32)parts * 0xC0 : 0));
	const u32 work = Rd(obj + 0xAC), model = Rd(obj + 0xA4);
	if (work && model && Ok(model + 4, 4)) {
		const u32 n = Rd(model + 4);
		if (n > 0 && n <= 128)
			SaveExtra(work, n * 0x40);
	}
	g_reviveCount[0]++;
}

// DG_SetCamera (src/game/mpo_patterns.h): its first instructions load the main screen
const char *const kSetCameraPattern = "?? ?? 02 3c d0 ff bd 27 ?? ?? 42 24 10 00 b0 af 21 80 80 00 14 00 bf af";

void Add(const char *name, const char *pattern, rc::HookFn fn) {
	rc::HookDef d;
	d.name = name;
	d.module = "mgp_main";
	d.pattern = pattern;
	d.offset = 0;
	d.fn = fn;
	rc::add_hook(d);
}

}  // namespace

// End of a logic tick (FrameSync): the setting takes effect here.
void on_tick() {
	if (g_nextChange < g_numChanges && CoreTiming::GetGlobalTimeUs() / 1e6 >= g_changes[g_nextChange].t)
		MpoDisplay::SetHudScale(g_changes[g_nextChange++].scale);
	MpoDisplay::NewTick();
	if (MpoDisplay::Active()) {
		u32 &mainScreen = g_mainScreen;
		if (!mainScreen) {
			const u32 f = rc::find_pattern(0x08804000, 0x08A00000, kSetCameraPattern);
			if (f && (Rd(f) >> 16) == 0x3C02 && (Rd(f + 8) >> 16) == 0x2442)
				mainScreen = (Rd(f) << 16) + (u32)(int32_t)(int16_t)(Rd(f + 8) & 0xFFFF);
		}
		if (mainScreen && Ok(mainScreen + 0x1B0, 0x1C)) {
			// focal is a float, the viewport width and height are integers
			float focal;
			const u32 v = Rd(mainScreen + 0x1C8);
			memcpy(&focal, &v, 4);
			const float w = (float)(int32_t)Rd(mainScreen + 0x1B0), h = (float)(int32_t)Rd(mainScreen + 0x1B4);
			if (focal > 0.0f && w > 0.0f && h > 0.0f)
				MpoDisplay::NoteMainView(focal, focal * w / h);
		}
	}
	// nothing revived stays past the drawing (a render that did not end)
	if (!g_revived.empty() || !g_revivedParts.empty())
		PutBack();
	if (g_count && (g_reviveCount[0] || g_reviveCount[1])) {
		glog("display: culling: %llu objects and %llu parts drawn beyond the stock view", (unsigned long long)g_reviveCount[0],
			(unsigned long long)g_reviveCount[1]);
		g_reviveCount[0] = g_reviveCount[1] = 0;
	}
	if (g_count && MpoDisplay::AppliedScale() != g_periodScale) {
		const double now = CoreTiming::GetGlobalTimeUs() / 1e6;
		glog("display: HUD %.0f%% from %.2f s to %.2f s: %llu draw calls, %llu past the early return",
			g_periodScale * 100.0f, g_periodStart, now, g_calls, g_passed);
		g_periodScale = MpoDisplay::AppliedScale();
		g_periodStart = now;
		g_calls = g_passed = 0;
	}
}

// Patterns: tools/display/dispre.py pattern (one match on each of the six discs).
void init() {
	const char *n = mpo_test_env("MPO_HUD_COUNT");
	g_count = n && *n == '1';
	const char *w = mpo_test_env("MPO_WIDE_ASPECT");
	if (w && *w)
		MpoDisplay::SetWideAspect((float)atof(w));
	const char *wc = mpo_test_env("MPO_WIDE_CAP");
	if (wc && *wc)
		MpoDisplay::SetWideCap((float)atof(wc));
	const char *fv = mpo_test_env("MPO_FOV_HOST");
	if (fv && *fv)
		MpoDisplay::SetFov((float)atof(fv));
	const char *s = mpo_test_env("MPO_HUD_SCALE");
	if (s && *s)
		MpoDisplay::SetHudScale((float)atof(s));
	for (const char *p = mpo_test_env("MPO_HUD_SCALE_AT"); p && *p && g_numChanges < 16;) {
		char *end;
		const double t = strtod(p, &end);
		if (*end != ':')
			break;
		g_changes[g_numChanges++] = {t, (float)strtod(end + 1, &end)};
		p = *end == ',' ? end + 1 : end;
	}
	Add("display_layout", "d0 ff bd 27 20 00 be af 21 f0 20 01 1c 00 b7 af 21 b8 00 01 18 00 b6 af 21 b0 e0 00 14 00 b5 af 21 a8 c0 00 10 00 b4 af 21 a0 a0 00 0c 00 b3 af 21 98 80 00 08 00 b2 af 21 90 60 01 04 00 b1 af", LayoutHook);
	Add("display_register", "f0 ff bd 27 00 00 b0 af 21 80 80 00 ?? ?? 02 24 04 00 bf af 0f 00 00 12 21 20 a0 00 ?? ?? 02 96 ?? ?? 05 a6 ?? ?? ?? ?? ?? ?? 02 a6 ?? ?? 04 86 21 28 00 02", RegisterHook);
	Add("display_unregister", "f0 ff bd 27 04 00 bf af 00 00 b0 af 21 80 80 00 ?? ?? ?? ?? ?? ?? 84 94 ?? ?? 04 86 21 28 00 02 80 18 04 00 21 18 64 00 c0 18 03 00 21 10 43 00 ?? ?? 42 24", UnregisterHook);
	Add("display_interp", "f0 ff bd 27 00 00 b0 af 21 80 a0 00 08 00 bf af 18 00 c0 10 04 00 b1 af ?? ?? 02 3c 0e 00 00 12 ?? ?? 40 ac ?? ?? 02 3c ?? ?? 51 24 00 00 02 92 21 20 00 02", InterpHook);
	Add("display_drawarray", "07 00 8c 30 00 1e ea 7c 00 1e 0b 7d 00 1c 0c 00 ?? ?? 0d 3c 25 10 66 00 f0 ff bd 27 ?? ?? 18 3c 00 7c 0a 00 00 74 0b 00 ?? ?? 03 3c 00 00 bf af 25 50 ed 01 25 58 cd 01 ?? ?? 09 8f 08 00 a0 10", DrawArrayHook);
	Add("display_objects_pass", "f0 ff bd 27 08 00 bf af 04 00 b1 af 21 88 80 00 00 00 b0 af ?? ?? 90 8c ?? ?? ?? ?? ?? ?? 05 26 ?? ?? 05 26 21 20 20 02 ?? ?? ?? ?? ?? ?? 10 26", ObjectsPassHook);
	Add("display_cull_test", "00 00 88 d8 ?? ?? 89 d8 6c 00 06 d0 ?? ?? 08 24 21 48 00 00 21 38 00 00 01 00 e2 30 56 00 40 10 00 00 00 00 0a 09 00 d0 0b bc 8a f1 ff 0f 00 dd 87 8b 0b 6c 6c 6b 6c 60 ff 0f 0f dd 82 8b 0b 6c", CullTestHook);
	Add("display_render", "e0 ff bd 27 14 00 bf af ?? ?? 03 3c ?? ?? 02 3c 0c 00 b3 af ?? ?? 42 24 ?? ?? 45 24 08 00 b2 af ?? ?? 13 3c 21 90 00 00 04 00 b1 af 21 88 80 00 21 20 40 00 00 00 b0 af 10 00 b4 af", RenderHook);
	Add("display_drawarrayn", "f0 ff bd 27 ?? ?? 03 3c 00 00 bf af 21 58 80 00 08 00 a0 10 ?? ?? 6a 8c ?? ?? 44 8d 04 fe 05 7c ?? ?? 0c 3c 25 18 ac 00 ?? ?? 82 24 00 00 83 ac ?? ?? 42 ad 0d 00 00 11 00 1e 03 7d ?? ?? 58 8d", DrawArrayNHook);
}

}  // namespace display
}  // namespace mpo
