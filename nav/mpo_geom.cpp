// MPO .geom reader (mpo_geom.h). Mirrors tools/mapaudit/geomfile.py of the project:
//   header: u32 magic, u32 size, u32 chunk count, u32; chunk entries of 12 bytes (u16 type, u16 0, u32 size, u32 offset)
//   type 0 collision grid: base f32 x3, sound table offset, steps, counts, radix (6 bytes a cell: s16 first descriptor,
//     8 type nibbles), descriptors (24 bytes: type, node count, chain size, ..., chain offset), chains of 16-byte nodes
//     (box 0x042004 with its polygon leaf child, polygon leaf 0x2012 with faces in the top byte, zones 0x802024 /
//     0x802044 ...); a face is a u64 of six 10-bit record indices (8-byte units from the face): 4 vertices (i16),
//     the normal (i16 * 32000), the translation (f32 x4); then u32 0, u32 material
//   type 6 locator tree: nodes (next, child, name, layout), position / rotation / scale records by the layout bits
#include "mpo_geom.h"
#include <algorithm>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <functional>
#include <map>
#include <set>
#include <tuple>
#include <unordered_map>

namespace mponav {
namespace {

struct Reader {
    const uint8_t* d;
    size_t n;
    bool ok = true;
    template <class T> T At(size_t off) {
        T v{};
        if (off + sizeof(T) > n) { ok = false; return v; }
        memcpy(&v, d + off, sizeof(T));
        return v;
    }
};

uint32_t NodeLen(uint32_t kind) {
    switch (kind) {
    case 0x042004: return 0x40;
    case 0x042005: return 0x90;
    case 0x802023: return 0x80;
    case 0x802024: return 0x40;
    case 0x802043: return 0xB0;
    case 0x802044: return 0x70;
    default: return 0;
    }
}

}  // namespace

uint32_t StrCode24(const char* s) {
    uint32_t h = 0;
    for (; *s; ++s) h = (((h << 5) | (h >> 19)) + (uint8_t)*s) & 0xFFFFFF;
    return h ? h : 1;
}

const Locator* Geom::Find(uint32_t name) const {
    for (const Locator& l : locators)
        if (l.name == name) return &l;
    return nullptr;
}

bool DecodeGeom(const uint8_t* data, size_t size, Geom& g, std::string& err) {
    g = Geom();
    Reader r{data, size};
    const uint32_t magic = r.At<uint32_t>(0), count = r.At<uint32_t>(8);
    if (!r.ok || magic != kGeomMagic) {
        char b[96];
        snprintf(b, sizeof b, "not an MPO .geom (magic %08x%s)", magic, magic == kGeomMagicPW ? ", the PW layout" : "");
        err = b;
        return false;
    }
    if (count > 64) { err = "chunk count"; return false; }
    uint32_t gridOff = 0, locOff = 0, locSize = 0;
    bool haveGrid = false;
    for (uint32_t k = 0; k < count; ++k) {
        const uint16_t type = r.At<uint16_t>(0x0C + 12 * k);
        const uint32_t sz = r.At<uint32_t>(0x0C + 12 * k + 4), off = r.At<uint32_t>(0x0C + 12 * k + 8);
        if (type == 0 && !haveGrid) { gridOff = off; haveGrid = true; }
        if (type == 6 && !locSize) { locOff = off; locSize = sz; }
    }
    if (!r.ok) { err = "truncated chunk table"; return false; }

    // ---- locator tree (type 6) ----
    if (locSize >= 16) {
        std::set<uint32_t> seen;
        // the tree in file order: a node, its children, then its next (depth first, as geomfile.py walks it)
        std::function<bool(uint32_t, uint32_t)> walk;
        int guard = 0;
        walk = [&](uint32_t off, uint32_t parent) -> bool {
            while (off) {
                if (++guard > 200000 || seen.count(off) || off < locOff || off >= locOff + locSize) return false;
                seen.insert(off);
                const uint32_t next = r.At<uint32_t>(off), child = r.At<uint32_t>(off + 4), name = r.At<uint32_t>(off + 8),
                               layout = r.At<uint32_t>(off + 12);
                if (!r.ok) return false;
                Locator l{};
                l.name = name; l.parent = parent;
                const uint32_t ip = layout & 0x3FF, ir = (layout >> 10) & 0x3FF;
                if (ip) { l.hasPos = true; for (int i = 0; i < 4; ++i) l.pos[i] = r.At<float>(off + 8 * ip + 4 * i); }
                if (ir) { l.hasRot = true; for (int i = 0; i < 4; ++i) l.rot[i] = r.At<uint16_t>(off + 8 * ir + 2 * i); }
                if (l.hasPos) g.locators.push_back(l);
                if (child && !walk(child, name)) return false;
                off = next;
            }
            return true;
        };
        if (!walk(locOff, 0) || !r.ok) { err = "bad locator tree"; return false; }
    }

    // ---- collision grid (type 0) ----
    if (!haveGrid) { err = "no collision grid"; return false; }
    const uint32_t o = gridOff;
    for (int i = 0; i < 3; ++i) g.gridBase[i] = r.At<float>(o + 4 * i);
    g.gridStep[0] = r.At<uint16_t>(o + 0x10); g.gridStep[1] = r.At<uint16_t>(o + 0x12); g.gridStep[2] = (int)r.At<uint32_t>(o + 0x14);
    g.gridN[0] = r.At<uint16_t>(o + 0x18); g.gridN[1] = r.At<uint16_t>(o + 0x1A); g.gridN[2] = (int)r.At<uint32_t>(o + 0x1C);
    const uint16_t rsize = r.At<uint16_t>(o + 0x26);
    const uint32_t radixOff = r.At<uint32_t>(o + 0x28), descOff = r.At<uint32_t>(o + 0x2C);
    if (!r.ok || rsize < 3 || rsize > 16) { err = "bad grid header"; return false; }
    const long long ncell = (long long)g.gridN[0] * g.gridN[1] * g.gridN[2];
    if (ncell <= 0 || ncell > 4000000) { err = "bad grid size"; return false; }
    std::set<uint32_t> descs;
    for (long long k = 0; k < ncell; ++k) {
        const size_t a = radixOff + (size_t)rsize * k;
        const int16_t first = r.At<int16_t>(a);
        if (first < 0 || first == 0x7FFF) continue;
        for (int t = 0; t < 2 * (rsize - 2); ++t) {
            const uint8_t v = (r.At<uint8_t>(a + 2 + t / 2) >> (4 * (t & 1))) & 0xF;
            if (v == 0xF) continue;
            // a type's descriptors run on until one has bit 0 of its type set (0x10 more, 0x11 last), as the game's
            // grid loader walks them (ULUS10290 0x86D64..0x86DB4; the project's notes)
            for (uint32_t j = (uint32_t)first + v, guard = 0; guard < 4096; ++j, ++guard) {
                descs.insert(j);
                const uint8_t dt = r.At<uint8_t>(descOff + 24 * j);
                if (!r.ok || (dt & 1)) break;
            }
        }
    }
    if (!r.ok) { err = "truncated radix"; return false; }
    // chains in the order of their first descriptor (as geomfile.py lists them: the first copy of a face is the one kept)
    std::vector<uint32_t> chains;
    std::set<uint32_t> chainSeen;
    for (uint32_t i : descs) {
        const uint32_t ptr = r.At<uint32_t>(descOff + 24 * i + 8);
        if (chainSeen.insert(ptr).second) chains.push_back(ptr);
    }
    if (!r.ok) { err = "truncated descriptors"; return false; }

    // distinct faces: key = rounded world vertices + material (tools/mapaudit/walkgraph.py unique_faces)
    std::map<std::tuple<long long, long long, long long, long long, long long, long long, long long, long long, long long, long long, long long, long long, uint32_t>, size_t> faceIndex;
    std::set<std::tuple<uint32_t, uint32_t, int, int, int>> zoneSeen;
    std::vector<uint32_t> instNodes;                           // 0x042005 nodes: placed objects
    auto parseNode = [&](uint32_t at, uint32_t& next, uint32_t& childAt) -> bool {
        const uint32_t flag = r.At<uint32_t>(at);
        const int32_t nxt = r.At<int32_t>(at + 4), sz = r.At<int32_t>(at + 12);
        if (!r.ok) return false;
        next = nxt ? at + 16 * nxt : 0;
        childAt = 0;
        if ((flag & 7) == 2) {                                  // polygon leaf
            const uint32_t nf = flag >> 24, fh = r.At<uint32_t>(at + 0x10);
            for (uint32_t s = 0; s < nf; ++s) {
                const uint32_t fo = at + 0x18 + 16 * s;
                const uint64_t b58 = r.At<uint64_t>(fo);
                const uint32_t mat = r.At<uint32_t>(fo + 12);
                uint32_t tg[6];
                for (int i = 0; i < 6; ++i) tg[i] = fo + 8 * (uint32_t)((b58 >> (10 * i)) & 0x3FF);
                Face f{};
                float tr[4];
                for (int i = 0; i < 4; ++i) tr[i] = r.At<float>(tg[5] + 4 * i);
                double w[4][3];
                for (int k = 0; k < 4; ++k)
                    for (int i = 0; i < 3; ++i) { w[k][i] = (double)r.At<int16_t>(tg[k] + 2 * i) + (double)tr[i]; f.v[k][i] = (float)w[k][i]; }
                for (int i = 0; i < 3; ++i) { f.nraw[i] = r.At<int16_t>(tg[4] + 2 * i); f.n[i] = f.nraw[i] / 32000.f; }
                f.mat = mat; f.facehash = fh;
                if (!r.ok) return false;
                ++g.faceRecords;
                // (round half to even on the exact sums, as Python's round() in walkgraph.unique_faces)
                auto R = [](double x) { return (long long)std::nearbyint(x); };
                const auto key = std::make_tuple(R(w[0][0]), R(w[0][1]), R(w[0][2]), R(w[1][0]), R(w[1][1]), R(w[1][2]), R(w[2][0]),
                                                 R(w[2][1]), R(w[2][2]), R(w[3][0]), R(w[3][1]), R(w[3][2]), mat);
                auto it = faceIndex.find(key);
                if (it == faceIndex.end()) {
                    f.records = 1;
                    faceIndex[key] = g.faces.size();
                    g.faces.push_back(f);
                } else {
                    g.faces[it->second].records++;
                }
            }
            return true;
        }
        const uint32_t kind = flag & 0xFFFFFF, len = NodeLen(kind);
        if (!len || !((flag >> 24) == 1 || kind == 0x802044)) return false;
        if (kind == 0x042005) instNodes.push_back(at);
        if (kind == 0x802024 || kind == 0x802044) {
            Zone z{};
            z.kind = kind; z.id = r.At<uint32_t>(at + 0x10);
            for (int i = 0; i < 3; ++i) { z.half[i] = r.At<float>(at + 0x18 + 4 * i); z.centre[i] = r.At<float>(at + 0x28 + 4 * i); }
            const auto zk = std::make_tuple(z.kind, z.id, (int)std::lround(z.centre[0]), (int)std::lround(z.centre[1]), (int)std::lround(z.centre[2]));
            if (!zoneSeen.count(zk)) { zoneSeen.insert(zk); g.zones.push_back(z); }
        }
        if (sz > 0) childAt = at + 16 * sz;
        return r.ok;
    };
    for (uint32_t ptr : chains) {
        uint32_t at = ptr;
        int guard = 0;
        while (at) {
            if (++guard > 100000) { err = "chain loop"; return false; }
            uint32_t next = 0, child = 0;
            if (!parseNode(at, next, child)) { char b[64]; snprintf(b, sizeof b, "bad chain node at 0x%x", at); err = b; return false; }
            if (child) {
                uint32_t n2 = 0, c2 = 0;
                if (!parseNode(child, n2, c2)) { char b[64]; snprintf(b, sizeof b, "bad child node at 0x%x", child); err = b; return false; }
            }
            at = next;
        }
    }
    // ---- placed objects (0x042005 nodes, as MGO1 Host's doll_geom reads its chunk 5 instances): at node + 0x18 the box (half
    // extents, attribute, centre), at + 0x38 a 4 x 4 matrix (row vectors: rows 0..2 the axes, row 3 the translation), at + 0x78
    // the object's first descriptor (in the object group, chunk type 1). The object's faces are local; placed once each even
    // when its node is copied into several cells
    std::set<std::vector<uint32_t>> instSeen;
    for (uint32_t at : instNodes) {
        const uint32_t ua = at + 0x18;
        std::vector<uint32_t> key;
        for (int i = 0; i < 16; ++i) key.push_back(r.At<uint32_t>(ua + 0x20 + 4 * i));
        uint32_t desc = r.At<uint32_t>(ua + 0x60);
        key.push_back(desc);
        if (!r.ok || !instSeen.insert(key).second) continue;
        float m[16];
        for (int i = 0; i < 16; ++i) m[i] = r.At<float>(ua + 0x20 + 4 * i);
        const int objId = ++g.objects;
        for (int dguard = 0; dguard < 64 && desc && desc + 24 <= size; ++dguard, desc += 24) {
            const uint8_t dtype = r.At<uint8_t>(desc);
            uint32_t at2 = r.At<uint32_t>(desc + 8);
            for (int guard = 0; at2 && guard < 4096; ++guard) {
                const uint32_t flag = r.At<uint32_t>(at2);
                const int32_t nxt = r.At<int32_t>(at2 + 4), sz = r.At<int32_t>(at2 + 12);
                if (!r.ok) break;
                const uint32_t leaf = (flag & 7) == 2 ? at2 : (sz > 0 ? at2 + 16 * sz : 0);
                const uint32_t lflag = leaf ? r.At<uint32_t>(leaf) : 0;
                if (leaf && (lflag & 7) == 2) {
                    const uint32_t nf = lflag >> 24, fh = r.At<uint32_t>(leaf + 0x10);
                    for (uint32_t s2 = 0; s2 < nf; ++s2) {
                        const uint32_t fo = leaf + 0x18 + 16 * s2;
                        const uint64_t b58 = r.At<uint64_t>(fo);
                        uint32_t tg[6];
                        for (int i = 0; i < 6; ++i) tg[i] = fo + 8 * (uint32_t)((b58 >> (10 * i)) & 0x3FF);
                        float tr[3];
                        for (int i = 0; i < 3; ++i) tr[i] = r.At<float>(tg[5] + 4 * i);
                        Face f{};
                        for (int k = 0; k < 4; ++k) {
                            double l[3];
                            for (int i = 0; i < 3; ++i) l[i] = (double)r.At<int16_t>(tg[k] + 2 * i) + tr[i];
                            for (int a = 0; a < 3; ++a) f.v[k][a] = (float)(l[0] * m[a] + l[1] * m[4 + a] + l[2] * m[8 + a] + m[12 + a]);
                        }
                        double n[3], nl = 0;
                        for (int a = 0; a < 3; ++a) {
                            const double x = r.At<int16_t>(tg[4]) / 32000.0, y = r.At<int16_t>(tg[4] + 2) / 32000.0, z = r.At<int16_t>(tg[4] + 4) / 32000.0;
                            n[a] = x * m[a] + y * m[4 + a] + z * m[8 + a];
                            nl += n[a] * n[a];
                        }
                        nl = std::sqrt(nl);
                        for (int a = 0; a < 3; ++a) { f.n[a] = nl > 1e-6 ? (float)(n[a] / nl) : 0.f; f.nraw[a] = (int16_t)std::lround(f.n[a] * 32000.0); }
                        f.mat = r.At<uint32_t>(fo + 12); f.facehash = fh; f.records = 1; f.object = objId;
                        if (!r.ok) break;
                        g.faces.push_back(f);
                        ++g.objectFaces;
                    }
                }
                if (nxt == 0) break;
                at2 += 16 * nxt;
            }
            if (dtype & 1) break;
        }
        if (!r.ok) { err = "bad placed object"; return false; }
    }
    if (g.faces.empty()) { err = "no faces"; return false; }
    for (int i = 0; i < 3; ++i) { g.bmin[i] = 1e30f; g.bmax[i] = -1e30f; }
    for (const Face& f : g.faces)
        for (int k = 0; k < 4; ++k)
            for (int i = 0; i < 3; ++i) { g.bmin[i] = std::fmin(g.bmin[i], f.v[k][i]); g.bmax[i] = std::fmax(g.bmax[i], f.v[k][i]); }
    return true;
}

bool InZone(const Geom& g, uint32_t id, const float* p) {
    for (const Zone& z : g.zones)
        if (z.id == id && std::fabs(p[0] - z.centre[0]) <= z.half[0] && std::fabs(p[1] - z.centre[1]) <= z.half[1] && std::fabs(p[2] - z.centre[2]) <= z.half[2])
            return true;
    return false;
}

bool LoadGeomFile(const std::string& path, Geom& out, std::string& err) {
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) { err = "cannot open " + path; return false; }
    std::vector<uint8_t> b;
    uint8_t buf[65536];
    size_t n;
    while ((n = fread(buf, 1, sizeof buf, f)) > 0) b.insert(b.end(), buf, buf + n);
    fclose(f);
    return DecodeGeom(b.data(), b.size(), out, err);
}

bool LoadStage(const std::string& dir, Geom& out, std::string& err) {
    if (!LoadGeomFile(dir + "/stage.geom", out, err)) return false;
    std::ifstream in(dir + "/objects.tsv");
    std::string line;
    while (std::getline(in, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream s(line);
        int obj; std::string mat;
        Face f{};
        if (!(s >> obj >> mat >> f.n[0] >> f.n[1] >> f.n[2])) { err = "damaged objects.tsv"; return false; }
        for (int k = 0; k < 4; ++k)
            for (int i = 0; i < 3; ++i)
                if (!(s >> f.v[k][i])) { err = "damaged objects.tsv"; return false; }
        for (int i = 0; i < 3; ++i) f.nraw[i] = (int16_t)(f.n[i] * 32000.f);
        f.mat = (uint32_t)std::strtoul(mat.c_str(), nullptr, 16);
        f.records = 1;
        f.object = -2;
        for (int k = 0; k < 4; ++k)
            for (int i = 0; i < 3; ++i) { out.bmin[i] = std::min(out.bmin[i], f.v[k][i]); out.bmax[i] = std::max(out.bmax[i], f.v[k][i]); }
        out.faces.push_back(f);
    }
    return true;
}

}  // namespace mponav
