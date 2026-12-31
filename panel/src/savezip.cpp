// The owner's save folder (<DISC>NNN, as his PSP or PPSSPP made it) as a .zip for the server: the agent's save-add and
// install.sh --save (the project's notes). Stored entries, no compression: a save is a few hundred KB.
#include "savezip.h"
#include "platform.h"
#include "rules.h"
#include "zipstore.h"
#include <cctype>
#include <cstdio>
#include <utility>
#include <vector>

namespace {
bool ReadAll(const std::string& path, std::string& out, size_t most = 256u << 20) {
    FILE* f = plat::Open(path, "rb");
    if (!f) return false;
    char buf[65536];
    size_t n;
    while (out.size() <= most && (n = fread(buf, 1, sizeof buf, f)) > 0) out.append(buf, n);
    fclose(f);
    return true;
}

// every file under dir as "<prefix>/<relative path>"
bool Collect(const std::string& dir, const std::string& prefix, FileList& files, size_t& total) {
    for (const std::string& n : plat::List(dir, false)) {
        std::string data;
        if (!ReadAll(plat::Join(dir, n), data)) return false;
        total += data.size();
        if (total > 32u * 1024 * 1024) return false;
        files.push_back({prefix + "/" + n, std::move(data)});
    }
    for (const std::string& n : plat::List(dir, true))
        if (n != "." && n != ".." && !Collect(plat::Join(dir, n), prefix + "/" + n, files, total)) return false;
    return true;
}
}  // namespace

static std::string Trimmed(std::string folder) {
    while (folder.size() > 1 && (folder.back() == '/' || folder.back() == '\\')) folder.pop_back();
    return folder;
}
static std::string LastPart(const std::string& path) { const size_t cut = path.find_last_of("/\\"); return cut == std::string::npos ? path : path.substr(cut + 1); }

bool CheckSave(std::string folder, std::string& disc, std::string& why) {
    folder = Trimmed(folder);
    const std::string name = LastPart(folder);
    if (!plat::IsDir(folder)) { why = "@qs_save_read|" + folder; return false; }
    if (!plat::IsFile(plat::Join(folder, "PARAM.SFO"))) { why = "@qs_save_nosfo|" + name; return false; }
    std::string id;
    for (char c : name.substr(0, 9)) id += (char)toupper((unsigned char)c);
    const bool looksId = id.size() == 9 && isalpha((unsigned char)id[0]) && isdigit((unsigned char)id[4]) && isdigit((unsigned char)id[8]);
    if (disc.empty() && looksId) disc = id;
    if (disc.empty() || id != disc) { why = "@qs_save_wrong|" + name + "|" + (disc.empty() ? std::string("?") : disc); return false; }
    return true;
}

// the save folder (<DISC>NNN, holding PARAM.SFO) -> a .zip holding that folder; why: the program's message when it is not one
bool ZipSave(std::string folder, std::string& disc, std::string& zip, std::string& why) {
    if (!CheckSave(folder, disc, why)) return false;
    folder = Trimmed(folder);
    FileList files;
    size_t total = 0;
    if (!Collect(folder, LastPart(folder), files, total) || files.empty()) { why = "@qs_save_read|" + folder; return false; }
    zip = ZipFiles(files, false);
    return true;
}

// a map's folder: named after a custom map, with its data.cnf; a pack's stage/<map>.zip. Not deeper than a memory stick goes
static const size_t kMapsMax = 128u << 20;
static bool FindMaps(const std::string& dir, int depth, FileList& files, std::vector<std::string>& maps, size_t& total) {
    const auto take = [&](const std::string& from, const std::string& as) {
        std::string data;
        if (!ReadAll(from, data) || (total += data.size()) > kMapsMax) return false;
        files.push_back({as, std::move(data)});
        return true;
    };
    const auto has = [&](const std::string& m) { for (const std::string& x : maps) if (x == m) return true; return false; };
    const std::string name = LastPart(dir);
    if (CustomMapOf(name) && plat::IsFile(plat::Join(dir, "data.cnf"))) {
        if (has(name)) return true;
        maps.push_back(name);
        for (const std::string& n : plat::List(dir, false)) if (!take(plat::Join(dir, n), name + "/" + n)) return false;
        return true;
    }
    for (const std::string& n : plat::List(dir, false)) {
        const std::string m = n.size() > 4 && n.compare(n.size() - 4, 4, ".zip") == 0 ? n.substr(0, n.size() - 4) : "";
        if (m.empty() || !CustomMapOf(m) || has(m)) continue;
        maps.push_back(m);
        if (!take(plat::Join(dir, n), "stage/" + n)) return false;
    }
    if (depth < 6)
        for (const std::string& n : plat::List(dir, true))
            if (n != "." && n != ".." && !FindMaps(plat::Join(dir, n), depth + 1, files, maps, total)) return false;
    return true;
}

bool PackMaps(std::string path, std::string& pack, std::string& why) {
    path = Trimmed(plat::ExpandHome(path));
    if (plat::IsFile(path)) {
        pack.clear();
        if (!ReadAll(path, pack) || pack.empty() || pack.size() > kMapsMax) { why = "@e_maps_bad"; return false; }
        return true;
    }
    if (!plat::IsDir(path)) { why = "@qs_save_read|" + path; return false; }
    FileList files;
    std::vector<std::string> maps;
    size_t total = 0;
    if (!FindMaps(path, 0, files, maps, total)) { why = "@e_maps_bad"; return false; }
    if (maps.empty()) { why = "@e_maps_folder"; return false; }
    pack = ZipFiles(files, false);
    if (pack.size() > kMapsMax) { why = "@e_maps_bad"; return false; }
    return true;
}
