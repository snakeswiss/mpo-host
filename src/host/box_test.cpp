// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: the game's test "is this box in the picture" in C++ (--box-test=own; the project's notes). The game asks it for every object
// of the level at every tick, with 72 matrix by vector products of the vector unit, which the program interprets: a third of an
// instance's time. The stage code reads the answer (it removes actors nobody sees), so the test stays and only its execution changes.
//
// Same bits as before, not about the same: the products are the vector unit's own (integers, its truncation and rounding, as
// PPSSPP's vfpu_dot computes them), and the registers, flags, cycles and the word written to memory are those the game's
// function leaves. What it cannot give exactly goes to the game's function: infinities and NaN, prefixes set at the entry, a time slice
// that ends inside, other code at that place. --box-test=compare runs both every time and counts every difference.
#include "box_test.h"

#include <cstring>

#if defined(_MSC_VER) && !defined(__clang__)
#include <intrin.h>
#endif

// Set when a function is entered by falling into it; the generated functions clear it at their entry (src/gen, recomp_runtime.cpp).
namespace rcgen_rt {
inline bool g_fall = false;
}

namespace mpohost {
namespace {

using rc::u32;
using rc::u64;

inline int Clz(u32 v) {
#if defined(_MSC_VER) && !defined(__clang__)
	unsigned long i;
	_BitScanReverse(&i, v);
	return 31 ^ (int)i;
#else
	return __builtin_clz(v);
#endif
}

inline float AsFloat(u32 v) { float f; memcpy(&f, &v, 4); return f; }
inline u32 AsBits(float f) { u32 v; memcpy(&v, &f, 4); return v; }

// One term of a dot product: the 24 x 24 bit product with 2 extra bits and a sticky one, its exponent (0 = the term is 0), its sign.
struct Term {
	u32 p, e, minus;
};

inline Term Mul(u32 x, u32 y) {
	const u32 ex = (x >> 23) & 0xFF, ey = (y >> 23) & 0xFF;
	Term t{0, 0, (u32)((int32_t)(x ^ y) >> 31)};
	if (ex && ey) {
		const u64 v = (u64)((x & 0x007FFFFF) | 0x00800000) * ((y & 0x007FFFFF) | 0x00800000);
		t.p = (u32)(v >> 21) | ((v & ((1 << 21) - 1)) != 0);
		t.e = ex + ey;
	}
	return t;
}

inline int32_t Aligned(const Term &t, u32 top) {
	const u32 d = top - t.e, v = t.p >> (d < 31 ? d : 31);
	return (int32_t)((v ^ t.minus) - t.minus);
}

// The sum of four terms as the vector unit gives it: aligned to the largest exponent by truncation, added exactly, the extra bits
// dropped, rounded to nearest even, results under the normal numbers 0, over them infinite.
inline u32 Sum(const Term &a, const Term &b, const Term &c, const Term &d) {
	const u32 ab = a.e > b.e ? a.e : b.e, cd = c.e > d.e ? c.e : d.e, top = ab > cd ? ab : cd;
	const int32_t val = Aligned(a, top) + Aligned(b, top) + Aligned(c, top) + Aligned(d, top);
	const u32 sign = (u32)val & 0x80000000u;
	const u32 m = (val < 0 ? 0u - (u32)val : (u32)val) >> 2;
	if (!m)
		return sign;
	const int lz = 32 + Clz(m);
	const u64 full = (u64)m << (lz - 1);
	const u64 q = (full + ((1ULL << 38) - 1) + ((full >> 39) & 1)) >> 39;
	const int64_t t = ((int64_t)((int)top - 88 - lz) << 23) + (int64_t)q;
	return sign | (t < 0x00800000 ? 0u : t >= 0x7F800000 ? 0x7F800000u : (u32)t);
}

// vadd.s, a plain addition for this program
inline u32 Add(u32 s, u32 t) { return AsBits(AsFloat(s) + AsFloat(t)); }

inline bool Special(u32 v) { return (v & 0x7F800000) == 0x7F800000; }

constexpr u32 kCc = 3;                           // vfpuCtrl: the condition bits
constexpr u32 kCorner = 2 * 16 + 2 * 4, kOut = 2 * 16 + 3 * 4, kSum = 3 * 16 + 3;      // C220, C230, S303 in Ctx::v
constexpr int kMost = 700;                       // more cycles than any way through the function takes

// The eight corners of the box through one matrix. any / all: the planes (left, below, in front, twice: the two condition words the
// function reads are the same one for this program) that at least one / every corner lies outside of.
struct Seen {
	u32 any, all, last;
};

Seen Corners(rc::Ctx *c, u32 matrix) {
	const u32 *m = c->vi + matrix * 16, *lo = c->vi + 32, *hi = c->vi + 36;
	Term x[2][4], y[2][4], z[2][4], w[4];
	for (int r = 0; r < 4; r++) {
		x[0][r] = Mul(m[r], lo[0]);
		x[1][r] = Mul(m[r], hi[0]);
		y[0][r] = Mul(m[4 + r], lo[1]);
		y[1][r] = Mul(m[4 + r], hi[1]);
		z[0][r] = Mul(m[8 + r], lo[2]);
		z[1][r] = Mul(m[8 + r], hi[2]);
		w[r] = Mul(m[12 + r], 0x3F800000);
	}
	Seen s{0, 0x3F, 0};
	u32 sum = 0, out[4] = {};
	bool less[4] = {};
	for (int i = 0; i < 8; i++) {
		const Term *tx = x[i & 1], *ty = y[(i >> 1) & 1], *tz = z[i >> 2];
		for (int r = 0; r < 4; r++)
			out[r] = Sum(tx[r], ty[r], tz[r], w[r]);
		sum = Add(out[3], sum);
		const float edge = AsFloat(out[3] | 0x80000000);
		for (int r = 0; r < 4; r++)
			less[r] = AsFloat(out[r]) < edge;
		const u32 code = (u32)less[0] | (u32)less[1] << 1 | (u32)less[2] << 2;
		s.last = code | code << 3;
		s.any |= s.last;
		s.all &= s.last;
	}
	memcpy(c->vi + kOut, out, sizeof(out));
	c->vi[kSum] = sum;
	const u32 four = (s.last & 7) | (u32)less[3] << 3;
	c->vfpuCtrl[kCc] = (c->vfpuCtrl[kCc] & ~0x3Fu) | four | (four != 0) << 4 | (four == 15) << 5;
	return s;
}

inline bool User(u32 a) { return a >= 0x08800000 && a < 0x0A000000 - 0x20 && !(a & 3); }

}  // namespace

bool BoxTestOwn(rc::Ctx *c, u32 fb, BoxTestWrite *write) {
	u32 *const r = c->r;
	const u32 box = r[4], depth = r[6];
	write->addr = 0;
	if (c->downcount < kMost || c->vfpuCtrl[0] != 0xE4 || c->vfpuCtrl[1] != 0xE4 || c->vfpuCtrl[2] || (box & 15) || !User(box) ||
	    (depth && !User(depth)))
		return false;
	u32 in[8];
	memcpy(in, rc::host(box), sizeof(in));
	u32 bad = 0;
	for (int i = 0; i < 8; i++)
		bad |= (u32)Special(in[i]);
	for (int i = 6 * 16; i < 8 * 16; i++)
		bad |= (u32)Special(c->vi[i]);
	const u32 factorHigh = rc::imm16(fb + 0x78) << 16;
	u32 was = 0, factor = 0;
	if (depth) {
		was = rc::rd32(depth);
		factor = rc::rd32(factorHigh + (u32)(int32_t)(int16_t)rc::imm16(fb + 0x80));
		bad |= (u32)Special(was) | (u32)Special(factor);
	}
	if (bad)
		return false;

	memcpy(c->vi + 32, in, sizeof(in));             // C200, C210
	c->vi[kCorner] = in[4];                         // the last corner stays in C220
	c->vi[kCorner + 1] = in[5];
	c->vi[kCorner + 2] = in[6];
	int cycles = 9 + 290 + 2;
	Seen s = Corners(c, 7);
	r[4] = 0;
	r[7] = 8;
	r[8] = s.all;
	r[9] = s.any;
	if (depth) {
		cycles += 7;
		c->vi[kSum] = was;
		r[2] = factorHigh;
		c->fi[0] = was;
		c->fi[1] = factor;
		c->f[0] = c->f[0] * c->f[1];
		write->addr = depth;
		write->value = c->fi[0];
	}
	cycles += 2;
	r[2] = r[8] & 0x3F;
	if (r[5]) {
		cycles += 2;
		r[3] = 2;
		if (!r[2]) {
			cycles += 4;
			r[3] = r[9] << 2 | 1;
			r[2] = r[9] & 0x3F;
			if (!r[2]) {
				cycles += 2;
				r[3] = 0;
			}
		}
	} else {
		cycles += 2;
		r[3] = 2;
		if (!r[2]) {
			cycles += 4;
			r[3] = r[9] << 2 | 1;
			r[2] = r[9] & 0x24;
			if (!r[2]) {
				cycles += 4 + 282 + 3;
				s = Corners(c, 6);
				r[7] = 8;
				r[9] = s.any;
				r[2] = r[9] << 8;
				r[3] = r[2] | 1;
				if (!r[9]) {
					cycles += 1;
					r[3] = 0;
				}
			}
		}
	}
	cycles += 2;
	r[2] = r[3];
	rcgen_rt::g_fall = false;
	c->downcount -= cycles;
	c->pc = r[31] & ~3u;
	return true;
}

// The function's 108 words, without the addresses in them (a constant's at +0x78 and +0x80, the jumps' targets counted from the function's start):
// the same on the six discs.
bool BoxTestSameCode(u32 fb) {
	u32 h = 2166136261u;
	for (u32 o = 0; o < 0x1B0; o += 4) {
		u32 w = rc::rd32(fb + o);
		if (o == 0x78 || o == 0x80)
			w >>= 16;
		else if (w >> 26 == 2)
			w = (w << 2) - (fb & 0x0FFFFFFF);
		for (int k = 0; k < 4; k++)
			h = (h ^ ((w >> (8 * k)) & 0xFF)) * 16777619u;
	}
	return h == 0xF692D027u;
}

}  // namespace mpohost
