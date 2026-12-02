# Realm flightmaster discovery

Export this read-only query from the same realm world database used for the
creature spawn snapshot (TSV, with a header):

```sql
SELECT entry, name, npcflag
FROM creature_template
WHERE (npcflag & 8192) != 0
ORDER BY entry;
```

Save as Flightmasters.local.tsv (local only). No geography download needed.
Then run:

```powershell
py -3.12 tools/inspect_flightmasters.py --templates datadb/Flightmasters.local.tsv --map 0 --position 522 1652 126 --team horde --radius 300
```

The catalog associates taxi-node positions with exact flagged NPC spawns from
the realm snapshot. A node with multiple candidate spawns is not authorized.
This is a static discovery stage, not a live NPC visit or unlocked-node proof.
Use a realm-specific spawn database if the default snapshot differs.
