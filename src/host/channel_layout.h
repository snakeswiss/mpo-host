// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: layout of the brain channel, one shared-memory segment per instance (/dev/shm/<name>).
// brain/channel.py reads and writes the same offsets; the project's notes describes the protocol.
// All values little endian. The game (mpo-host) creates the segment; one brain process attaches.
#pragma once
#include <cstdint>

namespace mpohost {

static constexpr char kMagic[16] = "MPOHOST-CHAN-01";   // 15 characters and a NUL
static constexpr uint32_t kVersion = 1;
static constexpr uint32_t kHeaderSize = 0x4000;
static constexpr uint32_t kMaxRanges = 256;
static constexpr uint32_t kRangeEntry = 24;
static constexpr uint32_t kEventSlots = 64;
static constexpr uint32_t kEventEntry = 64;
static constexpr uint32_t kEventText = 48;

enum Role : uint32_t { ROLE_HOST = 1, ROLE_DOLL = 2 };

enum Flags : uint32_t {
	FLAG_PICTURES = 1u << 0,    // software graphics: screenshots answer
	FLAG_BOOTED = 1u << 1,      // the disc id is in place
	FLAG_EXITING = 1u << 2,     // the instance is shutting down
};

enum ReqKind : uint32_t {
	REQ_PING = 1,               // no-op (latency)
	REQ_READ = 2,               // guest memory [addr, addr + size) into the reply buffer
	REQ_SCREENSHOT = 3,         // the displayed frame as PNG into the reply buffer
};

enum RepStatus : int32_t {
	REP_OK = 0,
	REP_BAD_RANGE = -1,         // address range not in guest memory, or larger than the reply buffer
	REP_NO_PICTURE = -2,        // no software graphics (--graphics=null)
	REP_TOO_BIG = -3,           // the PNG does not fit the reply buffer
	REP_UNKNOWN = -4,           // unknown request kind
};

enum EventKind : uint32_t {
	EV_STARTED = 1,             // text: role and options
	EV_BOOTED = 2,              // text: disc id
	EV_BRAIN_ATTACHED = 3,      // text: brain pid
	EV_BRAIN_GONE = 4,          // the brain's process ended without detaching; pad released
	EV_BRAIN_LATE = 5,          // a tick went on without the brain's answer (text: tick)
	EV_PACE = 6,                // pace changed (text: new pace)
	EV_REBASE = 7,              // the pacer was too far behind real time and started its schedule again
	EV_EXIT = 8,                // the instance is shutting down
	EV_BRAIN_DETACHED = 9,      // the brain detached itself
	EV_KEYBOARD = 10,           // an on-screen keyboard answered or left (text: field kind, length; never the text)
	EV_IDENTITY = 11,           // the instance's network identity (text: instance, MAC, UDP port)
};

// Header offsets (bytes). Words used as futexes sit on lines of their own.
enum Off : uint32_t {
	OFF_MAGIC = 0x000,          // char[16]
	OFF_VERSION = 0x010,        // u32
	OFF_HEADER_SIZE = 0x014,    // u32
	OFF_TOTAL_SIZE = 0x018,     // u32
	OFF_ROLE = 0x01C,           // u32 Role
	OFF_GAME_PID = 0x020,       // u32
	OFF_DATA_OFF = 0x024,       // u32 tick data area (the declared ranges, copied every tick)
	OFF_DATA_SIZE = 0x028,      // u32
	OFF_RBUF_OFF = 0x02C,       // u32 reply buffer (READ, SCREENSHOT)
	OFF_RBUF_SIZE = 0x030,      // u32
	OFF_FLAGS = 0x034,          // u32 Flags
	OFF_TIMEOUT_MS = 0x038,     // u32 how long the game waits for the brain at a tick
	OFF_DISC_ID = 0x040,        // char[16]

	// game -> brain: the tick (written before TICK_SEQ moves)
	OFF_TICK_SEQ = 0x080,       // u32 futex: low 32 bits of TICK
	OFF_TICK = 0x088,           // u64 FrameSync count since start (the game's logic ticks)
	OFF_TICK_US = 0x090,        // u64 emulated time at the tick, microseconds
	OFF_VBLANKS = 0x098,        // u64 vblanks since start
	OFF_RANGES_USED = 0x0A0,    // u32 RANGES_SEQ the data area was filled with (odd: not filled, the table moved)
	OFF_RANGES_BAD = 0x0A4,     // u32 ranges zero-filled at this tick (address not in guest memory)

	// brain -> game
	OFF_BRAIN_EV = 0x0C0,       // u32 futex: the brain adds 1 after every post (attach, tick done, request)
	OFF_BRAIN_PID = 0x0C4,      // u32 0 = no brain
	OFF_BRAIN_DONE = 0x0C8,     // u32 the TICK_SEQ whose input is in place (input for the next tick)

	// brain -> game: one request at a time
	OFF_REQ_SEQ = 0x100,        // u32 added 1 per request, after KIND/ADDR/SIZE
	OFF_REQ_KIND = 0x104,       // u32 ReqKind
	OFF_REQ_ADDR = 0x108,       // u32
	OFF_REQ_SIZE = 0x10C,       // u32
	// game -> brain
	OFF_REP_SEQ = 0x140,        // u32 futex: = REQ_SEQ once the reply is in place
	OFF_REP_STATUS = 0x144,     // i32 RepStatus
	OFF_REP_LEN = 0x148,        // u32 bytes in the reply buffer

	// brain -> game: the pad for the next tick (read by the game after its wait for the brain at each tick)
	OFF_IN_BUTTONS = 0x180,     // u32 sceCtrl bits (CTRL_CROSS ... as PPSSPP's sceCtrl.h)
	OFF_IN_LX = 0x184,          // f32 -1..1 (left stick, right = +)
	OFF_IN_LY = 0x188,          // f32 -1..1 (up = +, as the WebSocket input.analog.send)
	OFF_IN_RX = 0x18C,          // f32 right stick
	OFF_IN_RY = 0x190,          // f32
	OFF_IN_MOUSE_DX = 0x198,    // f64 mouse counts since the brain attached (running total; the game adds
	OFF_IN_MOUSE_DY = 0x1A0,    // f64 what is new at each tick, as a PC mouse's counts; + = right / down)

	// brain -> game: pacing
	OFF_PACE_REQ = 0x1C0,       // f32 x real time, 0 = as fast as possible
	OFF_PACE_SEQ = 0x1C4,       // u32 added 1 to apply PACE_REQ

	// game -> brain: statistics
	OFF_ST_PACE = 0x200,        // f32 pace in force
	OFF_ST_SPEED = 0x204,       // f32 emulated / wall time over the last 2 s or so
	OFF_ST_BEHIND_MS = 0x208,   // f32 behind the pacer's schedule
	OFF_ST_REBASES = 0x20C,     // u32
	OFF_ST_BRAIN_LATE = 0x210,  // u32 ticks that went on without the brain's answer
	OFF_ST_PAD_LATE = 0x214,    // u32 ticks whose input no vblank sampled before the next tick began
	OFF_ST_WAIT_US_LAST = 0x218,// u32 wall time the game waited for the brain at the last tick
	OFF_ST_WAIT_US_MAX = 0x21C, // u32
	OFF_ST_WAIT_US_SUM = 0x220, // u64
	OFF_ST_REQS = 0x228,        // u64 requests served
	OFF_ST_TICKS_WAITED = 0x230,// u64 ticks the game waited for a brain

	// brain -> game: the ranges copied into the data area at every tick
	OFF_RANGES_SEQ = 0x800,     // u32 seqlock: odd while the brain rewrites the table, even after
	OFF_RANGES_COUNT = 0x804,   // u32 entries in use
	OFF_RANGES = 0x810,         // kMaxRanges x kRangeEntry: u32 kind (0 address, 1 pointer: [addr] + off),
	                            // u32 addr, u32 off, u32 size, u32 data_off, u32 status (game: 0 ok, 1 zero-filled)

	// game -> brain: events (a ring)
	OFF_EV_HEAD = 0x2400,       // u32 events written since start; slot = n % kEventSlots
	OFF_EVENTS = 0x2440,        // kEventSlots x kEventEntry: u32 n, u32 kind, u64 emulated us, char text[48]
};

static_assert(OFF_RANGES + kMaxRanges * kRangeEntry <= OFF_EV_HEAD, "ranges overlap events");
static_assert(OFF_EVENTS + kEventSlots * kEventEntry <= kHeaderSize, "events overlap the data area");

}  // namespace mpohost
