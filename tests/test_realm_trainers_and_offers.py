"""Live 20261219-200007: walked from the Undercity to Brill to train; skipped Faranell's and Cain's offers."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.npc_catalog import nearby_service_npcs, realm_mage_trainers
from wotlkbuddy.questing.npc_followup import accept_followup


class Spawns:
    def __init__(self, specs):
        self.rows = {s.entry: s.world_position for s in specs}

    def find(self, entry, map_id, limit):
        p = self.rows.get(entry)
        return (NS(position=p),) if p is not None and map_id == 0 else ()


def test_the_undercity_trainers_are_found_and_nearer_than_brill():
    trainers = realm_mage_trainers('Scourge')
    names = {t.name for t in trainers}
    assert {'Anastasia Hartwell', 'Pierce Shackleton', 'Cain Firesong'} <= names
    assert 'Mage Trainer' not in names                    # a template spawned all over the world
    assert not any(t.world_position.x < -4000 for t in trainers if t.entry in (198, 328, 331))  # Stormwind's: hostile
    faranell = Vec3(1434.5, 404.9, -85.2)
    profile = NS(vendors=(), source_path='')
    found = nearby_service_npcs(profile=profile, spawns=Spawns(trainers), origin=faranell, map_id=0,
                                role='train', radius=1500, race='Scourge')
    assert found[0].name != 'Cain Firesong' and found[0].position.distance_to(faranell) < 600
    assert any(f.name == 'Cain Firesong' for f in found)


def test_a_lost_target_after_a_hand_in_is_selected_again_for_follow_ups():
    logs, said = [], []
    before = NS(truncated=False, player=NS(guid='p', target_name=None, target_guid=None, level=16),
                quests=(), quest_completions=())
    after = NS(truncated=False, player=NS(guid='p', target_name='Master Apothecary Faranell',
                                          target_guid='0xF130000807000123', level=16),
               quests=(), quest_completions=(), resources=NS(race_token='Scourge', class_token='MAGE'))
    driver = NS(target_objective_name=lambda name: said.append(name) or True)
    profile = NS(steps=())
    assert accept_followup(profile, before, 2055, 'Master Apothecary Faranell', 447, capture=lambda: after,
                           driver=driver, sleep=lambda s: None, now=lambda: 0., log=logs.append) == ()
    assert said == ['Master Apothecary Faranell']
    assert 'selected again for follow-up offers' in logs[0]
    assert 'no remaining eligible pickup after quest 447' in logs[-1]
