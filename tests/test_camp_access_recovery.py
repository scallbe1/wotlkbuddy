from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.camp_access import (
    reachable_prefix, access_stage, plan_camp_access, recover_camp_access)
from wotlkbuddy.horde.hunt_retry import HuntRouteState, run_spawn_route
from wotlkbuddy.horde.worlddata import Spawn
from wotlkbuddy.live.control import LiveControlError


def test_route_prefix_prefers_complete_unsmoothed_mesh():
    origin,dest=Vec3(0,0,0),Vec3(100,0,30)
    class Nav:
        def find_path(self,map_id,start,end,*,smooth=True):
            return [start,Vec3(30,10,10)] if smooth else [start,Vec3(60,20,20),end]
    path=reachable_prefix(Nav(),0,origin,dest,guard=lambda:None)
    assert path[-1]==dest
    assert Vec3(60,20,20) in path


def test_standoff_retains_actual_path_floor_and_does_not_enter_camp():
    origin,center=Vec3(0,0,0),Vec3(70,0,30)
    route=(origin,Vec3(15,12,1),Vec3(35,12,5),Vec3(50,10,12),center)
    stage=access_stage(route,center,origin,[],[])
    assert stage is not None
    assert stage[1][-1]==Vec3(50,10,12)
    assert stage[1][-1].distance_to(center)>=19
    assert stage[1][-1].z!=center.z


def test_alternate_route_uses_live_projected_relay_not_spawn_height(monkeypatch):
    from wotlkbuddy.horde import camp_access
    origin=Vec3(0,0,0)
    center=Vec3(150,0,30)
    relay=Vec3(70,30,10)
    class Nav:
        def find_path(self,map_id,start,end,*,smooth=True):
            if end==center:
                return [start,Vec3(5,0,0)]
            return [start,Vec3(35,20,5),relay]
    monkeypatch.setattr(camp_access,'projected_relays',lambda *a,**kw:iter((relay,)))
    path=plan_camp_access(Nav(),NS(map_id=0,position=origin),center,
                          visited=[],hazards=[],guard=lambda:None)
    assert path[-1]==relay
    assert path[-1].z!=center.z


def test_camp_access_observation_failure_not_swallowed():
    nav=Mock()
    nav.find_path.return_value=[Vec3(0,0,0),Vec3(20,0,0)]
    guard=Mock(side_effect=[None,LiveControlError('WoW lost focus')])
    with pytest.raises(LiveControlError,match='lost focus'):
        reachable_prefix(nav,0,Vec3(0,0,0),Vec3(20,0,0),guard=guard)


def test_actual_spawn_route_recovers_before_excluding_required_spawn(monkeypatch):
    from wotlkbuddy.horde import camp_access
    origin=Vec3(0,0,0)
    relay=Vec3(60,20,4)
    goal=Spawn(777,0,150,0,30)
    state=NS(player=NS(in_combat=False),position=origin)
    arrived=NS(player=NS(in_combat=False),position=relay)
    world=NS(map_id=0,x=0,y=0,z=0,position=origin)
    routes=HuntRouteState()
    path=(origin,relay)
    monkeypatch.setattr(camp_access,'plan_camp_access',lambda *a,**kw:path)
    navigate=Mock(side_effect=[LiveControlError('Backtracked but fresh Detour route unavailable: partial path'),arrived])
    driver=NS(awareness=None,dangerous_hunt_positions=[])
    def locate(s):
        p=s.position
        return 42,NS(map_id=0,x=p.x,y=p.y,z=p.z,position=p)
    run_spawn_route(state,routes=routes,goal=goal,nearby=[goal],world=world,
        reference_only=False,remote_camp=False,allowed_sources=(777,),
        driver=driver,nav=Mock(),now=lambda:0,rest=Mock(),fresh=Mock(),
        clear_remaining_aggro=Mock(),navigate=navigate,capture=lambda:state,
        guard=Mock(),world_position=locate,pid=42,drain_travel_corpses=Mock(),log=Mock())
    assert navigate.call_count==2
    assert navigate.call_args.args==(state,relay)
    assert navigate.call_args.kwargs=={'approach_path':path}
    assert not routes.failed_navigation
    assert routes.recently_visited[(150,0,30)]==0
