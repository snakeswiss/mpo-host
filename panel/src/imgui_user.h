// Dear ImGui's checks do not stop the program (no assertion box): they are written to checks.log in
// the settings folder (%APPDATA%\MPO Host on Windows), once per place (gui.cpp).
#pragma once
void MpoCheckFailed(const char* expr, const char* file, int line);
#define IM_ASSERT(_EXPR) do { if (!(_EXPR)) MpoCheckFailed(#_EXPR, __FILE__, __LINE__); } while (0)
