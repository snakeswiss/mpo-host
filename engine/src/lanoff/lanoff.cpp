// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine: no LAN modes (GAME SHARING, FREE VS, ADHOC, soldier TRADE).
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "Core/CoreTiming.h"
#include "Core/ELF/ParamSFO.h"
#include "Core/MIPS/MIPS.h"
#include "Core/System.h"

#include "mpo_testenv.h"
#include "recomp_hooks.h"

#include "lanoff.h"
#include "lanoff_patterns.h"
#include "gpsoff_patterns.h"

namespace lanoff {

namespace {

using rc::Ctx;
using rc::GuestFn;
using rc::u32;

const u32 kMainBase = 0x08804000;
const u32 kMainScanEnd = 0x08A00000;

// strcode24 the briefing scripts store in the online mode variable for the ad hoc entries.
const u32 kModeAdhoc = 0x332a27;

// Title menu (six discs): rows 3 and 4 are FREE VS and GAME SHARING.
const u32 kTitleRows = 7;
const u32 kTitleCursor = 0x14, kTitleCount = 0x18;
const u32 kRowsLabel7 = 0xf9f705, kRowsLabel5 = 0xf9f703;  // layout labels: 7 rows, 5 rows
const u32 kCursorLabel0 = 0xf65fa9;                        // cursor label of row 0, rows follow

// Soldier command list: 6 items of 0x18 bytes, TRADE and TRADE (SLEEP MODE) are the last two.
const u32 kCmdItems = 6, kCmdItemSize = 0x18, kCmdKept = 4;
// MATCH label functions: the 5th instruction picks the text by item id (t1) or by row (a3).
const u32 kLabelById = 0x00094880, kLabelByRow = 0x00073880;  // sll t1,t1,2 / sll a3,a3,2
const u32 kLabelPatternSize = 0x140;
const u32 kCmdWork = 0x40, kCmdTradeProc = 0x3c;

// Stages that open the soldier command list, and whether it gets 4 rows there. Only the briefing
// script registers the trade proc; in the other stages the game already shows both TRADE
// entries in its disabled state, and they stay so until the stage has its own proof.
struct CommandStage {
	const char *stage;
	bool fourRows;
};
const CommandStage kCommandStages[] = {
	{"briefing", true},
	{"minibriefing", true},
	{"ntmenu2", true},
	{"cyberval2", true},
	{"trade", true},
	{"apscan", false},
	{"addscvr", false},
	{"gpstest", false},
};

bool g_active = true;
bool g_discResolved = false;
std::string g_disc;
bool g_plus = false;
u32 g_matchHeader = 0;        // label id of the MATCH list header on this disc
u32 g_lanItems = 0;           // bit per MATCH item id that starts an ad hoc mode
u32 g_recruitHeader = 0;      // label id of the RECRUIT list header on a disc with GPS SCAN
u32 g_gpsItems = 0;           // bit per RECRUIT item id that opens GPS SCAN (removed on PC)
u32 g_titleStateOff = 0;      // title state variable, offset in the GCL region 0 block
u32 g_stageReqVar = 0, g_stageNameOff = 0;
bool g_stageResolved = false;

// MATCH list being built: handle of the list and its row count once the LAN items are out.
struct Pending {
	bool valid = false;
	u32 lo = 0, hi = 0, rows = 0;
} g_pending;

// RECRUIT list of this briefing page with GPS SCAN left out: its handle and the removed ids, for
// the row the page restores (MPO+ JP sets the cursor to the id of the item confirmed last).
struct Compacted {
	bool valid = false;
	u32 lo = 0, hi = 0, removed = 0;
} g_recruit;

// MATCH header label id, ad hoc item ids and title state variable (stage scripts, six discs).
void ResolveDisc() {
	if (g_discResolved)
		return;
	g_discResolved = true;
	g_disc = g_paramSFO.GetDiscID();
	g_plus = g_disc == "ULUS10290" || g_disc == "ULES01003" || g_disc == "ULJM05261";
	const bool mpo = g_disc == "ULUS10202" || g_disc == "ULES00645" || g_disc == "ULJM05193";
	g_matchHeader = g_plus ? 73 : g_disc == "ULES00645" ? 61 : mpo ? 59 : 0;
	g_lanItems = g_plus ? 0x9 : mpo ? 0x1 : 0;
	// GPS SCAN: item 1 of RECRUIT on the three MPO discs and MPO+ JP
	// (MPO+ US / EU have no GPS SCAN; MPO EU leaves it out by itself under a condition of its own).
	g_recruitHeader = g_disc == "ULJM05261" ? 64 : g_disc == "ULES00645" ? 57 : mpo ? 55 : 0;
	g_gpsItems = g_recruitHeader ? 0x2 : 0;
	g_titleStateOff = g_plus ? 0x3e4 : g_disc == "ULES00645" ? 0x178 : mpo ? 0x120 : 0;
}

#ifdef MPO_PRODUCT
// Product builds write no line of this module, on the console or in a log: the texts are not
// compiled in.
#define LanLog(...) ((void)0)
#define LogOnce(k, text) ((void)0)
#else
FILE *g_logFile = nullptr;   // test switch MPO_LANOFF_LOG
bool g_logged[8];

void LanLog(const char *fmt, ...) {
	char buf[256];
	va_list args;
	va_start(args, fmt);
	vsnprintf(buf, sizeof(buf), fmt, args);
	va_end(args);
	const double t = CoreTiming::GetGlobalTimeUs() / 1e6;
	fprintf(stderr, "lanoff: [%.2f] %s\n", t, buf);
	if (g_logFile) {
		fprintf(g_logFile, "[%.2f] %s\n", t, buf);
		fflush(g_logFile);
	}
}

void LogOnce(int k, const char *text) {
	if (!g_logged[k]) {
		g_logged[k] = true;
		LanLog("%s", text);
	}
}
#endif

bool GuestRange(u32 a, u32 n) {
	return a >= 0x08000000u && a + n <= 0x0A000000u && a + n >= a;
}

const char *PatternOf(const char *name) {
	for (const Pattern &p : kPatterns) {
		if (!strcmp(p.name, name))
			return p.pattern;
	}
	for (const Pattern &p : kGpsPatterns) {
		if (!strcmp(p.name, name))
			return p.pattern;
	}
	return nullptr;
}

std::string CurrentStage() {
	if (!g_stageResolved) {
		g_stageResolved = true;
		const char *pat = PatternOf("StageReq");
		const u32 a = pat ? rc::find_pattern(kMainBase, kMainScanEnd, pat) : 0;
		if (a) {
			g_stageReqVar = ((rc::rd32(a) & 0xFFFFu) << 16) + (u32)(int32_t)(int16_t)(rc::rd32(a + 4) & 0xFFFFu);
			g_stageNameOff = rc::rd32(a + 20) & 0xFFFF;
		}
	}
	const u32 req = GuestRange(g_stageReqVar, 4) ? rc::rd32(g_stageReqVar) : 0;
	std::string s;
	for (u32 i = 0; i < 16 && GuestRange(req + g_stageNameOff + i, 1); i++) {
		const char ch = (char)rc::rd8(req + g_stageNameOff + i);
		if (!ch)
			break;
		s += ch;
	}
	return s;
}

// Registers and emulated time around game calls made from a hook: the calls leave no trace in
// the registers and, when no timing slice ended meanwhile, none in emulated time.
struct Saved {
	u32 r[32], fi[32], vi[128], vfpuCtrl[16];
	u32 lo, hi, fcr31, fpcond, pc;
	int downcount;
	u64 ticks;
	explicit Saved(const Ctx *c) {
		memcpy(r, c->r, sizeof(r));
		memcpy(fi, c->fi, sizeof(fi));
		memcpy(vi, c->vi, sizeof(vi));
		memcpy(vfpuCtrl, c->vfpuCtrl, sizeof(vfpuCtrl));
		lo = c->lo;
		hi = c->hi;
		fcr31 = c->fcr31;
		fpcond = c->fpcond;
		pc = c->pc;
		downcount = c->downcount;
		ticks = CoreTiming::GetTicks(currentMIPS);
	}
	void Restore(Ctx *c) const {
		const u64 spent = CoreTiming::GetTicks(currentMIPS) - ticks;
		const bool sameSlice = (u64)(int64_t)(downcount - c->downcount) == spent;
		memcpy(c->r, r, sizeof(r));
		memcpy(c->fi, fi, sizeof(fi));
		memcpy(c->vi, vi, sizeof(vi));
		memcpy(c->vfpuCtrl, vfpuCtrl, sizeof(vfpuCtrl));
		c->lo = lo;
		c->hi = hi;
		c->fcr31 = fcr31;
		c->fpcond = fpcond;
		c->pc = pc;
		if (sameSlice)
			c->downcount = downcount;
		rc::fpu_sync(c);
	}
};

// A game function called from a hook on the game thread (everything below sp is free there).
void CallGuest(Ctx *c, u32 fb, const Saved &saved, u32 fn, u32 a0, u32 a1 = 0, u32 a2 = 0, u32 a3 = 0) {
	memcpy(c->r, saved.r, sizeof(saved.r));
	c->r[4] = a0;
	c->r[5] = a1;
	c->r[6] = a2;
	c->r[7] = a3;
	c->r[29] -= 0x40;
	c->r[31] = fb;
	rc::call(c, fn, fb);
}

// ---- title menu ----

// Argument of a call in the menu setup, read from its instructions: the menu object, one of its
// fields, or a constant.
struct Arg {
	enum Kind { Unknown, Obj, Field, Const } kind = Unknown;
	u32 v = 0;
	u32 Value(u32 obj) const {
		return kind == Field ? rc::rd32(obj + v) : kind == Obj ? obj : v;
	}
};

struct Call {
	u32 target = 0;
	Arg a[4];
};

struct TitleSites {
	u32 fn = 0;          // setup function these were read from
	bool ok = false;
	u32 textFn = 0;      // text(layout, field, table, index)
	u32 labelFn = 0;     // play(layout, label)
	Arg layout;
	Arg field[kTitleRows];
	Arg table[kTitleRows];
} g_title;

void StepInsn(u32 w, Arg reg[32]) {
	const u32 op = w >> 26, rs = (w >> 21) & 31, rt = (w >> 16) & 31, rd = (w >> 11) & 31;
	const u32 imm = w & 0xFFFF;
	const u32 simm = (u32)(int32_t)(int16_t)imm;
	if (op == 0) {
		const u32 fnc = w & 0x3F;
		if (fnc == 0x08 || fnc == 0x09)  // jr, jalr
			return;
		Arg out;
		if ((fnc == 0x21 || fnc == 0x25) && rt == 0) {  // move rd, rs
			if (rs == 0) {
				out.kind = Arg::Const;
				out.v = 0;
			} else {
				out = reg[rs];
			}
		}
		if (rd)
			reg[rd] = out;
		return;
	}
	Arg out;
	switch (op) {
	case 0x23:  // lw
		if (reg[rs].kind == Arg::Obj) {
			out.kind = Arg::Field;
			out.v = simm;
		}
		break;
	case 0x0F:  // lui
		out.kind = Arg::Const;
		out.v = imm << 16;
		break;
	case 0x0D:  // ori
		if (rs == 0 || reg[rs].kind == Arg::Const) {
			out.kind = Arg::Const;
			out.v = (rs ? reg[rs].v : 0) | imm;
		}
		break;
	case 0x09:  // addiu
		if (rs == 0 || reg[rs].kind == Arg::Const) {
			out.kind = Arg::Const;
			out.v = (rs ? reg[rs].v : 0) + simm;
		}
		break;
	case 0x08: case 0x0A: case 0x0B: case 0x0C: case 0x0E:  // other immediates
	case 0x20: case 0x21: case 0x24: case 0x25:              // other loads
	case 0x1F:                                               // ext, ins
		break;
	default:  // branches, stores, the rest: no integer register written
		return;
	}
	if (rt)
		reg[rt] = out;
}

// Reads the calls of the title menu setup (straight-line code on the six discs).
void ResolveTitle(u32 fn) {
	TitleSites &t = g_title;
	if (t.fn == fn)
		return;
	t = TitleSites();
	t.fn = fn;
	Arg reg[32];
	reg[4].kind = Arg::Obj;
	std::vector<Call> calls;
	bool ended = false;
	for (u32 pc = fn; pc < fn + 0x200 && GuestRange(pc, 8); pc += 4) {
		const u32 w = rc::rd32(pc);
		if (w == 0x03E00008) {  // jr ra
			ended = true;
			break;
		}
		if ((w >> 26) == 3) {  // jal: delay slot first
			StepInsn(rc::rd32(pc + 4), reg);
			Call call;
			call.target = rc::jtarget(pc);
			for (int i = 0; i < 4; i++)
				call.a[i] = reg[4 + i];
			calls.push_back(call);
			for (int r = 1; r < 16; r++)
				reg[r] = Arg();
			reg[24] = reg[25] = Arg();
			pc += 4;
			continue;
		}
		StepInsn(w, reg);
	}
	if (!ended)
		return;
	// Row texts: the 7 last calls of one function with index 0 .. 6; then the row count label.
	u32 rows = 0;
	for (size_t i = 0; i < calls.size(); i++) {
		const Call &k = calls[i];
		if (k.a[1].kind == Arg::Const && k.a[1].v == kRowsLabel7 && k.a[0].kind == Arg::Field) {
			t.labelFn = k.target;
			if (rows != kTitleRows || t.layout.kind != Arg::Field || t.layout.v != k.a[0].v)
				return;
			t.ok = true;
			return;
		}
		const bool row = k.a[0].kind == Arg::Field && k.a[1].kind == Arg::Field && k.a[3].kind == Arg::Const &&
			(k.a[2].kind == Arg::Field || k.a[2].kind == Arg::Const);
		if (row && k.a[3].v == rows && (rows == 0 || (k.target == t.textFn && k.a[0].v == t.layout.v))) {
			t.textFn = k.target;
			t.layout = k.a[0];
			t.field[rows] = k.a[1];
			t.table[rows] = k.a[2];
			rows++;
		} else if (row && k.a[3].v == 0) {
			// a new run starts here (the header texts use indices 0 and 1 of another table)
			t.textFn = k.target;
			t.layout = k.a[0];
			t.field[0] = k.a[1];
			t.table[0] = k.a[2];
			rows = 1;
		} else {
			rows = 0;
		}
	}
}

// Cursor label table of the title module: 7 labels, one per row. Rows 5 and 6 are shown on rows
// 3 and 4; entries 3 and 4 are only played while the cursor passes over them (down: row 3,
// up: row 2).
void PatchCursorLabels(u32 near) {
	static const char *kHead = "a9 5f f6 00 aa 5f f6 00 ab 5f f6 00 ac 5f f6 00";
	u32 from = 0;
	for (int tries = 0; tries < 8; tries++) {
		const u32 end = near + 0x40000 < 0x0A000000u ? near + 0x40000 : 0x0A000000u;
		const u32 a = rc::find_pattern(near, end, kHead, from);
		if (!a || !GuestRange(a - 4, 40))
			return;
		from = a + 4;
		const bool orig = rc::rd32(a + 16) == kCursorLabel0 + 4 && rc::rd32(a + 20) == kCursorLabel0 + 5 &&
			rc::rd32(a + 24) == kCursorLabel0 + 6;
		const bool done = rc::rd32(a + 16) == kCursorLabel0 + 2 && rc::rd32(a + 20) == kCursorLabel0 + 3 &&
			rc::rd32(a + 24) == kCursorLabel0 + 4;
		// not a part of a longer run (the 9-row tables of the list component)
		if (rc::rd32(a - 4) == kCursorLabel0 - 1 || rc::rd32(a + 28) == kCursorLabel0 + 7)
			continue;
		if (done)
			return;
		if (!orig)
			continue;
		rc::wr32(a + 16, kCursorLabel0 + 2);
		rc::wr32(a + 20, kCursorLabel0 + 3);
		rc::wr32(a + 24, kCursorLabel0 + 4);
		return;
	}
}

bool RemovedTitleRow(u32 cursor) {
	return cursor == 3 || cursor == 4;
}

void TitleSetupHook(Ctx *c, u32 fb, GuestFn original) {
	const u32 obj = c->r[4];
	if (!g_active || !GuestRange(obj, 0x400)) {
		original(c, fb);
		return;
	}
	ResolveTitle(fb);
	// A remembered cursor on a removed row: the game's own rule for a cursor out of range.
	if (RemovedTitleRow(rc::rd32(obj + kTitleCursor)))
		rc::wr32(obj + kTitleCursor, 0);
	original(c, fb);
	const TitleSites &t = g_title;
	if (!t.ok) {
		LogOnce(0, "title menu setup not understood: rows kept, LAN loads refused");
		return;
	}
	PatchCursorLabels(fb);
	const Saved saved(c);
	const u32 layout = t.layout.Value(obj);
	CallGuest(c, fb, saved, t.textFn, layout, t.field[3].Value(obj), t.table[5].Value(obj), 5);
	CallGuest(c, fb, saved, t.textFn, layout, t.field[4].Value(obj), t.table[6].Value(obj), 6);
	CallGuest(c, fb, saved, t.labelFn, layout, kRowsLabel5);
	saved.Restore(c);
	LogOnce(1, "title menu: FREE VS and GAME SHARING removed (5 rows)");
}

void TitleInputHook(Ctx *c, u32 fb, GuestFn original) {
	const u32 obj = c->r[4];
	const bool on = g_active && g_title.ok && GuestRange(obj, 0x400) && rc::rd32(obj + kTitleCount) == kTitleRows;
	u32 before = 0;
	if (on) {
		before = rc::rd32(obj + kTitleCursor);
		if (RemovedTitleRow(before)) {
			before = 0;
			rc::wr32(obj + kTitleCursor, 0);
		}
	}
	original(c, fb);
	if (!on || rc::rd32(obj + kTitleCount) != kTitleRows)
		return;
	const u32 cursor = rc::rd32(obj + kTitleCursor);
	if (RemovedTitleRow(cursor))
		rc::wr32(obj + kTitleCursor, cursor > before ? 5 : 2);
}

// ---- MATCH list ----

// Header label id of the list page that calls "set items": the page sets it right after
// (jal free; lw a0; lw a1; addiu a3, zero, id; jal set header).
bool HeaderIdAfter(u32 ra, u32 *id) {
	int jals = 0;
	for (u32 pc = ra; pc < ra + 0x30 && GuestRange(pc, 4); pc += 4) {
		const u32 w = rc::rd32(pc);
		if ((w & 0xFFFF0000u) == 0x24070000u) {
			*id = w & 0xFFFF;
			return true;
		}
		if ((w >> 26) == 3 && ++jals > 2)
			break;
	}
	return false;
}

// A label function that picks its text by row is safe to compact only when the MatchLabel hook
// sits on it (same pattern as the runtime used to install it).
bool LabelKeepsItemText(u32 fn) {
	if (!GuestRange(fn, kLabelPatternSize + 4))
		return false;
	const u32 pick = rc::rd32(fn + 0x10);
	if (pick == kLabelById)
		return true;
	if (pick != kLabelByRow)
		return false;
	for (const char *name : {"MatchLabel", "MatchLabel2", "RecruitLabel"}) {
		const char *pat = PatternOf(name);
		if (pat && rc::find_pattern(fn, fn + kLabelPatternSize + 4, pat) == fn)
			return true;
	}
	return false;
}

// Leaves the items of `mask` out of a plain list (ids 0 .. n-1, one label function): the
// component then draws, wraps and returns ids as for any list, and the page's script proc gets
// the ids it always did. Returns the row count, or 0 when the list was left as it is.
u32 CompactPlainList(Ctx *c, u32 mask) {
	const u32 items = c->r[6], n = c->r[7];
	bool plain = true;
	for (u32 k = 0; k < n; k++)
		plain = plain && rc::rd32(items + 12 * k) == k && rc::rd32(items + 12 * k + 4) == rc::rd32(items + 4);
	if (!plain || !LabelKeepsItemText(rc::rd32(items + 4)))
		return 0;
	u32 kept = 0;
	for (u32 k = 0; k < n; k++) {
		if (mask & (1u << k))
			continue;
		if (kept != k)
			memmove(rc::host(items + 12 * kept), rc::host(items + 12 * k), 12);
		kept++;
	}
	if (kept == 0 || kept == n)
		return 0;
	c->r[7] = kept;
	g_pending.valid = true;
	g_pending.lo = c->r[4];
	g_pending.hi = c->r[5];
	g_pending.rows = kept;
	return kept;
}

void ListItemsHook(Ctx *c, u32 fb, GuestFn original) {
	g_pending.valid = false;
	ResolveDisc();
	const u32 items = c->r[6], n = c->r[7];
	u32 header = 0;
	if (g_active && n >= 2 && n <= 9 && GuestRange(items, n * 12) && HeaderIdAfter(c->r[31], &header) &&
	    CurrentStage() == "briefing") {
		if (g_lanItems && header == g_matchHeader) {
			if (CompactPlainList(c, g_lanItems))
				LogOnce(2, "MATCH list: ad hoc entries removed");
			else
				LogOnce(3, "MATCH list items not understood: rows kept, LAN loads refused");
		} else if (g_gpsItems && header == g_recruitHeader) {
			g_recruit.valid = false;
			if (CompactPlainList(c, g_gpsItems)) {
				g_recruit.valid = true;
				g_recruit.lo = c->r[4];
				g_recruit.hi = c->r[5];
				g_recruit.removed = g_gpsItems;
				LogOnce(5, "RECRUIT list: GPS SCAN removed");
			} else {
				LogOnce(6, "RECRUIT list as the game built it (GPS SCAN not there, or items not understood)");
			}
		}
	}
	original(c, fb);
}

// Set cursor of the RECRUIT list: MPO+ JP opens the page on the row of the item confirmed last,
// passing that item's id, which is its row only while no row is left out. Gives the row the item
// has now (an id left out: the next row; the component keeps the row under its count).
void ListCursorHook(Ctx *c, u32 fb, GuestFn original) {
	if (g_active && g_recruit.valid && c->r[4] == g_recruit.lo && c->r[5] == g_recruit.hi && c->r[6] < 32 &&
	    CurrentStage() == "briefing") {
		const u32 id = c->r[6];
		u32 below = 0;
		for (u32 k = 0; k < id; k++)
			below += (g_recruit.removed >> k) & 1;
		c->r[6] = id - below;
	}
	original(c, fb);
}

// MATCH label function of MPO US / JP (texts by row): in this plain list the item id (t1) is the
// original row, so the label follows the item when rows are removed.
void MatchLabelHook(Ctx *c, u32 fb, GuestFn original) {
	if (g_active && c->r[9] < 16 && CurrentStage() == "briefing")
		c->r[7] = c->r[9];
	original(c, fb);
}

void ListCountHook(Ctx *c, u32 fb, GuestFn original) {
	if (g_pending.valid && c->r[4] == g_pending.lo && c->r[5] == g_pending.hi) {
		if (c->r[6] > g_pending.rows)
			c->r[6] = g_pending.rows;
		g_pending.valid = false;
	}
	original(c, fb);
}

// ---- soldier command list ----

bool FourRowsHere() {
	const std::string stage = CurrentStage();
	for (const CommandStage &s : kCommandStages) {
		if (stage == s.stage)
			return s.fourRows;
	}
	return false;
}

// The command table: {type 3, label id, 0, 0, value k + 1, flags} with consecutive label ids.
// The briefing and the stages that share the soldier screen (online menus, scans) have it.
bool CommandItems(u32 items) {
	if (!GuestRange(items, kCmdItemSize * kCmdItems))
		return false;
	const u32 label0 = rc::rd32(items + 4);
	for (u32 k = 0; k < kCmdItems; k++) {
		const u32 it = items + kCmdItemSize * k;
		if (rc::rd32(it) != 3 || rc::rd32(it + 4) != label0 + k || rc::rd32(it + 0x10) != k + 1)
			return false;
	}
	return true;
}

// Guard behind the 4-row list: without a trade proc the game's own builder disables TRADE and
// TRADE (SLEEP MODE) and cannot start the ad hoc trade.
void CommandMenuHook(Ctx *c, u32 fb, GuestFn original) {
	const u32 work = c->r[4] + kCmdWork;
	if (g_active && GuestRange(work, 0x60) && rc::rd32(fb + 0x24) == 0x26510040u && rc::rd32(work + kCmdTradeProc))
		rc::wr32(work + kCmdTradeProc, 0);
	original(c, fb);
}

void PopupOpenHook(Ctx *c, u32 fb, GuestFn original) {
	if (g_active && c->r[6] == kCmdItems && CommandItems(c->r[7]) && FourRowsHere()) {
		c->r[6] = kCmdKept;
		LogOnce(4, "soldier command list: TRADE entries removed (4 rows)");
	}
	original(c, fb);
}

void Hook(const char *name, rc::HookFn fn) {
	const char *pat = PatternOf(name);
	if (!pat)
		return;
	rc::HookDef d;
	d.name = std::string("lanoff_") + name;
	d.module = "mgp_stage";
	d.pattern = pat;
	d.offset = 0;
	d.fn = fn;
	rc::add_hook(d);
}

bool g_hooksRegistered = false;

}  // namespace

bool Active() {
	return g_active;
}

LoadVerdict FilterLoad(const std::string &target, const std::string &stage, uint32_t mode) {
	LoadVerdict v;
	if (!g_active)
		return v;
	ResolveDisc();
	if (target == "frvsmenu" || target == "gsmenu" || target == "gsclimenu") {
		v.to = Redirect::Title;
		v.stateOff = g_titleStateOff;
		v.stateValue = target == "frvsmenu" ? 2 : 3;
	} else if (target == "ntmenu2" && (mode & 0xFFFFFF) == kModeAdhoc) {
		v.to = Redirect::Briefing;
	}
	if (v.to != Redirect::None)
		LanLog("load %s from %s refused (LAN mode): back to the %s", target.c_str(), stage.c_str(),
		    v.to == Redirect::Title ? "title menu" : "briefing");
	return v;
}

}  // namespace lanoff

void mpo_lanoff_init() {
	using namespace lanoff;
	g_active = !mpo_test_flag("MPO_TEST_LAN");
#ifndef MPO_PRODUCT
	memset(g_logged, 0, sizeof(g_logged));
	if (const char *f = mpo_test_env("MPO_LANOFF_LOG")) {
		if (!g_logFile && *f)
			g_logFile = fopen(f, "a");
	}
#endif
	g_pending = Pending();
	g_recruit = Compacted();
	g_title = TitleSites();
	g_stageResolved = false;
	g_stageReqVar = g_stageNameOff = 0;
	g_discResolved = false;
#ifndef MPO_PRODUCT
	if (!g_active)
		LanLog("LAN modes kept (MPO_TEST_LAN)");
#endif
	if (g_hooksRegistered)
		return;
	g_hooksRegistered = true;
	Hook("TitleSetup", TitleSetupHook);
	Hook("TitleSetup2", TitleSetupHook);
	Hook("TitleInput", TitleInputHook);
	Hook("ListItems", ListItemsHook);
	Hook("ListCount", ListCountHook);
	Hook("MatchLabel", MatchLabelHook);
	Hook("MatchLabel2", MatchLabelHook);
	Hook("RecruitLabel", MatchLabelHook);   // same rule: the row's text follows its item id
	Hook("ListCursor", ListCursorHook);
	Hook("PopupOpen", PopupOpenHook);
	Hook("CommandMenu", CommandMenuHook);
}
