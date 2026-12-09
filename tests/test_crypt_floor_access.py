"""Regression: do not leave a verified crypt descent for an upper-floor XY match."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import camp_access
from wotlkbuddy.questing.hunt_retry import HuntRouteState
from wotlkbuddy.live.control import LiveControlError


START=Vec3(3042.19,670.06,81.05)
BEND=Vec3(3042.96,666.67,80.00)
LOWER=Vec3(3041.78,659.56,75.42)
SPAWN=Vec3(3044,647,59)
SURFACE=Vec3(3047.31,650.17,95.02)


def test_crypt_partial_descent_is_preferred_over_surface_relay(monkeypatch):
    # Coordinates from the run; the path is a synthetic fixture for the
    # verified lower bend, not an assertion that the final room is reachable.
    where=NS(map_id=0,position=START)
    monkeypatch.setattr(camp_access,'reachable_prefix',
        lambda nav,m,origin,end,**kw:(START,BEND,LOWER) if end==SPAWN else (START,SURFACE))
    relays=Mock(return_value=[SURFACE])
    monkeypatch.setattr(camp_access,'projected_relays',relays)
    stage=camp_access.plan_camp_access(NS(),where,SPAWN,visited=[],hazards=[],guard=lambda:None)
    assert stage==(START,BEND)
    relays.assert_not_called()
    assert stage[-1]!=SPAWN


def test_floor_plan_can_follow_a_bend_away_from_target():
    origin=Vec3(0,0,24)
    target=Vec3(0,0,0)
    path=(origin,Vec3(4,0,24),Vec3(8,0,22),Vec3(8,4,18),Vec3(4,8,12),Vec3(0,4,3))
    stage=camp_access.floor_access_stage(path,target,origin,[],[])
    assert stage[-1].x>0
    assert stage[-1].distance_to(target)>origin.distance_to(target)-2
    assert sum(a.distance_to(b) for a,b in zip(stage,stage[1:]))<=10


def test_floor_plan_refuses_same_floor_dead_end_and_remembered_pack():
    assert not camp_access.floor_access_stage((START,SURFACE),SPAWN,START,[],[])
    assert not camp_access.floor_access_stage((START,BEND,LOWER),SPAWN,START,[],[BEND])


def test_interruption_after_measured_descent_reobserves_without_retreat(monkeypatch):
    origin=Vec3(0,0,24)
    point=Vec3(6,0,20)
    target=Vec3(18,0,0)
    state=NS(player=NS(in_combat=False))
    moved=NS(player=NS(in_combat=False))
    where=lambda s:(1,NS(map_id=0,position=origin if s is state else point))
    capture=Mock(side_effect=[state,state,moved])
    monkeypatch.setattr(camp_access,'plan_camp_access',lambda *a,**k:(origin,point))
    navigate=Mock(side_effect=LiveControlError('Possible pack behind cave bend; holding position'))
    routes=HuntRouteState(force_spawn_search=True)
    goal=NS(x=target.x,y=target.y,z=target.z,position=target,entry=1658)
    assert camp_access.recover_camp_access(goal,routes=routes,driver=NS(),nav=NS(),
        capture=capture,guard=lambda _:None,world_position=where,pid=1,map_id=0,
        navigate=navigate,now=lambda:0,clear_remaining_aggro=Mock(),log=Mock())
    assert navigate.call_count==1
    assert navigate.call_args.kwargs['preserve_approach'] is True
    assert routes.access_attempts[(18,0,0)]==0
    assert routes.recently_visited[(18,0,0)]==0
    assert not routes.force_spawn_search


def test_entrance_does_not_reuse_empty_suffix_after_partial_floor_stage(monkeypatch):
    from wotlkbuddy.questing.entrance_model import EntranceMemory,choose_route
    where=NS(map_id=0,position=START)
    memory=EntranceMemory(0,1658,'boss',SPAWN,pending_path=(START,))
    # The live query yields a partial route and no alternative complete route.
    nav=NS(find_path=lambda *_:(START,BEND,LOWER),nearest_point=lambda *_:None)
    monkeypatch.setattr(camp_access,'projected_relays',lambda *a,**kw:iter(()))
    path=choose_route(nav,where,memory,lambda:None)
    assert len(path)>=2
    assert path[0]==START and path[-1]!=SPAWN
