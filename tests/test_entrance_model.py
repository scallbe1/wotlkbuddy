from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.entrance_model import (
    EntranceMemory, choose_route, next_stage, ready_position, move_entrance)
from wotlkbuddy.questing.hunt_terrain import HuntTerrain


class RampMesh:
    def find_path(self,map_id,start,end):
        # Once on the ramp's top, the route is direct.
        if start.z>=4:
            return (start,end)
        return (start,Vec3(-8,0,0),Vec3(-8,12,4),Vec3(4,12,6),end)

    def segment_clear(self,map_id,start,end):
        return start.z>=4


def test_ramp_route_can_begin_away_from_enemy():
    where=NS(map_id=0,position=Vec3(0,0,0))
    memory=EntranceMemory(0,1662,'perrine',Vec3(12,0,6))
    path=choose_route(RampMesh(),where,memory,lambda:None)
    stage=next_stage(path,memory.target)
    assert stage.x<0
    assert stage.distance_to(memory.target)>where.position.distance_to(memory.target)


def test_remembered_route_suffix_wins_over_new_shortest_path():
    class UnexpectedMesh:
        def find_path(self,*args):
            raise AssertionError('must retain verified entrance suffix')
    start=Vec3(-8,0,0)
    memory=EntranceMemory(0,1662,'perrine',Vec3(12,0,6),
        pending_path=(start,Vec3(-8,5,2),Vec3(-8,10,4),Vec3(12,0,6)))
    assert choose_route(UnexpectedMesh(),NS(map_id=0,position=start),memory,
                        lambda:None)==memory.pending_path


def test_wrong_floor_and_already_offered_positions_are_not_ready():
    memory=EntranceMemory(0,1662,'perrine',Vec3(12,0,6))
    assert not ready_position(RampMesh(),NS(map_id=0,position=Vec3(0,0,1)),memory)
    where=NS(map_id=0,position=Vec3(0,0,5))
    assert ready_position(RampMesh(),where,memory)
    memory.offered.append(where.position)
    assert not ready_position(RampMesh(),where,memory)


def test_measured_failed_climb_records_blocked_corridor():
    start=Vec3(0,0,0)
    where=NS(map_id=0,position=start,x=0,y=0,z=0)
    memory=EntranceMemory(0,1662,'perrine',Vec3(12,0,6))
    terrain=HuntTerrain(entrance=memory)
    state=NS(player=NS(guid='player',in_combat=False))
    routes=NS(force_spawn_search=True)
    def navigate(s,point,*,approach_path):
        assert approach_path[-1]==point
        return NS(player=s.player,where=NS(map_id=0,
            position=Vec3(point.x,point.y,point.z-2),x=point.x,y=point.y,z=point.z-2))
    awareness=NS(capture=lambda:state,_guard=lambda *_:None)
    assert move_entrance(terrain,memory,state,where,routes=routes,
        world_position=lambda s:(1,getattr(s,'where',where)),navigate=navigate,
        nav=RampMesh(),driver=NS(),awareness=awareness,log=lambda _:None)
    assert memory.blocked_edges
    assert not memory.reached
    assert not memory.pending_path


def test_entrance_does_not_advance_toward_recently_rejected_required_group():
    from time import monotonic
    import pytest
    from unittest.mock import Mock
    from wotlkbuddy.questing.entrance_model import advance_entrance
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    from wotlkbuddy.questing.rejected_encounters import remember_rejection
    where=NS(map_id=7,position=Vec3(0,0,0))
    primary=NS(entry=42,guid='required',health=100,position=Vec3(25,0,0))
    add=NS(entry=43,guid='escort',health=100,position=Vec3(24,2,0))
    state=NS(player=NS(guid='player',in_combat=False))
    driver=NS(active_quest_entries=(42,),awareness=NS(read=lambda *_:[primary,add]))
    remember_rejection(driver,where,NS(allowed=False,enemies=(primary,add),
                       reason='linked pack exceeds budget'),monotonic())
    nav,navigate=Mock(),Mock()
    with pytest.raises(EncounterRouteUnavailable,match='rejected encounter memory'):
        advance_entrance(HuntTerrain(),state,routes=NS(route_replans=2),
            world_position=lambda s:(1,where),navigate=navigate,nav=nav,driver=driver,log=lambda _:None)
    nav.find_path.assert_not_called()
    navigate.assert_not_called()


def test_entrance_stage_rejects_route_into_other_remembered_group():
    from time import monotonic
    from unittest.mock import Mock
    import pytest
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    start=Vec3(0,0,0)
    where=NS(map_id=7,position=start,x=0,y=0,z=0)
    target=Vec3(30,0,0)
    memory=EntranceMemory(7,42,'required',target)
    state=NS(player=NS(guid='player',in_combat=False))
    driver=NS(rejected_encounters={(7,'escort'):(Vec3(20,0,0),monotonic()+300)})
    nav=NS(find_path=lambda *args:(start,Vec3(8,0,0),target))
    awareness=NS(capture=lambda:state,_guard=lambda *_:None)
    navigate=Mock()
    with pytest.raises(EncounterRouteUnavailable,match='proposed stage enters'):
        move_entrance(HuntTerrain(entrance=memory),memory,state,where,
            routes=NS(force_spawn_search=True),world_position=lambda s:(1,where),
            navigate=navigate,nav=nav,driver=driver,awareness=awareness,log=lambda _:None)
    navigate.assert_not_called()
    assert memory.steps==0


def test_stationary_threat_veto_does_not_retry_identical_entrance_forever():
    from wotlkbuddy.live.control import LiveControlError
    start=Vec3(0,0,0)
    where=NS(map_id=0,position=start,x=0,y=0,z=0)
    memory=EntranceMemory(0,1662,'required',Vec3(12,0,6))
    terrain=HuntTerrain(entrance=memory)
    state=NS(player=NS(guid='player',in_combat=False))
    awareness=NS(capture=lambda:state,_guard=lambda *_:None)
    def navigate(*args,**kwargs):
        raise LiveControlError('Possible pack behind cave bend; holding position')
    assert move_entrance(terrain,memory,state,where,routes=NS(force_spawn_search=True),
        world_position=lambda s:(1,where),navigate=navigate,nav=RampMesh(),
        driver=NS(),awareness=awareness,log=lambda _:None)
    assert memory.threat_edges and not memory.pending_path
    assert not memory.blocked_edges and not memory.reached
    assert terrain.entrance is memory


def test_tactical_veto_expires_without_poisoning_physical_memory(monkeypatch):
    from wotlkbuddy.questing import entrance_model
    clock=[100.]
    monkeypatch.setattr(entrance_model,'monotonic',lambda:clock[0])
    start=Vec3(0,0,0)
    memory=EntranceMemory(0,1662,'required',Vec3(12,0,6))
    memory.defer_threat_edge(start,Vec3(5,0,0))
    assert memory.avoidance_edges()==[(start,0.)]
    assert not memory.blocked_edges
    clock[0]=131.
    assert not memory.avoidance_edges()
    assert not memory.threat_edges


def test_access_sections_follow_mesh_not_direct_bearing():
    from wotlkbuddy.questing.entrance_model import access_sections,next_stage
    path=(Vec3(0,0,0),Vec3(3,0,0),Vec3(3,3,2),Vec3(3,6,4),Vec3(0,9,4))
    sections=access_sections(path)
    assert sections[1][2]>0.35
    assert sections[-1][0]>path[0].distance_to(path[-1])
    assert next_stage(path,path[-1])==path[1]
    assert next_stage(path[1:],path[-1])==path[2]


def test_entrance_guard_clearance_prefers_outer_guard_over_boss():
    from wotlkbuddy.questing.threat_scan import entrance_guard_order
    origin=Vec3(0,0,0)
    path=(Vec3(10,0,0),Vec3(10,10,3))
    enemies=[NS(guid='boss',position=Vec3(10,10,3)),
             NS(guid='outer',position=Vec3(5,0,0)),
             NS(guid='inner',position=Vec3(10,5,1))]
    rows=[(14,'boss',1),(11,'inner',2),(5,'outer',3)]
    assert [row[1] for row in entrance_guard_order(NS(entrance_approach_guid='boss'),
        rows,enemies,origin,path)]==['outer','inner','boss']


def test_suspend_resume_entrance_retains_measured_history_not_stale_route(monkeypatch):
    from wotlkbuddy.questing import hunt_terrain
    clock=[100.]
    monkeypatch.setattr(hunt_terrain,'monotonic',lambda:clock[0])
    origin=Vec3(0,0,0)
    reached=Vec3(8,0,0)
    target=Vec3(30,0,4)
    memory=EntranceMemory(7,42,'required',target,reached=[reached],
        offered=[reached],steps=3,pending_path=(reached,target))
    terrain=HuntTerrain(entrance=memory)
    terrain.suspend_entrance()
    assert terrain.entrance is None
    assert terrain.resume_entrance(8,42,'required',target,origin) is None
    clock[0]=180.
    restored=terrain.resume_entrance(7,42,'required',target,origin)
    assert restored is memory and restored.reached==[reached]
    assert restored.steps==3
    assert not restored.pending_path and not restored.offered


def test_entrance_archive_expires_and_rejects_moved_spawn(monkeypatch):
    from wotlkbuddy.questing import hunt_terrain
    clock=[100.]
    monkeypatch.setattr(hunt_terrain,'monotonic',lambda:clock[0])
    origin=Vec3(0,0,0)
    target=Vec3(30,0,4)
    terrain=HuntTerrain(entrance=EntranceMemory(7,42,'required',target))
    terrain.suspend_entrance()
    assert terrain.resume_entrance(7,42,'required',Vec3(40,0,4),origin) is None
    terrain.entrance=EntranceMemory(7,42,'required',target)
    terrain.suspend_entrance()
    clock[0]=401.
    assert terrain.resume_entrance(7,42,'required',target,origin) is None


def test_withdrawal_prefers_previous_approach_ground():
    from wotlkbuddy.questing.entrance_model import withdrawal_route
    origin=Vec3(20,0,0)
    outer=Vec3(0,0,0)
    inner=Vec3(12,0,0)
    target=Vec3(30,0,0)
    memory=EntranceMemory(7,42,'required',target,reached=[outer,inner,origin])
    where=NS(map_id=7,position=origin)
    nav=NS(find_path=lambda map_id,start,end:(start,end))
    path=withdrawal_route(nav,where,memory,[target])
    assert path[0]==origin and path[-1]==inner
    assert not withdrawal_route(nav,where,memory,[Vec3(15,0,0)])
    memory.withdrawals=2
    assert not withdrawal_route(nav,where,memory,[target])


def test_withdrawal_requires_complete_mesh_route_and_same_map():
    from wotlkbuddy.questing.entrance_model import withdrawal_route
    origin=Vec3(20,0,0)
    memory=EntranceMemory(7,42,'required',Vec3(30,0,0),reached=[Vec3(0,0,0)])
    nav=NS(find_path=lambda map_id,start,end:(start,Vec3(16,0,0)))
    assert not withdrawal_route(nav,NS(map_id=7,position=origin),memory,[])
    assert not withdrawal_route(nav,NS(map_id=8,position=origin),memory,[])


def test_fatal_entrance_evidence_survives_archive_expiry_and_spawn_guid_change(monkeypatch):
    from wotlkbuddy.questing import hunt_terrain
    # Recorded approach and corpse positions from the repeated failed
    # Tirisfal assault, used only as regression fixtures.
    start=Vec3(2165.56,-504.46,79.79)
    stage=Vec3(2159.39,-502.73,81.72)
    target=Vec3(2146,-528,82)
    death=Vec3(2159.987,-502.695,81.340)
    later_death=Vec3(2161.264,-502.558,81.458)
    clock=[100.]
    monkeypatch.setattr(hunt_terrain,'monotonic',lambda:clock[0])
    memory=EntranceMemory(0,1664,'old-spawn',target,pending_path=(start,stage,target))
    terrain=HuntTerrain(entrance=memory)
    logs=[]
    terrain.record_assault_loss(NS(map_id=0,position=death,x=death.x,y=death.y,z=death.z),logs.append)
    assert not memory.pending_path
    assert memory.steps==0
    terrain.suspend_entrance()
    clock[0]+=5100.
    assert terrain.resume_entrance(0,1664,'old-spawn',target,start) is None
    failures=terrain.failed_assault_positions(0,1664,target)
    assert failures==(death,)
    assert later_death.distance_to(failures[0])<2
    assert not terrain.failed_assault_positions(1,1664,target)
    assert not terrain.failed_assault_positions(0,999,target)
    assert not terrain.failed_assault_positions(0,1664,Vec3(100,100,100))


def test_entrance_search_rejects_lethal_shortest_and_retained_paths():
    from wotlkbuddy.questing.hunt_routes import path_avoids_pack
    start,target=Vec3(0,-30,0),Vec3(0,0,0)
    failed=Vec3(0,-10,0)
    class Mesh:
        def find_path(self,map_id,a,b):
            return [a,b]
        def nearest_point(self,map_id,point):
            return point
    memory=EntranceMemory(0,42,'new-spawn',target,pending_path=(start,failed,target))
    logs=[]
    path=choose_route(Mesh(),NS(map_id=0,position=start),memory,lambda:None,
                      failed_positions=(failed,),log=logs.append)
    assert path and path[-1]==target
    assert path_avoids_pack(path,(failed,),radius=8)
    assert len(path)>2
    assert any('recorded fatal approach' in line for line in logs)


def test_entrance_scan_keeps_full_ranged_budget_and_connected_suffix():
    from wotlkbuddy.questing.threat_scan import entrance_scan_scope, entrance_guard_order
    origin=Vec3(0,0,0)
    stage=Vec3(7,0,0)
    bend=Vec3(7,10,-2)
    distant=Vec3(7,29,-4)
    driver=NS(entrance_approach_guid='boss',
              entrance_guard_path=(origin,stage,bend,distant))
    path,radius,corridor=entrance_scan_scope(driver,(stage,),35.,12.)
    assert path==(stage,bend,distant)
    assert (radius,corridor)==(35.,12.)
    guards=(NS(guid='near',position=stage),NS(guid='far',position=distant),
            NS(guid='boss',position=Vec3(7,30,-7)))
    rows=[(7,'near',1),(30,'far',2),(32,'boss',3)]
    assert [r[1] for r in entrance_guard_order(driver,rows,guards,origin,path)]==['far','near','boss']


def test_entrance_never_walks_into_four_unpulled_guards():
    from wotlkbuddy.questing.threat_scan import require_safe_entrance_step
    from wotlkbuddy.live.control import TargetInterrupted
    import pytest
    origin=Vec3(0,0,0)
    path=(Vec3(7,0,-1),)
    guards=tuple(NS(position=Vec3(15,i,-1)) for i in range(4))
    driver=NS(entrance_approach_guid='boss')
    with pytest.raises(TargetInterrupted,match='fresh Detour replan'):
        require_safe_entrance_step(driver,guards,origin,path,lambda _:None)
    # Objects on the unrelated floor must not block the descent.
    require_safe_entrance_step(driver,tuple(NS(position=Vec3(15,i,-15))
        for i in range(4)),origin,path,lambda _:None)


def test_measured_descent_xy_with_two_yard_mesh_offset_replans_not_collision(monkeypatch):
    from wotlkbuddy.questing import entrance_model
    origin=Vec3(3038.33,682.41,66.74)
    stage=Vec3(3041.75,677.68,66.18)
    actual=Vec3(3041.79,677.55,64.24)
    memory=EntranceMemory(0,42,'boss',Vec3(3072,677,59))
    where=NS(map_id=0,position=origin,x=origin.x,y=origin.y,z=origin.z)
    measured=NS(map_id=0,position=actual,x=actual.x,y=actual.y,z=actual.z)
    terrain=HuntTerrain(entrance=memory)
    monkeypatch.setattr(entrance_model,'choose_route',lambda *a,**k:(origin,stage))
    state=NS(player=NS(guid='player',in_combat=False))
    assert move_entrance(terrain,memory,state,where,routes=NS(force_spawn_search=False),
        world_position=lambda s:(1,getattr(s,'where',where)),
        navigate=lambda *a,**k:NS(player=state.player,where=measured),
        nav=NS(),driver=NS(),awareness=NS(capture=lambda:state,_guard=lambda *_:None),
        log=lambda _:None)
    assert memory.reached[-1]==actual
    assert not memory.blocked_edges and not memory.pending_path


def test_stalled_final_approach_offers_exact_ranged_target_and_tilts(monkeypatch):
    from wotlkbuddy.questing import entrance_model
    from unittest.mock import Mock
    origin=Vec3(0,0,64.24)
    target=Vec3(30.66,0,59.04)
    memory=EntranceMemory(0,42,'boss',target)
    where=NS(map_id=0,position=origin,x=origin.x,y=origin.y,z=origin.z,facing_rad=0.)
    state=NS(player=NS(guid='player',target_guid='boss',in_combat=False),
             combat_target=NS(entry_id=42,attackable=True,dead=False,reaction=2,
                              fireball_in_range=True))
    driver=NS(corpse_mouse=lambda:mouse)
    mouse=NS(tilt_view=Mock())
    navigate=Mock()
    monkeypatch.setattr(entrance_model,'choose_route',lambda *a,**k:())
    assert move_entrance(HuntTerrain(entrance=memory),memory,state,where,
        routes=NS(force_spawn_search=False),world_position=lambda s:(1,where),
        navigate=navigate,nav=NS(),driver=driver,
        awareness=NS(capture=lambda:state,_guard=lambda *_:None),log=lambda _:None) is False
    mouse.tilt_view.assert_called_once_with(45)
    navigate.assert_not_called()
    assert entrance_model.valid_firing_offer(driver,state,where,target)
    state.player.target_guid='wrong'
    assert not entrance_model.valid_firing_offer(driver,state,where,target)


def test_local_firing_step_is_verified_short_connected_progress():
    from wotlkbuddy.questing.entrance_model import local_firing_step
    origin=Vec3(0,0,64)
    target=Vec3(31,0,59)
    where=NS(map_id=0,position=origin)
    memory=EntranceMemory(0,42,'boss',target)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:(a,b))
    path=local_firing_step(nav,where,memory,(),lambda:None)
    assert path[0]==origin and path[-1]==Vec3(4,0,64)
    nav.find_path=lambda m,a,b:(a,)
    assert not local_firing_step(nav,where,memory,(),lambda:None)
