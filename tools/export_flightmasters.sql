-- Read-only AzerothCore creature flags. Use the same realm snapshot as the spawn DB.
SELECT entry,name,npcflag FROM creature_template WHERE (npcflag & 8192) != 0 ORDER BY entry;
