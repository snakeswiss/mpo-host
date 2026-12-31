// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// The engine content: disc discovery, plan choice (program disc + voice overlay), activation.
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>

#include "Common/File/DirListing.h"
#include "Common/File/FileUtil.h"
#include "Common/File/Path.h"
#include "Common/StringUtils.h"
#include "Core/Config.h"

#include "content_internal.h"
#include "../runtime/mpo_testenv.h"

namespace mpo {
namespace content {

extern thread_local int g_noWrap;

namespace {

std::recursive_mutex g_lock;
std::unique_ptr<Plan> g_plan;
bool g_envTried = false;
std::function<void(Lang)> g_langCb;

const char *const kLangCodes[] = {"en", "fr", "de", "it", "es", "ja"};

bool EndsWith(const std::string &s, const char *suffix) {
	size_t n = strlen(suffix);
	return s.size() >= n && s.compare(s.size() - n, n, suffix) == 0;
}

int PspLanguage(Lang l) {
	switch (l) {
	case Lang::EN: return 1;
	case Lang::FR: return 2;
	case Lang::DE: return 4;
	case Lang::IT: return 5;
	case Lang::ES: return 3;
	case Lang::JA: return 0;
	}
	return 1;
}

int EuIndex(Lang l) {
	switch (l) {
	case Lang::EN: return 0;
	case Lang::FR: return 1;
	case Lang::DE: return 2;
	case Lang::IT: return 3;
	case Lang::ES: return 4;
	default: return -1;
	}
}

const char *GameName(Game g) {
	return g == Game::MPO ? "Metal Gear Solid: Portable Ops" : "Metal Gear Solid: Portable Ops Plus";
}

const char *RegionDiscs(Game g, Region r) {
	static const char *k[2][3] = {{"ULUS10202", "ULES00645", "ULJM05193"}, {"ULUS10290", "ULES01003", "ULJM05261"}};
	return k[g == Game::MPO ? 0 : 1][(int)r];
}

// Player-facing texts (shown by the launcher, translated there: MpoStrings rows keyed by this
// English text; the full list is PlayerTexts()). No disc ids, paths or console wording.
const char *SavesShared(Region r) {
	return r == Region::US ? "Saves are shared with the US version"
	       : r == Region::EU ? "Saves are shared with the European version"
	                         : "Saves are shared with the Japanese version";
}

const char *TextNeeds(Lang text) {
	switch (text) {
	case Lang::EN: return "English text needs the US or European version of the game";
	case Lang::FR: return "French text needs the European version of the game";
	case Lang::DE: return "German text needs the European version of the game";
	case Lang::IT: return "Italian text needs the European version of the game";
	case Lang::ES: return "Spanish text needs the European version of the game";
	case Lang::JA: return "Japanese text needs the Japanese version of the game";
	}
	return "English text needs the US or European version of the game";
}

const char *kVoicesNeedJA = "Japanese voices need the Japanese version of the game";
const char *kVoicesNeedEN = "English voices need the US or European version of the game";
const char *kOnlineSoundsJA = "A few sounds of online play stay in Japanese (the European version lacks them)";
const char *kVideosKeepEN = "Videos keep their English voices";
const char *kSubtitleTiming = "Subtitles keep the timing of the original voices";
const char *kEuScenesEN = "A few scenes of the European version keep their English voices";
const char *kOpeningFromUS = "Opening videos missing from this version are added from the US version";
const char *kOpeningFrench = "Opening videos missing from this version are replaced by the French ones";
const char *kBossRushHere = "This version has the Boss Rush and other stages the US and Japanese versions lack";
const char *kBossRushEU = "The Boss Rush is only in the European version";
const char *kJapanStage = "This version has one extra stage (Japan only)";

const Disc *Pick(const std::vector<Disc> &found, Game g, Region r) {
	for (const Disc &d : found)
		if (d.game == g && d.region == r)
			return &d;
	return nullptr;
}

bool SamePath(const std::string &a, const std::string &b) {
	return Path(a).ToString() == Path(b).ToString();
}

// True when the program disc lacks opening videos its title script plays (see MissingOpeningVideos).
bool NeedsRepair(const Disc &d) {
	if (d.game != Game::MPO || d.region != Region::EU)
		return false;
	g_noWrap++;
	DiscImage img;
	bool need = false;
	if (img.Open(d.path, nullptr)) {
		IsoReader iso(&img);
		need = iso.Load(nullptr) && !MissingOpeningVideos(iso).empty();
	}
	g_noWrap--;
	return need;
}

// Overlay needed when voices change, files are missing or host files are given.
void SetCachePath(Plan &p, const std::string &overlayDir) {
	p.overlay = p.voice || p.repair || !p.hostFiles.empty() || !p.hostSlotPages.empty();
	if (!p.overlay) {
		p.cachePath.clear();
		return;
	}
	std::string suffix = p.voice ? p.voiceDisc.id : (p.repair ? std::string("fix") : std::string("base"));
	p.cachePath = (Path(overlayDir) / (p.program.id + "_" + suffix + ".bin")).ToString();
}

// Fills everything but the program choice.
void FinishPlan(Plan &p, Game game, Lang text, Lang voice, const std::vector<Disc> &found, const std::string &overlayDir) {
	const Disc &prog = p.program;
	p.ok = true;
	p.pspLanguage = PspLanguage(text);
	p.langIndex = prog.region == Region::EU ? EuIndex(text) : -1;
	Lang progVoice = prog.region == Region::JP ? Lang::JA : Lang::EN;
	if (voice != Lang::JA)
		voice = Lang::EN;  // voices exist in English and Japanese only
	if (voice != progVoice) {
		const Disc *v = nullptr;
		if (voice == Lang::JA) {
			v = Pick(found, game, Region::JP);
		} else {
			// MPO+: the US disc has 31 sound packs the EU disc lacks; MPO: US and EU voices are identical.
			v = Pick(found, game, Region::US);
			if (!v && prog.region != Region::EU)
				v = Pick(found, game, Region::EU);
		}
		if (!v) {
			p.notes.push_back(voice == Lang::JA ? kVoicesNeedJA : kVoicesNeedEN);
			p.details.push_back(std::string(voice == Lang::JA ? "Japanese" : "English") + " voices need the " +
			                    (voice == Lang::JA ? RegionDiscs(game, Region::JP) : RegionDiscs(game, Region::US)) +
			                    " disc: using the voices of " + prog.id);
		} else {
			p.voice = true;
			p.voiceDisc = *v;
			if (game == Game::MPOPlus && prog.region == Region::JP && v->region == Region::EU) {
				p.notes.push_back(kOnlineSoundsJA);
				p.details.push_back("ULES01003 lacks 31 sound packs of the US disc (online jingles, Gene packs): those stay Japanese");
			}
			if (game == Game::MPOPlus && voice == Lang::JA) {
				p.notes.push_back(kVideosKeepEN);
				p.details.push_back("videos keep their English voices (the EU videos carry per-language text)");
			}
			if (game == Game::MPO) {
				p.notes.push_back(kSubtitleTiming);
				p.details.push_back("cutscene captions are timed for the program disc's voices");
			}
			if (game == Game::MPO && prog.region == Region::EU) {
				p.notes.push_back(kEuScenesEN);
				p.details.push_back("6 EU-only scene streams keep their English voices");
			}
		}
	}
	if (NeedsRepair(prog)) {
		p.repair = true;
		const Disc *us = Pick(found, game, Region::US);
		if (us)
			p.extraDisc = *us;
		p.notes.push_back(us ? kOpeningFromUS : kOpeningFrench);
		p.details.push_back(prog.id + " lacks the opening videos of every language but French: the overlay adds " +
		                    (us ? "the English ones from " + us->id : std::string("links to the French ones (no US disc found)")));
	}
	SetCachePath(p, overlayDir);
	if (game == Game::MPO && prog.region == Region::EU) {
		p.notes.push_back(kBossRushHere);
		p.details.push_back("this disc has the boss rush and 4 other stages missing from the US and JP discs");
	}
	if (game == Game::MPO && prog.region != Region::EU) {
		p.notes.push_back(kBossRushEU);
		p.details.push_back("the boss rush stages (bossrush01..06, n06, n13, r_title, st10m2) are only on ULES00645");
	}
	if (prog.region == Region::JP) {
		p.notes.push_back(kJapanStage);
		p.details.push_back("this disc has the hellowork stage (JP only)");
	}
	p.notes.push_back(SavesShared(prog.region));
	p.details.push_back("saves belong to " + prog.id + " (save folders " + prog.id + "...)");
}

void ConfigureFromEnvironmentLocked(const std::string &bootPath) {
#ifdef MPO_PRODUCT
	// Product: the plan comes from the launcher only (ChoosePlan + Activate); no test switch.
	(void)bootPath;
#else
	// Test switches of headless runs (src/runtime/mpo_testenv.h).
	const char *tv = mpo_test_env("MPO_TEXT_LANG"), *vv = mpo_test_env("MPO_VOICE_LANG");
	const char *hv = mpo_test_env("MPO_HOST_FILES"), *sv = mpo_test_env("MPO_SAVE_COPY");
	if ((!tv || !*tv) && (!vv || !*vv) && (!hv || !*hv) && (!sv || !*sv))
		return;
	Disc boot;
	if (!IdentifyDisc(bootPath, &boot))
		return;
	Lang text = boot.region == Region::JP ? Lang::JA : Lang::EN, voice = text;
	if (tv && *tv && !ParseLang(tv, &text))
		clog("MPO_TEXT_LANG=%s not understood", tv);
	if (vv && *vv && !ParseLang(vv, &voice))
		clog("MPO_VOICE_LANG=%s not understood", vv);
	Lang fixed = text;
	if (boot.region == Region::JP)
		fixed = Lang::JA;
	else if (boot.region == Region::US || text == Lang::JA)
		fixed = Lang::EN;
	if (fixed != text)
		clog("text language %s is not on %s, using %s", LangCode(text), boot.id.c_str(), LangCode(fixed));
	text = fixed;
	const char *dd = mpo_test_env("MPO_DISC_DIR");
	std::string dir = dd && *dd ? std::string(dd) : Path(bootPath).NavigateUp().ToString();
	std::vector<Disc> found = ScanDirectory(dir);
	const char *od = mpo_test_env("MPO_OVERLAY_DIR");
	std::string overlayDir = od && *od ? std::string(od) : (g_Config.memStickDirectory / "MPO" / "overlay").ToString();
	Plan p;
	p.program = boot;
	FinishPlan(p, boot.game, text, voice, found, overlayDir);
	if (!tv || !*tv)
		p.langIndex = -1;  // no text language asked: the game's own choice stays
	if (hv && *hv) {
		AddSaveMgoFiles(p, hv, overlayDir);
		clog("host files from %s: %zu stage folders, %zu slot pages", hv, p.hostFiles.size(), p.hostSlotPages.size());
	}
	clog("environment plan: %s, text %s, voices %s%s%s%s", boot.id.c_str(), LangCode(text), LangCode(voice),
	     p.voice ? " from " : "", p.voice ? p.voiceDisc.id.c_str() : "", p.repair ? ", missing files added" : "");
	for (const std::string &n : p.details)
		clog("  note: %s", n.c_str());
	if (p.overlay) {
		std::string why;
		if (!OverlayCacheValid(p, &why)) {
			clog("overlay cache %s: %s, building", p.cachePath.c_str(), why.c_str());
			int last = -1;
			std::string err;
			if (!BuildOverlay(p, [&](float f, const std::string &what) {
				    int pc = (int)(f * 10);
				    if (pc != last) {
					    last = pc;
					    clog("building overlay: %d%% (%s)", pc * 10, what.c_str());
				    }
			    }, &err)) {
				clog("overlay build failed: %s", err.c_str());
				p.overlay = false;
			}
		}
	}
	if (sv && *sv) {
		std::string saveData = (g_Config.memStickDirectory / "PSP" / "SAVEDATA").ToString();
		std::vector<SaveCopy> copies = PlanSaveCopies(p, saveData);
		for (const SaveCopy &c : copies)
			clog("save copy planned: %s", c.detail.c_str());
		std::string err;
		int n = ApplySaveCopies(copies, saveData, &err);
		clog("save copies done: %d%s%s", n, err.empty() ? "" : ", error: ", err.c_str());
	}
	if (boot.region == Region::EU && tv && *tv) {
		g_Config.iLanguage = p.pspLanguage;
		clog("system language set to %d (game index %d)", p.pspLanguage, p.langIndex);
	}
	Activate(p);
#endif
}

}  // namespace

const char *LangCode(Lang l) {
	return kLangCodes[(int)l];
}

bool ParseLang(const std::string &s, Lang *out) {
	static const char *const names[] = {"english", "french", "german", "italian", "spanish", "japanese"};
	static const char *const native[] = {"english", "francais", "deutsch", "italiano", "espanol", "nihongo"};
	for (int i = 0; i < 6; i++) {
		if (equalsNoCase(s, kLangCodes[i]) || equalsNoCase(s, names[i]) || equalsNoCase(s, native[i])) {
			*out = (Lang)i;
			return true;
		}
	}
	return false;
}

bool IdentifyDisc(const std::string &path, Disc *out) {
	DiscImage d;
	if (!d.Open(path, nullptr))
		return false;
	std::string id;
	if (!ReadParamSfoDiscId(d, &id) || !DiscIdInfo(id, &out->game, &out->region))
		return false;
	out->path = path;
	out->id = id;
	return true;
}

std::vector<Disc> ScanDiscs(const std::vector<std::string> &paths) {
	std::vector<Disc> out;
	for (const std::string &p : paths) {
		Disc d;
		if (IdentifyDisc(p, &d))
			out.push_back(d);
	}
	return out;
}

std::vector<Disc> ScanDirectory(const std::string &dir) {
	std::vector<File::FileInfo> files;
	File::GetFilesInDir(Path(dir), &files, "iso:cso:chd");
	std::sort(files.begin(), files.end(), [](const File::FileInfo &a, const File::FileInfo &b) { return a.name < b.name; });
	std::vector<std::string> paths;
	for (const File::FileInfo &f : files)
		if (!f.isDirectory)
			paths.push_back(f.fullName.ToString());
	return ScanDiscs(paths);
}

Plan ChoosePlan(Game game, Lang text, Lang voice, const std::vector<Disc> &found, const std::string &overlayDir,
                bool preferUSForEnglish) {
	Plan p;
	const Disc *prog = nullptr;
	if (text == Lang::JA) {
		prog = Pick(found, game, Region::JP);
	} else if (text == Lang::EN) {
		const Disc *us = Pick(found, game, Region::US), *eu = Pick(found, game, Region::EU);
		prog = preferUSForEnglish && us ? us : (eu ? eu : us);
	} else {
		prog = Pick(found, game, Region::EU);
	}
	if (!prog) {
		Region need = text == Lang::JA ? Region::JP : Region::EU;
		p.error = TextNeeds(text);
		p.details.push_back(std::string(GameName(game)) + ": " + LangCode(text) + " text needs the " + RegionDiscs(game, need) +
		                    " disc" + (text == Lang::EN ? std::string(" or ") + RegionDiscs(game, Region::US) : std::string()));
		return p;
	}
	p.program = *prog;
	FinishPlan(p, game, text, voice, found, overlayDir);
	return p;
}

std::vector<std::string> PlayerTexts() {
	std::vector<std::string> v = {SavesShared(Region::US), SavesShared(Region::EU), SavesShared(Region::JP)};
	for (Lang l : {Lang::EN, Lang::FR, Lang::DE, Lang::IT, Lang::ES, Lang::JA})
		v.push_back(TextNeeds(l));
	for (const char *t : {kVoicesNeedJA, kVoicesNeedEN, kOnlineSoundsJA, kVideosKeepEN, kSubtitleTiming, kEuScenesEN,
	                      kOpeningFromUS, kOpeningFrench, kBossRushHere, kBossRushEU, kJapanStage})
		v.push_back(t);
	for (const char *t : {"Preparing the game files", "Preparing the characters", "Preparing the videos",
	                      "Preparing the voices", "Preparing the stages", "Done",
	                      "The prepared files could not be written (is the drive full?)",
	                      "The game files could not be read", "The game files could not be prepared"})
		v.push_back(t);
	for (const std::string &t : SaveCopyTexts())
		v.push_back(t);
	return v;
}

bool OverlayCacheValid(const Plan &plan, std::string *why) {
	if (!plan.overlay)
		return true;
	g_noWrap++;
	OverlayFile f;
	DiscImage base, voice;
	std::string err;
	bool ok = ReadOverlayFile(plan.cachePath, &f, &err) && base.Open(plan.program.path, &err) &&
	          (!plan.voice || voice.Open(plan.voiceDisc.path, &err)) &&
	          CheckOverlayFile(f, base, plan.voice ? &voice : nullptr, &err);
	if (ok && !plan.extraDisc.id.empty() && plan.extraDisc.id != f.header.extraId) {
		err = "built without " + plan.extraDisc.id;
		ok = false;
	}
	if (ok) {
		u8 hh[16];
		HostInputsHash(plan.hostFiles, plan.hostSlotPages, hh);
		if (memcmp(hh, f.header.hostHash, 16)) {
			err = "host files changed";
			ok = false;
		}
	}
	g_noWrap--;
	if (!ok && why)
		*why = err;
	return ok;
}

bool BuildOverlay(const Plan &plan, const ProgressFn &progress, std::string *error) {
	if (!plan.overlay)
		return true;
	g_noWrap++;
	OverlayReport rep;
	BuildInputs in;
	in.basePath = plan.program.path;
	in.voicePath = plan.voice ? plan.voiceDisc.path : std::string();
	in.extraPath = plan.extraDisc.path;
	in.outPath = plan.cachePath;
	in.hostFiles = plan.hostFiles;
	in.hostSlotPages = plan.hostSlotPages;
	in.region = plan.program.region == Region::US ? "us" : plan.program.region == Region::EU ? "eu" : "jp";
	// The builder reports disc paths; the player sees what is being prepared.
	ProgressFn shown;
	if (progress) {
		shown = [&progress](float f, const std::string &what) {
			const char *t = "Preparing the game files";
			if (what == "slot.dat")
				t = "Preparing the characters";
			else if (what.find("/mpg/") != std::string::npos)
				t = "Preparing the videos";
			else if (what.find("/oss/") != std::string::npos)
				t = "Preparing the voices";
			else if (what.find("/stage/") != std::string::npos)
				t = "Preparing the stages";
			else if (what == "done")
				t = "Done";
			progress(f, t);
		};
	}
	std::string err;
	bool ok = BuildOverlayFile(in, shown, &rep, &err);
	g_noWrap--;
	if (!ok && error) {
		// Technical reason in the log (the builder logs it), a player-facing one for the screen.
		bool write = err.find("cannot write") != std::string::npos || err.find("write") != std::string::npos;
		bool read = err.find("read") != std::string::npos || err.find("cannot unpack") != std::string::npos ||
		            err.find("not a supported disc") != std::string::npos || err.find("PARAM.SFO") != std::string::npos;
		*error = write ? "The prepared files could not be written (is the drive full?)"
		         : read ? "The game files could not be read" : "The game files could not be prepared";
	}
	return ok;
}

void AddHostFiles(Plan &plan, const std::vector<HostFile> &files, const std::vector<std::string> &slotPages,
                  const std::string &overlayDir) {
	plan.hostFiles.insert(plan.hostFiles.end(), files.begin(), files.end());
	plan.hostSlotPages.insert(plan.hostSlotPages.end(), slotPages.begin(), slotPages.end());
	SetCachePath(plan, overlayDir);
}

static void ListFolder(const Path &dir, const std::string &disc, std::vector<HostFile> &out, int depth) {
	std::vector<File::FileInfo> files;
	if (depth > 8 || !File::GetFilesInDir(dir, &files))
		return;
	std::sort(files.begin(), files.end(), [](const File::FileInfo &a, const File::FileInfo &b) { return a.name < b.name; });
	for (const File::FileInfo &f : files) {
		std::string d = disc.empty() ? f.name : disc + "/" + f.name;
		if (f.isDirectory)
			ListFolder(f.fullName, d, out, depth + 1);
		else
			out.push_back({d, f.fullName.ToString()});
	}
}

std::vector<HostFile> HostFilesFromFolder(const std::string &hostDir, const std::string &discDir) {
	std::vector<HostFile> out;
	ListFolder(Path(hostDir), NormalizeDiscPath(discDir), out, 0);
	return out;
}

void AddSaveMgoFiles(Plan &plan, const std::string &filesRoot, const std::string &overlayDir) {
	std::vector<HostFile> stages;
	std::vector<std::string> pages;
	std::vector<File::FileInfo> list;
	File::GetFilesInDir(Path(filesRoot) / "stage", &list);
	std::sort(list.begin(), list.end(), [](const File::FileInfo &a, const File::FileInfo &b) { return a.name < b.name; });
	for (const File::FileInfo &f : list) {
		if (f.isDirectory)
			stages.push_back({"PSP_GAME/USRDIR/stage/" + f.name + "/_zar", f.fullName.ToString(), true});
	}
	const char *suffix = plan.program.region == Region::US ? "_us" : plan.program.region == Region::EU ? "_eu" : "_jp";
	list.clear();
	File::GetFilesInDir(Path(filesRoot) / "slot", &list);
	std::sort(list.begin(), list.end(), [](const File::FileInfo &a, const File::FileInfo &b) {
		return strtoul(a.name.c_str(), nullptr, 10) < strtoul(b.name.c_str(), nullptr, 10);
	});
	for (const File::FileInfo &f : list) {
		if (!f.isDirectory && EndsWith(f.name, suffix))
			pages.push_back(f.fullName.ToString());
	}
	AddHostFiles(plan, stages, pages, overlayDir);
}

std::vector<uint32_t> HostSlotKeys(const Plan &plan) {
	std::vector<uint32_t> keys;
	OverlayFile f;
	if (plan.hostSlotPages.empty() || !ReadOverlayFile(plan.cachePath, &f, nullptr))
		return keys;
	keys.assign(plan.hostSlotPages.size(), 0);
	// Report lines: "host slot page <index> <path>: key <hex> (...)".
	size_t pos = 0;
	while ((pos = f.report.find("host slot page ", pos)) != std::string::npos) {
		pos += 15;
		size_t idx = strtoul(f.report.c_str() + pos, nullptr, 10);
		size_t k = f.report.find(": key ", pos);
		if (k != std::string::npos && idx < keys.size())
			keys[idx] = (uint32_t)strtoul(f.report.c_str() + k + 6, nullptr, 16);
	}
	return keys;
}

void Activate(const Plan &plan) {
	std::lock_guard<std::recursive_mutex> lock(g_lock);
	g_plan.reset(new Plan(plan));
	g_envTried = true;
	RegisterLanguageHooks(plan.program.id, plan.langIndex);
}

void Deactivate() {
	std::lock_guard<std::recursive_mutex> lock(g_lock);
	g_plan.reset();
	RegisterLanguageHooks("", -1);
}

const Plan *ActivePlan() {
	std::lock_guard<std::recursive_mutex> lock(g_lock);
	return g_plan.get();
}

void OnLanguageChanged(std::function<void(Lang)> cb) {
	std::lock_guard<std::recursive_mutex> lock(g_lock);
	g_langCb = std::move(cb);
}

void SetLanguageChangedCallback(std::function<void(Lang)> cb) {
	OnLanguageChanged(std::move(cb));
}

void ConfigureFromEnvironment(const std::string &bootPath) {
	std::lock_guard<std::recursive_mutex> lock(g_lock);
	g_envTried = true;
	ConfigureFromEnvironmentLocked(bootPath);
}

void NotifyLanguageChanged(int index) {
	static const Lang k[] = {Lang::EN, Lang::FR, Lang::DE, Lang::IT, Lang::ES};
	if (index < 0 || index > 4)
		return;
	std::function<void(Lang)> cb;
	{
		std::lock_guard<std::recursive_mutex> lock(g_lock);
		cb = g_langCb;
		if (g_plan)
			g_plan->langIndex = index;
	}
	clog("in-game language changed to %s", LangCode(k[index]));
	if (cb)
		cb(k[index]);
}

RawDiscScope::RawDiscScope() {
	g_noWrap++;
}

RawDiscScope::~RawDiscScope() {
	g_noWrap--;
}

bool OverlayPlanFor(const std::string &path, Plan *out) {
	std::lock_guard<std::recursive_mutex> lock(g_lock);
	if (!g_plan && !g_envTried) {
		g_envTried = true;
		ConfigureFromEnvironmentLocked(path);
	}
	if (!g_plan || !g_plan->overlay || !SamePath(path, g_plan->program.path))
		return false;
	*out = *g_plan;
	return true;
}

}  // namespace content
}  // namespace mpo
