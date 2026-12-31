// MPO / MPO+ stage collision file (.geom) for the bots (the project's notes). The format is the one the project
// project proved byte for byte (its the project's notes, tools/mapaudit/geomfile.py); this is a
// read-only C++ port of that reader, checked face for face against it (tools/nav/check_decoder.py).
//
// Units and axes: game units (consistent with millimetres), Y up, the world as the game holds it: no
// conversion anywhere (a bot reads the player's position in the same space).
#pragma once
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace mponav {

constexpr uint32_t kGeomMagic = 0x0BF1F882u;   // MPO / MPO+ (.geom of the online stages)
constexpr uint32_t kGeomMagicPW = 0x0BF81E1Au; // the "PW" stage folders: another layout, not read (the project's notes)
// The game's own ray masks on a face's material: a ray
// meets the face when (mat & mask) != 0 and (mat & exclude) == 0 (the project's notes).
inline bool HoldsWalker(uint32_t m) { return (m & 0x10u) && !(m & 0x20002u); }   // the body, soft radius 400
inline bool StopsBullet(uint32_t m) { return (m & 0x42u) != 0; }                 // a gun's bullet, the sight's point
inline bool StopsCamera(uint32_t m) { return (m & 0x82u) != 0; }
inline bool StopsLock(uint32_t m) { return (m & 0x2000u) && !(m & 0x2u); }       // the lock-on, taken and kept; the marks on players in first person
inline bool StopsGrenade(uint32_t m) { return (m & 0x82u) != 0; }                // thrown, in flight (radius 50)
inline bool StopsClimb(uint32_t m) { return (m & 0x10u) && !(m & 0x424002u); }   // the way of a climb (the project's notes)
inline bool ClimbFloor(uint32_t m) { return StopsClimb(m) && (m & 0x4u); }       // the floor it ends on
inline bool SlidesOff(uint32_t m) { return (m & 0x404000u) != 0; }                // a floor that puts him in the sliding state
inline bool StopsRocket(uint32_t m) { return (m & 0xC6u) != 0; }

struct Face {
    float v[4][3];      // world vertices (local i16 + the record's f32 translation)
    float n[3];         // stored normal (i16 / 32000)
    int16_t nraw[3];    // the stored normal as read
    uint32_t mat;       // material word (low 24 bits: surface behaviour, the ray masks above)
    uint32_t facehash;  // the leaf's surface effect id
    int records;        // how many cells hold this face (the grid copies a face into every cell it crosses)
    int object;         // 0: a face of the grid; n: a face of placed object n (a 0x042005 node: an object of the object
                        // group, chunk type 1, placed by a matrix; the project's notes)
};

struct Locator {
    uint32_t name;      // strcode24 of the point's name (the scripts list points by these hashes)
    uint32_t parent;    // the group's name (0 at the top)
    bool hasPos, hasRot;
    float pos[4];
    uint16_t rot[4];    // rot[1] = yaw, 65536 = one turn; facing = (sin yaw, cos yaw) in (X, Z)
};

struct Zone {           // grid descriptor 0x21 / 0x41 nodes: volumes along the axes
    uint32_t kind;      // node kind (0x802024 zone, 0x802044 trigger)
    uint32_t id;
    float half[3], centre[3];
};

struct Geom {
    std::vector<Face> faces;            // distinct faces (deduplicated across cells)
    std::vector<Locator> locators;      // every node that carries a position
    std::vector<Zone> zones;            // distinct zone / trigger volumes
    int faceRecords = 0;                // face records in the grid (with the copies)
    int objects = 0;                    // distinct placed objects (0x042005 nodes) read
    int objectFaces = 0;                // their faces (in world coordinates)
    float gridBase[3] = {0, 0, 0};
    int gridStep[3] = {0, 0, 0}, gridN[3] = {0, 0, 0};
    float bmin[3] = {0, 0, 0}, bmax[3] = {0, 0, 0};   // the faces' extent
    const Locator* Find(uint32_t name) const;
};

// zone ids the game's own data gives a meaning (the project's notes): the stage scripts set a trap on 0x2826F3 volumes that turns
// the camera's dust effect off "(屋内)" (indoors) and on "(屋外)" (outdoors) (stock n01kai proc 82); 0x7AFC08 volumes are 500 tall
// and lie under low ceilings (the crawl spaces), one of the ids the main program knows by value (ULUS10290 BOOT.BIN link 0x863F0)
constexpr uint32_t kZoneIndoor = 0x2826F3u;
constexpr uint32_t kZoneCrawl = 0x7AFC08u;
// p inside a zone volume of that id (the volumes along the axes; a zone is stored once per grid cell it crosses)
bool InZone(const Geom& g, uint32_t id, const float* p);

// decode a .geom; false and err when the file is not one this reader knows
bool DecodeGeom(const uint8_t* data, size_t size, Geom& out, std::string& err);
bool LoadGeomFile(const std::string& path, Geom& out, std::string& err);
// a stage folder: stage.geom, and the faces of the objects its script places (objects.tsv, tools/nav/objects.py: doors, gates, trucks,
// which the game tests every ray against as well; the project's notes), when that file is there. Their Face::object is -2.
bool LoadStage(const std::string& dir, Geom& out, std::string& err);

// the engine's 24-bit name hash (rotate left 5, add the byte)
uint32_t StrCode24(const char* s);

}  // namespace mponav
