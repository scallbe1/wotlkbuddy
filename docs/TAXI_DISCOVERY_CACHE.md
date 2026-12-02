# Verified flight-path discovery cache

The cache is keyed by an explicit realm identifier and live character GUID,
not by character name or a taxi UI row index. It accepts only a complete
live map with a unique CURRENT node matching the verified source ID, then
maps CURRENT, REACHABLE and DISTANT exact unique names to DBC nodes. NONE
and ambiguous names are not persisted. Reopen the taxi map before spending
money; persisted knowledge is not live authorization.

The module is a storage and identity boundary; callers must supply the
verified source NPC/node association and current observation. A future
flightmaster visit controller wires the store into normal quest progression.
Keep cache files in the character's private local data directory.
