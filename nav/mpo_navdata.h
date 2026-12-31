// The per-stage tables the doll runtime reads beside the mesh (the project's notes): spawn / respawn points and objectives per
// rule (rules.tsv, tools/nav/spawns.py), cover points, sniper spots, choke points (cover.tsv, sniper.tsv, chokes.tsv,
// mpo_navtool build), ladders and storeys (points.txt). All in game units, the game's world coordinates.
// The sky (fulton or white flag) is asked of the collision at run time: NavMesh::CeilingAbove (the project's notes).
#pragma once
#include "mpo_nav.h"
#include <cstdint>
#include <string>
#include <vector>

namespace mponav {

struct RulePoint {
    int rule;                 // the script's rule value (0 DM, 1 TDM, 2 CM, 3 TCM, 4 SR, 5 any other: chat room)
    std::string role;         // "first", "respawn", "objective"
    char team;                // 'A', 'B' or '-' (team A = the script's first list: RED in TCM, the project's notes)
    std::string list;         // the script list (DM, TDM1_A, ..., KEROTAN, GOAL_A, CM_GOAL, TARGET)
    int count;                // how many of the list the script uses for this rule and role
    uint32_t name;            // the locator's name hash
    float p[3];
    int yaw;                  // 65536 = one turn; -1: none (facing +Z)
};

struct CoverPoint { float p[3], dir[2], top; bool full; };            // dir: toward the obstacle (the side it covers)
struct SniperSpot { float p[3]; int seen, far; float meanDist; };
struct ChokePoint { float p[3], width; int paths, ofPaths; };
struct StoreyDef { std::string name; float from; };

struct NavData {
    std::vector<RulePoint> points;
    std::vector<CoverPoint> cover;
    std::vector<SniperSpot> sniper;
    std::vector<ChokePoint> chokes;
    std::vector<LadderDef> ladders;
    std::vector<StoreyDef> storeys;
    // the points of a rule and role (team 0: any), in the script's order and count
    std::vector<const RulePoint*> Of(int rule, const char* role, char team = 0) const;
    // the storey the mini map shows for feet at y (the game takes it from the body centre, feet + 800)
    std::string StoreyOf(float y) const;
};

bool LoadNavData(const std::string& stageDir, NavData& out, std::string& err);

}  // namespace mponav
