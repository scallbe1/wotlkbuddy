-- Run a read-only query on the authoritative world database.
-- Export results as TSV (include column headers), not SQL statements.
-- Direct single-unit copper offers only; reference vendors and extended costs
-- are intentionally excluded until resolved from authoritative data.
SELECT v.entry AS entry, c.name AS name, i.entry AS item,
       i.RequiredLevel AS required_level, i.BuyPrice AS price,
       v.maxcount AS stock, c.faction AS faction
FROM npc_vendor v
JOIN item_template i ON i.entry = v.item
JOIN creature_template c ON c.entry = v.entry
WHERE v.ExtendedCost = 0 AND i.BuyCount = 1 AND i.BuyPrice > 0
  AND i.entry IN (118,858,929,1710,3928,13446,22829,33447,
                  2455,3385,3827,6149,13443,13444,22832,33448)
  AND EXISTS (SELECT 1 FROM creature s WHERE s.id = v.entry)
ORDER BY v.entry, i.entry;
