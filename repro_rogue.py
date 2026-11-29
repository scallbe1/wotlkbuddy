"""Replay the recovery-candidate filter for 'A Rogue's Deal' with cycle-2 telemetry."""
from pathlib import Path
from types import SimpleNamespace as NS
from wotlkbuddy.horde.profile import load_horde_profile
from wotlkbuddy.horde.missed_quests import recovery_offers
from wotlkbuddy.horde.quest_travel import DISCOVERY_RADIUS

ROOT = Path('src/wotlkbuddy')
profile = load_horde_profile(ROOT / 'profiles/Horde/Starter/Tirisfal-Glades-1-12.xml')

class V:  # Vec3-like
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z
    def distance_to(self, o):
        return ((self.x-o.x)**2 + (self.y-o.y)**2 + (self.z-o.z)**2) ** 0.5

CALVIN = V(2126.6, 1306.0, 54.0)
db = NS(path=Path('CreatureSpawns.db'), server_snapshot=True,
        find=lambda entry, map_id, cap: ([NS(position=CALVIN)] if entry == 6784 else []))

quest = NS(quest_id=369, complete=False)
state = NS(truncated=False,
           player=NS(dead=False, in_combat=False, guid='P1', level=12),
           resources=NS(race_token='Scourge', class_token='Mage'),
           quests=[quest], quest_completions=[])
current = NS(map_id=0, position=V(2518.0, -547.0, 85.0))

steps = [(i, s.kind, s.quest_id, s.entry, s.supported)
         for i, s in enumerate(profile.steps)
         if s.quest_id in (8, 369, 590)]
print('profile steps for 8/369/590:', steps[:12])
cands = recovery_offers(profile, state, current, db, {}, now=10_000.0,
                        radius=DISCOVERY_RADIUS)
print('candidates:', [(c.giver.name, c.giver.entry, sorted(c.quest_ids),
                       round(c.giver.distance, 1) if hasattr(c.giver, 'distance') else '?')
                      for c in cands])
