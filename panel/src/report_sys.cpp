// report.h: this PC's system, user and name.
#include "report.h"
#ifdef _WIN32
#include "platform.h"
#include <windows.h>
#include <lmcons.h>
#else
#include <pwd.h>
#include <sys/utsname.h>
#include <unistd.h>
#include <cstdio>
#include <cstdlib>
#endif

namespace report {
#ifdef _WIN32
static std::string Reg(const wchar_t* name) {
    wchar_t v[256];
    DWORD n = sizeof v;
    if (RegGetValueW(HKEY_LOCAL_MACHINE, L"SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion", name, RRF_RT_REG_SZ, nullptr, v, &n) != ERROR_SUCCESS) return {};
    return Narrow(v);
}

std::string System() {
    std::string name = Reg(L"ProductName");
    const std::string build = Reg(L"CurrentBuildNumber"), shown = Reg(L"DisplayVersion");
    // (Windows 11 still calls itself "Windows 10" there: its builds start at 22000; the servers' names are right)
    if (atoi(build.c_str()) >= 22000 && name.rfind("Windows 10", 0) == 0) name.replace(0, 10, "Windows 11");
    if (name.empty()) name = "Windows";
    // Wine (the tests on Linux) says so
    if (HMODULE nt = GetModuleHandleW(L"ntdll.dll")) if (GetProcAddress(nt, "wine_get_version")) name += " (Wine)";
    return name + (shown.empty() ? "" : " " + shown) + (build.empty() ? "" : " (build " + build + ")") + ", x86_64";
}
std::string UserName() {
    wchar_t v[UNLEN + 1];
    DWORD n = UNLEN + 1;
    return GetUserNameW(v, &n) ? Narrow(v) : std::string();
}
std::string ComputerName() {
    wchar_t v[MAX_COMPUTERNAME_LENGTH + 1];
    DWORD n = MAX_COMPUTERNAME_LENGTH + 1;
    return GetComputerNameW(v, &n) ? Narrow(v) : std::string();
}
#else
std::string System() {
    std::string name = "Linux";
    if (FILE* f = fopen("/etc/os-release", "rb")) {
        char l[512];
        while (fgets(l, sizeof l, f)) {
            std::string s = l;
            if (s.rfind("PRETTY_NAME=", 0) != 0) continue;
            s = s.substr(12);
            while (!s.empty() && (s.back() == '\n' || s.back() == '"')) s.pop_back();
            if (!s.empty() && s[0] == '"') s.erase(0, 1);
            if (!s.empty()) name = s;
        }
        fclose(f);
    }
    utsname u{};
    if (uname(&u) == 0) name += std::string(", ") + u.sysname + " " + u.release + ", " + u.machine;
    return name;
}
std::string UserName() { const passwd* p = getpwuid(getuid()); return p && p->pw_name ? p->pw_name : ""; }
std::string ComputerName() { char h[256] = ""; return gethostname(h, sizeof h - 1) == 0 ? h : ""; }
#endif
}  // namespace report
