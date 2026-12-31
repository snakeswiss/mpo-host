// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Access point scan of the game (RECRUIT menu): the Wi-Fi networks near the PC, or a generated set
// of the day when the PC has no Wi-Fi or the system refuses the scan. Network names and addresses
// stay in this module's memory: they are never logged, stored or sent, and the game only gets
// aliases of them (ApAliasOf). No PPSSPP dependency (unit tested).
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace mponet {

struct ApNetwork {
	uint8_t bssid[6] = {};
	std::string ssid;      // at most 32 bytes
	int signal = 0;        // percent, 0..100
	int channel = 0;       // 2.4 GHz channel 1..14, 0 = other band or unknown
	bool secured = false;
};

// The game reads at most 16 entries per scan (its list buffer) and drops those under 10 percent.
constexpr int kApScanMax = 16;
constexpr int kApMinSignal = 10;
// The generated set of the day: its size and the signal of its entries.
constexpr int kApDaySetSize = 3;
constexpr int kApGeneratedSignal = 80;
// Real networks: one per stay, each in turn (ApVisitPicker). false = the whole list at every scan,
// where the game only ever uses the strongest network (one soldier for a PC that does not move).
constexpr bool kApWifiOnePerStay = true;

enum class ApScanSource {
	Wifi,    // system scan; the day set when there is no Wi-Fi or the scan is refused (default)
	DaySet,  // never ask the system
};
// Wifi also starts one system scan in the background (at launch, on an option change).
void SetApScanSource(ApScanSource s);

enum class ApScanOrigin { None, Wifi, DaySet, Test };
// What a scan reports now. `visit` names one stay on the game's scan screen (the game scans again
// and again during a stay, and one stay recruits from one network: the strongest it is given).
// Each stay reports one network, see ApVisitPicker. Never waits (the game calls it on the
// emulation thread): the system is asked on a worker thread, the list at hand is used, and before
// the first result there is none.
std::vector<ApNetwork> ScanAccessPoints(int visit, ApScanOrigin *origin = nullptr);

// ---- pure parts (unit tested)

// The network of one stay: the strongest network in range (kApMinSignal or more) that had no turn
// yet since the program started; when all had their turn, the round starts again. The choice holds
// for the whole stay while that network stays in range. This gives every network near the PC its
// turn, as walking around with the console did; the game's own rules decide what a network gives.
class ApVisitPicker {
public:
	// `list`: the networks in range, strongest first. Returns the network of this stay, or nothing.
	std::vector<ApNetwork> Pick(const std::vector<ApNetwork> &list, int visit);

private:
	bool haveVisit_ = false;
	int visit_ = 0;
	bool haveChoice_ = false;
	std::array<uint8_t, 6> choice_{};
	std::vector<std::array<uint8_t, 6>> hadTurn_;
};

// What the game is given in place of a real network: an address and a name made from a fixed
// one-way transform of the real address. The same on every PC, so one network is the same source
// for every player; no secret per install. The real address and the real name never reach the
// game or its save. The address has the "locally administered" form: never a real device address.
struct ApAlias {
	uint8_t bssid[6];
	char name[12];  // "AP-" and six hex digits
};
constexpr int kApAliasRounds = 100000;  // hash rounds: about 30 ms per network, once per session
ApAlias ApAliasOf(const uint8_t realBssid[6]);
// Only MPO+ US and MPO+ EU read soldier codes. Off (default): every network gets its alias.
// The scan glue turns it on for these two discs.
void SetApGameCodes(bool on);
// MPO+ US and EU read a soldier code from a network name made for one network address. Such a
// network was set up on purpose for that soldier, so the game gets its real name and address
// when codes are on, the game's own check passes and the code's values stay inside the limits of
// the game's soldier check; every other network gets its alias.
bool ApIsGameCode(const std::string &ssid, const uint8_t bssid[6]);
// A network as the game gets it: unchanged when ApIsGameCode, else the alias address and name.
ApNetwork ApForGame(const ApNetwork &real);
// SHA-256 (FIPS 180-4), used by ApAliasOf.
void ApSha256(const uint8_t *data, size_t len, uint8_t out[32]);

// The set of the day: the same kApDaySetSize entries for every PC on that UTC date.
std::vector<ApNetwork> ApDaySet(int year, int month, int day);
// Fixed entries for tests (0..16), signals 90, 85, ... Not in product builds.
std::vector<ApNetwork> ApTestSet(int count);
// Unit tests: the system scan replaced by `scan` (true = Wi-Fi available), the list forgotten.
// Null restores the system scan. Not in product builds.
void ApSetSystemScanForTest(bool (*scan)(std::vector<ApNetwork> *out));
// What the game can use of a system scan: 2.4 GHz only (the console's radio), one entry per
// address, strongest first, at most kApScanMax.
void ApFilterForGame(std::vector<ApNetwork> *list);
// 2.4 GHz channel of a centre frequency in MHz (2412..2484), else 0.
int ApChannelFromMhz(int mhz);
// One line of `nmcli -t -f BSSID,FREQ,SIGNAL,SECURITY,SSID device wifi list`.
bool ApParseNmcliLine(const std::string &line, ApNetwork *out);

}  // namespace mponet
