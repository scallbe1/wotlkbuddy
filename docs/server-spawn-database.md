# Server-derived creature spawn database

WotLKBuddy consumes a SQLite `spawns(entry, map_id, x, y, z)` table.
The repository includes `datadb/CreatureSpawns.db`, a server-derived snapshot
of 153,126 unique positions. It is the default for source checkouts; installed
packages can fetch a pinned, hash-verified copy. No CopilotBuddy spawn database
is required. For a different world server, explicitly select its own snapshot
using `--spawns-db`.

## Export

From an authorized AzerothCore world database, export all creature spawns as
UTF-8 TSV without a header, five columns in the following order:
creature template entry, map ID, position_x, position_y, position_z.

For AzerothCore schemas with the id1/id2/id3 columns:

```sql
SELECT id1, map, position_x, position_y, position_z FROM creature WHERE id1 > 0
UNION ALL
SELECT id2, map, position_x, position_y, position_z FROM creature WHERE id2 > 0
UNION ALL
SELECT id3, map, position_x, position_y, position_z FROM creature WHERE id3 > 0;
```

For older schemas with a single `id` template column, use that column
instead. Check `SHOW COLUMNS FROM creature` on your own server first.
MySQL's `--batch --skip-column-names` output provides the expected format.
Export only the world creature positions; no accounts, characters or credentials.

## Import and use

Transfer the TSV to the client and run from the project checkout:

```powershell
py -3.12 -m wotlkbuddy.questing.import_server_spawns "$HOME\server-spawns.tsv" "$HOME\ServerCreatureSpawns.db"
```

For a custom server, use the existing option in your normal command:

```powershell
--spawns-db "$HOME\ServerCreatureSpawns.db"
```

Refresh after server world changes by exporting again and rerunning the import
with `--replace`, while the bot is stopped. Malformed or empty data never
replaces a working snapshot. The output records source filename, SHA-256,
import time and row count. Do not check private server snapshots into Git.

The snapshot is used by all existing CreatureSpawnDatabase queries.
For an NPC whose profile location no longer matches, a unique server spawn
cluster can replace that stale location; ambiguous locations remain rejected.
The existing Detour path and live NPC identity checks remain mandatory.
This is static world spawn data, not proof that an event, phase, spawn mask,
random template or temporarily absent NPC is currently active.

This does not yet import quest definitions, trainer services, NPC vendor
stock, or object spawn data. Those can use the same server-derived approach
in later work.

## Moving NPCs

An optional `CreaturePatrols.tsv` beside the selected spawn database supplies
server waypoint paths. The repository includes Gordo's 30 observed AzerothCore
waypoints as the first route; other NPCs use their static behavior until data
is supplied. Export the following read-only query (no header; tab-separated)
for servers with the single `creature.id` schema:

```sql
SELECT c.id, c.map, c.guid, w.id, w.point,
       w.position_x, w.position_y, w.position_z
FROM creature c
LEFT JOIN creature_addon ca ON ca.guid = c.guid
LEFT JOIN creature_template_addon cta ON cta.entry = c.id
JOIN waypoint_data w ON w.id = COALESCE(NULLIF(ca.path_id,0),
                                       NULLIF(cta.path_id,0))
WHERE c.MovementType = 2
ORDER BY c.id,c.map,c.guid,w.id,w.point;
```

For id1/id2/id3 schemas adapt the entry join to the server schema. SmartAI
scripted paths and random movement are not covered by this export. The lookup
requires a unique route near the selected static spawn. Each move is planned
through the existing Detour/encounter navigation. Live creature observations
and exact target GUID must agree at interaction range. No guessed map
percentage conversion is used.

Patrol pickup searches now use a separate initial approach budget and a distance-scaled
sweep budget. A timed-out leg can resume only after measured progress; a live
sighting during travel interrupts the sweep for exact NPC reacquisition. Failed
or skipped waypoints are reported separately from successfully reached waypoints.
The same data format works for any uniquely matched waypoint patrol. Scripted
movement and moving quest turn-in routing remain separate work.

For a complete server-specific export, save the TSV as
`datadb/CreaturePatrols.local.tsv` beside the default spawn snapshot (or beside
an explicitly selected spawn database). This ignored local file takes precedence
over the bundled example and survives normal Git updates without modifying
tracked files. Stop the bot before replacing it. The eight-column format is
unchanged; no new command-line flag is necessary.

### Moving NPC interactions

The shared patrol acquisition service identifies a uniquely matched server waypoint
route by NPC entry, map and spawn anchor. It is used by quest pickups, quest
receivers, vendors (including repair services), and class trainers through their
existing visit paths. Quest delivery checks the patrol before static navigation,
keeps the completed quest verified throughout acquisition, and requires live
selected GUID and interaction range at handoff. Static NPCs retain their existing
routes. A known patrol without live object awareness is unavailable rather than
silently treated as stationary. The delivery caller's time budget remains in
force. Random roaming, scripted movement and ambiguous multi-spawn paths are not
inferred from this TSV.
