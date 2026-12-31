// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: camera math and display list walk of the frame interpolation (interp.cpp), without the
// emulator, so that tools/timing/interptest can check them alone.
#pragma once

#include <cmath>
#include <cstdint>

namespace mpo {
namespace interp_math {

struct Quat {
	float w, x, y, z;
};

// m: 3x3 rotation, rows.
inline Quat QuatOf(const float *m) {
	Quat q;
	const float tr = m[0] + m[4] + m[8];
	if (tr > 0.0f) {
		const float s = sqrtf(tr + 1.0f) * 2.0f;
		q = {0.25f * s, (m[7] - m[5]) / s, (m[2] - m[6]) / s, (m[3] - m[1]) / s};
	} else if (m[0] > m[4] && m[0] > m[8]) {
		const float s = sqrtf(1.0f + m[0] - m[4] - m[8]) * 2.0f;
		q = {(m[7] - m[5]) / s, 0.25f * s, (m[1] + m[3]) / s, (m[2] + m[6]) / s};
	} else if (m[4] > m[8]) {
		const float s = sqrtf(1.0f + m[4] - m[0] - m[8]) * 2.0f;
		q = {(m[2] - m[6]) / s, (m[1] + m[3]) / s, 0.25f * s, (m[5] + m[7]) / s};
	} else {
		const float s = sqrtf(1.0f + m[8] - m[0] - m[4]) * 2.0f;
		q = {(m[3] - m[1]) / s, (m[2] + m[6]) / s, (m[5] + m[7]) / s, 0.25f * s};
	}
	return q;
}

inline void RotOf(const Quat &q, float *m) {
	m[0] = 1.0f - 2.0f * (q.y * q.y + q.z * q.z);
	m[1] = 2.0f * (q.x * q.y - q.w * q.z);
	m[2] = 2.0f * (q.x * q.z + q.w * q.y);
	m[3] = 2.0f * (q.x * q.y + q.w * q.z);
	m[4] = 1.0f - 2.0f * (q.x * q.x + q.z * q.z);
	m[5] = 2.0f * (q.y * q.z - q.w * q.x);
	m[6] = 2.0f * (q.x * q.z - q.w * q.y);
	m[7] = 2.0f * (q.y * q.z + q.w * q.x);
	m[8] = 1.0f - 2.0f * (q.x * q.x + q.y * q.y);
}

inline Quat Slerp(const Quat &a, Quat b, float t) {
	float dot = a.w * b.w + a.x * b.x + a.y * b.y + a.z * b.z;
	if (dot < 0.0f) {
		b = {-b.w, -b.x, -b.y, -b.z};
		dot = -dot;
	}
	float ka = 1.0f - t, kb = t;
	if (dot < 0.9995f) {
		const float th = acosf(dot), sn = sinf(th);
		ka = sinf((1.0f - t) * th) / sn;
		kb = sinf(t * th) / sn;
	}
	Quat q = {ka * a.w + kb * b.w, ka * a.x + kb * b.x, ka * a.y + kb * b.y, ka * a.z + kb * b.z};
	const float l = sqrtf(q.w * q.w + q.x * q.x + q.y * q.y + q.z * q.z);
	return {q.w / l, q.x / l, q.y / l, q.z / l};
}

// Angle between two rotations, degrees.
inline float TurnDeg(const Quat &a, const Quat &b) {
	const float dot = fabsf(a.w * b.w + a.x * b.x + a.y * b.y + a.z * b.z);
	return 2.0f * acosf(fminf(dot, 1.0f)) * 57.29578f;
}

// Camera of a view matrix (m: 3x3 rows, then the translation): p' = p * R + t, so
// eye_k = -dot(t, row k of R); the camera's z axis is the third column of R.
struct Cam {
	float r[9];
	float e[3];
	bool rotation;   // R is a rotation (unit rows, right-handed)
};

inline Cam CamOf(const float *m) {
	Cam c;
	for (int i = 0; i < 9; i++)
		c.r[i] = m[i];
	for (int k = 0; k < 3; k++) {
		c.e[k] = 0.0f;
		for (int j = 0; j < 3; j++)
			c.e[k] -= m[9 + j] * c.r[3 * k + j];
	}
	const float *a = c.r, *b = c.r + 3, *d = c.r + 6;
	const float det = a[0] * (b[1] * d[2] - b[2] * d[1]) - a[1] * (b[0] * d[2] - b[2] * d[0]) +
		a[2] * (b[0] * d[1] - b[1] * d[0]);
	c.rotation = fabsf(det - 1.0f) < 0.02f;
	for (int k = 0; k < 3; k++) {
		const float l = c.r[3 * k] * c.r[3 * k] + c.r[3 * k + 1] * c.r[3 * k + 1] + c.r[3 * k + 2] * c.r[3 * k + 2];
		c.rotation = c.rotation && fabsf(l - 1.0f) < 0.02f;
	}
	return c;
}

// What a camera did between two ticks. A camera that turns around the point it looks at moves its
// eye by distance * (change of its z axis), whatever the speed; what is left of the eye's step
// after that fit is the camera's own travel.
struct CamMotion {
	float turnDeg = 0.0f;
	float eyeStep = 0.0f;
	float travel = 0.0f;
	float orbit = 0.0f;   // fitted distance to the looked-at point
};

const float kMaxOrbit = 20000.0f;

inline bool CameraMotion(const float *cur, const float *prev, CamMotion *out) {
	const Cam a = CamOf(prev), b = CamOf(cur);
	if (!a.rotation || !b.rotation)
		return false;
	out->turnDeg = TurnDeg(QuatOf(a.r), QuatOf(b.r));
	float de[3], dz[3], ee = 0.0f, zz = 0.0f, ez = 0.0f;
	for (int k = 0; k < 3; k++) {
		de[k] = b.e[k] - a.e[k];
		dz[k] = b.r[3 * k + 2] - a.r[3 * k + 2];
		ee += de[k] * de[k];
		zz += dz[k] * dz[k];
		ez += de[k] * dz[k];
	}
	out->orbit = zz > 1e-9f ? fmaxf(-kMaxOrbit, fminf(kMaxOrbit, ez / zz)) : 0.0f;
	float travel2 = 0.0f;
	for (int k = 0; k < 3; k++) {
		const float r = de[k] - out->orbit * dz[k];
		travel2 += r * r;
	}
	out->eyeStep = sqrtf(ee);
	out->travel = sqrtf(travel2);
	return true;
}

// The view a fraction alpha of the way from prev to cur: the turn at constant speed over its last
// turnLerp degrees only (no view lags cur by more), the looked-at point on a straight line, the eye
// at its distance from that point.
inline void LerpView(const float *prev, const float *cur, float orbit, float turnDeg, float turnLerp, float alpha,
	float *out) {
	const Cam a = CamOf(prev), b = CamOf(cur);
	float r[9];
	const float back = (1.0f - alpha) * fminf(1.0f, turnLerp / fmaxf(turnDeg, 0.001f));
	RotOf(Slerp(QuatOf(a.r), QuatOf(b.r), 1.0f - back), r);
	float e[3];
	for (int k = 0; k < 3; k++) {
		const float ca = a.e[k] - orbit * a.r[3 * k + 2], cb = b.e[k] - orbit * b.r[3 * k + 2];
		e[k] = ca + (cb - ca) * alpha + orbit * r[3 * k + 2];
	}
	for (int i = 0; i < 9; i++)
		out[i] = r[i];
	for (int j = 0; j < 3; j++)
		out[9 + j] = -(e[0] * r[j] + e[1] * r[3 + j] + e[2] * r[6 + j]);
}

// A camera cut (nothing interpolated in that period): the eye travels more than eyeCut units, or the
// view turns freeTurn degrees more than the mouse asked, or more than maxTurn degrees.
struct CutLimits {
	float eyeCut;
	float freeTurn;
	float maxTurn;
};

inline bool ViewCut(const CamMotion &m, float mouseTurn, const CutLimits &l) {
	return m.travel > l.eyeCut || m.turnDeg > mouseTurn + l.freeTurn || m.turnDeg > l.maxTurn;
}

// A projection scale that changes by more than the share limit (field of view switch).
inline bool ScaleCut(float a, float b, float limit) {
	return fabsf(b - a) > limit * fmaxf(fabsf(a), fabsf(b));
}

// Command stream of a display list as the GE runs it: CALL / RET / JUMP, BASE / OFFSET / ORIGIN, END
// after FINISH ends it, SIGNAL + END with a jump, call or return behaviour; BJUMP falls through
// (its target lies ahead in the same list, so both paths are walked). Every word met is hashed with
// its address. mem: valid(addr) and read(addr) of 32-bit words.
struct CmdWalk {
	uint64_t hash = 1469598103934665603ull;
	uint32_t ops = 0;
	bool ended = false;
};

const uint32_t kMaxWalkOps = 2000000;

template <class Mem>
CmdWalk WalkCommands(uint32_t start, const Mem &mem) {
	enum : uint32_t { JUMP = 0x08, CALL = 0x0A, RET = 0x0B, END = 0x0C, SIGNAL = 0x0E, FINISH = 0x0F, BASE = 0x10,
		OFFSETADDR = 0x13, ORIGIN = 0x14 };
	enum : uint32_t { S_JUMP = 0x10, S_CALL = 0x11, S_RET = 0x12, S_RJUMP = 0x13, S_RCALL = 0x14, S_OJUMP = 0x15,
		S_OCALL = 0x16 };
	CmdWalk r;
	uint32_t pc = start, base = 0, offset = 0, prev = 0;
	uint32_t stack[32][2];
	int sp = 0;
	auto h = [&](uint32_t v) {
		for (int i = 0; i < 4; i++) {
			r.hash ^= (v >> (8 * i)) & 0xFF;
			r.hash *= 1099511628211ull;
		}
	};
	for (; r.ops < kMaxWalkOps; r.ops++) {
		if (!mem.valid(pc))
			return r;
		const uint32_t w = mem.read(pc), d = w & 0x00FFFFFF, cmd = w >> 24;
		h(pc);
		h(w);
		const uint32_t rel = ((((base & 0x000F0000) << 8) | d) + offset) & 0x0FFFFFFF;
		uint32_t next = pc + 4;
		switch (cmd) {
		case BASE: base = d; break;
		case OFFSETADDR: offset = d << 8; break;
		case ORIGIN: offset = pc; break;
		case CALL:
			if (sp >= 32)
				return r;
			stack[sp][0] = pc + 4;
			stack[sp][1] = offset;
			sp++;
			next = rel & ~3u;
			break;
		case JUMP:
			next = rel & ~3u;
			break;
		case RET:
			if (!sp)
				return r;
			sp--;
			next = stack[sp][0];
			offset = stack[sp][1];
			break;
		case END:
			if ((prev >> 24) == FINISH) {
				r.ended = true;
				r.ops++;
				return r;
			}
			if ((prev >> 24) == SIGNAL) {
				const uint32_t beh = (prev >> 16) & 0xFF;
				uint32_t t = (((prev & 0xFFFF) << 16) | (w & 0xFFFF)) & 0xFFFFFFFC;
				if (beh == S_RJUMP || beh == S_RCALL)
					t += pc - 4;
				else if (beh == S_OJUMP || beh == S_OCALL)
					t = (t + offset) & 0x0FFFFFFF;
				if (beh == S_JUMP || beh == S_RJUMP || beh == S_OJUMP) {
					next = t;
				} else if (beh == S_CALL || beh == S_RCALL || beh == S_OCALL) {
					if (sp >= 32)
						return r;
					stack[sp][0] = pc + 4;
					stack[sp][1] = offset;
					sp++;
					next = t;
				} else if (beh == S_RET) {
					if (!sp)
						return r;
					sp--;
					next = stack[sp][0];
					offset = stack[sp][1];
				}
			}
			break;
		default:
			break;
		}
		prev = w;
		pc = next;
	}
	return r;
}

}  // namespace interp_math
}  // namespace mpo
