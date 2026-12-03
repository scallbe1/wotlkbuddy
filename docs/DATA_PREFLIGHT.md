# Continuous progression data preflight

The CLI checks the active spawn database and data alongside it before the
continuous progression countdown. Use `horde-progress --only continuous
--check-data` with the usual profile, DLL, Python and spawn arguments to audit
without gameplay input. The normal resolver may retrieve the pinned spawn DB
if no explicit path or local snapshot exists.

Required for full continuous mode:
- CreatureSpawns.db, readable SQLite spawn table with rows.
- QuestMetadata.local.tsv, QuestObjectives.local.tsv, QuestRelations.local.tsv:
  authoritative quest tables, validated by their runtime readers.
- MageTrainerSpells.local.tsv, Flightmasters.local.tsv, PotionVendors.local.tsv:
  server exports from the corresponding tools/export_*.sql scripts.
- realm-source/dbc.tar.gz: usable TaxiNodes, TaxiPath and TaxiPathNode tables.
- Auto-Loader.xml in the configured profile root, Navigation.dll, adjacent
  mmaps tiles and the configured x86 Python executable.

All required failures are collected and shown before returning nonzero. Missing
optional object spawn hints, faction DBCs and static collision atlas produce
warnings. The check does not prove every regional tile exists, DLL architecture,
realm snapshot identity, live addon version, or live route accessibility.
The spawn directory follows --spawns-db, not the current working directory.
Other one-shot progression modes retain their existing validation.
