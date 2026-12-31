// mpo_navtool: the bots' navigation data of one MPO stage, built from its own files (the project's notes).
//
//   mpo_navtool dump  <stage.geom>                      every distinct face (decoder check: tools/nav/check_decoder.py)
//   mpo_navtool obj   <stage.geom> <out.obj>            the collision as triangles (groups by kind; game units, Y up)
//   mpo_navtool build <stage dir> [options]             navmesh + tests + sky map + combat helpers, into the stage dir:
//        reads  stage.geom, points.txt (tools/nav/spawns.py)
//        writes navmesh.bin, navmesh.obj, links.tsv, paths.tsv, sky.tsv, cover.tsv, sniper.tsv, chokes.tsv, report.json
//        options: --sky-step N (250), --sky-max N (100000, the height looked up for a face over a floor)
//   mpo_navtool path  <stage dir> x y z x y z           a path on the saved mesh (corners)
//   mpo_navtool los   <stage dir> x y z x y z           line test (all faces / bullet faces), first hit
//   mpo_navtool lines <stage dir> <segments.txt>        line tests of many segments (tools/nav/check_los.py)
//   mpo_navtool at    <stage dir> x y z                 the mesh under a place, its part, the floor, the sky over it, its storey
//   mpo_navtool data  <stage dir>                       the runtime's view (mesh + mpo_navdata tables), one path per rule
//   mpo_navtool version                                 the version of the mesh rules (kMeshRules)
#include "mpo_geom.h"
#include "mpo_nav.h"
#include "mpo_navdata.h"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <vector>

using namespace mponav;

namespace {

struct Point {
    std::string kind, group;   // kind: spawn, objective, camera; group: the script list (DM, TDM1_A, ...)
    uint32_t name = 0;
    float p[3];
};

struct Storey { std::string name; float from; };

bool ReadPoints(const std::string& path, std::vector<Point>& pts, std::vector<Storey>& storeys, std::vector<LadderDef>& ladders) {
    std::ifstream f(path);
    if (!f) return false;
    std::string line;
    while (std::getline(f, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream s(line);
        std::string kind;
        s >> kind;
        if (kind == "storey") {
            Storey st; s >> st.name >> st.from;
            storeys.push_back(st);
            continue;
        }
        if (kind == "ladder") {
            LadderDef L; std::string hex; int yaw = 0;
            s >> hex >> L.foot[0] >> L.foot[1] >> L.foot[2] >> L.top[0] >> L.top[1] >> L.top[2] >> L.base[0] >> L.base[1] >> L.base[2] >> L.height >> yaw;
            L.id = (uint32_t)strtoul(hex.c_str(), nullptr, 16); L.yaw = (uint16_t)yaw;
            if (s) ladders.push_back(L);
            continue;
        }
        Point p; p.kind = kind;
        std::string hex;
        s >> p.group >> hex >> p.p[0] >> p.p[1] >> p.p[2];
        p.name = (uint32_t)strtoul(hex.c_str(), nullptr, 16);
        if (s) pts.push_back(p);
    }
    return true;
}

// the storey the mini map shows for a body at feet height y: the highest storey whose start is under feet + 800 (the body
// centre: the game takes it from a point above the feet, the project's notes); else the lowest one
std::string StoreyOf(const std::vector<Storey>& st, float y) {
    if (st.empty()) return "1";
    const Storey* lowest = &st[0];
    for (auto& s : st) if (s.from < lowest->from) lowest = &s;
    const Storey* best = nullptr;
    for (auto& s : st) if (y + 800.f > s.from && (!best || s.from > best->from)) best = &s;
    return (best ? best : lowest)->name;
}

std::string Slurp(const std::string& p) {
    std::ifstream f(p, std::ios::binary);
    std::ostringstream s; s << f.rdbuf();
    return s.str();
}

double Now() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

const char* FaceKind(const Face& f) { return f.n[1] >= 0.6f ? "floor" : f.n[1] <= -0.3f ? "ceil" : "wall"; }

int CmdDump(const char* geomPath) {
    Geom g; std::string err;
    if (!LoadGeomFile(geomPath, g, err)) { fprintf(stderr, "%s\n", err.c_str()); return 1; }
    printf("# faces %zu (placed objects %d, %d faces) records %d locators %zu zones %zu grid %d %d %d step %d %d %d base %.1f %.1f %.1f\n", g.faces.size(),
           g.objects, g.objectFaces, g.faceRecords,
           g.locators.size(), g.zones.size(), g.gridN[0], g.gridN[1], g.gridN[2], g.gridStep[0], g.gridStep[1], g.gridStep[2], g.gridBase[0], g.gridBase[1], g.gridBase[2]);
    for (const Face& f : g.faces) {
        printf(f.object ? "O" : "F");
        for (int k = 0; k < 4; ++k) printf(" %.3f %.3f %.3f", f.v[k][0], f.v[k][1], f.v[k][2]);
        printf(" %d %d %d %08x %d\n", f.nraw[0], f.nraw[1], f.nraw[2], f.mat, f.records);
    }
    for (const Locator& l : g.locators) printf("L %06x %06x %.3f %.3f %.3f %d\n", l.name, l.parent, l.pos[0], l.pos[1], l.pos[2], l.hasRot ? l.rot[1] : -1);
    return 0;
}

int CmdObj(const char* geomPath, const char* outPath) {
    Geom g; std::string err;
    if (!LoadGeomFile(geomPath, g, err)) { fprintf(stderr, "%s\n", err.c_str()); return 1; }
    FILE* o = fopen(outPath, "w");
    if (!o) return 1;
    fprintf(o, "# MPO stage collision, %zu faces (%d records), game units, Y up; groups: floor (normal Y >= 0.6), wall, ceil (normal Y <= -0.3); "
               "_bp = a bullet passes it\n", g.faces.size(), g.faceRecords);
    int vi = 1;
    for (const char* kind : {"floor", "wall", "ceil"})
        for (int bp = 0; bp < 2; ++bp) {
            bool any = false;
            for (const Face& f : g.faces) {
                if (strcmp(FaceKind(f), kind) || !StopsBullet(f.mat) != (bp == 1)) continue;
                if (!any) { fprintf(o, "g %s%s\n", kind, bp ? "_bp" : ""); any = true; }
                for (int k = 0; k < 4; ++k) fprintf(o, "v %.3f %.3f %.3f\n", f.v[k][0], f.v[k][1], f.v[k][2]);
                fprintf(o, "f %d %d %d\nf %d %d %d\n", vi, vi + 1, vi + 2, vi, vi + 2, vi + 3);
                vi += 4;
            }
        }
    fclose(o);
    return 0;
}

struct BuildOpts { float skyStep = 250.f, skyMax = 100000.f; };

// Mesh fixes measured in play (the project's notes): $NAV_FIXES/<set>_<id>.tsv, one fix a line, '#' comments:
//   floor x0 z0 x1 z1 y     a walkable floor the game has and the collision file does not hold (a rectangle at height y,
//                           added as an upward face before the build; line tests and the sky map keep the file's faces)
//   open x0 y0 z0 x1 y1 z1  bit-25 faces wholly inside the box left out of the walk build (a doorway such a face closes)
int ApplyFixes(const std::string& dir, Geom& g) {
    const char* root = getenv("NAV_FIXES");
    if (!root || !*root) return 0;
    std::string d = dir;
    while (!d.empty() && d.back() == '/') d.pop_back();
    const size_t a = d.find_last_of('/'), b = a == std::string::npos ? a : d.find_last_of('/', a - 1);
    if (a == std::string::npos || b == std::string::npos) return 0;
    const std::string key = d.substr(b + 1, a - b - 1) + "_" + d.substr(a + 1);
    std::ifstream in(std::string(root) + "/" + key + ".tsv");
    if (!in) return 0;
    int n = 0;
    std::string line;
    while (std::getline(in, line)) {
        const size_t h = line.find('#');
        if (h != std::string::npos) line.resize(h);
        std::istringstream s(line);
        std::string kind;
        if (!(s >> kind)) continue;
        if (kind == "floor") {
            float x0, z0, x1, z1, y;
            if (!(s >> x0 >> z0 >> x1 >> z1 >> y)) { fprintf(stderr, "%s: bad fix line: %s\n", key.c_str(), line.c_str()); continue; }
            Face f{};
            const float q[4][2] = {{x0, z0}, {x0, z1}, {x1, z1}, {x1, z0}};
            for (int i = 0; i < 4; ++i) { f.v[i][0] = q[i][0]; f.v[i][1] = y; f.v[i][2] = q[i][1]; }
            f.n[1] = 1.f; f.nraw[1] = 32000; f.mat = 0x10; f.records = 1; f.object = -1;
            g.faces.push_back(f);
            g.bmin[0] = std::min(g.bmin[0], std::min(x0, x1)); g.bmax[0] = std::max(g.bmax[0], std::max(x0, x1));
            g.bmin[1] = std::min(g.bmin[1], y); g.bmax[1] = std::max(g.bmax[1], y);
            g.bmin[2] = std::min(g.bmin[2], std::min(z0, z1)); g.bmax[2] = std::max(g.bmax[2], std::max(z0, z1));
            ++n;
        } else if (kind == "open") {
            // open x0 y0 z0 x1 y1 z1: faces of bit 25 (the layer MGO1's engine walks through) lying wholly in the
            // box are left out of the walk build (a doorway closed only by such a face); line tests keep them
            float lo[3], hi[3];
            if (!(s >> lo[0] >> lo[1] >> lo[2] >> hi[0] >> hi[1] >> hi[2])) { fprintf(stderr, "%s: bad fix line: %s\n", key.c_str(), line.c_str()); continue; }
            size_t before = g.faces.size();
            g.faces.erase(std::remove_if(g.faces.begin(), g.faces.end(), [&](const Face& f) {
                if (!(f.mat & 0x02000000u)) return false;
                for (int k = 0; k < 4; ++k)
                    for (int i = 0; i < 3; ++i)
                        if (f.v[k][i] < lo[i] - 1.f || f.v[k][i] > hi[i] + 1.f) return false;
                return true;
            }), g.faces.end());
            fprintf(stderr, "%s: open: %zu bit-25 face(s) left out of the walk build\n", key.c_str(), before - g.faces.size());
            ++n;
        } else {
            fprintf(stderr, "%s: unknown fix %s\n", key.c_str(), kind.c_str());
        }
    }
    if (n) fprintf(stderr, "%s: %d mesh fix(es) from %s\n", key.c_str(), n, root);
    return n;
}

int CmdBuild(const std::string& dir, const BuildOpts& opt) {
    const double t0 = Now();
    Geom g; std::string err;
    if (!LoadStage(dir, g, err)) { fprintf(stderr, "%s: %s\n", dir.c_str(), err.c_str()); return 1; }
    ApplyFixes(dir, g);
    std::vector<Point> pts; std::vector<Storey> storeys; std::vector<LadderDef> ladders;
    if (!ReadPoints(dir + "/points.txt", pts, storeys, ladders)) fprintf(stderr, "%s: no points.txt (no spawns: run tools/nav/spawns.py)\n", dir.c_str());
    std::vector<std::array<float, 3>> keep;
    for (auto& p : pts) if (p.kind == "objective") keep.push_back({p.p[0], p.p[1], p.p[2]});
    NavConfig cfg;
    // (overrides for the values a run will measure: the project's notes)
    auto env = [](const char* n, float& v) { if (const char* e = getenv(n)) v = (float)atof(e); };
    env("NAV_RADIUS", cfg.radius); env("NAV_STAND", cfg.standHeight); env("NAV_CRAWL", cfg.crawlHeight); env("NAV_STEP", cfg.climb);
    env("NAV_DROP", cfg.dropMax); env("NAV_CLIMB_UP", cfg.climbUpMax); env("NAV_VAULT_TOP", cfg.vaultTopMax);
    NavMesh nav;
    std::string log;
    if (!nav.Build(g, cfg, keep, ladders, log)) { fprintf(stderr, "%s: %s\n", dir.c_str(), log.c_str()); return 1; }
    const double tBuild = Now() - t0;
    {
        std::string bin;
        nav.Save(bin);
        std::ofstream(dir + "/navmesh.bin", std::ios::binary).write(bin.data(), (std::streamsize)bin.size());
        // the saved mesh read back gives the same mesh (Load check)
        NavMesh again; std::string l2;
        if (!again.Load(g, bin, l2) || again.Polys() != nav.Polys() || again.ComponentCount() != nav.ComponentCount()) {
            fprintf(stderr, "%s: saved mesh does not read back (%s)\n", dir.c_str(), l2.c_str());
            return 1;
        }
    }
    // navmesh.obj (groups by area) and links.tsv
    std::vector<float> tris; std::vector<uint8_t> areas; std::vector<int> comps;
    nav.Triangles(tris, areas, &comps);
    {
        FILE* o = fopen((dir + "/navmesh.obj").c_str(), "w");
        fprintf(o, "# MPO nav mesh (detail triangles), game units, Y up; groups: area_component\n");
        int vi = 1; std::string cur;
        std::vector<size_t> order(areas.size());
        for (size_t i = 0; i < order.size(); ++i) order[i] = i;
        std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) { return std::make_pair(areas[a], comps[a]) < std::make_pair(areas[b], comps[b]); });
        for (size_t i : order) {
            char gname[64]; snprintf(gname, sizeof gname, "%s_%d", AreaName(areas[i]), comps[i]);
            if (cur != gname) { fprintf(o, "g %s\n", gname); cur = gname; }
            for (int k = 0; k < 3; ++k) fprintf(o, "v %.1f %.1f %.1f\n", tris[9 * i + 3 * k], tris[9 * i + 3 * k + 1], tris[9 * i + 3 * k + 2]);
            fprintf(o, "f %d %d %d\n", vi, vi + 1, vi + 2);
            vi += 3;
        }
        fclose(o);
        o = fopen((dir + "/links.tsv").c_str(), "w");
        fprintf(o, "area\tax\tay\taz\tbx\tby\tbz\n");
        for (int i = 0; i < nav.LinkCount(); ++i) {
            float a[3], b[3]; uint8_t ar;
            nav.LinkAt(i, a, b, &ar);
            fprintf(o, "%s\t%.0f\t%.0f\t%.0f\t%.0f\t%.0f\t%.0f\n", AreaName(ar), a[0], a[1], a[2], b[0], b[1], b[2]);
        }
        fclose(o);
    }

    // ---- points on the mesh, and paths between every pair of spawn points ----
    // the main part: the mesh component that holds the most spawn places (not the largest: a stage's catch floor far under
    // the play area, as the tanker's at Y -60,000, can be larger); the play area: every component holding a spawn or objective
    // each walked point on the mesh: the nearest mesh point within 600 across and 1,500 up and down; a point higher over its
    // floor (a spawn the game drops the player from) falls to the first floor under it (within 20,000) first
    std::vector<std::array<float, 3>> snapped(pts.size());
    std::vector<char> onMesh(pts.size(), 0);
    std::vector<uint8_t> ptArea(pts.size(), 0);
    std::vector<float> ptFall(pts.size(), 0.f);
    for (size_t i = 0; i < pts.size(); ++i) {
        if (pts[i].kind != "spawn" && pts[i].kind != "objective") continue;
        const float ext[3] = {600.f, 1500.f, 600.f};
        float sp[3]; uint8_t ar = 0;
        bool ok = nav.Nearest(pts[i].p, ext, sp, &ar);
        if (!ok) {
            const float top[3] = {pts[i].p[0], pts[i].p[1] + 100.f, pts[i].p[2]};
            const float gy = nav.GroundBelow(top, 20000.f);
            if (gy > -1e29f) {
                const float q[3] = {pts[i].p[0], gy, pts[i].p[2]};
                ok = nav.Nearest(q, ext, sp, &ar);
                if (ok) ptFall[i] = pts[i].p[1] - gy;
            }
        }
        if (ok) { snapped[i] = {sp[0], sp[1], sp[2]}; onMesh[i] = 1; ptArea[i] = ar; }
    }
    auto P = [&](size_t i) { return onMesh[i] ? snapped[i].data() : pts[i].p; };
    int big = nav.LargestComponent();
    std::map<int, int> spawnsIn;
    std::set<int> playComps;
    for (size_t i = 0; i < pts.size(); ++i) {
        const Point& p = pts[i];
        if (p.kind == "camera" || p.kind == "target") continue;
        const int c = nav.ComponentAt(P(i));
        if (c < 0) continue;
        playComps.insert(c);
        if (p.kind == "spawn") spawnsIn[c]++;
    }
    for (auto& kv : spawnsIn) if (kv.second > spawnsIn[big]) big = kv.first;
    double areaStand = 0, areaCrawl = 0, areaOther = 0;      // m2 (1e6 units^2): the play area's standing and crawling floor
    for (size_t i = 0; i < areas.size(); ++i) {
        const float* a = &tris[9 * i];
        const float ux = a[3] - a[0], uz = a[5] - a[2], vx = a[6] - a[0], vz = a[8] - a[2];
        const double ar = 0.5 * std::fabs(ux * vz - uz * vx) / 1e6;
        if (!playComps.count(comps[i])) areaOther += ar;
        else (areas[i] == AREA_STAND ? areaStand : areaCrawl) += ar;
    }
    std::vector<int> spawnIdx;
    std::vector<int> ptComp(pts.size(), -1);
    std::vector<float> ptOff(pts.size(), -1);
    int unsnapped = 0, offMain = 0, fell = 0;
    for (size_t i = 0; i < pts.size(); ++i) {
        const bool walked = pts[i].kind == "spawn" || pts[i].kind == "objective";
        if (walked && onMesh[i]) {
            ptComp[i] = nav.ComponentAt(snapped[i].data());
            ptOff[i] = std::hypot(snapped[i][0] - pts[i].p[0], snapped[i][2] - pts[i].p[2]);
            if (ptComp[i] != big) ++offMain;
            if (ptFall[i] > 0) ++fell;
        } else if (walked) {
            ++unsnapped;
        }
        if (pts[i].kind == "spawn") spawnIdx.push_back((int)i);
    }
    // distinct spawn places (the same locator is in several lists)
    std::vector<int> uniq;
    for (int i : spawnIdx) {
        bool dup = false;
        for (int j : uniq) if (pts[j].name == pts[i].name) dup = true;
        if (!dup) uniq.push_back(i);
    }
    int pairs = 0, pairFail = 0;
    double pathSum = 0;
    std::vector<int> failFrom(pts.size(), 0), failTo(pts.size(), 0);
    FILE* pf = fopen((dir + "/paths.tsv").c_str(), "w");
    fprintf(pf, "from\tto\tok\tlength\tcorners\tlinks\n");
    std::vector<Waypoint> way;
    for (int i : uniq)
        for (int j : uniq) {
            if (i == j) continue;
            ++pairs;
            float len = 0;
            const bool ok = nav.Path(P(i), P(j), way, &len);
            int nlinks = 0;
            for (auto& w : way) if (w.link) ++nlinks;
            if (!ok) { ++pairFail; failFrom[i]++; failTo[j]++; }
            else pathSum += len;
            fprintf(pf, "%06x\t%06x\t%d\t%.0f\t%zu\t%d\n", pts[i].name, pts[j].name, ok ? 1 : 0, ok ? len : -1.f, way.size(), nlinks);
        }
    fclose(pf);
    // objectives from every spawn of the lists that play them (both ways)
    int objPairs = 0, objFail = 0;
    for (size_t o = 0; o < pts.size(); ++o) {
        if (pts[o].kind != "objective") continue;
        for (int i : uniq) {
            float len = 0;
            ++objPairs;
            if (!nav.Path(P(i), P(o), way, &len) || !nav.Path(P(o), P(i), way, &len)) { ++objFail; failTo[o]++; }
        }
    }
    const double tPaths = Now() - t0 - tBuild;

    // ---- sky map: every walkable place on a grid, the first face straight above ----
    float mbmin[3] = {1e30f, 1e30f, 1e30f}, mbmax[3] = {-1e30f, -1e30f, -1e30f};
    for (size_t i = 0; i < tris.size(); i += 3)
        for (int k = 0; k < 3; ++k) { mbmin[k] = std::min(mbmin[k], tris[i + k]); mbmax[k] = std::max(mbmax[k], tris[i + k]); }
    std::map<std::string, std::array<long long, 4>> skyStat;   // storey -> samples, open (no face up to skyMax), open within 10 m, 20 m
    long long skyN = 0, skyOpen = 0;
    {
        FILE* o = fopen((dir + "/sky.tsv").c_str(), "w");
        fprintf(o, "# x z y area ceiling storey comp  (ceiling: height of the first face over the floor, -1 = none up to %.0f; area 1 stand 3 crawl; "
                   "comp: mesh component)\n", opt.skyMax);
        std::vector<std::pair<float, uint8_t>> hs;
        const float s = opt.skyStep;
        // (the grid is offset by 17 so that no sample sits on the voxel grid, where the mesh's polygon edges are)
        for (float x = std::floor(mbmin[0] / s) * s + 17.f; x <= mbmax[0]; x += s)
            for (float z = std::floor(mbmin[2] / s) * s + 17.f; z <= mbmax[2]; z += s) {
                nav.HeightsAt(x, z, mbmin[1] - 200.f, mbmax[1] + 200.f, hs);
                for (auto& h : hs) {
                    const float p[3] = {x, h.first + 100.f, z};
                    const float up = nav.CeilingAbove(p, opt.skyMax);
                    const float ceil = up > 1e29f ? -1.f : up + 100.f;
                    const float q[3] = {x, h.first, z};
                    const int comp = nav.ComponentAt(q);
                    const std::string st = StoreyOf(storeys, h.first);
                    fprintf(o, "%.0f\t%.0f\t%.0f\t%d\t%.0f\t%s\t%d\n", x, z, h.first, h.second, ceil, st.c_str(), comp);
                    if (!playComps.count(comp)) continue;           // the stats: the play area only
                    auto& a = skyStat[st];
                    a[0]++; skyN++;
                    if (ceil < 0) { a[1]++; skyOpen++; }
                    if (ceil < 0 || ceil > 10000.f) a[2]++;
                    if (ceil < 0 || ceil > 20000.f) a[3]++;
                }
            }
        fclose(o);
    }
    const double tSky = Now() - t0 - tBuild - tPaths;

    // ---- cover: the mesh's standing edges with an obstacle beside them; its top over the floor ----
    struct Cover { float p[3], dir[2], top; };
    std::vector<Cover> cover;
    {
        std::vector<Cover> raw;
        // boundary edges: from the detail triangles' polygon edges is costly; sample the mesh on a grid instead and look
        // round each standing place for an obstacle within reach (8 directions)
        std::vector<std::pair<float, uint8_t>> hs;
        const float s = 500.f;
        const float reach = cfg.radius + 300.f;
        for (float x = std::floor(mbmin[0] / s) * s; x <= mbmax[0]; x += s)
            for (float z = std::floor(mbmin[2] / s) * s; z <= mbmax[2]; z += s) {
                nav.HeightsAt(x, z, mbmin[1] - 200.f, mbmax[1] + 200.f, hs);
                for (auto& h : hs) {
                    if (h.second != AREA_STAND) continue;
                    for (int d = 0; d < 8; ++d) {
                        const float ang = d * 3.14159265f / 4.f, dx = std::sin(ang), dz = std::cos(ang);
                        const float a[3] = {x, h.first + 400.f, z}, b[3] = {x + dx * reach, h.first + 400.f, z + dz * reach};
                        if (nav.Clear(a, b, LINE_BULLET)) continue;      // (a rim the bullets pass is no cover)
                        // the obstacle's top: the lowest height from 400 up whose line is clear (2,500: a wall)
                        float top = 2500.f;
                        for (float hh = 500.f; hh <= 2400.f; hh += 100.f) {
                            const float a2[3] = {x, h.first + hh, z}, b2[3] = {x + dx * reach, h.first + hh, z + dz * reach};
                            if (nav.Clear(a2, b2, LINE_BULLET)) { top = hh; break; }
                        }
                        if (top < 900.f) continue;              // lower than a crouched body
                        raw.push_back({{x, h.first, z}, {dx, dz}, top});
                    }
                }
            }
        // one per 1,000 x 1,000 x storey cell and direction octant: the first found
        std::set<std::tuple<int, int, int, int>> taken;
        for (auto& c : raw) {
            const int oct = (int)std::lround(std::atan2(c.dir[0], c.dir[1]) / (3.14159265f / 4.f) + 8) % 8;
            const auto k = std::make_tuple((int)std::floor(c.p[0] / 1000.f), (int)std::floor(c.p[2] / 1000.f), (int)std::floor(c.p[1] / 2000.f), oct);
            if (taken.count(k)) continue;
            taken.insert(k);
            cover.push_back(c);
        }
        FILE* o = fopen((dir + "/cover.tsv").c_str(), "w");
        fprintf(o, "# x y z dirx dirz top kind  (dir: toward the obstacle = the side it covers; top over the floor; low: hides a crouched body, "
                   "full: hides a standing one)\n");
        for (auto& c : cover)
            fprintf(o, "%.0f\t%.0f\t%.0f\t%.3f\t%.3f\t%.0f\t%s\n", c.p[0], c.p[1], c.p[2], c.dir[0], c.dir[1], c.top, c.top >= 1500.f ? "full" : "low");
        fclose(o);
    }
    const double tCover = Now() - t0 - tBuild - tPaths - tSky;

    // ---- sniper spots: standing places that see the most of the map far away ----
    struct Spot { float p[3]; int seen = 0, far = 0; float meanDist = 0; };
    std::vector<Spot> spots;
    {
        std::vector<std::array<float, 3>> cand, targets;
        std::vector<std::pair<float, uint8_t>> hs;
        for (float x = std::floor(mbmin[0] / 2000.f) * 2000.f; x <= mbmax[0]; x += 2000.f)
            for (float z = std::floor(mbmin[2] / 2000.f) * 2000.f; z <= mbmax[2]; z += 2000.f) {
                nav.HeightsAt(x, z, mbmin[1] - 200.f, mbmax[1] + 200.f, hs);
                for (auto& h : hs) if (h.second == AREA_STAND && nav.ComponentAt(std::array<float, 3>{x, h.first, z}.data()) == big) cand.push_back({x, h.first, z});
            }
        for (float x = std::floor(mbmin[0] / 3000.f) * 3000.f + 1500.f; x <= mbmax[0]; x += 3000.f)
            for (float z = std::floor(mbmin[2] / 3000.f) * 3000.f + 1500.f; z <= mbmax[2]; z += 3000.f) {
                nav.HeightsAt(x, z, mbmin[1] - 200.f, mbmax[1] + 200.f, hs);
                for (auto& h : hs) if (nav.ComponentAt(std::array<float, 3>{x, h.first, z}.data()) == big) targets.push_back({x, h.first, z});
            }
        // at most 600 candidates and 300 targets (evenly thinned)
        auto thin = [](std::vector<std::array<float, 3>>& v, size_t n) {
            if (v.size() <= n) return;
            std::vector<std::array<float, 3>> o;
            for (size_t i = 0; i < n; ++i) o.push_back(v[i * v.size() / n]);
            v.swap(o);
        };
        thin(cand, 600); thin(targets, 300);
        for (auto& c : cand) {
            Spot s; memcpy(s.p, c.data(), sizeof s.p);
            const float eye[3] = {c[0], c[1] + 1300.f, c[2]};     // +0xF20 = feet + 1,300 standing
            double sum = 0;
            for (auto& t : targets) {
                const float d = std::hypot(t[0] - c[0], t[2] - c[2]);
                if (d < 1500.f) continue;
                const float chest[3] = {t[0], t[1] + 800.f, t[2]};  // +0x100 = feet + 800, the body centre
                if (!nav.Clear(eye, chest, LINE_FIRE)) continue;
                s.seen++; sum += d;
                if (d > 15000.f) s.far++;
            }
            s.meanDist = s.seen ? (float)(sum / s.seen) : 0.f;
            spots.push_back(s);
        }
        std::sort(spots.begin(), spots.end(), [](const Spot& a, const Spot& b) { return a.far * 3 + a.seen > b.far * 3 + b.seen; });
        std::vector<Spot> pick;
        for (auto& s : spots) {
            bool close = false;
            for (auto& p : pick) if (std::hypot(p.p[0] - s.p[0], p.p[2] - s.p[2]) < 8000.f) close = true;
            if (!close && s.seen > 0) pick.push_back(s);
            if (pick.size() >= 8) break;
        }
        FILE* o = fopen((dir + "/sniper.tsv").c_str(), "w");
        fprintf(o, "# x y z seen far mean_dist targets  (eye feet + 1,300 to chest feet + 800, every face stops the line; far: over 15,000)\n");
        for (auto& s : pick) fprintf(o, "%.0f\t%.0f\t%.0f\t%d\t%d\t%.0f\t%zu\n", s.p[0], s.p[1], s.p[2], s.seen, s.far, s.meanDist, targets.size());
        fclose(o);
        spots.swap(pick);
    }
    const double tSniper = Now() - t0 - tBuild - tPaths - tSky - tCover;

    // ---- choke points: narrow portals the paths between spawns and objectives cross most ----
    struct Choke { float p[3]; float width; int paths; };
    std::vector<Choke> chokes;
    int chokePaths = 0;
    {
        std::vector<int> anchors = uniq;
        for (size_t o = 0; o < pts.size(); ++o) if (pts[o].kind == "objective") anchors.push_back((int)o);
        std::map<std::tuple<int, int, int>, Choke> cells;
        std::vector<uint64_t> corridor;
        for (size_t ai = 0; ai < anchors.size(); ++ai)
            for (size_t bi = ai + 1; bi < anchors.size(); ++bi) {
                float len = 0;
                if (!nav.Path(P(anchors[ai]), P(anchors[bi]), way, &len, &corridor)) continue;
                ++chokePaths;
                std::set<std::tuple<int, int, int>> mine;
                for (size_t k = 0; k + 1 < corridor.size(); ++k) {
                    float l[3], r[3];
                    if (!nav.Portal(corridor[k], corridor[k + 1], l, r)) continue;
                    // the passage's width: the portal is a polygon edge; the free width there is that edge's run to the
                    // mesh's border on both sides (approximated by the portal itself plus the walk radius on each side)
                    const float w = std::hypot(r[0] - l[0], r[2] - l[2]) + 2.f * cfg.radius;
                    if (w > 3000.f) continue;
                    const float m[3] = {(l[0] + r[0]) * 0.5f, (l[1] + r[1]) * 0.5f, (l[2] + r[2]) * 0.5f};
                    const auto key = std::make_tuple((int)std::floor(m[0] / 1500.f), (int)std::floor(m[2] / 1500.f), (int)std::floor(m[1] / 2500.f));
                    if (mine.count(key)) continue;
                    mine.insert(key);
                    auto it = cells.find(key);
                    if (it == cells.end()) cells[key] = {{m[0], m[1], m[2]}, w, 1};
                    else { it->second.paths++; it->second.width = std::min(it->second.width, w); }
                }
            }
        for (auto& kv : cells) chokes.push_back(kv.second);
        std::sort(chokes.begin(), chokes.end(), [](const Choke& a, const Choke& b) { return a.paths > b.paths; });
        std::vector<Choke> pick;
        for (auto& c : chokes) {
            bool close = false;
            for (auto& p : pick) if (std::hypot(p.p[0] - c.p[0], p.p[2] - c.p[2]) < 4000.f && std::fabs(p.p[1] - c.p[1]) < 2500.f) close = true;
            if (!close) pick.push_back(c);
            if (pick.size() >= 12) break;
        }
        chokes.swap(pick);
        FILE* o = fopen((dir + "/chokes.tsv").c_str(), "w");
        fprintf(o, "# x y z width paths of_paths  (narrow portals, width < 3,000, crossed by the paths between every pair of spawn places "
                   "and objectives)\n");
        for (auto& c : chokes) fprintf(o, "%.0f\t%.0f\t%.0f\t%.0f\t%d\t%d\n", c.p[0], c.p[1], c.p[2], c.width, c.paths, chokePaths);
        fclose(o);
    }
    const double tAll = Now() - t0;

    // ---- report ----
    FILE* o = fopen((dir + "/report.json").c_str(), "w");
    fprintf(o, "{\n \"mesh_rules\": %d,\n \"log\": \"%s\",\n \"link_stats\": \"%s\",\n", kMeshRules, log.c_str(), nav.LinkStats().c_str());
    fprintf(o, " \"config\": {\"cs\": %.0f, \"ch\": %.0f, \"radius\": %.0f, \"stand_height\": %.0f, \"crawl_height\": %.0f, \"climb\": %.0f, "
               "\"walk_ny\": %.2f, \"drop_max\": %.0f, \"climb_up_max\": %.0f, \"vault_top_max\": %.0f},\n",
            cfg.cs, cfg.ch, cfg.radius, cfg.standHeight, cfg.crawlHeight, cfg.climb, cfg.walkNy, cfg.dropMax, cfg.climbUpMax, cfg.vaultTopMax);
    fprintf(o, " \"placed_objects\": %d, \"placed_object_faces\": %d,\n", g.objects, g.objectFaces);
    fprintf(o, " \"faces\": %zu, \"face_records\": %d, \"triangles\": %d, \"tiles\": %d, \"polys\": %d, \"links\": %d, \"components\": %d, "
               "\"largest_component_polys\": %d,\n", g.faces.size(), g.faceRecords, nav.SoupTriangles(), nav.Tiles(), nav.Polys(), nav.LinkCount(),
            nav.ComponentCount(), nav.ComponentSize(big));
    fprintf(o, " \"area_m2\": {\"stand\": %.0f, \"crawl\": %.0f, \"outside_play_area\": %.0f},\n", areaStand, areaCrawl, areaOther);
    fprintf(o, " \"main_component\": %d, \"main_component_polys\": %d, \"play_components\": [", big, nav.ComponentSize(big));
    { bool f1 = true; for (int c : playComps) { fprintf(o, "%s%d", f1 ? "" : ", ", c); f1 = false; } }
    fprintf(o, "],\n");
    fprintf(o, " \"points\": %zu, \"points_off_mesh\": %d, \"points_off_main_part\": %d, \"points_fallen\": %d,\n", pts.size(), unsnapped, offMain, fell);
    fprintf(o, " \"spawn_places\": %zu, \"spawn_pairs\": %d, \"spawn_pairs_no_path\": %d, \"mean_path\": %.0f,\n", uniq.size(), pairs, pairFail,
            pairs - pairFail ? pathSum / (pairs - pairFail) : 0.0);
    fprintf(o, " \"objective_pairs\": %d, \"objective_pairs_no_path\": %d,\n", objPairs, objFail);
    fprintf(o, " \"point_detail\": [\n");
    for (size_t i = 0; i < pts.size(); ++i)
        fprintf(o, "  {\"kind\": \"%s\", \"group\": \"%s\", \"name\": \"%06x\", \"pos\": [%.1f, %.1f, %.1f], \"mesh_offset\": %.0f, \"mesh_y\": %.0f, \"area\": \"%s\", "
                   "\"component\": %d, \"main\": %s, \"fall\": %.0f, \"no_path_from\": %d, \"no_path_to\": %d}%s\n",
                pts[i].kind.c_str(), pts[i].group.c_str(), pts[i].name, pts[i].p[0], pts[i].p[1], pts[i].p[2], ptOff[i], ptComp[i] >= 0 ? snapped[i][1] : 0.f,
                AreaName(ptArea[i]), ptComp[i], ptComp[i] == big ? "true" : "false", ptFall[i], failFrom[i], failTo[i], i + 1 < pts.size() ? "," : "");
    fprintf(o, " ],\n \"sky\": {\"step\": %.0f, \"max_up\": %.0f, \"samples\": %lld, \"open\": %lld, \"storeys\": {", opt.skyStep, opt.skyMax, skyN, skyOpen);
    bool first = true;
    for (auto& kv : skyStat) {
        fprintf(o, "%s\"%s\": {\"samples\": %lld, \"open\": %lld, \"open_or_over_10000\": %lld, \"open_or_over_20000\": %lld}", first ? "" : ", ", kv.first.c_str(),
                kv.second[0], kv.second[1], kv.second[2], kv.second[3]);
        first = false;
    }
    fprintf(o, "}},\n \"storeys\": [");
    for (size_t i = 0; i < storeys.size(); ++i) fprintf(o, "%s{\"name\": \"%s\", \"from\": %.0f}", i ? ", " : "", storeys[i].name.c_str(), storeys[i].from);
    int full = 0;
    for (auto& c : cover) if (c.top >= 1500.f) ++full;
    fprintf(o, "],\n \"cover\": %zu, \"cover_full\": %d, \"sniper\": %zu, \"chokes\": %zu, \"choke_paths\": %d,\n", cover.size(), full, spots.size(), chokes.size(), chokePaths);
    fprintf(o, " \"seconds\": {\"build\": %.1f, \"paths\": %.1f, \"sky\": %.1f, \"cover\": %.1f, \"sniper\": %.1f, \"all\": %.1f}\n}\n", tBuild, tPaths, tSky, tCover,
            tSniper, tAll);
    fclose(o);
    printf("%s: %s; spawn pairs %d, no path %d; objectives %d, no path %d; sky open %.1f %%; cover %zu; %.1f s\n", dir.c_str(), log.c_str(), pairs, pairFail,
           objPairs, objFail, skyN ? 100.0 * skyOpen / skyN : 0.0, cover.size(), tAll);
    return 0;
}

bool LoadMesh(const std::string& dir, Geom& g, NavMesh& nav) {
    std::string err, log;
    if (!LoadStage(dir, g, err)) { fprintf(stderr, "%s\n", err.c_str()); return false; }
    if (!nav.Load(g, Slurp(dir + "/navmesh.bin"), log)) { fprintf(stderr, "navmesh.bin: %s\n", log.c_str()); return false; }
    return true;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc >= 2 && !strcmp(argv[1], "version")) { printf("%d\n", kMeshRules); return 0; }
    if (argc >= 3 && !strcmp(argv[1], "dump")) return CmdDump(argv[2]);
    if (argc >= 4 && !strcmp(argv[1], "obj")) return CmdObj(argv[2], argv[3]);
    if (argc >= 3 && !strcmp(argv[1], "build")) {
        BuildOpts o;
        for (int i = 3; i + 1 < argc; i += 2) {
            if (!strcmp(argv[i], "--sky-step")) o.skyStep = (float)atof(argv[i + 1]);
            else if (!strcmp(argv[i], "--sky-max")) o.skyMax = (float)atof(argv[i + 1]);
        }
        return CmdBuild(argv[2], o);
    }
    if (argc >= 3 && !strcmp(argv[1], "data")) {      // the runtime's view: mesh + tables loaded as a doll would, one walk per rule
        Geom g; NavMesh nav; NavData d; std::string err;
        if (!LoadMesh(argv[2], g, nav) || !LoadNavData(argv[2], d, err)) { fprintf(stderr, "%s\n", err.c_str()); return 1; }
        printf("%zu rule points, %zu cover, %zu sniper, %zu chokes, %zu ladders, %zu storeys\n", d.points.size(), d.cover.size(), d.sniper.size(),
               d.chokes.size(), d.ladders.size(), d.storeys.size());
        int bad = 0;
        for (int rule = 0; rule <= 5; ++rule) {
            auto a = d.Of(rule, "first", 'A'), b = d.Of(rule, "first", 'B'), any = d.Of(rule, "first"), obj = d.Of(rule, "objective");
            const RulePoint* from = !a.empty() ? a[0] : !any.empty() ? any[0] : nullptr;
            const RulePoint* to = !obj.empty() && obj[0]->list != "TARGET" ? obj[0] : !b.empty() ? b[0] : any.size() > 1 ? any.back() : nullptr;
            if (!from || !to) continue;
            std::vector<Waypoint> w; float len = 0;
            const bool ok = nav.Path(from->p, to->p, w, &len);
            const float up = nav.CeilingAbove(std::array<float, 3>{from->p[0], from->p[1] + 100.f, from->p[2]}.data(), 100000.f);
            printf("rule %d: %s %06x -> %s %06x: %s %.0f, %zu corners; sky over the start: %s; storey %s\n", rule, from->list.c_str(), from->name,
                   to->list.c_str(), to->name, ok ? "path" : "NO PATH", len, w.size(), up > 1e29f ? "open" : "roofed", d.StoreyOf(from->p[1]).c_str());
            bad += !ok;
        }
        return bad ? 2 : 0;
    }
    if (argc >= 6 && !strcmp(argv[1], "at")) {        // a place: the mesh under it, its part, the storey the mini map shows
        Geom g; NavMesh nav;
        if (!LoadMesh(argv[2], g, nav)) return 1;
        std::vector<Point> pts; std::vector<Storey> st; std::vector<LadderDef> lad;
        ReadPoints(std::string(argv[2]) + "/points.txt", pts, st, lad);
        const float p[3] = {(float)atof(argv[3]), (float)atof(argv[4]), (float)atof(argv[5])};
        const float ext[3] = {600.f, 1500.f, 600.f};
        float o[3]; uint8_t ar = 0;
        const bool on = nav.Nearest(p, ext, o, &ar);
        const float ground = nav.GroundBelow(std::array<float, 3>{p[0], p[1] + 200.f, p[2]}.data(), 3000.f);
        const float up = nav.CeilingAbove(std::array<float, 3>{p[0], (ground > -1e29f ? ground : p[1]) + 100.f, p[2]}.data(), 100000.f);
        printf("mesh %s", on ? "yes" : "NO");
        if (on) printf(" at (%.0f, %.0f, %.0f) %.0f across, area %s, part %d (%d polygons)", o[0], o[1], o[2], std::hypot(o[0] - p[0], o[2] - p[2]), AreaName(ar),
                       nav.ComponentAt(o), nav.ComponentSize(nav.ComponentAt(o)));
        printf("; collision floor under it %.0f; first face over the floor %s", ground, up > 1e29f ? "none (open sky)" : std::to_string((int)(up + 100)).c_str());
        printf("; storey %s\n", StoreyOf(st, p[1]).c_str());
        return 0;
    }
    if (argc >= 4 && !strcmp(argv[1], "lines")) {     // segments from a file (ax ay az bx by bz a line): clear or not for every LineKind
        Geom g; NavMesh nav;
        if (!LoadMesh(argv[2], g, nav)) return 1;
        std::ifstream f(argv[3]);
        float a[3], b[3];
        while (f >> a[0] >> a[1] >> a[2] >> b[0] >> b[1] >> b[2]) {
            for (int k = LINE_ALL; k <= LINE_ROCKET; ++k) printf("%d%s", nav.Clear(a, b, (LineKind)k) ? 1 : 0, k == LINE_ROCKET ? "\n" : " ");
        }
        return 0;
    }
    if (argc >= 4 && !strcmp(argv[1], "pathlist")) {  // paths from a file (ax ay az bx by bz a line): "ok length" a line
        Geom g; NavMesh nav;
        if (!LoadMesh(argv[2], g, nav)) return 1;
        std::ifstream f(argv[3]);
        float a[3], b[3];
        std::vector<Waypoint> way;
        while (f >> a[0] >> a[1] >> a[2] >> b[0] >> b[1] >> b[2]) {
            float len = 0;
            const bool ok = nav.Path(a, b, way, &len);
            printf("%d %.0f\n", ok ? 1 : 0, ok ? len : -1.f);
        }
        return 0;
    }
    if (argc >= 9 && (!strcmp(argv[1], "path") || !strcmp(argv[1], "los"))) {
        Geom g; NavMesh nav;
        if (!LoadMesh(argv[2], g, nav)) return 1;
        const float a[3] = {(float)atof(argv[3]), (float)atof(argv[4]), (float)atof(argv[5])};
        const float b[3] = {(float)atof(argv[6]), (float)atof(argv[7]), (float)atof(argv[8])};
        if (!strcmp(argv[1], "path")) {
            std::vector<Waypoint> w; float len = 0;
            const bool ok = nav.Path(a, b, w, &len);
            printf("path %s, length %.0f, %zu corners\n", ok ? "found" : "NONE", len, w.size());
            for (auto& p : w) printf("  %.0f %.0f %.0f %s%s\n", p.p[0], p.p[1], p.p[2], AreaName(p.area), p.link ? " link" : "");
            return ok ? 0 : 2;
        }
        float t = 0, n[3]; uint32_t mat = 0;
        const bool all = nav.Clear(a, b, LINE_ALL), bullet = nav.Clear(a, b, LINE_BULLET);
        printf("all faces: %s; bullet faces: %s\n", all ? "clear" : "blocked", bullet ? "clear" : "blocked");
        if (nav.FirstHit(a, b, &t, n, &mat))
            printf("first hit at %.3f: (%.0f %.0f %.0f), material %08x, normal %.2f %.2f %.2f\n", t, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t,
                   a[2] + (b[2] - a[2]) * t, mat, n[0], n[1], n[2]);
        return 0;
    }
    fprintf(stderr, "usage: mpo_navtool dump|obj|build|data|at|lines|path|pathlist|los ...\n");
    return 1;
}
