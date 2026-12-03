# Automatic local flightpath discovery

Export tools/export_flightmasters.sql to a headered Flightmasters.local.tsv
beside the local spawn DB. The existing realm-source/dbc.tar.gz provides the
TaxiNodes/TaxiPath tables. Continuous questing will check for a compatible
unvisited flightmaster within 80 yards, with a complete walking route no longer
than 120 yards. The exact live taxi map must show the expected current node.
Existing known nodes are retained for this session. Set WOTLKBUDDY_REALM to an
explicit stable realm name to persist known nodes across sessions.

This change unlocks/observes nodes by interacting with the flightmaster; it
does not book flights. Actual route optimization and flight execution remain
a separate integration. Requires the current taxi telemetry addon.
