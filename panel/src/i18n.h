// The program's languages: MGO1 Host's eleven, in its order: English (the default), French, German, Italian, Spanish,
// Portuguese (Brazil), Russian, Japanese, Korean, Chinese (simplified, traditional); a text missing in one falls back to
// English.
#pragma once
#include <initializer_list>
#include <string>
#include <vector>

enum Lang { L_EN, L_FR, L_DE, L_IT, L_ES, L_PT, L_RU, L_JA, L_KO, L_ZHS, L_ZHT, L_COUNT };

extern const char* const kLangCodes[L_COUNT];
extern const char* const kLangNames[L_COUNT];

void SetLang(int lang);
int CurLang();
int LangFromCode(const std::string& code);
bool LangIsCjk();
const char* T(const char* key);
const char* TIn(int lang, const char* key);   // a key's text in a given language (a note shown in English when the
                                               // language's glyphs are missing)
std::string TF(const char* key, ...);          // T(key) as a printf format
bool HasKey(const char* key);
std::string AllText(int lang);                 // every string of a language (the font's glyphs)
// the strings of the keys that start with one of the prefixes (the glyphs a font draws only these needs)
std::string PrefixText(int lang, std::initializer_list<const char*> prefixes);
// a message carried as "@key|arg|arg" (the server side, SSH, the extraction): its text in the program's
// language, each argument that is itself "@key..." translated too; anything else as it is
std::string TrMsg(const std::string& m);
std::string Dec(double v, int places);          // a decimal number with the language's separator
