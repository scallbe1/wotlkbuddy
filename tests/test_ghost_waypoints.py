from types import SimpleNamespace as NS
from unittest.mock import Mock
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.ghost_waypoints import GhostRecoveryMemory,RecoveryWaypoint,route_to_waypoint
from wotlkbuddy.live.lua_corpse_position import CorpseSurfaceUnavailable


def test_known_waypoint_can_take_ghost_away_from_corpse():
    origin=Vec3(0,0,100)
    target=Vec3(-100,0,80)
    marker=CorpseSurfaceUnavailable(0,600,0)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,b])
    memory=GhostRecoveryMemory()
    anchor=RecoveryWaypoint('town',target,'taxi node')
    path=memory.waypoint_route(nav,NS(position=origin,map_id=0),marker,
        lambda p:[anchor],supervise=lambda:None,log=lambda _:None)
    assert path[-1]==target and memory.active==anchor
    memory.record_arrival(target)
    assert memory.active is None and anchor in memory.rejected
    assert memory.waypoint_route(nav,NS(position=target,map_id=0),marker,
        lambda p:[anchor],supervise=lambda:None,log=lambda _:None) is None


def test_partial_path_must_be_independently_verified():
    origin=Vec3(0,0,0)
    goal=Vec3(100,0,0)
    end=Vec3(50,0,0)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,end] if b==goal else [])
    path,complete=route_to_waypoint(nav,0,origin,goal,lambda:None)
    assert path is None and not complete


def test_recovery_memory_survives_a_failed_session_invocation(monkeypatch):
    import pytest
    from wotlkbuddy.horde import ghost_staging,ghost_waypoints
    args=NS()
    state=NS(player=NS(guid='mage'),death_state=NS(corpse_map_name='Silverpine',
        corpse_map_x=.5,corpse_map_y=.4))
    where=NS(map_id=0,position=Vec3(0,0,0))
    def fail(*a,**kw):
        kw['recovery_memory'].claim_stage(where.position)
        raise ghost_staging.GhostRouteExhausted('test interruption')
    monkeypatch.setattr(ghost_staging,'resolve_with_ghost_staging',fail)
    for _ in range(2):
        with pytest.raises(ghost_staging.GhostRouteExhausted):
            ghost_waypoints.resolve_session_ghost(args,Mock(),state,where)
    assert args._ghost_waypoint_recovery[1].stages==2
