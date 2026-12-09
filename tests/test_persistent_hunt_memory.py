from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_terrain import HuntTerrain, attach_hunt_memory, retreat_candidates
from wotlkbuddy.questing.hunt_routes import remember_pack


def test_phase_drivers_share_character_history_but_not_other_characters():
    memory={}
    first=NS()
    second=NS()
    other=NS()
    attach_hunt_memory(first,'A',memory)
    first.finished_corpses.add('corpse')
    first.seen_kill_events.add((1,'corpse'))
    first.hunt_terrain.remember(NS(map_id=0,position=Vec3(1,2,3)))
    remember_pack(first,[Vec3(4,5,6)],10)
    attach_hunt_memory(second,'A',memory)
    attach_hunt_memory(other,'B',memory)
    assert second.finished_corpses=={'corpse'}
    assert second.seen_kill_events=={(1,'corpse')}
    assert second.hunt_terrain.anchors==[(0,Vec3(1,2,3))]
    assert second.dangerous_hunt_positions==[(Vec3(4,5,6),10)]
    assert not other.finished_corpses


def test_fallback_retreat_searches_complete_navmesh_routes():
    where=NS(map_id=0,position=Vec3(0,0,0),z=0.)
    state=NS(player=NS(in_combat=False),resources=NS(race_token='undead'))
    threat=NS(position=Vec3(12,0,0),entry=1544,faction=14)
    driver=NS(awareness=NS(read=lambda *args:[threat]),
              emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:(a,b))
    points=list(retreat_candidates([],state,where,driver,nav,lambda _:None))
    assert points
    assert points[0][1].x<0
    assert all(p.distance_to(threat.position)>=24 for _,p in points)


def test_retreat_uses_fallback_when_no_history_exists():
    where=NS(map_id=0,position=Vec3(0,0,0),z=0.)
    state=NS(player=NS(in_combat=False),resources=NS(race_token='undead'))
    driver=NS(awareness=NS(read=lambda *args:[]),emergency_stop_requested=lambda:False,
              wow_is_foreground=lambda:True)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:(a,b))
    routes=NS(route_replans=0,force_spawn_search=False)
    terrain=HuntTerrain(failures=3)
    destinations=[]
    assert terrain.retreat(state,routes=routes,world_position=lambda _:(1,where),
        navigate=lambda s,p:destinations.append(p),nav=nav,driver=driver,
        now=lambda:10,log=lambda _:None)
    assert destinations[0].distance_to(where.position)>=18
    assert routes.force_spawn_search


def test_rejected_group_memory_survives_phase_not_map_or_character():
    from wotlkbuddy.questing.rejected_encounters import remember_rejection,recent_rejection
    memory={}
    first,second,other=NS(),NS(),NS()
    attach_hunt_memory(first,'A',memory)
    where=NS(map_id=4)
    enemy=NS(guid='a',position=Vec3(10,0,0))
    escort=NS(guid='b',position=Vec3(12,0,0))
    plan=NS(allowed=False,enemies=(enemy,escort),reason='linked group too strong')
    remember_rejection(first,where,plan,10.)
    attach_hunt_memory(second,'A',memory)
    attach_hunt_memory(other,'B',memory)
    assert recent_rejection(second,where,enemy,now=lambda:200.)
    assert not recent_rejection(other,where,enemy,now=lambda:200.)
    assert not recent_rejection(second,NS(map_id=5),enemy,now=lambda:200.)
    assert not recent_rejection(second,where,NS(guid='a',position=Vec3(30,0,0)),now=lambda:200.)
    assert not recent_rejection(second,where,escort,now=lambda:311.)


def test_resource_only_rejection_is_not_persistent():
    from wotlkbuddy.questing.rejected_encounters import remember_rejection
    driver=NS(rejected_encounters={})
    plan=NS(allowed=False,enemies=(NS(),NS()),reason='health or mana too low for a fresh pull')
    remember_rejection(driver,NS(map_id=1),plan,10.)
    assert not driver.rejected_encounters
