from types import SimpleNamespace as NS

from wotlkbuddy.combat.encounter_reserve import EncounterReserve,record_completed,reserve_for
from wotlkbuddy.questing.hunt_terrain import attach_hunt_memory


def test_multi_enemy_reserve_increases_and_only_eases_after_two_solo_fights():
    reserve=EncounterReserve()
    assert reserve.mana_goal==.60
    reserve.record(2)
    assert reserve.mana_goal==.90
    reserve.record(1)
    assert reserve.mana_goal==.90
    reserve.record(1)
    assert reserve.mana_goal==.80
    reserve.record(3)
    assert reserve.mana_goal==.95
    for _ in range(6):
        reserve.record(1)
    assert reserve.mana_goal==.60


def test_verified_attackers_and_new_kills_count_unique_guids_and_persist_per_character():
    driver=NS()
    memory={}
    attach_hunt_memory(driver,'mage',memory)
    p=NS(guid='mage',in_combat=False,dead=False)
    before=NS(player=p,recent_kills=((1,'old','old'),))
    after=NS(player=p,recent_kills=((1,'old','old'),(2,'first','guard'),(3,'second','guard')))
    record_completed(driver,before,after,('first','second'))
    assert reserve_for(driver).mana_goal==.90
    next_driver=NS()
    attach_hunt_memory(next_driver,'mage',memory)
    assert reserve_for(next_driver).mana_goal==.90
    other=NS()
    attach_hunt_memory(other,'other',memory)
    assert reserve_for(other).mana_goal==.60


def test_unknown_outcome_does_not_reduce_readiness():
    driver=NS(encounter_reserve=EncounterReserve(pressure=2))
    p=NS(guid='mage',in_combat=False,dead=False)
    state=NS(player=p,recent_kills=())
    record_completed(driver,state,state)
    assert driver.encounter_reserve.easy_streak==0
