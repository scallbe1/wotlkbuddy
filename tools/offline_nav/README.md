# Offline route replay

Replays the route planner from a logged position on the realm's real navmesh,
before a navigation change is merged.

1. Extract the map tiles: `tar xzf wotlk-world-geography.tar.gz --wildcards 'mmaps/000.mmap' 'mmaps/0002*.mmtile' 'mmaps/0003*.mmtile'`
2. Build Detour (Linux): `git clone --depth 1 https://github.com/recastnavigation/recastnavigation` then
   `g++ -O2 -shared -fPIC -DDT_POLYREF64 -Irecastnavigation/Detour/Include tools/offline_nav/nav.cpp recastnavigation/Detour/Source/*.cpp -o nav/libnav.so`
3. Run from a folder holding `nav/libnav.so` and `mmaps/`:
   `python tools/offline_nav/replay_route.py X Y Z  X Y Z` (start, destination). `POLYS=40` mimics a short Detour search budget.
