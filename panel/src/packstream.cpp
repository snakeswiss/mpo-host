// packstream.h
#include "packstream.h"
#include "platform.h"
#include "zipstore.h"
#include <cctype>
#include <cstring>
#include <ctime>
#include <functional>
#ifndef _WIN32
#include <sys/stat.h>
#endif

namespace {

// a file's mode on the server: its own on Linux; Windows keeps none, so a script (#!) or a Linux program (ELF) is executable
int ModeOf(const std::string& path) {
#ifndef _WIN32
    struct stat st;
    if (stat(path.c_str(), &st) == 0) return st.st_mode & 0777;
#endif
    char head[4] = {};
    if (FILE* f = plat::Open(path, "rb")) {
        if (fread(head, 1, 4, f) < 2) head[0] = 0;
        fclose(f);
    }
    return (head[0] == '#' && head[1] == '!') || !memcmp(head, "\x7f" "ELF", 4) ? 0755 : 0644;
}

std::string Header(const std::string& name, uint64_t size, int mode, char type) {
    std::string h(512, '\0');
    auto put = [&](size_t at, size_t n, const std::string& s) { h.replace(at, std::min(n, s.size()), s, 0, std::min(n, s.size())); };
    auto oct = [&](size_t at, int digits, uint64_t v) { char b[24]; snprintf(b, sizeof b, "%0*llo", digits, (unsigned long long)v); put(at, (size_t)digits, b); };
    put(0, 100, name);
    oct(100, 7, (uint64_t)mode); oct(108, 7, 0); oct(116, 7, 0);
    oct(124, 11, size); oct(136, 11, (uint64_t)time(nullptr));
    h[156] = type;
    put(257, 8, "ustar  ");                          // (GNU's: long names as 'L' entries)
    put(265, 32, "root"); put(297, 32, "root");
    h.replace(148, 8, "        ");
    unsigned sum = 0;
    for (unsigned char c : h) sum += c;
    char b[8];
    snprintf(b, sizeof b, "%06o", sum);
    h.replace(148, 7, std::string(b, 7));            // six digits, a NUL, then the space left there
    return h;
}

// a file's header, with an entry for its name before it when it is longer than a header holds
std::string Entry(const std::string& name, uint64_t size, int mode) {
    const char type = name.back() == '/' ? '5' : '0';
    if (name.size() < 100) return Header(name, size, mode, type);
    std::string l = name + '\0';
    const size_t n = l.size();
    l.resize((n + 511) / 512 * 512);
    return Header("././@LongLink", n, 0644, 'L') + l + Header(name.substr(0, 99), size, mode, type);
}

}  // namespace

PackStream::~PackStream() { if (f_) fclose(f_); }

std::string PackVersion(const std::string& path) {
    std::string at = path;
    if (plat::IsFile(path)) at.replace(at.size() >= 7 ? at.size() - 7 : 0, std::string::npos, ".version");      // (.tar.gz)
    else at = plat::Join(path, "VERSION");
    char line[128] = "";
    if (FILE* f = plat::Open(at, "rb")) { if (!fgets(line, sizeof line, f)) line[0] = 0; fclose(f); }
    std::string v;
    for (const char* c = line; *c && *c != '\n' && *c != '\r'; ++c)             // (as the agent gives its own)
        if (isalnum((unsigned char)*c) || strchr(" ._-", *c)) v += *c;
    return v;
}

bool PackStream::Open(const std::string& path) {
    if (plat::IsFile(path)) {
        gz_ = true;
        total_ = left_ = plat::FileSize(path);
        f_ = plat::Open(path, "rb");
        return f_ && total_ > 0;
    }
    if (!plat::IsFile(plat::Join(path, "install.sh"))) return false;
    std::function<void(const std::string&, const std::string&, int)> walk = [&](const std::string& dir, const std::string& rel, int depth) {
        for (const auto& n : plat::List(dir, false)) {
            const std::string local = plat::Join(dir, n);
            items_.push_back({local, rel + n, plat::FileSize(local), ModeOf(local)});
            ++files_;
        }
        if (depth > 60) { error_ = dir; return; }     // (a link that leads back into its own folder)
        for (const auto& n : plat::List(dir, true)) {
            if (n == "__pycache__") continue;
            const size_t before = items_.size();
            walk(plat::Join(dir, n), rel + n + "/", depth + 1);
            if (items_.size() == before) items_.push_back({"", rel + n + "/", 0, 0755});
        }
    };
    walk(path, "", 0);
    if (!error_.empty()) return false;
    for (const Item& i : items_) total_ += Entry(i.name, i.size, i.mode).size() + (i.size + 511) / 512 * 512;
    total_ += 1024;                                   // the end: two blocks of zeros
    return true;
}

bool PackStream::Next() {
    if (at_ >= items_.size()) {
        if (ended_ || gz_) return false;
        ended_ = true;
        pending_.assign(1024, '\0');
        pendingAt_ = 0;
        return true;
    }
    const Item& i = items_[at_++];
    if (!i.local.empty()) {
        f_ = plat::Open(i.local, "rb");
        if (!f_) { error_ = i.name; return false; }
    }
    pending_ = Entry(i.name, i.size, i.mode);
    pendingAt_ = 0;
    left_ = i.size;
    return true;
}

size_t PackStream::Read(char* to, size_t n) {
    size_t got = 0;
    while (got < n && error_.empty()) {
        if (pendingAt_ < pending_.size()) {
            const size_t k = std::min(n - got, pending_.size() - pendingAt_);
            memcpy(to + got, pending_.data() + pendingAt_, k);
            pendingAt_ += k;
            got += k;
            continue;
        }
        if (f_ && left_) {
            const size_t k = fread(to + got, 1, (size_t)std::min<uint64_t>(n - got, left_), f_);
            if (!k) { error_ = gz_ ? "server.tar.gz" : items_[at_ - 1].name; break; }      // (shorter than it was a moment ago)
            left_ -= k;
            got += k;
            continue;
        }
        if (f_) {
            fclose(f_);
            f_ = nullptr;
            if (gz_) break;
            pending_.assign((512 - items_[at_ - 1].size % 512) % 512, '\0');
            pendingAt_ = 0;
            continue;
        }
        if (!Next()) break;
    }
    return got;
}

std::string PackFile(const std::string& path, const std::string& name) {
    const bool folder = plat::IsDir(path);
    std::string data;
    if (FILE* f = plat::Open(folder ? plat::Join(path, name) : path, "rb")) {
        char b[1 << 16];
        while (const size_t k = fread(b, 1, sizeof b, f)) data.append(b, k);
        fclose(f);
    }
    if (folder) return data;
    FileList files;
    if (!UntarGz(data, files)) return "";
    for (auto& [n, text] : files) if (n == name || n == "./" + name) return std::move(text);
    return "";
}

int PackTo(const std::string& folder, const std::string& out) {
    PackStream p;
    if (!p.Open(folder)) { printf("pack: no package in %s %s\n", folder.c_str(), p.Error().c_str()); return 1; }
    FILE* f = plat::Open(out, "wb");
    if (!f) return 1;
    std::vector<char> b(1 << 16);
    uint64_t n = 0;
    bool ok = true;
    while (const size_t k = p.Read(b.data(), b.size())) { ok = ok && fwrite(b.data(), 1, k, f) == k; n += k; }
    ok = fclose(f) == 0 && ok && p.Error().empty() && n == p.Total();
    printf("pack: %d files, %llu bytes%s\n", p.Files(), (unsigned long long)n, ok ? "" : ", FAILED");
    return ok ? 0 : 1;
}
