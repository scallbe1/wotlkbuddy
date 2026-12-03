# Emergency potion procurement

Export tools/export_potion_vendors.sql as a headered TSV from the same world
database used for CreatureSpawns.db. Place it alongside CreatureSpawns.db as
PotionVendors.local.tsv. This is a small query result, not a new world dump.
Do not execute or restore the dump in the live realm. Existing realm snapshots
may have a different creature schema: inspect the creature entry column
before using the query (current AzerothCore uses id1).

Only direct, copper-priced, single-unit standard healing and mana potions are
included. Reference vendors and extended currency purchases are excluded.
Catalog prices and stock are advisory; the live merchant controls the
transaction. Missing local TSV disables dedicated local supplier discovery.
No Alchemy, Herbalism or auction-house actions.
