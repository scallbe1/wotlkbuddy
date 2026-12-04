-- AzerothCore world database; export as headerless TSV, preserving spawn GUID and route order.
-- Include hostile and friendly paths; consumers must corroborate live creature identity.
SELECT c.id1, c.map, c.guid, ca.path_id, w.point, w.position_x, w.position_y, w.position_z
FROM creature AS c
JOIN creature_addon AS ca ON ca.guid = c.guid
JOIN waypoint_data AS w ON w.id = ca.path_id
WHERE ca.path_id <> 0 AND c.id1 > 0
ORDER BY c.map, c.id1, c.guid, ca.path_id, w.point;
