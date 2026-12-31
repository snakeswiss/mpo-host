// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Used when the PPSSPP tree lacks 0001-net-override-hooks.patch: same API, no interception.
#include "net_hooks.h"

#include "Common/Log.h"
#include "Core/Config.h"
#include "Core/ConfigValues.h"
#include "net_rewrite.h"

namespace mponet {

namespace {
Config g_cfg = Preset("SaveMGO");
bool g_refused = false;
}

void Install(const Config &c) {
	g_cfg = c;
	WARN_LOG(Log::sceNet, "mponet: built without the PPSSPP net override patch, preset %s ignored", c.preset.c_str());
}

bool InstallFromFile(const std::string &iniPath) {
	Config c;
	bool ok = Load(iniPath, &c);
	Install(c);
	return ok;
}

const Config &Active() { return g_cfg; }

Stats GetStats() { return Stats(); }

// Without the hooks nothing can be intercepted; the state is kept so the frontend's API is the same.
void SetRefused(bool refused) { g_refused = refused; }
bool Refused() { return g_refused; }

void ForceAdhocLanOnly() {
	ApplyAdhocLanOnly(&g_Config.sProAdhocServer, &g_Config.iAdhocServerRelayMode,
		(int)AdhocServerRelayMode::AlwaysOff, &g_Config.sAdhocServerListUrl);
}

}  // namespace mponet
