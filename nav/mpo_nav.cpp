// The bots' navigation mesh and line tests on an MPO stage (mpo_nav.h, the project's notes)
#include <cstdlib>
#include "mpo_nav.h"
#include "recast/Recast.h"
#include "recast/DetourCommon.h"
#include "recast/DetourNavMesh.h"
#include "recast/DetourNavMeshBuilder.h"
#include "recast/DetourNavMeshQuery.h"
#include <algorithm>
#include <cfloat>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <memory>

namespace mponav {

const char* AreaName(uint8_t a) {
    switch (a) {
    case AREA_STAND: return "stand";
    case AREA_CRAWL: return "crawl";
    case AREA_DROP: return "drop";
    case AREA_CLIMB: return "climb";
    case AREA_LADDER: return "ladder";
    case AREA_VAULT: return "vault";
    case AREA_LEAP: return "leap";
    default: return "?";
    }
}

namespace {

// the stage's triangles (each face's quad as two), binned over x / z
struct Soup {
    std::vector<float> v;                    // 9 floats a triangle
    std::vector<uint8_t> walk;               // RC_WALKABLE_AREA or RC_NULL_AREA
    std::vector<float> nrm;                  // the face's stored normal
    std::vector<uint32_t> mat;               // the face's material word
    float bmin[3], bmax[3];
    float bin = 2000.f;
    int bw = 0, bh = 0;
    std::vector<std::vector<int>> bins;
    mutable std::vector<uint32_t> stamp;
    mutable uint32_t query = 0;
    int Tris() const { return (int)walk.size(); }
    const float* V(int t, int k) const { return &v[9 * (size_t)t + 3 * k]; }
    template <class F> void Near(float x0, float z0, float x1, float z1, F f) const {
        const int ax = std::max(0, (int)((x0 - bmin[0]) / bin)), bx = std::min(bw - 1, (int)((x1 - bmin[0]) / bin));
        const int az = std::max(0, (int)((z0 - bmin[2]) / bin)), bz = std::min(bh - 1, (int)((z1 - bmin[2]) / bin));
        for (int z = az; z <= bz; ++z)
            for (int x = ax; x <= bx; ++x)
                for (int t : bins[(size_t)z * bw + x]) f(t);
    }
    // the triangles of the bins a segment crosses, each once; f returns true to stop
    template <class F> void Along(const float* p, const float* q, F f) const {
        if (stamp.size() != walk.size()) { stamp.assign(walk.size(), 0); query = 0; }
        if (++query == 0) { std::fill(stamp.begin(), stamp.end(), 0); query = 1; }
        const int ax = std::max(0, (int)((std::min(p[0], q[0]) - 1 - bmin[0]) / bin)), bx = std::min(bw - 1, (int)((std::max(p[0], q[0]) + 1 - bmin[0]) / bin));
        const int az = std::max(0, (int)((std::min(p[2], q[2]) - 1 - bmin[2]) / bin)), bz = std::min(bh - 1, (int)((std::max(p[2], q[2]) + 1 - bmin[2]) / bin));
        const float dx = q[0] - p[0], dz = q[2] - p[2];
        for (int z = az; z <= bz; ++z)
            for (int x = ax; x <= bx; ++x) {
                const float r0[2] = {bmin[0] + x * bin - 2.f, bmin[2] + z * bin - 2.f}, r1[2] = {r0[0] + bin + 4.f, r0[1] + bin + 4.f};
                float t0 = 0.f, t1 = 1.f; bool in = true;
                for (int k = 0; k < 2 && in; ++k) {
                    const float o = k ? p[2] : p[0], dd = k ? dz : dx;
                    if (std::fabs(dd) < 1e-6f) { if (o < r0[k] || o > r1[k]) in = false; continue; }
                    float a = (r0[k] - o) / dd, b = (r1[k] - o) / dd;
                    if (a > b) std::swap(a, b);
                    t0 = std::max(t0, a); t1 = std::min(t1, b);
                    if (t0 > t1) in = false;
                }
                if (!in) continue;
                for (int t : bins[(size_t)z * bw + x]) {
                    if (stamp[t] == query) continue;
                    stamp[t] = query;
                    if (f(t)) return;
                }
            }
    }
};

void MakeSoup(const Geom& g, float walkNy, Soup& s) {
    auto tri = [&](const Face& f, int a, int b, int c) {
        const float* p[3] = {f.v[a], f.v[b], f.v[c]};
        float e0[3], e1[3], n[3];
        for (int k = 0; k < 3; ++k) { e0[k] = p[1][k] - p[0][k]; e1[k] = p[2][k] - p[0][k]; }
        n[0] = e0[1] * e1[2] - e0[2] * e1[1]; n[1] = e0[2] * e1[0] - e0[0] * e1[2]; n[2] = e0[0] * e1[1] - e0[1] * e1[0];
        if (n[0] * n[0] + n[1] * n[1] + n[2] * n[2] < 1.f) return;   // degenerate
        for (int k = 0; k < 3; ++k) for (int i = 0; i < 3; ++i) s.v.push_back(p[k][i]);
        s.walk.push_back(f.n[1] >= walkNy && !SlidesOff(f.mat) ? RC_WALKABLE_AREA : RC_NULL_AREA);
        for (int i = 0; i < 3; ++i) s.nrm.push_back(f.n[i]);
        s.mat.push_back(f.mat);
    };
    for (const Face& f : g.faces) { tri(f, 0, 1, 2); tri(f, 0, 2, 3); }
    memcpy(s.bmin, g.bmin, sizeof s.bmin); memcpy(s.bmax, g.bmax, sizeof s.bmax);
    s.bw = std::max(1, (int)((s.bmax[0] - s.bmin[0]) / s.bin) + 1);
    s.bh = std::max(1, (int)((s.bmax[2] - s.bmin[2]) / s.bin) + 1);
    s.bins.assign((size_t)s.bw * s.bh, {});
    for (int t = 0; t < s.Tris(); ++t) {
        float x0 = 1e30f, x1 = -1e30f, z0 = 1e30f, z1 = -1e30f;
        for (int k = 0; k < 3; ++k) { x0 = std::min(x0, s.V(t, k)[0]); x1 = std::max(x1, s.V(t, k)[0]); z0 = std::min(z0, s.V(t, k)[2]); z1 = std::max(z1, s.V(t, k)[2]); }
        const int ax = std::max(0, (int)((x0 - s.bmin[0]) / s.bin)), bx = std::min(s.bw - 1, (int)((x1 - s.bmin[0]) / s.bin));
        const int az = std::max(0, (int)((z0 - s.bmin[2]) / s.bin)), bz = std::min(s.bh - 1, (int)((z1 - s.bmin[2]) / s.bin));
        for (int z = az; z <= bz; ++z)
            for (int x = ax; x <= bx; ++x) s.bins[(size_t)z * s.bw + x].push_back(t);
    }
}

inline bool Skip(const Soup& s, int t, LineKind k) {
    const uint32_t m = s.mat[t];
    switch (k) {
    case LINE_BULLET: return !StopsBullet(m);
    case LINE_WALK: return !HoldsWalker(m);
    case LINE_SIGHT: return !StopsCamera(m) && !StopsLock(m);
    case LINE_FIRE: return !StopsBullet(m) && !StopsCamera(m) && !StopsLock(m);
    case LINE_GRENADE: return !StopsGrenade(m);
    case LINE_ROCKET: return !StopsRocket(m);
    case LINE_CLIMB_WAY: return !StopsClimb(m);
    case LINE_CLIMB_FLOOR: return !ClimbFloor(m);
    default: return false;
    }
}

// Moller-Trumbore, the segment p -> q (both ends open by 1e-4)
inline bool TriHit(const Soup& s, int t, const float* p, const float* d, float* tt) {
    const float *a = s.V(t, 0), *b = s.V(t, 1), *c = s.V(t, 2);
    const float e1[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]}, e2[3] = {c[0] - a[0], c[1] - a[1], c[2] - a[2]};
    const float h[3] = {d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0]};
    const float det = e1[0] * h[0] + e1[1] * h[1] + e1[2] * h[2];
    if (std::fabs(det) < 1e-6f) return false;
    const float inv = 1.f / det;
    const float sv[3] = {p[0] - a[0], p[1] - a[1], p[2] - a[2]};
    const float u = inv * (sv[0] * h[0] + sv[1] * h[1] + sv[2] * h[2]);
    if (u < 0.f || u > 1.f) return false;
    const float qv[3] = {sv[1] * e1[2] - sv[2] * e1[1], sv[2] * e1[0] - sv[0] * e1[2], sv[0] * e1[1] - sv[1] * e1[0]};
    const float v = inv * (d[0] * qv[0] + d[1] * qv[1] + d[2] * qv[2]);
    if (v < 0.f || u + v > 1.f) return false;
    *tt = inv * (e2[0] * qv[0] + e2[1] * qv[1] + e2[2] * qv[2]);
    return *tt > 1e-4f && *tt < 1.f - 1e-4f;
}

bool SegmentHits(const Soup& s, const float* p, const float* q, LineKind k) {
    const float d[3] = {q[0] - p[0], q[1] - p[1], q[2] - p[2]};
    bool hit = false;
    s.Along(p, q, [&](int t) {
        float tt;
        if (!Skip(s, t, k) && TriHit(s, t, p, d, &tt)) hit = true;
        return hit;
    });
    return hit;
}

bool SegmentFirstHit(const Soup& s, const float* p, const float* q, float* tOut, float* nOut, uint32_t* matOut = nullptr, LineKind k = LINE_ALL) {
    const float d[3] = {q[0] - p[0], q[1] - p[1], q[2] - p[2]};
    float best = 2.f; int bestT = -1;
    s.Along(p, q, [&](int t) {
        float tt;
        if (!Skip(s, t, k) && TriHit(s, t, p, d, &tt) && tt < best) { best = tt; bestT = t; }
        return false;
    });
    if (bestT < 0) return false;
    *tOut = best;
    float n[3] = {s.nrm[3 * (size_t)bestT], s.nrm[3 * (size_t)bestT + 1], s.nrm[3 * (size_t)bestT + 2]};
    if (n[0] * d[0] + n[1] * d[1] + n[2] * d[2] > 0) for (float& x : n) x = -x;
    if (nOut) memcpy(nOut, n, sizeof n);
    if (matOut) *matOut = s.mat[bestT];
    return true;
}

// the heights of the soup's triangles over (x, z): calls f(y, t) for each triangle whose x / z projection holds the point
template <class F> void Column(const Soup& s, float x, float z, F f) {
    s.Near(x - 1, z - 1, x + 1, z + 1, [&](int t) {
        const float *a = s.V(t, 0), *b = s.V(t, 1), *c = s.V(t, 2);
        const float d = (b[2] - c[2]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[2] - c[2]);
        if (std::fabs(d) < 1e-3f) return;
        const float l1 = ((b[2] - c[2]) * (x - c[0]) + (c[0] - b[0]) * (z - c[2])) / d;
        const float l2 = ((c[2] - a[2]) * (x - c[0]) + (a[0] - c[0]) * (z - c[2])) / d;
        const float l3 = 1.f - l1 - l2;
        if (l1 < 0 || l2 < 0 || l3 < 0) return;
        f(l1 * a[1] + l2 * b[1] + l3 * c[1], t);
    });
}

float SoupGround(const Soup& s, const float* p, float maxDown, bool floorsOnly = false) {
    float best = -1e30f;
    Column(s, p[0], p[2], [&](float y, int t) {
        if (floorsOnly && (s.nrm[3 * (size_t)t + 1] < 0.5f || !HoldsWalker(s.mat[t]))) return;
        if (y <= p[1] + 1.f && y >= p[1] - maxDown && y > best) best = y;
    });
    return best;
}

// TRIANGLE at a wall (ClimbRule): the player stands at p (a point of the mesh's border), walks along (nx, nz) until the wall holds him and
// presses. True when he climbs; *top = the floor he climbs to.
bool Climbs(const Soup& s, const float* p, float nx, float nz, float* top) {
    using R = ClimbRule;
    const float from[3] = {p[0], p[1] + 300.f, p[2]};
    const float F0 = SoupGround(s, from, 700.f, true), F = F0 > -1e29f ? F0 : p[1];
    float wall = 1e30f;
    for (const float h : {200.f, 600.f, 1000.f}) {
        const float a[3] = {p[0] - nx * 100.f, F + h, p[2] - nz * 100.f}, b[3] = {p[0] + nx * 900.f, F + h, p[2] + nz * 900.f};
        float t;
        if (SegmentFirstHit(s, a, b, &t, nullptr, nullptr, LINE_WALK)) wall = std::min(wall, t * 1000.f - 100.f);
    }
    if (wall > 1e29f) return false;                                      // nothing to climb on
    const float go = wall - R::touch, c[2] = {p[0] + nx * go, p[2] + nz * go}, l[2] = {c[0] + nx * R::reach, c[1] + nz * R::reach};
    // he stands there: under a ceiling he lies, and the ball would start above it (n01kai's space under the floor: 57 s
    // before a climb that the game does not give)
    const float h0[3] = {c[0], F + 300.f, c[1]}, h1[3] = {c[0], F + R::eye + R::ball, c[1]};
    if (SegmentHits(s, h0, h1, LINE_WALK)) return false;
    // the ball's way: its middle, its two sides, its top and bottom, each as far as the ball reaches
    for (int k = 0; k < 5; ++k) {
        const float side = k == 1 ? R::ball : k == 2 ? -R::ball : 0.f, dy = k == 3 ? R::ball : k == 4 ? -R::ball : 0.f, more = k == 0 ? R::ball : 0.f;
        const float a[3] = {c[0] - nz * side, F + R::eye + dy, c[1] + nx * side};
        const float b[3] = {l[0] - nz * side + nx * more, F + R::over + dy, l[1] + nx * side + nz * more};
        if (SegmentHits(s, a, b, LINE_CLIMB_WAY)) return false;
    }
    const float a[3] = {l[0], F + R::over, l[1]}, b[3] = {l[0], F + R::low - 5.f, l[1]};     // (a top of just 700 counts)
    float t;
    if (!SegmentFirstHit(s, a, b, &t, nullptr, nullptr, LINE_CLIMB_FLOOR)) return false;
    *top = a[1] + (b[1] - a[1]) * t;
    return true;
}

struct TileBuild {
    rcPolyMesh* pmesh = nullptr;
    rcPolyMeshDetail* dmesh = nullptr;
    int tx = 0, ty = 0;
    ~TileBuild() { rcFreePolyMesh(pmesh); rcFreePolyMeshDetail(dmesh); }
};

struct Link { float a[3], b[3]; uint8_t area; uint16_t flags; bool both = false; };

size_t PolyIndex(const dtNavMesh* m, dtPolyRef r) {
    unsigned salt, it, ip;
    m->decodePolyId(r, salt, it, ip);
    return (size_t)it * m->getParams()->maxPolys + ip;
}

// Per polygon: is there a way from it to the main floor (the largest floor joined by plain edges)?
std::vector<bool> ReachesMain(const dtNavMesh* m) {
    const size_t n = (size_t)m->getMaxTiles() * m->getParams()->maxPolys;
    std::vector<std::vector<uint32_t>> from(n), plain(n);
    std::vector<uint32_t> ground;
    for (int t = 0; t < m->getMaxTiles(); ++t) {
        const dtMeshTile* tile = m->getTile(t);
        if (!tile || !tile->header) continue;
        const dtPolyRef base = m->getPolyRefBase(tile);
        for (int i = 0; i < tile->header->polyCount; ++i) {
            const dtPoly& p = tile->polys[i];
            const uint32_t u = (uint32_t)PolyIndex(m, base | (dtPolyRef)i);
            const bool g = p.getType() == DT_POLYTYPE_GROUND;
            if (g) ground.push_back(u);
            for (unsigned k = p.firstLink; k != DT_NULL_LINK; k = tile->links[k].next) {
                const dtPolyRef r = tile->links[k].ref;
                const dtMeshTile* ot; const dtPoly* op;
                if (!r || dtStatusFailed(m->getTileAndPolyByRef(r, &ot, &op))) continue;
                const uint32_t v = (uint32_t)PolyIndex(m, r);
                from[v].push_back(u);
                if (g && op->getType() == DT_POLYTYPE_GROUND) plain[u].push_back(v);
            }
        }
    }
    auto flood = [&](const std::vector<std::vector<uint32_t>>& e, uint32_t s, std::vector<bool>& seen) {
        std::vector<uint32_t> st{s};
        size_t c = 0;
        seen[s] = true;
        while (!st.empty()) {
            const uint32_t u = st.back(); st.pop_back(); ++c;
            for (uint32_t v : e[u]) if (!seen[v]) { seen[v] = true; st.push_back(v); }
        }
        return c;
    };
    std::vector<bool> seen(n), back(n);
    size_t best = 0; uint32_t main = 0;
    for (uint32_t u : ground) if (!seen[u]) { const size_t c = flood(plain, u, seen); if (c > best) { best = c; main = u; } }
    if (best) flood(from, main, back);
    return back;
}

uint16_t FlagsOf(uint8_t area) {
    switch (area) {
    case AREA_STAND: return NF_STAND;
    case AREA_CRAWL: return NF_CRAWL;
    case AREA_DROP: return NF_DROP;
    case AREA_CLIMB: return NF_CLIMB;
    case AREA_LADDER: return NF_LADDER;
    case AREA_VAULT: return NF_VAULT;
    case AREA_LEAP: return NF_LEAP;
    default: return 0;
    }
}

// posture by the clearance over each walkable span, spread over the radius (a low ceiling's edge is crawled under before the
// head reaches it)
void MarkPostures(rcCompactHeightfield& chf, const NavConfig& c, int radiusCells) {
    const int stand = (int)std::ceil(c.standHeight / c.ch);
    for (int i = 0; i < chf.spanCount; ++i) {
        if (chf.areas[i] == RC_NULL_AREA) continue;
        chf.areas[i] = chf.spans[i].h >= std::min(stand, 255) ? AREA_STAND : AREA_CRAWL;
    }
    std::vector<uint8_t> next(chf.areas, chf.areas + chf.spanCount);
    for (int pass = 0; pass < radiusCells; ++pass) {
        for (int y = 0; y < chf.height; ++y)
            for (int x = 0; x < chf.width; ++x) {
                const rcCompactCell& cell = chf.cells[x + y * chf.width];
                for (int i = (int)cell.index, ni = (int)(cell.index + cell.count); i < ni; ++i) {
                    if (chf.areas[i] == RC_NULL_AREA) continue;
                    uint8_t a = chf.areas[i];
                    const rcCompactSpan& s = chf.spans[i];
                    for (int dir = 0; dir < 4; ++dir) {
                        if (rcGetCon(s, dir) == RC_NOT_CONNECTED) continue;
                        const int ax = x + rcGetDirOffsetX(dir), ay = y + rcGetDirOffsetY(dir);
                        const int ai = (int)chf.cells[ax + ay * chf.width].index + rcGetCon(s, dir);
                        if (chf.areas[ai] == AREA_CRAWL) a = AREA_CRAWL;
                    }
                    next[i] = a;
                }
            }
        std::copy(next.begin(), next.end(), chf.areas);
    }
}

// the floor within 1.5 m of an objective point kept walkable against the erosion (MGO1 doll_nav: a ledge's KEROTAN)
void KeepNear(rcCompactHeightfield& chf, const std::vector<unsigned char>& before, const std::vector<std::array<float, 3>>& pts) {
    const float r = 1500.f;
    for (const auto& o : pts) {
        if (o[0] + r < chf.bmin[0] || o[0] - r > chf.bmax[0] || o[2] + r < chf.bmin[2] || o[2] - r > chf.bmax[2]) continue;
        const int x0 = std::max(0, (int)((o[0] - r - chf.bmin[0]) / chf.cs)), x1 = std::min(chf.width - 1, (int)((o[0] + r - chf.bmin[0]) / chf.cs));
        const int z0 = std::max(0, (int)((o[2] - r - chf.bmin[2]) / chf.cs)), z1 = std::min(chf.height - 1, (int)((o[2] + r - chf.bmin[2]) / chf.cs));
        for (int z = z0; z <= z1; ++z)
            for (int x = x0; x <= x1; ++x) {
                const float wx = chf.bmin[0] + (x + 0.5f) * chf.cs, wz = chf.bmin[2] + (z + 0.5f) * chf.cs;
                if (std::hypot(wx - o[0], wz - o[2]) > r) continue;
                const rcCompactCell& cell = chf.cells[x + z * chf.width];
                for (int i = (int)cell.index, n = (int)(cell.index + cell.count); i < n; ++i) {
                    const float wy = chf.bmin[1] + chf.spans[i].y * chf.ch;
                    if (wy < o[1] - 2500.f || wy > o[1] + 1000.f) continue;
                    if (chf.areas[i] == RC_NULL_AREA && before[i] != RC_NULL_AREA) chf.areas[i] = before[i];
                }
            }
    }
}

}  // namespace

struct NavMesh::Soups { Soup s; };

NavMesh::NavMesh() {}
NavMesh::~NavMesh() {
    if (query_) dtFreeNavMeshQuery(query_);
    if (mesh_) dtFreeNavMesh(mesh_);
    delete filter_;
    delete soups_;
}

int NavMesh::SoupTriangles() const { return soups_ ? soups_->s.Tris() : 0; }

void NavMesh::Finish(dtNavMesh* mesh) {
    if (query_) dtFreeNavMeshQuery(query_);
    if (mesh_ && mesh_ != mesh) dtFreeNavMesh(mesh_);
    mesh_ = mesh;
    query_ = dtAllocNavMeshQuery();
    query_->init(mesh_, 65535);
    delete filter_;
    filter_ = new dtQueryFilter();
    filter_->setIncludeFlags(0xFFFF);
    filter_->setAreaCost(AREA_STAND, 1.0f);
    filter_->setAreaCost(AREA_CRAWL, 4.0f);      // crawling 700 to 1,000 units/s against 3,900 running
    filter_->setAreaCost(AREA_DROP, 1.5f);
    filter_->setAreaCost(AREA_LEAP, FallRule::leapCost);
    filter_->setAreaCost(AREA_CLIMB, 3.0f);
    filter_->setAreaCost(AREA_VAULT, 3.0f);
    filter_->setAreaCost(AREA_LADDER, 5.0f);     // (MGO1 doll_nav: taken and climbed, no shot meanwhile)
    Components();
}

bool NavMesh::Build(const Geom& g, const NavConfig& c, const std::vector<std::array<float, 3>>& keep, const std::vector<LadderDef>& ladders,
                    std::string& log) {
    cfg_ = c;
    delete soups_;
    soups_ = new Soups();
    Soup& soup = soups_->s;
    MakeSoup(g, c.walkNy, soup);
    rcContext ctx(false);
    rcConfig rc{};
    rc.cs = c.cs; rc.ch = c.ch;
    rc.walkableSlopeAngle = std::acos(c.walkNy) * 180.f / 3.14159265f;
    rc.walkableHeight = (int)std::ceil(c.crawlHeight / c.ch);
    rc.walkableClimb = (int)std::floor(c.climb / c.ch);
    rc.walkableRadius = (int)std::ceil(c.radius / c.cs);
    rc.maxEdgeLen = (int)(12000.f / c.cs);
    rc.maxSimplificationError = 1.3f;
    rc.minRegionArea = 4 * 4;                // (a 1,000 x 1,000 block's top keeps 8 x 8 cells or fewer after the erosion)
    rc.mergeRegionArea = 20 * 20;
    rc.maxVertsPerPoly = 6;
    rc.tileSize = c.tileCells;
    rc.borderSize = rc.walkableRadius + 3;
    rc.width = rc.tileSize + rc.borderSize * 2;
    rc.height = rc.tileSize + rc.borderSize * 2;
    rc.detailSampleDist = c.cs * 6;
    rc.detailSampleMaxError = c.ch;
    float bmin[3], bmax[3];
    memcpy(bmin, g.bmin, sizeof bmin); memcpy(bmax, g.bmax, sizeof bmax);
    int gw = 0, gh = 0;
    rcCalcGridSize(bmin, bmax, c.cs, &gw, &gh);
    const int tw = (gw + rc.tileSize - 1) / rc.tileSize, th = (gh + rc.tileSize - 1) / rc.tileSize;
    const float tcs = rc.tileSize * c.cs;

    // pass 1: the tiles' polygons
    std::vector<std::unique_ptr<TileBuild>> built;
    std::vector<float> tv;
    std::vector<int> ti;
    std::vector<uint8_t> ta;
    std::vector<char> seen(soup.Tris(), 0);
    int clampedTiles = 0;                                             // tiles whose heights do not fit the spans (their top cut)
    for (int ty = 0; ty < th; ++ty)
        for (int tx = 0; tx < tw; ++tx) {
            const float tbmin[3] = {bmin[0] + tx * tcs, bmin[1] - 100.f, bmin[2] + ty * tcs};
            const float tbmax[3] = {bmin[0] + (tx + 1) * tcs, bmax[1] + 100.f, bmin[2] + (ty + 1) * tcs};
            memcpy(rc.bmin, tbmin, sizeof tbmin); memcpy(rc.bmax, tbmax, sizeof tbmax);
            rc.bmin[0] -= rc.borderSize * c.cs; rc.bmin[2] -= rc.borderSize * c.cs;
            rc.bmax[0] += rc.borderSize * c.cs; rc.bmax[2] += rc.borderSize * c.cs;
            tv.clear(); ti.clear(); ta.clear();
            std::fill(seen.begin(), seen.end(), 0);
            float ylo = 1e30f, yhi = -1e30f;
            soup.Near(rc.bmin[0], rc.bmin[2], rc.bmax[0], rc.bmax[2], [&](int t) {
                if (seen[t]) return;
                seen[t] = 1;
                if (Skip(soup, t, LINE_WALK)) return;                 // a rim, a doorway or a drawn face: not there for a walker (the project's notes)
                const int base = (int)tv.size() / 3;
                for (int k = 0; k < 3; ++k) {
                    tv.insert(tv.end(), soup.V(t, k), soup.V(t, k) + 3); ti.push_back(base + k);
                    ylo = std::min(ylo, soup.V(t, k)[1]); yhi = std::max(yhi, soup.V(t, k)[1]);
                }
                ta.push_back(soup.walk[t]);
            });
            if (ta.empty()) continue;
            // the tile's own height range (the spans hold 13 bits of height: 81,910 units at ch 10)
            rc.bmin[1] = ylo - 100.f; rc.bmax[1] = yhi + c.standHeight + 100.f;
            if (rc.bmax[1] > rc.bmin[1] + (RC_SPAN_MAX_HEIGHT - 1) * c.ch) { rc.bmax[1] = rc.bmin[1] + (RC_SPAN_MAX_HEIGHT - 1) * c.ch; ++clampedTiles; }
            rcHeightfield* hf = rcAllocHeightfield();
            rcCompactHeightfield* chf = rcAllocCompactHeightfield();
            rcContourSet* cset = rcAllocContourSet();
            auto freeAll = [&]() { rcFreeHeightField(hf); rcFreeCompactHeightfield(chf); rcFreeContourSet(cset); };
            if (!rcCreateHeightfield(&ctx, *hf, rc.width, rc.height, rc.bmin, rc.bmax, rc.cs, rc.ch) ||
                !rcRasterizeTriangles(&ctx, tv.data(), (int)tv.size() / 3, ti.data(), ta.data(), (int)ta.size(), *hf, rc.walkableClimb)) { freeAll(); continue; }
            // a low thing without a floor on top (a kerb, a rail) is stepped over up to 400, not up to the step's 520: a crawl space's ceiling is
            // 500 over its floor, and the filter would make a floor of it, inside the block above (smgo n16's Kerotan, 22/12)
            rcFilterLowHangingWalkableObstacles(&ctx, std::min(rc.walkableClimb, (int)(kLowThing / c.ch)), *hf);
            rcFilterLedgeSpans(&ctx, rc.walkableHeight, rc.walkableClimb, *hf);
            rcFilterWalkableLowHeightSpans(&ctx, rc.walkableHeight, *hf);
            if (!rcBuildCompactHeightfield(&ctx, rc.walkableHeight, rc.walkableClimb, *hf, *chf)) { freeAll(); continue; }
            std::vector<unsigned char> before;
            if (!keep.empty()) before.assign(chf->areas, chf->areas + chf->spanCount);
            if (!rcErodeWalkableArea(&ctx, rc.walkableRadius, *chf)) { freeAll(); continue; }
            if (!before.empty()) KeepNear(*chf, before, keep);
            MarkPostures(*chf, c, rc.walkableRadius);
            auto tb = std::make_unique<TileBuild>();
            tb->tx = tx; tb->ty = ty;
            tb->pmesh = rcAllocPolyMesh(); tb->dmesh = rcAllocPolyMeshDetail();
            const bool ok = rcBuildDistanceField(&ctx, *chf) && rcBuildRegions(&ctx, *chf, rc.borderSize, rc.minRegionArea, rc.mergeRegionArea) &&
                            rcBuildContours(&ctx, *chf, rc.maxSimplificationError, rc.maxEdgeLen, *cset) && rcBuildPolyMesh(&ctx, *cset, rc.maxVertsPerPoly, *tb->pmesh) &&
                            tb->pmesh->npolys > 0 && rcBuildPolyMeshDetail(&ctx, *tb->pmesh, *chf, rc.detailSampleDist, rc.detailSampleMaxError, *tb->dmesh);
            freeAll();
            if (!ok) continue;
            for (int i = 0; i < tb->pmesh->npolys; ++i) tb->pmesh->flags[i] = FlagsOf(tb->pmesh->areas[i]);
            built.push_back(std::move(tb));
        }
    if (built.empty()) { log = "navigation: no walkable surface"; return false; }

    auto makeMesh = [&](dtNavMesh*& mesh, const std::vector<Link>& links, int& linkCount) -> bool {
        if (mesh) dtFreeNavMesh(mesh);
        mesh = dtAllocNavMesh();
        dtNavMeshParams mp{};
        memcpy(mp.orig, bmin, sizeof bmin);
        mp.tileWidth = tcs; mp.tileHeight = tcs;
        int tileBits = 1;
        while ((1 << tileBits) < tw * th) ++tileBits;
        tileBits = std::min(tileBits, 14);
        mp.maxTiles = 1 << tileBits;
        mp.maxPolys = 1 << (22 - tileBits);
        if (dtStatusFailed(mesh->init(&mp))) return false;
        linkCount = 0;
        for (auto& tb : built) {
            const float tx0 = bmin[0] + tb->tx * tcs, tz0 = bmin[2] + tb->ty * tcs;
            std::vector<float> lv, lr; std::vector<uint16_t> lf; std::vector<uint8_t> la, ld; std::vector<unsigned> lu;
            for (size_t k = 0; k < links.size(); ++k) {
                const Link& l = links[k];
                if (l.a[0] < tx0 || l.a[0] >= tx0 + tcs || l.a[2] < tz0 || l.a[2] >= tz0 + tcs) continue;
                lv.insert(lv.end(), l.a, l.a + 3); lv.insert(lv.end(), l.b, l.b + 3);
                lr.push_back(c.radius * 0.6f); lf.push_back(l.flags); la.push_back(l.area); ld.push_back(l.both ? DT_OFFMESH_CON_BIDIR : 0);
                lu.push_back((unsigned)k);
            }
            dtNavMeshCreateParams p{};
            const rcPolyMesh& pm = *tb->pmesh; const rcPolyMeshDetail& dm = *tb->dmesh;
            p.verts = pm.verts; p.vertCount = pm.nverts; p.polys = pm.polys; p.polyAreas = pm.areas; p.polyFlags = pm.flags;
            p.polyCount = pm.npolys; p.nvp = pm.nvp;
            p.detailMeshes = dm.meshes; p.detailVerts = dm.verts; p.detailVertsCount = dm.nverts; p.detailTris = dm.tris; p.detailTriCount = dm.ntris;
            p.offMeshConVerts = lv.empty() ? nullptr : lv.data(); p.offMeshConRad = lr.empty() ? nullptr : lr.data();
            p.offMeshConFlags = lf.empty() ? nullptr : lf.data(); p.offMeshConAreas = la.empty() ? nullptr : la.data();
            p.offMeshConDir = ld.empty() ? nullptr : ld.data(); p.offMeshConUserID = lu.empty() ? nullptr : lu.data();
            p.offMeshConCount = (int)la.size();
            p.walkableHeight = c.crawlHeight; p.walkableRadius = c.radius;
            // half the step: Detour joins the polygons on both sides of a tile's border up to TWICE this height apart (overlapSlabs), so a crawl
            // space was joined to the top of the block 1,000 over it (smgo n16, 22/12)
            p.walkableClimb = c.climb * 0.5f;
            p.tileX = tb->tx; p.tileY = tb->ty; p.tileLayer = 0;
            rcVcopy(p.bmin, pm.bmin); rcVcopy(p.bmax, pm.bmax);
            p.cs = rc.cs; p.ch = rc.ch; p.buildBvTree = true;
            unsigned char* data = nullptr; int size = 0;
            if (!dtCreateNavMeshData(&p, &data, &size)) continue;
            if (dtStatusFailed(mesh->addTile(data, size, DT_TILE_FREE_DATA, 0, nullptr))) { dtFree(data); continue; }
            linkCount += (int)la.size();
        }
        return true;
    };
    dtNavMesh* mesh = nullptr;
    int nl = 0;
    if (!makeMesh(mesh, {}, nl)) { log = "navigation: Detour refused the mesh"; return false; }
    dtNavMeshQuery* q = dtAllocNavMeshQuery();
    q->init(mesh, 4096);
    dtQueryFilter all;
    all.setIncludeFlags(0xFFFF);

    // pass 2: the ledges. A boundary edge of the mesh whose outside has, below, a walkable floor within dropMax (a drop, one
    // way) or, above, one within climbUpMax (a climb with the action button), the way between clear of the collision
    std::vector<Link> links;
    const float out = 2.f * c.radius + 250.f;                         // past both erosions (the ledge's, the floor's)
    std::vector<float> taken;
    std::vector<char> takenUp;
    int stEdges = 0, stFound = 0, stBlocked = 0, drops = 0, climbs = 0, vaultDowns = 0;
    auto nearTaken = [&](const float* p, bool up) {
        for (size_t k = 0; k < taken.size(); k += 3)
            if ((!up || takenUp[k / 3]) && std::fabs(taken[k] - p[0]) < 1200.f && std::fabs(taken[k + 2] - p[2]) < 1200.f && std::fabs(taken[k + 1] - p[1]) < 500.f) return true;
        return false;
    };
    auto boundaryEdges = [&](auto fn) {
        for (int i = 0; i < mesh->getMaxTiles(); ++i) {
            const dtMeshTile* tile = ((const dtNavMesh*)mesh)->getTile(i);
            if (!tile || !tile->header) continue;
            for (int pi = 0; pi < tile->header->polyCount; ++pi) {
                const dtPoly& poly = tile->polys[pi];
                if (poly.getType() != DT_POLYTYPE_GROUND) continue;
                float cen[3] = {0, 0, 0};
                for (int k = 0; k < poly.vertCount; ++k) rcVadd(cen, cen, &tile->verts[poly.verts[k] * 3]);
                for (int k = 0; k < 3; ++k) cen[k] /= poly.vertCount;
                for (int e = 0; e < poly.vertCount; ++e) {
                    if (poly.neis[e] != 0) continue;
                    const float* va = &tile->verts[poly.verts[e] * 3];
                    const float* vb = &tile->verts[poly.verts[(e + 1) % poly.vertCount] * 3];
                    const float ex = vb[0] - va[0], ez = vb[2] - va[2], el = std::sqrt(ex * ex + ez * ez);
                    if (el < 100.f) continue;
                    float nx = ez / el, nz = -ex / el;
                    const float mx = (va[0] + vb[0]) * 0.5f, mz = (va[2] + vb[2]) * 0.5f;
                    if ((cen[0] - mx) * nx + (cen[2] - mz) * nz > 0) { nx = -nx; nz = -nz; }
                    fn(va, vb, ex, ez, el, nx, nz, poly.getArea());
                }
            }
        }
    };
    // a second turn looks between the first turn's places (a way out narrower than the edge: REX's head on n21); it adds a link
    // only where none is near
    // the last turn takes the falls that cost LIFE (FallRule), after every free way is known
    struct Turn { float every; bool leap; };
    for (const Turn turn : {Turn{1500.f, false}, Turn{400.f, false}, Turn{1500.f, true}})
    boundaryEdges([&](const float* va, const float* vb, float ex, float ez, float el, float nx, float nz, uint8_t area) {
        ++stEdges;
        const int samples = std::max(1, (int)(el / turn.every));
        for (int si = 0; si < samples; ++si) {
            const float t = (si + 0.5f) / samples;
            float p[3] = {va[0] + ex * t, va[1] + (vb[1] - va[1]) * t, va[2] + ez * t};
            dtPolyRef ref = 0; float snap[3];
            const float ext0[3] = {300.f, 600.f, 300.f};
            if (dtStatusFailed(q->findNearestPoly(p, ext0, &all, &ref, snap)) || !ref) continue;
            p[1] = snap[1];
            // probes at three distances past the edge (a small block's top keeps only a few cells after the erosion: KILLHOUSE B's
            // stairs of 1,000 x 1,000 blocks)
            bool linked = false;
            for (float D : {out - 150.f, out, out + 200.f}) {
            if (linked) break;
            const float probe[3] = {p[0] + nx * D, p[1], p[2] + nz * D};
            for (int pass = 1; pass >= 0; --pass) {                     // the climb first, then the drop
                const bool up = pass == 1;
                if (up && (turn.leap || area != AREA_STAND)) continue;          // TRIANGLE climbs standing only
                // (the mesh's heights are up to a few ch off the faces: the window is widened by 60, the faces decide below)
                const float lo = up ? p[1] + ClimbRule::low - 60.f : p[1] - (turn.leap ? FallRule::leapMax : c.dropMax) - 60.f;
                const float hi = up ? p[1] + c.climbUpMax + 60.f : p[1] - c.climb - 10.f;
                const float qc[3] = {probe[0], (lo + hi) * 0.5f, probe[2]}, qe[3] = {150.f, (hi - lo) * 0.5f, 150.f};
                dtPolyRef cand[32]; int nc = 0;
                q->queryPolygons(qc, qe, &all, cand, &nc, 32);
                float bestY = up ? 1e30f : -1e30f; bool found = false;
                for (int k = 0; k < nc; ++k) {
                    float h = 0;
                    if (dtStatusFailed(q->getPolyHeight(cand[k], probe, &h)) || h < lo || h > hi) continue;
                    if (up ? h < bestY : h > bestY) { bestY = h; found = true; }
                }
                if (!found) continue;
                if (turn.leap && bestY > p[1] - c.dropMax - 60.f) continue;   // a free drop, or one whose way is held: the turns before
                ++stFound;
                if (nearTaken(p, up)) continue;
                const float best[3] = {probe[0], bestY, probe[2]};
                if (up) {                                               // the game's own rule decides, on the faces
                    float top = 0.f;
                    if (!Climbs(soup, p, nx, nz, &top) || std::fabs(top - best[1]) > 200.f) { ++stBlocked; continue; }
                }
                // the way over: from above the edge out over the probe, then down (or up) to the floor; on the line and 0.3 m to
                // each side, against the faces that hold a walker. A drop whose way is clear above but held at the feet (a low rim)
                // is taken with the action button (over it and down), not by walking off
                const float top = std::max(p[1], best[1]) + 900.f;
                bool blocked = false, thruOnly = false;
                for (int pass2 = 0; !up && pass2 < 2; ++pass2) {
                    bool bl = false;
                    for (int side = -1; side <= 1 && !bl; ++side) {
                        const float ox = ex / el * 300.f * side, oz = ez / el * 300.f * side;
                        const float a0[3] = {p[0] - nx * 100.f + ox, top, p[2] - nz * 100.f + oz}, a1[3] = {probe[0] + ox, top, probe[2] + oz};
                        const float b1[3] = {probe[0] + ox, best[1] + 300.f, probe[2] + oz};
                        const float c0[3] = {p[0] - nx * 100.f + ox, p[1] + 300.f, p[2] - nz * 100.f + oz};
                        // a drop walked off: the walk at the feet's height (a rim 300 over the floor stops a walk, not a fall)
                        const float d0[3] = {p[0] - nx * 100.f + ox, p[1] + 120.f, p[2] - nz * 100.f + oz}, d1[3] = {probe[0] + ox, p[1] + 120.f, probe[2] + oz};
                        bl = SegmentHits(soup, a0, a1, LINE_WALK) || SegmentHits(soup, a1, b1, LINE_WALK) || SegmentHits(soup, c0, a0, LINE_WALK) ||
                             (!up && pass2 == 1 && SegmentHits(soup, d0, d1, LINE_WALK));
                    }
                    if (pass2 == 0) blocked = bl; else thruOnly = bl;
                }
                // a drop walked off standing: room for his height all the way to the place over the landing. A slab a metre over the
                // floor lets nobody through who stands (HELIPORT's towers: the way led through a gap of 1,000 into the shaft behind it;
                // whoever took it climbed the roof instead and fell off its far side). From 880 up: what is lower
                // stands in the way and is climbed over (GHOST FACTORY's crates of 750 at the upper deck's edge)
                if (!up && area == AREA_STAND && !blocked) {
                    for (float d = 0.f; d <= D && !blocked; d += 100.f) {
                        const float h0[3] = {p[0] + nx * d, p[1] + 880.f, p[2] + nz * d}, h1[3] = {h0[0], p[1] + DropRoom, h0[2]};
                        blocked = SegmentHits(soup, h0, h1, LINE_WALK);
                    }
                    for (float h : {1000.f, 1200.f, DropRoom}) for (int side = -1; side <= 1 && !blocked; ++side) {
                        const float ox = ex / el * 300.f * side, oz = ez / el * 300.f * side;
                        const float g0[3] = {p[0] + ox, p[1] + h, p[2] + oz}, g1[3] = {probe[0] + ox, p[1] + h, probe[2] + oz};
                        blocked = SegmentHits(soup, g0, g1, LINE_WALK);
                    }
                }
                if (blocked) { ++stBlocked; continue; }
                Link l;
                memcpy(l.a, p, sizeof p); memcpy(l.b, best, sizeof best);
                l.area = up ? AREA_CLIMB : thruOnly ? AREA_VAULT : turn.leap ? AREA_LEAP : AREA_DROP; l.flags = FlagsOf(l.area);
                links.push_back(l);
                if (up) ++climbs; else if (thruOnly) ++vaultDowns; else ++drops;
                taken.insert(taken.end(), p, p + 3);
                takenUp.push_back(up ? 1 : 0);
                linked = true;
                break;
            }
            }
        }
    });

    // pass 3: over a block (area vault). A boundary edge with, beyond an obstacle too narrow for polygons of its own (thickMax at most, its
    // near face within 0.7 m) that the player climbs by the game's rule (Climbs), a floor
    // from vaultDownMax lower to climb higher, 0.9 to 2.4 m out: the obstacle's profile (rays 100 apart from 250 to 2,450
    // over the floors, on the line and 0.3 m to each side) must show a top under vaultTopMax and nothing above it
    int vaults = 0, stCross = 0;
    {
        float kH[23];
        const int nH = 23;
        for (int k = 0; k < nH; ++k) kH[k] = 250.f + 100.f * k;
        static const float kOut[] = {900.f, 1100.f, 1300.f, 1600.f, 2000.f, 2400.f};
        std::vector<float> ends;
        auto nearEnd = [&](const float* p) {
            for (size_t k = 0; k < ends.size(); k += 3)
                if (std::fabs(ends[k] - p[0]) < 1500.f && std::fabs(ends[k + 2] - p[2]) < 1500.f && std::fabs(ends[k + 1] - p[1]) < 700.f) return true;
            return false;
        };
        boundaryEdges([&](const float* va, const float* vb, float ex, float ez, float el, float nx, float nz, uint8_t area) {
            if (area != AREA_STAND) return;
            const float sx = ex / el, sz = ez / el;
            const int samples = std::max(1, (int)(el / 400.f));
            for (int si = 0; si < samples; ++si) {
                const float t = (si + 0.5f) / samples;
                float p[3] = {va[0] + ex * t, va[1] + (vb[1] - va[1]) * t, va[2] + ez * t};
                dtPolyRef ref = 0; float snap[3];
                const float ext0[3] = {300.f, 600.f, 300.f};
                if (dtStatusFailed(q->findNearestPoly(p, ext0, &all, &ref, snap)) || !ref) continue;
                p[1] = snap[1];
                ++stCross;
                if (nearEnd(p)) continue;
                float qf[3]; bool found = false;
                for (float D : kOut) {
                    const float probe[3] = {p[0] + nx * D, p[1], p[2] + nz * D};
                    const float lo = p[1] - c.vaultDownMax, hi = p[1] + c.climb;
                    const float qc[3] = {probe[0], (lo + hi) * 0.5f, probe[2]}, qe[3] = {120.f, (hi - lo) * 0.5f, 120.f};
                    dtPolyRef cand[32]; int nc = 0;
                    q->queryPolygons(qc, qe, &all, cand, &nc, 32);
                    float bestY = 1e30f;
                    for (int k = 0; k < nc; ++k) {
                        float h = 0;
                        if (cand[k] == ref || dtStatusFailed(q->getPolyHeight(cand[k], probe, &h)) || h < lo || h > hi) continue;
                        if (std::fabs(h - p[1]) < std::fabs(bestY - p[1])) bestY = h;
                    }
                    if (bestY < 1e29f) { qf[0] = probe[0]; qf[1] = bestY; qf[2] = probe[2]; found = true; break; }
                }
                if (!found) continue;
                // already joined on the mesh (a way round within twice the straight distance): not a vault
                bool clear[23];
                for (int k = 0; k < nH; ++k) {
                    clear[k] = true;
                    for (int side = -1; side <= 1 && clear[k]; ++side) {
                        const float ox = sx * 300.f * side, oz = sz * 300.f * side;
                        const float a[3] = {p[0] - nx * 100.f + ox, p[1] + kH[k], p[2] - nz * 100.f + oz};
                        const float b[3] = {qf[0] + nx * 100.f + ox, std::max(qf[1], p[1]) + kH[k], qf[2] + nz * 100.f + oz};
                        if (SegmentHits(soup, a, b, LINE_WALK)) clear[k] = false;
                    }
                }
                if (clear[0] || clear[1]) continue;                          // nothing at the bottom
                int firstClear = -1;
                for (int k = 2; k < nH; ++k) if (clear[k]) { firstClear = k; break; }
                if (firstClear < 0) continue;
                bool open = true;
                for (int k = firstClear; k < nH; ++k) if (!clear[k]) open = false;
                const float sill = kH[firstClear - 1] + 50.f;
                if (!open || sill > c.vaultTopMax) continue;
                const float a35[3] = {p[0] - nx * 100.f, p[1] + 350.f, p[2] - nz * 100.f};
                const float b35[3] = {qf[0] + nx * 100.f, std::max(qf[1], p[1]) + 350.f, qf[2] + nz * 100.f};
                const float len = std::sqrt((b35[0] - a35[0]) * (b35[0] - a35[0]) + (b35[2] - a35[2]) * (b35[2] - a35[2]));
                float ta = 0, tb = 0, nA[3], nB[3];
                if (!SegmentFirstHit(soup, a35, b35, &ta, nA, nullptr, LINE_WALK) || !SegmentFirstHit(soup, b35, a35, &tb, nB, nullptr, LINE_WALK)) continue;
                const float nearAt = ta * len - 100.f, thick = (1.f - ta - tb) * len;
                if (nearAt > 700.f || thick > c.thickMax || thick < -50.f) continue;
                float top = 0.f;
                if (!Climbs(soup, p, nx, nz, &top)) continue;            // (a thin wall, or no floor on it: TRIANGLE presses him to it)
                if (nearEnd(qf)) continue;
                Link l;
                memcpy(l.a, p, sizeof p); memcpy(l.b, qf, sizeof qf);
                l.area = AREA_VAULT; l.flags = NF_VAULT; l.both = qf[1] >= p[1] - c.climb && Climbs(soup, qf, -nx, -nz, &top);   // (over it and down: one way)
                links.push_back(l);
                ends.insert(ends.end(), p, p + 3); ends.insert(ends.end(), qf, qf + 3);
                ++vaults;
            }
        });
    }
    // the ladders: a link both ways between the floor at the foot volume and the floor at the top volume
    int ladderLinks = 0;
    for (const LadderDef& L : ladders) {
        const float ext[3] = {600.f, 800.f, 600.f};
        const float fp[3] = {L.foot[0], L.foot[1] + 50.f, L.foot[2]}, tp[3] = {L.top[0], L.top[1] + 50.f, L.top[2]};
        dtPolyRef fr = 0, tr = 0; float fm[3], tm[3];
        if (dtStatusFailed(q->findNearestPoly(fp, ext, &all, &fr, fm)) || !fr || dtStatusFailed(q->findNearestPoly(tp, ext, &all, &tr, tm)) || !tr) continue;
        Link l; memcpy(l.a, fm, sizeof fm); memcpy(l.b, tm, sizeof tm); l.area = AREA_LADDER; l.flags = NF_LADDER; l.both = true;
        links.push_back(l);
        ++ladderLinks;
    }
    dtFreeNavMeshQuery(q);
    if (!makeMesh(mesh, links, nl)) { dtFreeNavMesh(mesh); log = "navigation: Detour refused the mesh with links"; return false; }
    // NAV_CLOSE_POCKETS=1: no link into floor without a way back (the inside of a closed thing: over its rim and never out)
    int pocketLinks = 0;
    if (const char* e = getenv("NAV_CLOSE_POCKETS"); e && *e == '1') {
        std::vector<bool> back = ReachesMain(mesh);
        dtNavMeshQuery* q2 = dtAllocNavMeshQuery();
        q2->init(mesh, 4096);
        std::vector<Link> keep;
        for (const Link& l : links) {
            const float ext[3] = {c.radius, 300.f, c.radius};
            dtPolyRef ra = 0, rb = 0; float m[3];
            q2->findNearestPoly(l.a, ext, &all, &ra, m);
            q2->findNearestPoly(l.b, ext, &all, &rb, m);
            if (ra && rb && back[PolyIndex(mesh, ra)] && !back[PolyIndex(mesh, rb)]) { ++pocketLinks; continue; }
            keep.push_back(l);
        }
        dtFreeNavMeshQuery(q2);
        if (pocketLinks) {
            links.swap(keep);
            if (!makeMesh(mesh, links, nl)) { dtFreeNavMesh(mesh); log = "navigation: Detour refused the mesh without pockets"; return false; }
        }
    }
    Finish(mesh);
    tiles_ = (int)built.size(); polys_ = 0;
    for (auto& tb : built) polys_ += tb->pmesh->npolys;
    linkPts_.clear(); linkArea_.clear();
    for (const Link& l : links) { linkPts_.insert(linkPts_.end(), l.a, l.a + 3); linkPts_.insert(linkPts_.end(), l.b, l.b + 3); linkArea_.push_back(l.area); }
    char b[512];
    snprintf(b, sizeof b, "%d boundary edges, %d ledge candidates, %d blocked; %d vault samples; %d tiles with their top cut", stEdges, stFound, stBlocked,
             stCross, clampedTiles);
    linkStats_ = b;
    snprintf(b, sizeof b, "navigation: %d triangles, %d tiles of %.1f, %d polygons, %d drops, %d climbs, %d vaults (%d over a rim and down), %d of %zu ladders, "
             "%d parts (largest %d polygons)", soup.Tris(), tiles_, tcs, polys_, drops, climbs, vaults + vaultDowns, vaultDowns, ladderLinks, ladders.size(),
             ComponentCount(), ComponentSize(LargestComponent()));
    log = b;
    if (pocketLinks) log += "; " + std::to_string(pocketLinks) + " links into closed pockets left out";
    return true;
}

// ---- saved mesh ----
static const char kNavStamp[16] = "MPONAV1";
namespace {
struct Out {
    std::string& o;
    void Raw(const void* p, size_t n) { o.append((const char*)p, n); }
    template <class T> void Pod(const T& v) { Raw(&v, sizeof v); }
    template <class T> void Vec(const std::vector<T>& v) { const uint32_t n = (uint32_t)v.size(); Pod(n); if (n) Raw(v.data(), n * sizeof(T)); }
};
struct In {
    const std::string& s; size_t at = 0; bool ok = true;
    bool Raw(void* p, size_t n) { if (!ok || at + n > s.size()) return ok = false; memcpy(p, s.data() + at, n); at += n; return true; }
    template <class T> bool Pod(T& v) { return Raw(&v, sizeof v); }
    template <class T> bool Vec(std::vector<T>& v) {
        uint32_t n = 0;
        if (!Pod(n) || n > (1u << 24) || at + (size_t)n * sizeof(T) > s.size()) return ok = false;
        v.resize(n);
        return !n || Raw(v.data(), n * sizeof(T));
    }
};
}  // namespace

bool NavMesh::Save(std::string& out) const {
    out.clear();
    if (!mesh_) return false;
    Out o{out};
    o.Raw(kNavStamp, sizeof kNavStamp);
    o.Pod(cfg_);
    const dtNavMesh* m = mesh_;
    o.Pod(*m->getParams());
    uint32_t n = 0;
    for (int i = 0; i < m->getMaxTiles(); ++i) if (m->getTile(i) && m->getTile(i)->header && m->getTile(i)->data) ++n;
    o.Pod(n);
    for (int i = 0; i < m->getMaxTiles(); ++i) {
        const dtMeshTile* t = m->getTile(i);
        if (!t || !t->header || !t->data) continue;
        const int32_t size = t->dataSize;
        o.Pod(size); o.Raw(t->data, (size_t)size);
    }
    const int32_t counts[2] = {tiles_, polys_};
    o.Pod(counts);
    o.Vec(linkPts_); o.Vec(linkArea_);
    return true;
}

bool NavMesh::Load(const Geom& g, const std::string& in, std::string& log) {
    In r{in};
    char stamp[sizeof kNavStamp];
    if (!r.Raw(stamp, sizeof stamp) || memcmp(stamp, kNavStamp, sizeof stamp)) { log = "not a saved MPO mesh"; return false; }
    NavConfig c; dtNavMeshParams prm; uint32_t n = 0;
    if (!r.Pod(c) || !r.Pod(prm) || !r.Pod(n) || n > 100000) { log = "damaged"; return false; }
    dtNavMesh* mesh = dtAllocNavMesh();
    if (!mesh || dtStatusFailed(mesh->init(&prm))) { if (mesh) dtFreeNavMesh(mesh); log = "Detour refused"; return false; }
    for (uint32_t k = 0; k < n; ++k) {
        int32_t size = 0;
        if (!r.Pod(size) || size <= 0 || r.at + (size_t)size > in.size()) { dtFreeNavMesh(mesh); log = "damaged tile"; return false; }
        unsigned char* data = (unsigned char*)dtAlloc(size, DT_ALLOC_PERM);
        if (!data || !r.Raw(data, (size_t)size) || dtStatusFailed(mesh->addTile(data, size, DT_TILE_FREE_DATA, 0, nullptr))) {
            if (data) dtFree(data);
            dtFreeNavMesh(mesh); log = "damaged tile"; return false;
        }
    }
    int32_t counts[2];
    std::vector<float> lp; std::vector<uint8_t> la;
    if (!r.Pod(counts) || !r.Vec(lp) || !r.Vec(la)) { dtFreeNavMesh(mesh); log = "damaged links"; return false; }
    cfg_ = c;
    delete soups_;
    soups_ = new Soups();
    MakeSoup(g, c.walkNy, soups_->s);
    linkPts_ = std::move(lp); linkArea_ = std::move(la);
    tiles_ = counts[0]; polys_ = counts[1];
    Finish(mesh);
    return true;
}

// ---- queries ----
bool NavMesh::Nearest(const float* p, const float* ext, float* out, uint8_t* area) const {
    if (!query_) return false;
    dtPolyRef ref = 0;
    if (dtStatusFailed(query_->findNearestPoly(p, ext, filter_, &ref, out)) || !ref) return false;
    if (area) {
        const dtMeshTile* t = nullptr; const dtPoly* poly = nullptr;
        *area = dtStatusSucceed(mesh_->getTileAndPolyByRef(ref, &t, &poly)) ? poly->getArea() : 0;
    }
    return true;
}

uint8_t NavMesh::AreaAt(const float* p) const {
    float o[3]; uint8_t a = 0;
    const float ext[3] = {300.f, 600.f, 300.f};
    return Nearest(p, ext, o, &a) ? a : 0;
}

bool NavMesh::Path(const float* from, const float* to, std::vector<Waypoint>& out, float* length, std::vector<uint64_t>* corridor) const {
    out.clear();
    if (corridor) corridor->clear();
    if (!query_) return false;
    const float ext[3] = {600.f, 1500.f, 600.f};
    dtPolyRef a = 0, b = 0;
    float pa[3], pb[3];
    if (dtStatusFailed(query_->findNearestPoly(from, ext, filter_, &a, pa)) || !a) return false;
    if (dtStatusFailed(query_->findNearestPoly(to, ext, filter_, &b, pb)) || !b) return false;
    static thread_local std::vector<dtPolyRef> polys(8192);
    int np = 0;
    const dtStatus st = query_->findPath(a, b, pa, pb, filter_, polys.data(), &np, (int)polys.size());
    if (dtStatusFailed(st) || np == 0 || polys[np - 1] != b) return false;   // a partial path: not reachable
    if (corridor) corridor->assign(polys.begin(), polys.begin() + np);
    static thread_local std::vector<float> sp(3 * 2048);
    static thread_local std::vector<unsigned char> sf(2048);
    static thread_local std::vector<dtPolyRef> sr(2048);
    int ns = 0;
    query_->findStraightPath(pa, pb, polys.data(), np, sp.data(), sf.data(), sr.data(), &ns, 2048, DT_STRAIGHTPATH_AREA_CROSSINGS);
    float len = 0;
    for (int i = 0; i < ns; ++i) {
        Waypoint w;
        memcpy(w.p, &sp[3 * i], sizeof w.p);
        const dtMeshTile* t = nullptr; const dtPoly* poly = nullptr;
        w.area = AREA_STAND;
        if (sr[i] && dtStatusSucceed(mesh_->getTileAndPolyByRef(sr[i], &t, &poly))) w.area = poly->getArea();
        w.link = (sf[i] & DT_STRAIGHTPATH_OFFMESH_CONNECTION) != 0;
        if (i) len += dtVdist(&sp[3 * (i - 1)], &sp[3 * i]);
        out.push_back(w);
    }
    if (length) *length = len;
    return ns > 0;
}

void NavMesh::HeightsAt(float x, float z, float ylo, float yhi, std::vector<std::pair<float, uint8_t>>& out) const {
    out.clear();
    if (!query_) return;
    const float qc[3] = {x, (ylo + yhi) * 0.5f, z}, qe[3] = {1.f, (yhi - ylo) * 0.5f, 1.f};
    dtPolyRef cand[64]; int nc = 0;
    query_->queryPolygons(qc, qe, filter_, cand, &nc, 64);
    const float p[3] = {x, 0, z};
    for (int k = 0; k < nc; ++k) {
        float h = 0;
        const dtMeshTile* t = nullptr; const dtPoly* poly = nullptr;
        if (dtStatusFailed(mesh_->getTileAndPolyByRef(cand[k], &t, &poly)) || poly->getType() != DT_POLYTYPE_GROUND) continue;
        if (dtStatusFailed(query_->getPolyHeight(cand[k], p, &h))) continue;
        // getPolyHeight answers for a point outside the polygon too (its nearest edge): keep the polygons that hold (x, z)
        bool inside = true;
        const int nv = poly->vertCount;
        float sgn = 0;
        for (int i = 0; i < nv && inside; ++i) {
            const float* a = &t->verts[poly->verts[i] * 3];
            const float* b = &t->verts[poly->verts[(i + 1) % nv] * 3];
            const float cr = (b[0] - a[0]) * (z - a[2]) - (b[2] - a[2]) * (x - a[0]);
            if (std::fabs(cr) < 1e-3f) continue;
            if (sgn == 0) sgn = cr; else if ((cr > 0) != (sgn > 0)) inside = false;
        }
        if (!inside || h < ylo || h > yhi) continue;
        bool dup = false;
        for (auto& o : out) if (std::fabs(o.first - h) < 200.f) dup = true;
        if (!dup) out.push_back({h, poly->getArea()});
    }
    std::sort(out.begin(), out.end(), [](auto& a, auto& b) { return a.first > b.first; });
}

bool NavMesh::LinkAt(int i, float* a, float* b, uint8_t* area) const {
    if (i < 0 || i >= (int)linkArea_.size()) return false;
    memcpy(a, &linkPts_[6 * (size_t)i], 3 * sizeof(float));
    memcpy(b, &linkPts_[6 * (size_t)i + 3], 3 * sizeof(float));
    *area = linkArea_[i];
    return true;
}

bool NavMesh::PolyCenter(uint64_t ref, float* out) const {
    const dtMeshTile* t = nullptr; const dtPoly* p = nullptr;
    if (!mesh_ || dtStatusFailed(mesh_->getTileAndPolyByRef((dtPolyRef)ref, &t, &p))) return false;
    out[0] = out[1] = out[2] = 0;
    for (int k = 0; k < p->vertCount; ++k) for (int i = 0; i < 3; ++i) out[i] += t->verts[p->verts[k] * 3 + i];
    for (int i = 0; i < 3; ++i) out[i] /= std::max(1, (int)p->vertCount);
    return true;
}

bool NavMesh::Portal(uint64_t from, uint64_t to, float* left, float* right) const {
    const dtMeshTile* t = nullptr; const dtPoly* p = nullptr;
    if (!mesh_ || dtStatusFailed(mesh_->getTileAndPolyByRef((dtPolyRef)from, &t, &p))) return false;
    for (unsigned l = p->firstLink; l != DT_NULL_LINK; l = t->links[l].next) {
        const dtLink& lk = t->links[l];
        if (lk.ref != (dtPolyRef)to) continue;
        if (lk.edge == 0xff || p->getType() != DT_POLYTYPE_GROUND) return false;   // an off-mesh link
        const float* va = &t->verts[p->verts[lk.edge] * 3];
        const float* vb = &t->verts[p->verts[(lk.edge + 1) % p->vertCount] * 3];
        if (lk.side != 0xff && (lk.bmin != 0 || lk.bmax != 255)) {               // a tile border: the shared part only
            const float s = 1.f / 255.f;
            dtVlerp(left, va, vb, lk.bmin * s);
            dtVlerp(right, va, vb, lk.bmax * s);
        } else {
            dtVcopy(left, va); dtVcopy(right, vb);
        }
        return true;
    }
    return false;
}

void NavMesh::Components() {
    const dtNavMesh* m = mesh_;
    comp_.assign(m->getMaxTiles(), {});
    compSize_.clear();
    std::vector<std::vector<std::vector<std::pair<int, int>>>> in(m->getMaxTiles());
    for (int i = 0; i < m->getMaxTiles(); ++i) {
        const dtMeshTile* t = m->getTile(i);
        if (!t || !t->header) continue;
        comp_[i].assign(t->header->polyCount, -1);
        in[i].resize(t->header->polyCount);
    }
    for (int i = 0; i < m->getMaxTiles(); ++i) {
        const dtMeshTile* t = m->getTile(i);
        if (!t || !t->header) continue;
        for (int p = 0; p < t->header->polyCount; ++p)
            for (unsigned l = t->polys[p].firstLink; l != DT_NULL_LINK; l = t->links[l].next) {
                const dtMeshTile* nt = nullptr; const dtPoly* np = nullptr;
                if (dtStatusFailed(m->getTileAndPolyByRef(t->links[l].ref, &nt, &np))) continue;
                const int ti = (int)(nt - m->getTile(0)), pi = (int)(np - nt->polys);
                if (ti >= 0 && ti < (int)in.size() && pi >= 0 && pi < (int)in[ti].size()) in[ti][pi].push_back({i, p});
            }
    }
    std::vector<std::pair<int, int>> stack;
    for (int i = 0; i < m->getMaxTiles(); ++i)
        for (int p = 0; p < (int)comp_[i].size(); ++p) {
            if (comp_[i][p] >= 0) continue;
            const int c = (int)compSize_.size();
            compSize_.push_back(0);
            stack.push_back({i, p}); comp_[i][p] = c;
            while (!stack.empty()) {
                auto [ti, pi] = stack.back(); stack.pop_back();
                ++compSize_[c];
                const dtMeshTile* t = m->getTile(ti);
                auto visit = [&](int a, int b2) { if (comp_[a][b2] < 0) { comp_[a][b2] = c; stack.push_back({a, b2}); } };
                for (unsigned l = t->polys[pi].firstLink; l != DT_NULL_LINK; l = t->links[l].next) {
                    const dtMeshTile* nt = nullptr; const dtPoly* np = nullptr;
                    if (dtStatusFailed(m->getTileAndPolyByRef(t->links[l].ref, &nt, &np))) continue;
                    visit((int)(nt - m->getTile(0)), (int)(np - nt->polys));
                }
                for (auto& qq : in[ti][pi]) visit(qq.first, qq.second);
            }
        }
}

int NavMesh::LargestComponent() const {
    int big = -1;
    for (int k = 0; k < (int)compSize_.size(); ++k) if (big < 0 || compSize_[k] > compSize_[big]) big = k;
    return big;
}

int NavMesh::CompOf(uint64_t ref) const {
    const dtMeshTile* t = nullptr; const dtPoly* p = nullptr;
    if (!mesh_ || dtStatusFailed(mesh_->getTileAndPolyByRef((dtPolyRef)ref, &t, &p))) return -1;
    const int ti = (int)(t - ((const dtNavMesh*)mesh_)->getTile(0)), pi = (int)(p - t->polys);
    return ti >= 0 && ti < (int)comp_.size() && pi >= 0 && pi < (int)comp_[ti].size() ? comp_[ti][pi] : -1;
}

int NavMesh::ComponentAt(const float* p) const {
    if (!query_) return -1;
    const float e[3] = {600.f, 1200.f, 600.f};
    dtPolyRef ref = 0; float s[3];
    if (dtStatusFailed(query_->findNearestPoly(p, e, filter_, &ref, s)) || !ref) return -1;
    return CompOf(ref);
}

void NavMesh::Triangles(std::vector<float>& tris, std::vector<uint8_t>& areas, std::vector<int>* comps) const {
    tris.clear(); areas.clear();
    if (comps) comps->clear();
    if (!mesh_) return;
    const dtNavMesh* m = mesh_;
    for (int i = 0; i < m->getMaxTiles(); ++i) {
        const dtMeshTile* t = m->getTile(i);
        if (!t || !t->header) continue;
        for (int p = 0; p < t->header->polyCount; ++p) {
            const dtPoly& poly = t->polys[p];
            if (poly.getType() != DT_POLYTYPE_GROUND) continue;
            const dtPolyDetail& pd = t->detailMeshes[p];
            for (int j = 0; j < pd.triCount; ++j) {
                const unsigned char* tri = &t->detailTris[(pd.triBase + j) * 4];
                for (int k = 0; k < 3; ++k) {
                    const float* v = tri[k] < poly.vertCount ? &t->verts[poly.verts[tri[k]] * 3] : &t->detailVerts[(pd.vertBase + tri[k] - poly.vertCount) * 3];
                    tris.insert(tris.end(), v, v + 3);
                }
                areas.push_back(poly.getArea());
                if (comps) comps->push_back(i < (int)comp_.size() && p < (int)comp_[i].size() ? comp_[i][p] : -1);
            }
        }
    }
}

// ---- the collision itself ----
bool NavMesh::Clear(const float* a, const float* b, LineKind k) const { return soups_ && !SegmentHits(soups_->s, a, b, k); }

bool NavMesh::FirstHit(const float* a, const float* b, float* t, float* normal, uint32_t* mat, LineKind k) const {
    return soups_ && SegmentFirstHit(soups_->s, a, b, t, normal, mat, k);
}

float NavMesh::GroundBelow(const float* p, float maxDown) const { return soups_ ? SoupGround(soups_->s, p, maxDown, true) : -1e30f; }

float NavMesh::CeilingAbove(const float* p, float maxUp, uint32_t* mat) const {
    if (!soups_) return 1e30f;
    float best = 1e30f;
    uint32_t bm = 0;
    const Soup& s = soups_->s;
    Column(s, p[0], p[2], [&](float y, int t) {
        const float d = y - p[1];
        if (d > 0.5f && d <= maxUp && d < best) { best = d; bm = s.mat[t]; }
    });
    if (mat) *mat = bm;
    return best;
}

}  // namespace mponav
