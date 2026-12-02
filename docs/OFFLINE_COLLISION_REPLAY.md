# Offline collision replay

The historical deathknell-geography archive has nine MAPS tiles and nine
MMAP tiles (grid indices 27–29 on both axes), plus 000.mmap. It contains
no VMAP data. The Agamand Mills replay region (26,30) is not in that archive.

Offline replay remains the default. An experimental opt-in for native-validated
firing recovery is provided below; do not enable it before replay validation.

## Export from the realm data host

The data root must contain maps/, mmaps/, and vmaps/. Copy or check out
this branch on the host (the Python tools have no third-party dependencies).
The centers below are logged encounter coordinates, not production rules:

```bash
python3 tools/export_collision_geography.py \
  --data-root /path/to/azerothcore/data \
  --map 0 --center 2767 782 --center 2146 -528 \
  --neighbors 1 --output tirisfal-collision-geography.tar.gz
```

The exporter includes every referenced VMAP model and the map tree,
MAPS and MMAP tiles, and SHA-256 manifest. Missing central VMAP tiles,
terrain, navigation tiles, and unresolved model files are errors. Missing
neighboring VMAP tiles are recorded as unknown coverage. Verified model
filename aliases are stored under the canonical referenced names; the
manifest records each alias.
Do not commit a large binary export to the repository; provide the archive
as a separate replay input. For local use place it in
`datadb/realm-source/tirisfal-collision-geography.tar.gz`.

## Offline replay

```powershell
py -3.12 tools/inspect_firing_access.py --archive tirisfal-collision-geography.tar.gz --map 0 --start 2761.9 770.9 115.0 --target 2767.19 781.84 119.13
```

These are example coordinates from the log, not a guaranteed live spawn
position; replay other observed target/player pairs as well. JSON reports
static visibility, coverage failures, searched nodes and candidate XYZ
path. The reader is static VMAP 4.8 only. Dynamic gameobjects, terrain
occlusion beyond walkable surface evidence, server spell flags and exact
unit collision heights are not reproduced. A candidate is not a live
authorization. Before live integration, compare the resulting path against
native Detour, verify doorway/ramp geometry against the actual realm
models, and verify real client spell behavior. Do not silently substitute
unknown collision for a clear ray.

The algorithm performs bounded Dijkstra search on sampled adjacent
walkable surfaces with collision rays. It does not require fixed target
circling, or repeated spell attempts as visibility sensors. It is not
a complete Detour implementation, and grid resolution may miss narrow
passages. Synthetic doorway and malformed-data tests run in CI.


## Experimental live validation (Windows)

Keep the uploaded archive in the local checkout at
`datadb/realm-source/tirisfal-collision-geography.tar.gz`. It is not a required
repository asset. First run the offline replay using that archive and observed
world coordinates. In PowerShell, opt in only for a monitored test:

```powershell
$env:WOTLKBUDDY_STATIC_COLLISION = "1"
$env:WOTLKBUDDY_COLLISION_ARCHIVE = "$HOME\wotlkbuddy-v05\datadb\realm-source\tirisfal-collision-geography.tar.gz"
```

Then use the normal questing command. A known wall vetoes a blind approach.
For blocked LOS, sampled walkable surfaces and static model collision propose
a firing position. Prefer a complete native Detour route, but if that
route is rejected, preserve the sampled path's bends and independently
validate every leg with native short raycasts and static body clearance. The character must retain the exact target,
recheck live position and aggro before movement, and confirm live spell
damage afterward. Unknown geometry keeps the existing native recovery
behavior. A failed bounded search reports its status and does not guess a
path through the wall. The experiment can be disabled with
`Remove-Item Env:WOTLKBUDDY_STATIC_COLLISION`.

This does not implement dynamic door state or terrain spell LOS, or guarantee
a route through every entrance. The search tries up to six distinct endpoints per search tree, with at most
18 candidate validations, nine search passes, 9,000 examined nodes and a 12-second
planning budget. A failed sampled walking edge is remembered locally; the
next search discards its stale parent tree and checks native clearance on
nearby edges. The static edge cache is scoped to the current planning session. Real client validation and wider-zone coverage
remain required. To exercise the exact experimental native planner without
keyboard input, add `--nav-dll` and `--python32` to the offline replay command.
The report includes `native_status`, `native_path`, `native_cost`, and timing.
The complete route must satisfy a 55-yard walking-length limit and a
45-yard horizontal displacement limit. Per-candidate diagnostics include
native rejection reasons, sampled-route validation, and the selected
route source. The deadline is checked between native requests, not a hard
interrupt of a request already in flight.

`replan_requested` and `learned_edges_before` show whether rejected walking
segments actually influenced later searches. A learned edge is local to this
planning session, not a permanent world obstruction.

When the search tree is exhausted, the planner tries alternate grid spacings
(1.5, 1, 2 and 2.5 yards) within the same overall budget. `native_search`
reports each pass's resolution, termination status, remaining nodes and
native edge checks. `native_detail` reports the actual short-ray hit fraction
or native mesh surface mismatch, including horizontal and vertical gaps.
Neither failure type is treated as clearance.

## Full local geography library

Extract the realm's maps/, mmaps/ and vmaps/ into datadb/geography/.
The terrain and mesh readers discover that directory automatically; to use
another location set WOTLKBUDDY_GEOGRAPHY_ROOT to its absolute path.
Keep these generated files outside version control. The readers use native
flat MAP/MMAP names and existing VMAP tile coordinates, with bounded caches.
Static collision remains opt-in: set WOTLKBUDDY_STATIC_COLLISION=1 and remove
WOTLKBUDDY_COLLISION_ARCHIVE to prefer the full directory, or set the latter
to that directory explicitly. Missing or incompatible tiles remain unknown.
The offline --archive argument also accepts the extracted directory.
