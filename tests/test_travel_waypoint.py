"""Waypoint execution preserves measured movement and recovery boundaries."""
from dataclasses import dataclass
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.travel_waypoint import execute_waypoint


@dataclass
class WaypointState:
    """Minimal stand-in for the travel session state execute_waypoint mutates."""
    current: object
    world: object
    moves: int
    turns: int


def position(x=0, y=0, z=0, facing=0):
    return NS(x=x, y=y, z=z, facing_rad=facing, position=Vec3(x, y, z))


def context(**overrides):
    args = dict(index=1, waypoint_count=1, arrival_yards=1.8,
                guard=Mock(), turn_rate=2., right_sign=1, pulse=Mock(return_value=.2),
                sample=Mock(), checked=Mock(), cautious=False, on_threat=None,
                continuous_forward=False, ghost_only=False, fast_observe=None,
                smooth_forward=Mock(), recover_collision=Mock(return_value=False),
                replan_path=None, recover_around_wall=Mock(return_value=False),
                breadcrumbs=[Vec3(0, 0, 0)])
    args.update(overrides)
    return args


def test_arrived_waypoint_issues_no_input():
    state = WaypointState(object(), position(), 0, 0)
    args = context()
    assert execute_waypoint(state, Vec3(1, 0, 0), **args) is False
    args['pulse'].assert_not_called()


def test_turn_disagreement_records_turn_before_stopping():
    state = WaypointState(object(), position(facing=1), 0, 0)
    observed = (object(), position(facing=1))
    args = context(sample=Mock(return_value=observed), checked=Mock(return_value=observed))
    with pytest.raises(LiveControlError, match='did not rotate'):
        execute_waypoint(state, Vec3(10, 0, 0), **args)
    assert state.turns == 1


def test_forward_jump_preserves_measured_state():
    state = WaypointState(object(), position(), 0, 0)
    observed = (object(), position(x=20))
    args = context(sample=Mock(return_value=observed), checked=Mock(return_value=observed))
    with pytest.raises(LiveControlError, match='Implausible world jump'):
        execute_waypoint(state, Vec3(10, 0, 0), **args)
    assert state.moves == 1 and state.world is observed[1]


def test_four_stalled_pulses_request_recovery():
    observed = (object(), position())
    state = WaypointState(*observed, 0, 0)
    args = context(sample=Mock(return_value=observed), checked=Mock(return_value=observed),
                   recover_collision=Mock(return_value=True))
    assert execute_waypoint(state, Vec3(10, 0, 0), **args) is True
    assert state.moves == 4
    args['recover_collision'].assert_called_once_with('no forward progress')


def test_successful_leg_records_breadcrumb():
    state = WaypointState(object(), position(), 0, 0)
    observed = (object(), position(x=3))
    args = context(sample=Mock(return_value=observed), checked=Mock(return_value=observed))
    assert execute_waypoint(state, Vec3(4, 0, 0), **args) is False
    assert state.moves == 1
    assert args['breadcrumbs'][-1] == Vec3(3, 0, 0)


def test_calibrated_quarter_turn_uses_one_hold_then_forward():
    from math import pi
    state = WaypointState(object(), position(facing=pi/2), 0, 0)
    turned = (object(), position(facing=pi/40))
    arrived = (object(), position(x=3, facing=pi/40))
    args = context(sample=Mock(side_effect=[turned, arrived]),
                   checked=Mock(side_effect=[turned, arrived]),
                   turn_rate=3., pulse=Mock(return_value=.5))
    assert execute_waypoint(state, Vec3(4, 0, 0), **args) is False
    commands = args['pulse'].call_args_list
    assert [c.args[0] for c in commands] == ['turn-left', 'forward']
    assert .48 < commands[0].args[1] < .52
    assert state.turns == 1


def test_living_ledge_drop_requires_fresh_route_not_blind_backtrack():
    from wotlkbuddy.questing.hunt_routes import encounter_displaced_route, recoverable_hunt_failure
    state = WaypointState(object(), position(z=104, facing=1), 0, 0)
    landed = (object(), position(x=2.5, z=99, facing=.15))
    args = context(sample=Mock(return_value=landed), checked=Mock(return_value=landed))
    with pytest.raises(LiveControlError, match='Terrain drop during turn') as error:
        execute_waypoint(state, Vec3(10, 0, 104), **args)
    assert state.world is landed[1]
    assert encounter_displaced_route(error.value) and recoverable_hunt_failure(error.value)
    args['recover_collision'].assert_not_called()
    assert args['pulse'].call_count == 1
