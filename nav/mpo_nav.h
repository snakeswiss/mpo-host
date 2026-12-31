// The bots' navigation on an MPO / MPO+ stage (the project's notes): a Recast navigation mesh built from the stage's own
// collision faces (mpo_geom.h), Detour paths over it, and the line tests the bots' eyes and guns need (no sight and no
// shot through what the collision holds: the MGO1 Host wall-bang lesson, the project's notes).
//
// Modelled on MGO1 Host's doll_nav (MGO1Loader/doll_nav.cpp, build 1.02): tiles, postures by clearance, one-way drops,
// climbs and vaults with the action button as off-mesh links, components, a saved mesh. MPO differs: no crouch walk (a
// crouched player who moves crawls, the project's notes), so two postures (stand, crawl); no ladder volumes.
// Units: game units (= millimetres, the project's notes), Y up, the game's own world coordinates.
#pragma once
#include "mpo_geom.h"
#include <array>
#include <cstdint>
#include <string>
#include <vector>

class dtNavMesh;
class dtNavMeshQuery;
class dtQueryFilter;

namespace mponav {

enum NavArea : uint8_t { AREA_STAND = 1, AREA_CRAWL = 3, AREA_DROP = 4, AREA_CLIMB = 5, AREA_LADDER = 6, AREA_VAULT = 7, AREA_LEAP = 8 };
enum NavFlag : uint16_t { NF_STAND = 1, NF_CRAWL = 4, NF_DROP = 8, NF_CLIMB = 16, NF_LADDER = 32, NF_VAULT = 64, NF_LEAP = 128 };

// A ladder the stage script places (its "climb trap": tools/nav/spawns.py ladders): the two volumes the player takes it from
// (foot, top: the volumes' bottom centre), its base, height and facing (yaw, 65536 = one turn)
struct LadderDef {
    uint32_t id = 0;
    float foot[3], top[3], base[3];
    float height = 0;
    uint16_t yaw = 0;
};
const char* AreaName(uint8_t area);

// Every value says where it comes from (the project's notes). = measured in the game by the project's map audit.
// navmesh.bin holds this block as it stands: with a field more or less, no other build of the library reads the files. Do not change
// its layout; new constants go elsewhere (ClimbRule).
struct NavConfig {
    float cs = 25.f, ch = 10.f;          // voxel size: a 850 walkway (passed by players) keeps 2 cells after the erosion, a 810 one
                                         // (held them, the project's notes) 0 or 1
    float radius = 400.f;                // a wall faced head-on stops the player's centre 410 from its plane
    float standHeight = 1500.f;          // clearance to walk standing (the walk model's body band: 120 to 1,500)
    float crawlHeight = 450.f;           // clearance to crawl (crawling: body centre feet + 300; stock n01kai's tunnels
                                         // under the ground between its trenches are 500 high)
    float climb = 520.f;                 // a step walked up: 500, and 20 for the rounding to cells.
                                         //  283 rises of 500 with a walking action at both ends, against
                                         // 2 of 550, 6 of 600, 3 of 700; one seen close: work/speed/cap/work/run/cap2_B_h, n15, t 775.00 to
                                         // 775.35, feet 5,000 to 5,499, action 6. From 700 on TRIANGLE (ClimbRule); 550 to 650 is open
    float walkNy = 0.6f;                 // a floor: stored normal Y >= 0.6 (the walk model's WALK_NY)
    float dropMax = 6000.f;              // a ledge dropped down, one way: falls of 2,500 to 6,000 cost no LIFE (119 of 119)
    float climbUpMax = 1240.f;           // the highest step TRIANGLE climbs (ClimbRule)
    float vaultTopMax = 1000.f;          // a block climbed over: its top at most this high (as climbUpMax)
    float vaultDownMax = 1000.f;         // the far floor up to this much lower
    float thickMax = 1300.f;             // the block at most this thick (a wider top keeps polygons of its own: a climb, then a drop)
    int tileCells = 256;
};
static_assert(sizeof(NavConfig) == 52, "navmesh.bin holds NavConfig: every stage's mesh and every navserve would have to be replaced together");

// The version of the rules a mesh is made by, in its report.json ("mesh_rules") and from `mpo_navtool version`: raised with every change that
// makes other meshes. 1: the game's own rules (e6a320a, 22/12/2026); 2: a climb starts only where he can stand;
// 3: a drop walked off standing has room for him up to the edge and past it (DropRoom).
constexpr int kMeshRules = 3;
constexpr float DropRoom = 1400.f;      // over the floor he comes from; under NavConfig::standHeight by the rounding of the mesh's heights

// When TRIANGLE climbs:
//  standing, F the height of the own floor: a ball of `ball` from F + eye at the centre to F + over at `reach` straight ahead
// must pass, and there a floor must lie between F + low and F + over. Otherwise TRIANGLE presses the player to the wall. No vault exists.
struct ClimbRule {
    static constexpr float reach = 655.f, eye = 1243.f, over = 1450.f, low = 700.f, ball = 200.f;
    static constexpr float touch = 405.f;            // his centre before the wall he pushes against
};

// Something low without a floor on top is stepped over up to this height.
constexpr float kLowThing = 400.f;

// A fall that costs LIFE: a drop from dropMax to leapMax, taken only where no other way leads on (its path cost). 8,000 cost
// 82 of 274 and 70 of 234, 7,600 cost 76 of 256: 30 % of the soldier's maximum each time; 14,450 killed. What lies between 8,500 and that is not
// known. n15's terrace (Y 11,000 over 3,000) has no other way out: its windows are closed to TRIANGLE.
struct FallRule {
    static constexpr float leapMax = 8500.f, leapCost = 20.f;
};

struct Waypoint {
    float p[3];
    uint8_t area;                        // the area from this point on (NavArea)
    bool link;                           // a drop, climb or vault starts here (to the next point)
};

// Which faces a line test holds (the game's own masks: mpo_geom.h, the project's notes).
// LINE_ALL     every face of the file: nothing at all between two points (the old, safest test).
// LINE_BULLET  the faces that stop a bullet.
// LINE_WALK    the faces that hold a walker: the mesh, its links and the ways out of a floor are built with it.
// LINE_SIGHT   what a player cannot see through: the faces that stop the camera or the lock-on. The game draws from another
//              file, so this is the nearest the collision tells; both masks together are the careful side.
// LINE_FIRE    what stops the sight or the bullet: a shot worth firing needs it clear.
// LINE_GRENADE a grenade in flight, LINE_ROCKET a rocket.
enum LineKind : uint8_t { LINE_ALL = 0, LINE_BULLET = 1, LINE_WALK = 2, LINE_SIGHT = 3, LINE_FIRE = 4, LINE_GRENADE = 5, LINE_ROCKET = 6,
                          LINE_CLIMB_WAY = 7, LINE_CLIMB_FLOOR = 8 };       // the two tests of ClimbRule

class NavMesh {
public:
    NavMesh();
    ~NavMesh();
    NavMesh(const NavMesh&) = delete;
    NavMesh& operator=(const NavMesh&) = delete;

    // keep: points (objectives) whose floor within 1.5 m stays walkable against the erosion
    bool Build(const Geom& g, const NavConfig& c, const std::vector<std::array<float, 3>>& keep, const std::vector<LadderDef>& ladders,
               std::string& log);
    bool Save(std::string& out) const;                       // the mesh and its links, in bytes
    bool Load(const Geom& g, const std::string& in, std::string& log);
    bool Ready() const { return query_ != nullptr; }

    bool Nearest(const float* p, const float* ext, float* out, uint8_t* area = nullptr) const;
    // a path (corners); false when either end is off the mesh or only a partial path exists
    bool Path(const float* from, const float* to, std::vector<Waypoint>& out, float* length = nullptr,
              std::vector<uint64_t>* corridor = nullptr) const;
    // heights of the mesh at (x, z), every storey (the polygons over the column), top first
    void HeightsAt(float x, float z, float ylo, float yhi, std::vector<std::pair<float, uint8_t>>& out) const;
    int ComponentAt(const float* p) const;
    int ComponentSize(int c) const { return c >= 0 && c < (int)compSize_.size() ? compSize_[c] : 0; }
    int ComponentCount() const { return (int)compSize_.size(); }
    int LargestComponent() const;
    uint8_t AreaAt(const float* p) const;
    void Triangles(std::vector<float>& tris, std::vector<uint8_t>& areas, std::vector<int>* comps = nullptr) const;
    int LinkCount() const { return (int)linkArea_.size(); }
    bool LinkAt(int i, float* a, float* b, uint8_t* area) const;
    // portal of two neighbour polygons of a corridor (their shared edge), false when they are not neighbours
    bool Portal(uint64_t from, uint64_t to, float* left, float* right) const;
    bool PolyCenter(uint64_t ref, float* out) const;

    // ---- the collision itself (every face, not the mesh) ----
    bool Clear(const float* a, const float* b, LineKind k = LINE_ALL) const;            // nothing between a and b
    bool FirstHit(const float* a, const float* b, float* t, float* normal, uint32_t* mat = nullptr, LineKind k = LINE_ALL) const;
    float GroundBelow(const float* p, float maxDown) const;    // the first floor that carries a player under p within maxDown, -1e30 if none
    // the first face straight above p within maxUp: its height over p (1e30 when none: open sky up to maxUp)
    float CeilingAbove(const float* p, float maxUp, uint32_t* mat = nullptr) const;

    const NavConfig& Config() const { return cfg_; }
    int Tiles() const { return tiles_; }
    int Polys() const { return polys_; }
    int SoupTriangles() const;
    std::string LinkStats() const { return linkStats_; }

private:
    dtNavMesh* mesh_ = nullptr;
    dtNavMeshQuery* query_ = nullptr;
    dtQueryFilter* filter_ = nullptr;
    NavConfig cfg_;
    int tiles_ = 0, polys_ = 0;
    std::vector<int> compSize_;
    std::vector<std::vector<int>> comp_;
    std::vector<float> linkPts_;
    std::vector<uint8_t> linkArea_;
    std::string linkStats_;
    struct Soups;
    Soups* soups_ = nullptr;
    void Finish(dtNavMesh* mesh);
    void Components();
    int CompOf(uint64_t ref) const;
};

}  // namespace mponav
