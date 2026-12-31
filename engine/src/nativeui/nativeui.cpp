// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Core side of the native system dialogs (nativeui.h).

#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>

#include "Common/Log.h"
#include "Common/StringUtils.h"
#include "Core/Config.h"
#include "Core/Dialog/PSPDialog.h"
#include "Core/System.h"
#if NATIVEUI_HAVE_SAVE_FAILURE
#include "Core/Dialog/SavedataParam.h"
#endif

#include "../runtime/mpo_testenv.h"
#include "nativeui.h"

namespace nativeui {

namespace {

std::mutex g_logMutex;
FILE *g_log = nullptr;
std::string g_oskText;
bool g_oskAnswer = false;
int g_oskAnswered = 0;
bool g_installed = false;
bool g_wanted = false;
// Save failures (SaveFailure): the reason, the dialog showing it, the text given to it.
std::atomic<int> g_saveFailure{0};
std::atomic<int> g_failureSerial{0};
std::mutex g_failureMutex;
std::string g_failureText;

const char *TypeName(UtilityDialogType t) {
	switch (t) {
	case UtilityDialogType::SAVEDATA: return "SAVEDATA";
	case UtilityDialogType::MSG: return "MSG";
	case UtilityDialogType::OSK: return "OSK";
	case UtilityDialogType::NET: return "NET";
	case UtilityDialogType::HTMLVIEWER: return "HTMLVIEWER";
	default: return "OTHER";
	}
}

std::string OneLine(const std::string &s) {
	std::string out;
	for (char c : s) {
		if (c == '\n')
			out += "\\n";
		else if (c == '\t')
			out += "\\t";
		else
			out += c;
	}
	return out;
}

int CodePointCount(const std::string &s) {
	int n = 0;
	for (unsigned char c : s) {
		if ((c & 0xC0) != 0x80)
			n++;
	}
	return n;
}

std::string Describe(const NativeDialogFrame &f) {
	if (f.serial == 0)
		return "closed";
	std::string d = StringFromFormat("%s #%d", TypeName(f.type), f.serial);
	if (!f.banner.empty())
		d += " banner=" + f.banner;
	if (f.type == UtilityDialogType::SAVEDATA)
		d += StringFromFormat(" screen=%d", f.saveScreen);
	if (!f.textKey.empty())
		d += " key=" + f.textKey;
	if (!f.text.empty())
		d += " text=\"" + OneLine(f.text) + "\"";
	if (f.text != f.textOriginal && !f.textOriginal.empty())
		d += " original=\"" + OneLine(f.textOriginal) + "\"";
	for (const std::string &l : f.lines)
		d += " line=\"" + OneLine(l) + "\"";
	if (f.hasError)
		d += StringFromFormat(" error=%08x", f.error);
	if (f.yesNo)
		d += StringFromFormat(" yesno choice=%s", f.choice ? "yes" : "no");
	if (f.ok)
		d += " ok";
	if (f.okButton)
		d += " [confirm" + (f.okLabel.empty() ? std::string() : ":" + f.okLabel) + "]";
	if (f.cancelButton)
		d += " [back" + (f.cancelLabel.empty() ? std::string() : ":" + f.cancelLabel) + "]";
	if (!f.saves.empty()) {
		d += StringFromFormat(" saves=%d%s sel=%d", (int)f.saves.size(), f.list ? " list" : "", f.selected);
		for (const NativeDialogSave &s : f.saves) {
			d += StringFromFormat(" {\"%s\" \"%s\" %04d/%02d/%02d %02d:%02d %lld B%s%s%s}", s.title.c_str(), s.saveTitle.c_str(), s.year,
				s.month, s.day, s.hour, s.minute, (long long)s.size, s.newData ? " new" : "", s.broken ? " broken" : "",
				s.iconKey.empty() ? "" : " icon");
		}
	}
	if (f.type == UtilityDialogType::OSK) {
		// Typed text never goes to a log (names, accounts, passwords): its length only.
		d += StringFromFormat(" osk desc=\"%s\" text=%d chars max=%d type=%08x lang=%d", OneLine(f.oskDesc).c_str(),
			CodePointCount(f.oskText), f.oskMaxLength, f.oskInputType, f.oskLanguage);
	}
	if (!f.url.empty())
		d += " url=" + f.url;
	if (f.busy)
		d += " busy";
	if (f.closing)
		d += " closing";
	return d;
}

void NoteFailureDialog(const NativeDialogFrame &f) {
	if (f.serial == 0) {
		// The dialog that told the player closed: the next failure starts afresh.
		if (g_failureSerial.exchange(0) != 0)
			g_saveFailure = 0;
		return;
	}
	if (f.type == UtilityDialogType::SAVEDATA && f.saveScreen == (int)NativeSaveScreen::SAVE_FAILED) {
		if (SaveFailure())
			g_failureSerial = f.serial;
		return;
	}
	if (f.type == UtilityDialogType::MSG && g_saveFailure) {
		std::lock_guard<std::mutex> guard(g_failureMutex);
		if (!g_failureText.empty() && f.text == g_failureText)
			g_failureSerial = f.serial;
	}
}

void OnFrame(const NativeDialogFrame &f) {
	NoteFailureDialog(f);
	const std::string d = Describe(f);
	INFO_LOG(Log::sceUtility, "nativeui: %s", d.c_str());
	{
		std::lock_guard<std::mutex> guard(g_logMutex);
		if (g_log) {
			fprintf(g_log, "%s\n", d.c_str());
			fflush(g_log);
		}
	}
	// Headless: the text typed for the keyboard, once per dialog.
	if (g_oskAnswer && f.type == UtilityDialogType::OSK && f.serial != 0 && f.serial != g_oskAnswered) {
		g_oskAnswered = f.serial;
		NativeDialog::Post(f.serial, NativeDialogInput::Text, -1, g_oskText);
	}
}

// English, French, German, Italian, Spanish, Japanese. %1: the save folder.
const char *const kSaveFailure[3][6] = {
	// disk full
	{"The game could not be saved: the disk is full.",
		"La partie n'a pas pu \xC3\xAAtre sauvegard\xC3\xA9" "e : le disque est plein.",
		"Das Spiel konnte nicht gespeichert werden: Der Datentr\xC3\xA4ger ist voll.",
		"Impossibile salvare la partita: il disco \xC3\xA8 pieno.",
		"No se pudo guardar la partida: el disco est\xC3\xA1 lleno.",
		"\xE3\x82\xBB\xE3\x83\xBC\xE3\x83\x96\xE3\x81\xA7\xE3\x81\x8D\xE3\x81\xBE\xE3\x81\x9B\xE3\x82\x93\xE3\x81\xA7\xE3\x81\x97\xE3\x81\x9F\xE3\x80\x82\xE3\x83\x87\xE3\x82\xA3\xE3\x82\xB9\xE3\x82\xAF\xE3\x81\xAE\xE7\xA9\xBA\xE3\x81\x8D\xE5\xAE\xB9\xE9\x87\x8F\xE3\x81\x8C\xE4\xB8\x8D\xE8\xB6\xB3\xE3\x81\x97\xE3\x81\xA6\xE3\x81\x84\xE3\x81\xBE\xE3\x81\x99\xE3\x80\x82"},
	// save folder cannot be written
	{"The game could not be saved: the save folder cannot be written (%1).",
		"La partie n'a pas pu \xC3\xAAtre sauvegard\xC3\xA9" "e : impossible d'\xC3\xA9" "crire dans le dossier de sauvegarde (%1).",
		"Das Spiel konnte nicht gespeichert werden: In den Speicherordner kann nicht geschrieben werden (%1).",
		"Impossibile salvare la partita: non \xC3\xA8 possibile scrivere nella cartella dei salvataggi (%1).",
		"No se pudo guardar la partida: no se puede escribir en la carpeta de datos guardados (%1).",
		"\xE3\x82\xBB\xE3\x83\xBC\xE3\x83\x96\xE3\x81\xA7\xE3\x81\x8D\xE3\x81\xBE\xE3\x81\x9B\xE3\x82\x93\xE3\x81\xA7\xE3\x81\x97\xE3\x81\x9F\xE3\x80\x82\xE3\x82\xBB\xE3\x83\xBC\xE3\x83\x96\xE3\x83\x95\xE3\x82\xA9\xE3\x83\xAB\xE3\x83\x80\xE3\x81\xAB\xE6\x9B\xB8\xE3\x81\x8D\xE8\xBE\xBC\xE3\x82\x81\xE3\x81\xBE\xE3\x81\x9B\xE3\x82\x93\xEF\xBC\x88%1\xEF\xBC\x89\xE3\x80\x82"},
	// other write error
	{"The game could not be saved. Check the save folder (%1).",
		"La partie n'a pas pu \xC3\xAAtre sauvegard\xC3\xA9" "e. V\xC3\xA9rifiez le dossier de sauvegarde (%1).",
		"Das Spiel konnte nicht gespeichert werden. Bitte den Speicherordner pr\xC3\xBC" "fen (%1).",
		"Impossibile salvare la partita. Controlla la cartella dei salvataggi (%1).",
		"No se pudo guardar la partida. Comprueba la carpeta de datos guardados (%1).",
		"\xE3\x82\xBB\xE3\x83\xBC\xE3\x83\x96\xE3\x81\xA7\xE3\x81\x8D\xE3\x81\xBE\xE3\x81\x9B\xE3\x82\x93\xE3\x81\xA7\xE3\x81\x97\xE3\x81\x9F\xE3\x80\x82\xE3\x82\xBB\xE3\x83\xBC\xE3\x83\x96\xE3\x83\x95\xE3\x82\xA9\xE3\x83\xAB\xE3\x83\x80\xE3\x82\x92\xE7\xA2\xBA\xE8\xAA\x8D\xE3\x81\x97\xE3\x81\xA6\xE3\x81\x8F\xE3\x81\xA0\xE3\x81\x95\xE3\x81\x84\xEF\xBC\x88%1\xEF\xBC\x89\xE3\x80\x82"},
};

int LangIndex(const std::string &lang) {
	static const char *const codes[] = {"en", "fr", "de", "it", "es", "ja"};
	for (int i = 0; i < 6; i++) {
		if (lang == codes[i])
			return i;
	}
	return 0;
}

// The game's messages after a failed save talk about a missing or unreadable save (its write
// error and missing Memory Stick share one text): those are the ones the reason replaces.
bool IsSaveProblem(const std::string &cls) {
	return cls == "no_save" || cls == "save_unreadable" || cls == "save_space" || cls == "disk_full" || cls == "save_required";
}

std::string Filter(UtilityDialogType type, const std::string &text) {
	std::string cls, lang;
	if (type == UtilityDialogType::MSG && WordingInfo(text, &cls, &lang) && IsSaveProblem(cls)) {
		const int reason = SaveFailure();
		if (reason) {
			const std::string message = SaveFailureText(reason, LangIndex(lang));
			std::lock_guard<std::mutex> guard(g_failureMutex);
			g_failureText = message;
			return message;
		}
	}
	return PcWording(text);
}

}  // namespace

void TestLog(const std::string &line) {
	std::lock_guard<std::mutex> guard(g_logMutex);
	if (g_log) {
		fprintf(g_log, "%s\n", line.c_str());
		fflush(g_log);
	}
}

int SaveFailure() {
#if NATIVEUI_HAVE_SAVE_FAILURE
	const int taken = (int)SavedataTakeWriteFailure();
	if (taken != 0) {
		g_saveFailure = taken;
		ERROR_LOG(Log::sceUtility, "nativeui: the last save failed (%s)", taken == 1 ? "disk full" : taken == 2 ? "save folder cannot be written" : "write error");
	}
#endif
	return g_saveFailure;
}

std::string SaveFailureText(int reason, int lang) {
	if (reason < 1 || reason > 3)
		return "";
	if (lang < 0 || lang > 5)
		lang = 0;
	std::string text = kSaveFailure[reason - 1][lang];
	const size_t at = text.find("%1");
	if (at != std::string::npos)
		text.replace(at, 2, GetSysDirectory(DIRECTORY_SAVEDATA).ToVisualString());
	return text;
}

void Enable(bool on, bool textHost) {
	if (!g_installed) {
		g_installed = true;
		NativeDialog::SetTextFilter(&Filter);
		NativeDialog::SetFrameListener(&OnFrame);
	}
	g_wanted = on;
	if (on) {
		// The network dialog reads the DNS table bundled in assets, not the copy on PPSSPP's server.
		g_Config.bDontDownloadInfraJson = true;
	}
	NativeDialog::SetTextHost(on && textHost);
	NativeDialog::SetEnabled(on);
	SetTextPatch(on);
	INFO_LOG(Log::sceUtility, "nativeui: native system dialogs %s%s, %d wording entries", on ? "on" : "off",
		on && textHost ? " (text entry by the product)" : "", WordingEntries());
}

}  // namespace nativeui

void mpo_nativeui_init() {
	// Test switches (headless); a product build has none and turns the native UI on itself.
	const char *on = mpo_test_env("MPO_NATIVEUI");
	const char *osk = mpo_test_env("MPO_NATIVEUI_OSK");
	const char *log = mpo_test_env("MPO_NATIVEUI_LOG");
	if (log && *log) {
		std::lock_guard<std::mutex> guard(nativeui::g_logMutex);
		if (!nativeui::g_log)
			nativeui::g_log = fopen(log, "a");
	}
	// A failure of an earlier boot is not this game's.
	nativeui::SaveFailure();
	nativeui::g_saveFailure = 0;
	nativeui::g_failureSerial = 0;
	nativeui::g_oskAnswer = osk != nullptr;
	nativeui::g_oskText = osk ? osk : "";
	nativeui::g_oskAnswered = 0;
	if (on && *on && *on != '0') {
		nativeui::Enable(true, osk != nullptr);
	}
	// Hooks are matched when a module loads: registered before the first boot's modules.
	if (nativeui::g_wanted) {
		nativeui::RegisterTextHooks();
		nativeui::RegisterKeyboardHook();
	}
}
