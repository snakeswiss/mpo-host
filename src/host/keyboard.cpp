// SPDX-License-Identifier: GPL-2.0-or-later
// MPO Host: the on-screen keyboard answered field by field (the project's notes). The engine's test switch MPO_NATIVEUI_OSK
// types one text into every keyboard, so a host's password had to equal its id. Here each keyboard gets the text of
// its field: the account id, the password, the room's name, comment and password, the display name. The field is told
// by the game's own field record (its mode: 2 = password, 1 = the 128-character comment; its lengths) and by the title
// the game gives the keyboard, never by the order the screens come in. A field it cannot tell, or has no text for, is
// left to MPO_NATIVEUI_OSK as before. Answers are upper case (the game's fields keep upper case only: a lower-case
// comment stops Create Game) and keep only the characters the field keeps. No answer is ever logged.
#include "channel_layout.h"
#include "host_int.h"

#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include <string>

#include "Core/ELF/ParamSFO.h"
#include "Core/System.h"
#include "../nativeui/nativeui.h"

namespace mpohost {

namespace {

enum Kind { K_NONE, K_ACCOUNT_ID, K_ACCOUNT_PASSWORD, K_ROOM_NAME, K_ROOM_COMMENT, K_ROOM_PASSWORD, K_DISPLAY_NAME, K_COUNT };

const char *const kNames[K_COUNT] = {"none", "account id", "password", "room name", "room comment", "room password",
                                     "display name"};
// Where each answer comes from: the environment, or a KEY=VALUE line of --keyboard=FILE.
const char *const kKeys[K_COUNT] = {"", "HOST_ACCOUNT_ID", "HOST_ACCOUNT_PASSWORD", "HOST_ROOM_NAME", "HOST_ROOM_COMMENT",
                                    "HOST_ROOM_PASSWORD", "HOST_DISPLAY_NAME"};

std::string g_answer[K_COUNT];
bool g_have[K_COUNT] = {};
Kind g_lastName = K_NONE;      // the last name field answered: the password that follows belongs to it

std::string Upper(const std::string &s) {
	std::string o;
	for (unsigned char c : s)
		o += (char)std::toupper(c);
	return o;
}

bool Has(const std::string &hay, const char *needle) { return hay.find(needle) != std::string::npos; }

// The game's titles of its keyboards, upper case, in English, French, German, Italian and Spanish (the European discs
// carry all five; the Japanese titles are told by the field record alone).
bool TitleIs(const std::string &t, std::initializer_list<const char *> words) {
	for (const char *w : words)
		if (Has(t, w))
			return true;
	return false;
}

Kind Classify(const nativeui::OskQuestion &q, std::string *why) {
	const std::string t = Upper(q.desc);
	const int mode = q.field.valid ? q.field.mode : -1;
	char buf[96];
	snprintf(buf, sizeof buf, "mode %d, %d to %d", mode, q.field.valid ? q.field.minLength : 0, q.maxLength);
	*why = buf;
	if (mode == 4 || (mode < 0 && q.inputType == 0x1))
		return K_NONE;                                   // digits only: no field of ours
	if (mode == 1)
		return K_ROOM_COMMENT;                           // the game's one 128-character field
	if (TitleIs(t, {"COMMENT", "KOMMENTAR", "COMENTARIO"}))
		return K_ROOM_COMMENT;
	const bool secret = mode == 2;
	if (secret || TitleIs(t, {"PASSWORD", "MOT DE PASSE", "PASSWORT", "CONTRASE"})) {
		if (TitleIs(t, {"LOCK", "GAME", "ROOM", "PARTIE", "SPIEL", "PARTITA", "PARTIDA", "VERROU", "SPERRE", "BLOCC", "BLOQUEO"}))
			return K_ROOM_PASSWORD;
		if (TitleIs(t, {"ACCOUNT", "COMPTE", "KONTO", "CUENTA"}))
			return K_ACCOUNT_PASSWORD;
		// A password with a bare title: the one of the name field it follows (the log-in's id, or the room's name).
		return g_lastName == K_ROOM_NAME ? K_ROOM_PASSWORD : K_ACCOUNT_PASSWORD;
	}
	if (TitleIs(t, {"ACCOUNT", "COMPTE", "KONTO", "CUENTA", " ID", "ID "}) || t == "ID")
		return K_ACCOUNT_ID;
	if (TitleIs(t, {"HOST", "HÔTE", "HOTE", "GASTGEBER", "ANFITRI", "GAME NAME", "ROOM", "PARTIE", "SPIEL", "PARTITA", "PARTIDA"}))
		return K_ROOM_NAME;
	if (TitleIs(t, {"DISPLAY", "NICKNAME", "HANDLE", "PSEUDO", "ANZEIGE", "VISUALIZ", "APODO"}))
		return K_DISPLAY_NAME;
	return K_NONE;
}

// Upper case, only the characters the field keeps, at most its length.
std::string Fit(const std::string &v, const nativeui::OskQuestion &q, int *dropped) {
	const int mode = q.field.valid ? q.field.mode : 0;
	const std::u32string keep = nativeui::FieldCharacters(mode >= 0 && mode <= 3 ? mode : 0, g_paramSFO.GetDiscID());
	std::string o;
	*dropped = 0;
	for (unsigned char c : Upper(v)) {
		if (c >= 0x80 || keep.find((char32_t)c) == std::u32string::npos) {
			(*dropped)++;
			continue;
		}
		if ((int)o.size() >= q.maxLength && q.maxLength > 0) {
			(*dropped)++;
			continue;
		}
		o += (char)c;
	}
	return o;
}

bool Answer(const nativeui::OskQuestion &q, std::string *text) {
	std::string why;
	const Kind k = Classify(q, &why);
	if (k == K_NONE || !g_have[k]) {
		Log("keyboard: field \"%s\" (%s): %s, left to MPO_NATIVEUI_OSK", q.desc.c_str(), why.c_str(),
		    k == K_NONE ? "not one of ours" : "no text given for it");
		ChannelEvent(EV_KEYBOARD, "%s: left", kNames[k]);
		return false;
	}
	int dropped = 0;
	*text = Fit(g_answer[k], q, &dropped);
	if (k == K_ACCOUNT_ID || k == K_ROOM_NAME)
		g_lastName = k;
	const int minLength = q.field.valid ? q.field.minLength : 0;
	Log("keyboard: %s field \"%s\" (%s): answered, %d characters%s%s", kNames[k], q.desc.c_str(), why.c_str(),
	    (int)text->size(), dropped ? " (characters the field does not keep, or past its length, left out)" : "",
	    (int)text->size() < minLength ? " - SHORTER than the field's minimum" : "");
	ChannelEvent(EV_KEYBOARD, "%s: %d chars%s", kNames[k], (int)text->size(), dropped ? ", some left out" : "");
	return true;
}

void Take(Kind k, const char *v) {
	if (!v)
		return;
	g_answer[k] = v;
	g_have[k] = true;
}

}  // namespace

bool KeyboardInit(const std::string &option) {
	for (int k = 1; k < K_COUNT; k++) {
		Take((Kind)k, getenv(kKeys[k]));
		unsetenv(kKeys[k]);                             // not passed on to anything this process starts
	}
	// The file: --keyboard=FILE, else HOST_KEYBOARD_FILE (for launchers that pass the environment but no options).
	const char *envFile = getenv("HOST_KEYBOARD_FILE");
	const std::string file = !option.empty() ? option : envFile ? envFile : "";
	unsetenv("HOST_KEYBOARD_FILE");
	if (!file.empty()) {
		FILE *f = fopen(file.c_str(), "r");
		if (!f) {
			Log("keyboard: %s: cannot be read", file.c_str());
			return false;
		}
		char line[512];
		while (fgets(line, sizeof line, f)) {
			std::string l = line;
			while (!l.empty() && (l.back() == '\n' || l.back() == '\r'))
				l.pop_back();
			const size_t eq = l.find('=');
			if (eq == std::string::npos || l[0] == '#')
				continue;
			const std::string key = l.substr(0, eq);
			for (int k = 1; k < K_COUNT; k++)
				if (key == kKeys[k])
					Take((Kind)k, l.c_str() + eq + 1);
		}
		fclose(f);
	}
	std::string which;
	for (int k = 1; k < K_COUNT; k++)
		if (g_have[k])
			which += std::string(which.empty() ? "" : ", ") + kNames[k];
	if (!which.empty()) {
		nativeui::SetOskAnswerProvider(&Answer);
		Log("keyboard: answers for %s", which.c_str());
	}
	return true;
}

}  // namespace mpohost
