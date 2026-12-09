from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy,PullPlan,assess_encounter
from wotlkbuddy.questing.elite_avoidance import reject_patrol_corridor,reject_selected_threat
from wotlkbuddy.questing.threat_scan import _reject_corridor_pack
from wotlkbuddy.live.control import LiveControlError


PLAYER=NS(level=14,health=237,max_health=237)
RES=NS(mana=477,max_mana=748)
ELITE=Enemy('elite',2529,'Son of Arugal',Vec3(34.6,0,0),-1,'elite',1953)
BEAR=Enemy('bear',1778,'Bear',Vec3(30,0,0),11,'unknown',267)
ORIGIN=Vec3(0,0,0)


@pytest.mark.parametrize('enemies',[(ELITE,),(ELITE,BEAR)])
def test_elite_rejection_cannot_become_resource_retry(enemies):
    driver=NS()
    # The linked control layer can replace the original reason.
    plan=PullPlan(False,enemies,'prefer isolated enemy; nearby linked group')
    with pytest.raises(LiveControlError,match='Unsafe encounter: prefer isolated'):
        _reject_corridor_pack(lambda _:None,driver,plan,PLAYER,RES,[])
    assert ELITE.position in [p for p,_ in driver.dangerous_hunt_positions]


def test_genuine_resource_rejection_still_recovers():
    driver=NS()
    plan=PullPlan(False,(BEAR,),'health or mana too low for a fresh pull')
    with pytest.raises(LiveControlError,match='resource-gated corridor pack'):
        _reject_corridor_pack(lambda _:None,driver,plan,PLAYER,RES,[])


def test_unclassified_high_hp_patrol_rejected_even_off_narrow_corridor():
    driver=NS()
    patrol=Enemy('patrol',2529,'',Vec3(30,20,0),None,'unknown',1953)
    with pytest.raises(LiveControlError,match='stronger patrol'):
        reject_patrol_corridor(driver,PLAYER,(patrol,),(),ORIGIN,[Vec3(25,0,0)],lambda _:None)
    assert driver.dangerous_hunt_positions
    # Escape direction must remain usable.
    reject_patrol_corridor(driver,PLAYER,(patrol,),(),ORIGIN,[Vec3(-20,0,0)],lambda _:None)


def test_exact_elite_is_rejected_before_range_closure():
    state=NS(player=PLAYER,combat_target=NS(entry_id=2529,classification='elite',level=-1,health=1953))
    driver=NS()
    with pytest.raises(LiveControlError,match='stronger selected enemy'):
        reject_selected_threat(state,driver,lambda _:ELITE.position,ORIGIN,[Vec3(20,0,0)],lambda _:None)
    assert driver.dangerous_hunt_positions


def test_high_hp_enemy_rejected_even_at_full_resources():
    enemy=Enemy('strong',1234,'',Vec3(25,0,0),14,'normal',1000)
    plan=assess_encounter(PLAYER,NS(mana=748,max_mana=748),ORIGIN,enemy,(enemy,))
    assert not plan.allowed
    assert 'stronger' in plan.reason
