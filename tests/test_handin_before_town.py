"""The operator 20261221: he climbed Fenris Keep and stood at the Dusty Shelf for the
bot to hand The Hidden Niche in; a run-start walk to town would waste it."""
from pathlib import Path
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import session_inventory as inv
from wotlkbuddy.questing.profile import load_questing_profile

ROOT = Path(__file__).resolve().parents[1] / 'src/wotlkbuddy/questing_profiles/Profile v3/Horde'


def test_a_hand_in_at_his_feet_comes_before_town(monkeypatch):
    profile = load_questing_profile(ROOT / 'Extra Zones_Silverpine Forest.xml')
    niche = NS(quest_id=461, complete=True, title='The Hidden Niche')
    state = NS(quests=(niche,))
    at = lambda p: monkeypatch.setattr('wotlkbuddy.live.world_position.verified_live_position',
                                       lambda s, pid: (pid, NS(position=p)))
    at(Vec3(970.58, 706.18, 85.0))                      # where the demo ended
    assert inv.ready_hand_in_here(state, profile, 1) == 'The Hidden Niche'
    at(Vec3(941.8, 687.2, 59.3))                        # the keep gate: not right here
    assert inv.ready_hand_in_here(state, profile, 1) is None
    assert inv.ready_hand_in_here(NS(quests=(NS(quest_id=461, complete=False, title='x'),)), profile, 1) is None
