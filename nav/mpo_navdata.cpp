// Per-stage tables beside the mesh (mpo_navdata.h)
#include "mpo_navdata.h"
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>

namespace mponav {
namespace {

template <class F> bool Lines(const std::string& path, F f) {
    std::ifstream in(path);
    if (!in) return false;
    std::string line;
    while (std::getline(in, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream s(line);
        f(s, line);
    }
    return true;
}

}  // namespace

std::vector<const RulePoint*> NavData::Of(int rule, const char* role, char team) const {
    std::vector<const RulePoint*> out;
    for (const RulePoint& p : points)
        if (p.rule == rule && p.role == role && (!team || p.team == team)) out.push_back(&p);
    return out;
}

std::string NavData::StoreyOf(float y) const {
    if (storeys.empty()) return "1";
    const StoreyDef* lowest = &storeys[0];
    for (auto& s : storeys) if (s.from < lowest->from) lowest = &s;
    const StoreyDef* best = nullptr;
    for (auto& s : storeys) if (y + 800.f > s.from && (!best || s.from > best->from)) best = &s;
    return (best ? best : lowest)->name;
}

bool LoadNavData(const std::string& dir, NavData& d, std::string& err) {
    d = NavData();
    bool ok = Lines(dir + "/rules.tsv", [&](std::istringstream& s, const std::string&) {
        RulePoint p; std::string team, hex;
        s >> p.rule >> p.role >> team >> p.list >> p.count >> hex >> p.p[0] >> p.p[1] >> p.p[2] >> p.yaw;
        if (!s) return;
        p.team = team.empty() ? '-' : team[0];
        p.name = (uint32_t)strtoul(hex.c_str(), nullptr, 16);
        d.points.push_back(p);
    });
    if (!ok) { err = "no rules.tsv in " + dir; return false; }
    Lines(dir + "/cover.tsv", [&](std::istringstream& s, const std::string&) {
        CoverPoint c; std::string kind;
        s >> c.p[0] >> c.p[1] >> c.p[2] >> c.dir[0] >> c.dir[1] >> c.top >> kind;
        c.full = kind == "full";
        if (s) d.cover.push_back(c);
    });
    Lines(dir + "/sniper.tsv", [&](std::istringstream& s, const std::string&) {
        SniperSpot x; int targets = 0;
        s >> x.p[0] >> x.p[1] >> x.p[2] >> x.seen >> x.far >> x.meanDist >> targets;
        if (s) d.sniper.push_back(x);
    });
    Lines(dir + "/chokes.tsv", [&](std::istringstream& s, const std::string&) {
        ChokePoint c;
        s >> c.p[0] >> c.p[1] >> c.p[2] >> c.width >> c.paths >> c.ofPaths;
        if (s) d.chokes.push_back(c);
    });
    Lines(dir + "/points.txt", [&](std::istringstream& s, const std::string&) {
        std::string kind;
        s >> kind;
        if (kind == "storey") {
            StoreyDef st; s >> st.name >> st.from;
            if (s) d.storeys.push_back(st);
        } else if (kind == "ladder") {
            LadderDef L; std::string hex; int yaw = 0;
            s >> hex >> L.foot[0] >> L.foot[1] >> L.foot[2] >> L.top[0] >> L.top[1] >> L.top[2] >> L.base[0] >> L.base[1] >> L.base[2] >> L.height >> yaw;
            L.id = (uint32_t)strtoul(hex.c_str(), nullptr, 16); L.yaw = (uint16_t)yaw;
            if (s) d.ladders.push_back(L);
        }
    });
    return true;
}

}  // namespace mponav
