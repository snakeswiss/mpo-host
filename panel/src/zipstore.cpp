// zipstore.h: deflate and inflate are stb_image_write's and stb_image's (stb_impl.cpp).
#include "zipstore.h"
#include "platform.h"
#include "stb_image.h"
#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <ctime>

extern "C" unsigned char* stbi_zlib_compress(unsigned char* data, int data_len, int* out_len, int quality);   // (stb_image_write.h
                                                                                                             // declares it in its implementation only)
namespace {

constexpr size_t kMaxFile = 256u << 20;

uint32_t Crc32(const char* p, size_t n) {
    static uint32_t t[256];
    static const bool made = [] {
        for (uint32_t i = 0; i < 256; ++i) { uint32_t c = i; for (int k = 0; k < 8; ++k) c = c & 1 ? 0xEDB88320u ^ (c >> 1) : c >> 1; t[i] = c; }
        return true;
    }();
    (void)made;
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; ++i) c = t[(c ^ (unsigned char)p[i]) & 0xFF] ^ (c >> 8);
    return c ^ 0xFFFFFFFFu;
}

void Le(std::string& o, uint32_t v, int bytes) { for (int i = 0; i < bytes; ++i) o += (char)((v >> (8 * i)) & 0xFF); }
uint32_t Rd(const std::string& s, size_t at, int bytes) {
    uint32_t v = 0;
    for (int i = 0; i < bytes; ++i) v |= (uint32_t)(unsigned char)s[at + i] << (8 * i);
    return v;
}

// raw deflate: the zlib stream without its 2 bytes of header and 4 of checksum; "" when it would not be smaller
std::string Deflate(const std::string& d) {
    if (d.size() < 64 || d.size() > kMaxFile) return {};
    int n = 0;
    unsigned char* z = stbi_zlib_compress((unsigned char*)d.data(), (int)d.size(), &n, 8);
    if (!z) return {};
    std::string o;
    if (n > 6 && (size_t)n - 6 < d.size()) o.assign((const char*)z + 2, (size_t)n - 6);
    free(z);
    return o;
}

bool Inflate(const char* p, size_t n, size_t guess, std::string& out) {
    if (!n || n > kMaxFile) return false;
    int len = 0;
    char* r = stbi_zlib_decode_malloc_guesssize_headerflag(p, (int)n, (int)std::min(std::max<size_t>(guess, 1024), kMaxFile), &len, 0);
    if (!r) return false;
    out.assign(r, (size_t)len);
    free(r);
    return true;
}

}  // namespace

std::string ZipFiles(const FileList& files, bool pack) {
    uint32_t dosTime = 0, dosDate = 0x21;                    // (1980-01-01 when the clock cannot be read)
    struct tm lt{};
    if (plat::LocalTime(time(nullptr), lt) && lt.tm_year >= 80) {
        dosTime = (uint32_t)(lt.tm_hour << 11 | lt.tm_min << 5 | lt.tm_sec / 2);
        dosDate = (uint32_t)((lt.tm_year - 80) << 9 | (lt.tm_mon + 1) << 5 | lt.tm_mday);
    }
    std::string zip, cd;
    for (const auto& [path, data] : files) {
        const std::string z = pack ? Deflate(data) : std::string();
        const uint32_t method = z.empty() ? 0 : 8, size = (uint32_t)data.size(), crc = Crc32(data.data(), data.size()), off = (uint32_t)zip.size();
        const std::string& body = z.empty() ? data : z;
        auto common = [&](std::string& o) {
            Le(o, 20, 2); Le(o, 0, 2); Le(o, method, 2); Le(o, dosTime, 2); Le(o, dosDate, 2);
            Le(o, crc, 4); Le(o, (uint32_t)body.size(), 4); Le(o, size, 4); Le(o, (uint32_t)path.size(), 2); Le(o, 0, 2);
        };
        Le(zip, 0x04034b50, 4); common(zip);
        zip += path; zip += body;
        Le(cd, 0x02014b50, 4); Le(cd, 20, 2); common(cd);
        Le(cd, 0, 2); Le(cd, 0, 2); Le(cd, 0, 2); Le(cd, 0, 4); Le(cd, off, 4);
        cd += path;
    }
    const uint32_t cdAt = (uint32_t)zip.size();
    zip += cd;
    Le(zip, 0x06054b50, 4); Le(zip, 0, 2); Le(zip, 0, 2); Le(zip, (uint32_t)files.size(), 2); Le(zip, (uint32_t)files.size(), 2);
    Le(zip, (uint32_t)cd.size(), 4); Le(zip, cdAt, 4); Le(zip, 0, 2);
    return zip;
}

bool UnzipFiles(const std::string& zip, FileList& files) {
    files.clear();
    if (zip.size() < 22) return false;
    const size_t end = zip.size() - 22;                      // (ZipFiles writes no comment)
    if (Rd(zip, end, 4) != 0x06054b50) return false;
    const uint32_t n = Rd(zip, end + 10, 2);
    size_t at = Rd(zip, end + 16, 4);
    for (uint32_t i = 0; i < n; ++i) {
        if (at + 46 > end || Rd(zip, at, 4) != 0x02014b50) return false;
        const uint32_t method = Rd(zip, at + 10, 2), crc = Rd(zip, at + 16, 4), csize = Rd(zip, at + 20, 4), size = Rd(zip, at + 24, 4);
        const uint32_t nameLen = Rd(zip, at + 28, 2), extra = Rd(zip, at + 30, 2), comment = Rd(zip, at + 32, 2), off = Rd(zip, at + 42, 4);
        if (at + 46 + nameLen > end || (size_t)off + 30 > zip.size() || Rd(zip, off, 4) != 0x04034b50) return false;
        const std::string name = zip.substr(at + 46, nameLen);
        const size_t body = (size_t)off + 30 + Rd(zip, off + 26, 2) + Rd(zip, off + 28, 2);
        if (body + csize > zip.size()) return false;
        std::string data;
        if (method == 0) data = zip.substr(body, csize);
        else if (method != 8 || !Inflate(zip.data() + body, csize, size, data)) return false;
        if (data.size() != size || Crc32(data.data(), data.size()) != crc) return false;
        files.push_back({name, std::move(data)});
        at += 46 + nameLen + extra + comment;
    }
    return true;
}

bool UntarGz(const std::string& gz, FileList& files) {
    files.clear();
    if (gz.size() < 18 || (unsigned char)gz[0] != 0x1f || (unsigned char)gz[1] != 0x8b || gz[2] != 8) return false;
    const int flags = (unsigned char)gz[3];
    size_t at = 10;
    if (flags & 4) { if (at + 2 > gz.size()) return false; at += 2 + Rd(gz, at, 2); }
    for (int bit : {8, 16})                                  // the file's name, a comment: up to a NUL
        if (flags & bit) { at = gz.find('\0', at); if (at == std::string::npos) return false; ++at; }
    if (flags & 2) at += 2;
    if (at + 8 >= gz.size()) return false;
    std::string tar;
    if (!Inflate(gz.data() + at, gz.size() - at - 8, Rd(gz, gz.size() - 4, 4), tar)) return false;
    if (tar.size() != Rd(gz, gz.size() - 4, 4) || Crc32(tar.data(), tar.size()) != Rd(gz, gz.size() - 8, 4)) return false;
    auto text = [&](size_t a, size_t n) { std::string s = tar.substr(a, n); const size_t z = s.find('\0'); if (z != std::string::npos) s.resize(z); return s; };
    std::string longName;
    for (size_t p = 0; p + 512 <= tar.size();) {
        if (!tar[p]) break;                                  // the end: blocks of zeros
        const uint64_t size = strtoull(text(p + 124, 12).c_str(), nullptr, 8);
        const char type = tar[p + 156];
        if (size > kMaxFile || p + 512 + size > tar.size()) return false;
        std::string name = text(p, 100);
        const std::string prefix = tar.compare(p + 257, 5, "ustar") == 0 && tar[p + 262] == '\0' ? text(p + 345, 155) : std::string();
        if (!prefix.empty()) name = prefix + "/" + name;
        if (type == 'L') longName = text(p + 512, (size_t)size);
        else if (type == 'x') {                              // pax: "<length> path=<name>\n"
            const std::string pax = tar.substr(p + 512, (size_t)size);
            const size_t k = pax.find(" path=");
            if (k != std::string::npos) longName = pax.substr(k + 6, pax.find('\n', k) - k - 6);
        } else {
            if (!longName.empty()) { name = longName; longName.clear(); }
            if (type == '0' || type == '\0') files.push_back({name, tar.substr(p + 512, (size_t)size)});
        }
        p += 512 + (size_t)((size + 511) / 512 * 512);
    }
    return true;
}

std::string FromBase64Text(const std::string& b64) {
    std::string out;
    out.reserve(b64.size() / 4 * 3);
    unsigned v = 0;
    int bits = 0;
    for (char c : b64) {
        const int d = c >= 'A' && c <= 'Z' ? c - 'A' : c >= 'a' && c <= 'z' ? c - 'a' + 26 : c >= '0' && c <= '9' ? c - '0' + 52 : c == '+' ? 62 : c == '/' ? 63 : -1;
        if (d < 0) continue;
        v = v << 6 | (unsigned)d;
        bits += 6;
        if (bits >= 8) { bits -= 8; out += (char)(v >> bits & 0xFF); }
    }
    return out;
}
