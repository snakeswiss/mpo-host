// navserve: the stage's navigation queries for the Python doll brain (brain/nav.py), one process per doll, a line
// protocol on stdin / stdout. It links the NAV library (nav/mpo_geom, mpo_nav) as it is; the C++ brain of a host-only
// build will call the same functions in process (the project's notes).
//
//   load DIR                     -> ok POLYS PARTS | err MSG      (DIR: work/nav/stages/<set>/<id>: stage.geom + navmesh.bin)
//   path ax ay az bx by bz       -> ok LEN N x y z area link ...  | none
//   clear k ax ay az bx by bz ... -> one 0/1 per segment (k: LineKind of nav/mpo_nav.h)
//   ceil x y z                   -> height of the first face over p (1e30: open sky up to 100,000)
//   indoor x y z                 -> 1 inside one of the game's indoor volumes (zone 0x2826F3), else 0
//   near x y z                   -> ok x y z area part | none     (nearest mesh point within 600 across, 1,500 up / down)
//   ground x y z                 -> y of the first surface under p within 5,000 (-1e30 none)
//   quit
#include "mpo_geom.h"
#include "mpo_nav.h"
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

using namespace mponav;

static std::string Slurp(const std::string& p) {
    std::ifstream f(p, std::ios::binary);
    std::ostringstream s;
    s << f.rdbuf();
    return s.str();
}

int main() {
    std::ios::sync_with_stdio(false);
    std::unique_ptr<Geom> g;
    std::unique_ptr<NavMesh> nav;
    std::string line;
    while (std::getline(std::cin, line)) {
        std::istringstream in(line);
        std::string cmd;
        in >> cmd;
        std::ostringstream out;
        if (cmd == "quit") break;
        if (cmd == "load") {
            std::string dir, err, log;
            in >> dir;
            auto ng = std::make_unique<Geom>();
            auto nn = std::make_unique<NavMesh>();
            if (!LoadStage(dir, *ng, err)) out << "err geom " << err;
            else if (!nn->Load(*ng, Slurp(dir + "/navmesh.bin"), log)) out << "err navmesh " << log;
            else {
                g = std::move(ng);
                nav = std::move(nn);
                out << "ok " << nav->Polys() << " " << nav->ComponentCount();
            }
        } else if (!nav) {
            out << "err not loaded";
        } else if (cmd == "path") {
            float a[3], b[3];
            in >> a[0] >> a[1] >> a[2] >> b[0] >> b[1] >> b[2];
            std::vector<Waypoint> w;
            float len = 0;
            if (nav->Path(a, b, w, &len)) {
                out << "ok " << (int)len << " " << w.size();
                for (auto& p : w) out << " " << (int)p.p[0] << " " << (int)p.p[1] << " " << (int)p.p[2] << " " << (int)p.area << " " << (p.link ? 1 : 0);
            } else out << "none";
        } else if (cmd == "clear") {
            int k = 0;
            in >> k;
            float a[3], b[3];
            bool first = true;
            while (in >> a[0] >> a[1] >> a[2] >> b[0] >> b[1] >> b[2]) {
                out << (first ? "" : " ") << (nav->Clear(a, b, (LineKind)k) ? 1 : 0);
                first = false;
            }
        } else if (cmd == "ceil") {
            float p[3];
            in >> p[0] >> p[1] >> p[2];
            const float h = nav->CeilingAbove(p, 100000.f);
            out << (h > 1e29f ? 1e30 : (double)h);
        } else if (cmd == "indoor") {
            float p[3];
            in >> p[0] >> p[1] >> p[2];
            out << (InZone(*g, kZoneIndoor, p) ? 1 : 0);
        } else if (cmd == "near") {
            float p[3], o[3];
            in >> p[0] >> p[1] >> p[2];
            const float ext[3] = {600.f, 1500.f, 600.f};
            uint8_t ar = 0;
            if (nav->Nearest(p, ext, o, &ar)) out << "ok " << (int)o[0] << " " << (int)o[1] << " " << (int)o[2] << " " << (int)ar << " " << nav->ComponentAt(o);
            else out << "none";
        } else if (cmd == "ground") {
            float p[3];
            in >> p[0] >> p[1] >> p[2];
            out << nav->GroundBelow(p, 5000.f);
        } else {
            out << "err unknown " << cmd;
        }
        std::cout << out.str() << "\n" << std::flush;
    }
    return 0;
}
