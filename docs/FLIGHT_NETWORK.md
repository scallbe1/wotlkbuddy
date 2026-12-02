# Flight network foundation

The read-only taxi catalog loads TaxiNodes.dbc, TaxiPath.dbc and
TaxiPathNode.dbc from the existing realm DBC archive or an extracted directory.
The layout follows AzerothCore's DBCfmt.h:
https://www.azerothcore.org/doxygen/d8/dd6/DBCfmt_8h.html

Inspect nearby static candidates without changing the game:

```powershell
py -3.12 tools/inspect_taxi_network.py --map 0 --position 522 1652 126 --team horde --radius 300
```

The graph includes paid same-map paths with complete ordered geometry. Mount
availability is only a faction hint, not proof that a player can use a node.
Free scripted paths and cross-map travel are intentionally excluded.
DBC coordinates identify taxi nodes, not necessarily actual NPC spawn locations.

Next steps: correlate realm flightmaster NPC flags and live identity; capture
taxi-map nodes and their known/current/reachable status, persist verified
discoveries by realm and character, compare walk/flight/Hearthstone costs,
and implement guarded boarding, flight monitoring and arrival. No automatic
unlock or flight input is implemented by this foundation.
