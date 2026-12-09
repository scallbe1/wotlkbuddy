from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.death_hazards import DeathHazards,risky_receivers,objective_risky


def test_death_cluster_is_character_map_floor_and_time_scoped():
    memory=DeathHazards()
    a=Vec3(0,0,60)
    b=Vec3(10,0,60)
    assert memory.record('guid',0,a,now=lambda:0)
    assert not memory.record('guid',0,a,now=lambda:2)
    assert not memory.risky('guid',0,b,now=lambda:3)
    assert memory.record('guid',0,b,now=lambda:20)
    assert memory.risky('guid',0,Vec3(20,0,60),now=lambda:21)
    assert not memory.risky('other',0,b,now=lambda:21)
    assert not memory.risky('guid',1,b,now=lambda:21)
    assert not memory.risky('guid',0,Vec3(10,0,80),now=lambda:21)
    assert not memory.risky('guid',0,b,now=lambda:620)


def test_objective_with_safe_hotspot_remains_eligible():
    memory=NS(risky=lambda owner,mid,p:p.x<50)
    current=NS(map_id=0)
    state=NS(player=NS(guid='owner'))
    spec=NS(entry=5,kind='KillMob',hotspots=(Vec3(0,0,0),Vec3(100,0,0)))
    step=NS(kind='objective',entry=5,objective_type='KillMob')
    receiver=NS(kind='turnin',supported=True,quest_id=2,world_position=Vec3(0,0,0))
    profile=NS(steps=[step,receiver],quests=[NS(quest_id=1,objectives=[spec])])
    candidate=NS(quest_id=1,profile_step=1)
    assert not objective_risky(memory,profile,state,current,candidate)
    spec.hotspots=(Vec3(0,0,0),)
    assert objective_risky(memory,profile,state,current,candidate)
    assert risky_receivers(memory,profile,state,current)=={2}
