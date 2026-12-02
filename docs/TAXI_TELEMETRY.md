# Taxi map observations

The addon reports UnitOnTaxi and complete bounded taxi-map snapshots when
the taxi UI is open. Rows expose the displayed name, transient UI index,
node type and reachable-node price. A missing or incomplete snapshot is
not flight authorization. UI indices are not DBC IDs; exact association
and persistence must be implemented separately. Reinstall the addon before
live validation; older addons produce no taxi observation.
