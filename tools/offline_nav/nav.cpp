// Minimal Detour pathfinder over AzerothCore MMAP tiles, for offline replays.
#include "DetourNavMesh.h"
#include "DetourNavMeshQuery.h"
#include "DetourCommon.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

static dtNavMesh* mesh = nullptr;
static dtNavMeshQuery* query = nullptr;
static dtQueryFilter filter;

static bool read_file(const std::string& path, std::vector<unsigned char>& out) {
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) return false;
    fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    out.resize(n);
    size_t got = fread(out.data(), 1, n, f); fclose(f);
    return got == (size_t)n;
}

extern "C" int nav_init(const char* dir) {
    std::vector<unsigned char> p;
    if (!read_file(std::string(dir) + "/000.mmap", p) || p.size() < 28) return -1;
    dtNavMeshParams params; memcpy(&params, p.data(), sizeof(params));
    params.maxTiles = 4096; params.maxPolys = 1 << 20;
    mesh = dtAllocNavMesh();
    if (dtStatusFailed(mesh->init(&params))) return -2;
    int added = 0;
    for (int x = 20; x < 40; ++x) for (int y = 20; y < 50; ++y) {
        char name[64]; snprintf(name, sizeof name, "%s/000%02d%02d.mmtile", dir, x, y);
        std::vector<unsigned char> t;
        if (!read_file(name, t) || t.size() < 20) continue;
        unsigned int size; memcpy(&size, t.data() + 12, 4);
        if (size > t.size()) continue;
        unsigned char* data = (unsigned char*)dtAlloc(size, DT_ALLOC_PERM);
        memcpy(data, t.data() + (t.size() - size), size);
        if (dtStatusSucceed(mesh->addTile(data, size, DT_TILE_FREE_DATA, 0, nullptr))) ++added;
        else dtFree(data);
    }
    query = dtAllocNavMeshQuery();
    if (dtStatusFailed(query->init(mesh, 65535))) return -3;
    filter.setIncludeFlags(0xffff); filter.setExcludeFlags(0);
    return added;
}

static void to_dt(const float* wow, float* dt) { dt[0] = wow[1]; dt[1] = wow[2]; dt[2] = wow[0]; }
static void to_wow(const float* dt, float* wow) { wow[0] = dt[2]; wow[1] = dt[0]; wow[2] = dt[1]; }

extern "C" int nav_nearest(const float* p, float* out) {
    float c[3], ext[3] = {3, 6, 3}, hit[3]; dtPolyRef ref = 0; to_dt(p, c);
    if (dtStatusFailed(query->findNearestPoly(c, ext, &filter, &ref, hit)) || !ref) return 0;
    to_wow(hit, out); return 1;
}

// max_polys mimics the in-game DLL's search budget; 0 = unlimited (2048).
extern "C" int nav_path(const float* a, const float* b, float* out, int max_points, int max_polys) {
    float s[3], e[3], ext[3] = {3, 6, 3}, sp[3], ep[3]; to_dt(a, s); to_dt(b, e);
    dtPolyRef sr = 0, er = 0;
    query->findNearestPoly(s, ext, &filter, &sr, sp);
    query->findNearestPoly(e, ext, &filter, &er, ep);
    if (!sr || !er) return 0;
    int limit = max_polys > 0 ? max_polys : 2048;
    std::vector<dtPolyRef> polys(limit); int n = 0;
    query->findPath(sr, er, sp, ep, &filter, polys.data(), &n, limit);
    if (!n) return 0;
    float end[3]; dtVcopy(end, ep);
    if (polys[n-1] != er) query->closestPointOnPoly(polys[n-1], ep, end, nullptr);
    std::vector<float> pts(max_points * 3); int m = 0;
    query->findStraightPath(sp, end, polys.data(), n, pts.data(), nullptr, nullptr, &m, max_points);
    for (int i = 0; i < m; ++i) to_wow(&pts[i*3], &out[i*3]);
    return m;
}
