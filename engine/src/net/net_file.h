// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// File access with UTF-8 paths for src/net (converted to UTF-16 on Windows).
#pragma once

#include <cstdio>
#include <filesystem>
#include <string>

namespace mponet {

std::filesystem::path FsPath(const std::string &utf8);
FILE *OpenFileUtf8(const std::string &utf8, const char *mode);
bool ReadFileUtf8(const std::string &utf8, std::string *out);
// Writes <path>.part, then replaces <path>.
bool WriteFileUtf8(const std::string &utf8, const std::string &data);
bool MakeParentDirsUtf8(const std::string &utf8File);
bool RemoveAllUtf8(const std::string &utf8);

}  // namespace mponet
