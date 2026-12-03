-- Read-only default Mage class trainer catalog (AzerothCore world database).
-- Confirm creature_default_trainer, trainer and trainer_spell exist on the realm.
SELECT d.CreatureId AS entry, s.SpellId AS spell, s.ReqLevel AS required_level
FROM creature_default_trainer d
JOIN trainer t ON t.Id=d.TrainerId
JOIN trainer_spell s ON s.TrainerId=t.Id
WHERE t.Type=0 AND t.Requirement=8
ORDER BY d.CreatureId,s.ReqLevel,s.SpellId;
