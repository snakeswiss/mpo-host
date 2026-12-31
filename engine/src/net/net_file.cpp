// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
#include "net_file.h"

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace mponet {

#ifdef _WIN32
static std::wstring Widen(const std::string &s) {
	if (s.empty()) return std::wstring();
	int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), nullptr, 0);
	std::wstring w(n > 0 ? n : 0, L'\0');
	if (n > 0) MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), &w[0], n);
	return w;
}
#endif

std::filesystem::path FsPath(const std::string &utf8) {
#ifdef _WIN32
	return std::filesystem::path(Widen(utf8));
#else
	return std::filesystem::path(utf8);
#endif
}

FILE *OpenFileUtf8(const std::string &utf8, const char *mode) {
#ifdef _WIN32
	return _wfopen(Widen(utf8).c_str(), Widen(mode).c_str());
#else
	return fopen(utf8.c_str(), mode);
#endif
}

bool ReadFileUtf8(const std::string &utf8, std::string *out) {
	FILE *f = OpenFileUtf8(utf8, "rb");
	if (!f) return false;
	out->clear();
	char buf[65536];
	size_t n;
	while ((n = fread(buf, 1, sizeof(buf), f)) > 0) out->append(buf, n);
	bool ok = !ferror(f);
	fclose(f);
	return ok;
}

bool WriteFileUtf8(const std::string &utf8, const std::string &data) {
	std::string part = utf8 + ".part";
	FILE *f = OpenFileUtf8(part, "wb");
	if (!f) return false;
	bool ok = fwrite(data.data(), 1, data.size(), f) == data.size();
	ok = (fclose(f) == 0) && ok;
	if (ok) {
#ifdef _WIN32
		ok = MoveFileExW(Widen(part).c_str(), Widen(utf8).c_str(), MOVEFILE_REPLACE_EXISTING) != 0;
#else
		ok = rename(part.c_str(), utf8.c_str()) == 0;
#endif
	}
	if (!ok) {
		std::error_code ec;
		std::filesystem::remove(FsPath(part), ec);
	}
	return ok;
}

bool MakeParentDirsUtf8(const std::string &utf8File) {
	std::filesystem::path dir = FsPath(utf8File).parent_path();
	if (dir.empty()) return true;
	std::error_code ec;
	std::filesystem::create_directories(dir, ec);
	return std::filesystem::is_directory(dir, ec);
}

bool RemoveAllUtf8(const std::string &utf8) {
	std::error_code ec;
	std::filesystem::remove_all(FsPath(utf8), ec);
	return !ec;
}

}  // namespace mponet
