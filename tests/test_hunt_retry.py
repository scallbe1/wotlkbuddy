"""Route retry state preserves safety bounds and persistent failures."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_retry import HuntRouteState, handle_spawn_failure, select_spawn_goal
from wotlkbuddy.live.control import LiveControlError


def failure_context(**overrides):
    world = NS(map_id=0, x=10, y=20, z=30)
    args = dict(routes=HuntRouteState(), key=(1, 2, 3), allowed_sources=(123,),
                capture=Mock(return_value=NS(player=NS(in_combat=False))),
                guard=Mock(), world_position=Mock(return_value=(42, world)),
                pid=42, world=world, log=Mock())
    args.update(overrides)
    return args


def test_wrong_floor_excluded_without_counting_collision():
    args = failure_context()
    error = LiveControlError('height/floor')
    handle_spawn_failure(error, **args)
    assert args['routes'].failed_navigation == {(1, 2, 3): error}
    assert args['routes'].recently_visited[(1, 2, 3)] == 2
    assert args['routes'].navigation_mismatches == 0


def test_unique_required_target_unsafe_pack_remains_retryable():
    args = failure_context()
    handle_spawn_failure(LiveControlError('unsafe encounter: pack'), **args)
    routes = args['routes']
    assert routes.force_spawn_search and routes.route_replans == 1
    assert routes.recently_visited[(1, 2, 3)] == 0
    assert not routes.failed_navigation
    for _ in range(2):
        handle_spawn_failure(LiveControlError('unsafe encounter: pack'), **args)
    assert routes.recently_visited[(1, 2, 3)] == 2      # the third time another one's turn has come


def test_second_collision_stops_route_retries():
    args = failure_context(routes=HuntRouteState(navigation_mismatches=1))
    with pytest.raises(LiveControlError, match='Two off-axis navigation failures'):
        handle_spawn_failure(LiveControlError('no forward progress'), **args)
    assert args['routes'].navigation_mismatches == 2


def test_nonrecoverable_failure_is_propagated_before_observation():
    args = failure_context()
    error = LiveControlError('focus lost')
    with pytest.raises(LiveControlError) as caught:
        handle_spawn_failure(error, **args)
    assert caught.value is error
    args['capture'].assert_not_called()


def test_combat_blocks_alternate_route():
    args = failure_context(capture=Mock(return_value=NS(player=NS(in_combat=True))))
    with pytest.raises(LiveControlError, match='refusing alternate routing'):
        handle_spawn_failure(LiveControlError('no forward progress'), **args)
    assert not args['routes'].failed_navigation


def test_patrol_refresh_does_not_clear_failed_navigation():
    error = LiveControlError('height/floor')
    routes = HuntRouteState(recently_visited={(1, 2, 3): 2},
                            failed_navigation={(1, 2, 3): error})
    guids, positions = {'mob'}, [Vec3(1, 2, 3)]
    rest, sleep = Mock(), Mock()
    assert select_spawn_goal(
        object(), routes=routes, nearby=[], spec=NS(entry=123),
        allowed_sources=(123,), expected=123, collect_items=False,
        rest=rest, sleep=sleep, unhittable_guids=guids,
        unhittable_positions=positions, log=Mock()) is None
    assert routes.refresh_rounds == 1
    assert not routes.recently_visited and not guids and not positions
    assert routes.failed_navigation == {(1, 2, 3): error}
    sleep.assert_called_once_with(8)


def test_combat_during_failed_route_is_resolved_without_excluding_objective():
    fighting=NS(player=NS(in_combat=True))
    safe=NS(player=NS(in_combat=False))
    defend=Mock(return_value=safe)
    routes=HuntRouteState(recently_visited={(1,2,3):1})
    args=failure_context(routes=routes,capture=Mock(return_value=fighting),
                         clear_remaining_aggro=defend)
    handle_spawn_failure(LiveControlError('Unsafe encounter: could not acquire exact discovered hostile GUID'),**args)
    defend.assert_called_once_with(fighting)
    assert not routes.failed_navigation
    assert not routes.recently_visited
    assert routes.route_replans==0


def test_off_axis_combat_is_recoverable_at_session_boundary():
    from wotlkbuddy.questing.aggro_recovery import recoverable_aggro_error
    assert recoverable_aggro_error(LiveControlError('Combat began during off-axis navigation; refusing alternate routing'))
    assert not recoverable_aggro_error(LiveControlError('Cannot verify map/PID after interrupted navigation'))


def test_loot_displacement_preserves_required_spawn_and_collision_budget():
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    routes=HuntRouteState(recently_visited={(1,2,3):1},navigation_mismatches=1)
    args=failure_context(routes=routes)
    with pytest.raises(EncounterRouteUnavailable,match='refreshing same objective'):
        handle_spawn_failure(LiveControlError(
            'Navigation stopped: Threat scan changed player position; fresh Detour replan is required'),**args)
    assert not routes.failed_navigation
    assert not routes.recently_visited
    assert routes.navigation_mismatches==1


def test_navigation_preflight_combat_transitions_to_defense():
    fighting=NS(player=NS(in_combat=True))
    safe=NS(player=NS(in_combat=False))
    defend=Mock(return_value=safe)
    routes=HuntRouteState(recently_visited={(1,2,3):1})
    args=failure_context(routes=routes,capture=Mock(return_value=fighting),
                         clear_remaining_aggro=defend)
    handle_spawn_failure(LiveControlError(
        'Combat or death present; navigation is not a combat routine'),**args)
    defend.assert_called_once_with(fighting)
    assert not routes.recently_visited
    assert not routes.failed_navigation
    assert routes.navigation_mismatches==0


def test_navigation_preflight_aggro_already_ended_does_not_blacklist_spawn():
    routes=HuntRouteState(recently_visited={(1,2,3):1})
    args=failure_context(routes=routes)
    handle_spawn_failure(LiveControlError(
        'Combat or death present; navigation is not a combat routine'),**args)
    assert not routes.recently_visited
    assert not routes.failed_navigation


def test_navigation_preflight_error_can_recover_at_session_boundary():
    from wotlkbuddy.questing.aggro_recovery import recoverable_aggro_error
    assert recoverable_aggro_error(LiveControlError(
        'Combat or death present; navigation is not a combat routine'))
    assert not recoverable_aggro_error(LiveControlError(
        'World map/GUID inconsistent with live addon before navigation'))


def test_exhausted_staging_search_follows_actual_detour(monkeypatch):
    from wotlkbuddy.questing import hunt_retry
    state=NS(player=NS(in_combat=False))
    world=NS(map_id=0,position=Vec3(0,0,0))
    goal=Vec3(60,0,0)
    path=[world.position,Vec3(20,20,0),goal]
    monkeypatch.setattr(hunt_retry,'alternate_hunt_routes',Mock(return_value=[]))
    monkeypatch.setattr(hunt_retry,'detour_around_encounters',Mock(return_value=path))
    navigate=Mock(return_value=state)
    routes=HuntRouteState()
    result=hunt_retry.find_hunt_alternative(state,routes=routes,world=world,
        staging=goal,nearby=[],hazards=[Vec3(20,0,0)],driver=Mock(),nav=Mock(),
        capture=lambda:state,guard=Mock(),world_position=lambda _:(42,world),
        pid=42,clear_remaining_aggro=Mock(),navigate=navigate,log=Mock())
    assert result==(None,True)
    navigate.assert_called_once_with(state,goal,approach_path=path)
    assert not routes.force_spawn_search
    assert routes.staging_visited==[goal]


def test_aggro_interrupts_alternate_search_before_movement(monkeypatch):
    from wotlkbuddy.questing import hunt_retry
    fighting=NS(player=NS(in_combat=True))
    world=NS(map_id=0,position=Vec3(0,0,0))
    def search(*args,guard,**kwargs):
        guard()
    monkeypatch.setattr(hunt_retry,'alternate_hunt_routes',search)
    defend,navigate=Mock(),Mock()
    result=hunt_retry.find_hunt_alternative(fighting,routes=HuntRouteState(),
        world=world,staging=Vec3(60,0,0),nearby=[],hazards=[],driver=Mock(),nav=Mock(),
        capture=lambda:fighting,guard=Mock(),world_position=lambda _:(42,world),
        pid=42,clear_remaining_aggro=defend,navigate=navigate,log=Mock())
    assert result==(None,True)
    defend.assert_called_once_with(fighting)
    navigate.assert_not_called()


def test_exhausted_wall_recovery_retries_another_spawn_then_defers():
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    args=failure_context()
    error=LiveControlError('Navigation stopped: Backtracked but fresh Detour route unavailable: Fresh route returns to blocked corridor or snaps away from actual position')
    handle_spawn_failure(error,**args)
    assert args['routes'].force_spawn_search
    assert args['routes'].failed_navigation[args['key']] is error
    assert args['routes'].recently_visited[args['key']]==2
    with pytest.raises(EncounterRouteUnavailable,match='Repeated blocked hunting corridors'):
        handle_spawn_failure(error,**dict(args,key=(4,5,6)))
    assert args['routes'].navigation_mismatches==2


def test_remote_camp_bypass_uses_local_prefix_not_distant_goal(monkeypatch):
    from wotlkbuddy.questing import hunt_retry
    from wotlkbuddy.questing import hunt_routes
    start=Vec3(2800,1000,100)
    target=Vec3(3075,-529,100)
    state=NS(player=NS(in_combat=False))
    world=NS(map_id=0,position=start)
    nav=Mock()
    nav.find_path.return_value=[start,target]
    point=hunt_retry.remote_transit_waypoint(nav,world,target)
    assert 8<=start.distance_to(point)<=180
    path=(start,point)
    detour=Mock(return_value=path)
    monkeypatch.setattr(hunt_routes,'detour_around_encounters',detour)
    current=NS(map_id=0,position=point)
    positions=Mock(side_effect=[(42,world),(42,world),(42,current)])
    navigate=Mock(return_value=state)
    routes=HuntRouteState()
    hunt_retry.remote_camp_bypass(state,routes=routes,world=world,
        goal=NS(position=target),hazards=[Vec3(2800,980,100)],driver=Mock(),
        nav=nav,navigate=navigate,capture=lambda:state,guard=Mock(),
        world_position=positions,pid=42,clear_remaining_aggro=Mock(),log=Mock())
    assert detour.call_args.args[3]==point
    assert detour.call_args.kwargs['max_distance']==float('inf')
    navigate.assert_called_once_with(state,point,approach_path=path)
    assert not routes.failed_navigation


def test_the_same_spot_gives_the_same_answer_for_every_spawn():
    """Live 20261231-041716: in front of Maggot Eye, three tries for each spawn at the mills, 50 in all."""
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    args = failure_context()
    refuse = lambda key: handle_spawn_failure(LiveControlError('unsafe encounter: camp'), **{**args, 'key': key})
    refuse((1, 2, 3))
    assert args['routes'].recently_visited[(1, 2, 3)] == 0
    refuse((1, 2, 3))
    assert args['routes'].recently_visited[(1, 2, 3)] == 2      # another spawn, perhaps another way
    refuse((4, 5, 6))
    with pytest.raises(EncounterRouteUnavailable):
        refuse((7, 8, 9))
    moved = failure_context()
    for n in range(6):                                          # he gets on between them: no end to it
        moved['world'].x += 20
        handle_spawn_failure(LiveControlError('unsafe encounter: camp'), **{**moved, 'key': (n, 0, 0)})
