// MPO Host's version and the rule by which it compares the server's agent with the one it expects.
// One place for the number: the About page, the window's title, the saved logs' first line, res/app.rc.
#pragma once
#define MPOHOST_VERSION "build 1.00"
#define MPOHOST_VERSION_RC 1,0,0,0

#ifndef RC_INVOKED
#include <string>

namespace hostver {

// "build 1.00" -> 100, "build 1.02" -> 102 ("build 1.5" is 150); -1 when it is not a build.
inline long BuildCode(const std::string& v) {
    if (v.compare(0, 6, "build ") != 0) return -1;
    size_t i = 6;
    long major = 0, minor = 0;
    int nm = 0, nd = 0;
    while (i < v.size() && v[i] >= '0' && v[i] <= '9' && nm < 6) major = major * 10 + (v[i++] - '0'), ++nm;
    if (nm == 0) return -1;
    if (i < v.size() && v[i] == '.') {
        ++i;
        while (i < v.size() && v[i] >= '0' && v[i] <= '9' && nd < 2) minor = minor * 10 + (v[i++] - '0'), ++nd;
        if (nd == 0) return -1;
        if (nd == 1) minor *= 10;
    }
    if (i != v.size()) return -1;
    return major * 100 + minor;
}

// a older than b (builds by their number; anything that is not a build is older than every build)
inline bool Less(const std::string& a, const std::string& b) {
    const long x = BuildCode(a), y = BuildCode(b);
    if (x >= 0 && y >= 0) return x < y;
    return y >= 0 && x < 0;
}

}  // namespace hostver
#endif
