// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Test-only environment switches (headless runs, scenario tests, multi-instance tests).
// Product builds (MPO_PRODUCT, CMake option of the same name) compile every one of them out:
// mpo_test_env() returns nullptr there and the switch names are not in the binary.
// Use std::getenv directly only for platform paths (HOME, APPDATA, XDG_*, USERPROFILE).
#pragma once

#include <cstdlib>
#include <cstring>

// mpo_test_flag(): true when the switch is set to a non-zero number.
#ifdef MPO_PRODUCT
#define mpo_test_env(name) (static_cast<const char *>(nullptr))
#define mpo_test_flag(name) (false)
#else
#define mpo_test_env(name) (std::getenv(name))
#define mpo_test_flag(name) (std::getenv(name) && std::atoi(std::getenv(name)) != 0)
#endif

// MPO_TEST_NOHOOK=a,b,...: game hooks (hook names as in recomp.log) or hook parts left out, for
// timing bisection against the interpreter. The SetStage hook (MPO_STAGE_JUMP) always stays.
inline bool mpo_test_nohook(const char *name) {
#ifdef MPO_PRODUCT
	(void)name;
	return false;
#else
	const char *list = std::getenv("MPO_TEST_NOHOOK");
	if (!list || !name)
		return false;
	const size_t n = std::strlen(name);
	for (const char *p = list; *p;) {
		const char *e = std::strchr(p, ',');
		const size_t len = e ? (size_t)(e - p) : std::strlen(p);
		if (len == n && std::strncmp(p, name, n) == 0)
			return true;
		if (!e)
			break;
		p = e + 1;
	}
	return false;
#endif
}
