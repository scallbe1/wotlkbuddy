"""Steep terrain: a small-XY height disagreement is a slope, not a floor."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.travel_session import TravelServices, run_route
from wotlkbuddy.live.travel_state import TravelSessionState
from wotlkbuddy.live.travel_waypoint import height_floor_exceeded


def position(x=0., y=0., z=0.):
    return NS(x=x, y=y, z=z, position=Vec3(x, y, z))


def test_flat_ground_keeps_the_five_yard_floor_rule():
    assert height_floor_exceeded(10.0, 5.5)
    assert not height_floor_exceeded(10.0, 5.0)


def test_slope_landing_accepts_one_floor_of_terrain_error():
    # Both observed Tirisfal hill failures: XY arrived, live z 5.5-6.5y
    # below the coarse navmesh leg.
    assert not height_floor_exceeded(1.64, 6.52)
    assert not height_floor_exceeded(1.26, 5.51)


def test_real_floor_change_still_raises():
    # A story-height disagreement (>=7y) at the same XY is a floor,
    # and any disagreement beyond the slope window is one too.
    assert height_floor_exceeded(1.0, 9.0)
    assert height_floor_exceeded(4.0, 6.0)


def services(world):
    state = TravelSessionState(object(), position(),
                               (Vec3(0, 0, 0), Vec3(5, 0, 5), Vec3(10, 0, 5)))
    state.world = world
    return TravelServices(state, state.waypoints[-1], [state.world.position],
                          Mock(), Mock(), Mock(), Mock(), Mock(), Mock(), 1, 2.)


def args(**overrides):
    values = dict(distance_status=None, destination_status=None, on_threat=None,
                  continuous_forward=False, fast_observe=None, arrival_yards=1.8,
                  sample=Mock(), ghost_only=False, replan_path=None, notify=Mock())
    values.update(overrides)
    return values


def test_hillside_arrival_credits_the_waypoint(monkeypatch):
    # The delivery log's 6.5y terrain-vs-mesh error with 1.6y XY
    # remaining: the route must keep walking, not abort.
    from wotlkbuddy.live import travel_waypoint

    calls = []

    def execute(state, waypoint, **kwargs):
        calls.append(waypoint)
        if len(calls) == 1:
            state.world = position(5, 1.6, -1.5)  # slope at the middle leg
        else:
            state.world = position(waypoint.x, 0, waypoint.z)
        return False
    monkeypatch.setattr(travel_waypoint, 'execute_waypoint', execute)
    session = services(position())
    run_route(session, **args())
    assert session.state.reached == 2


def test_story_height_at_arrival_still_aborts(monkeypatch):
    from wotlkbuddy.live import travel_waypoint

    def execute(state, waypoint, **kwargs):
        state.world = position(5, 0.5, 14.5)
        return False
    monkeypatch.setattr(travel_waypoint, 'execute_waypoint', execute)
    session = services(position(5, 0.5, 14.5))
    with pytest.raises(LiveControlError, match='another height/floor'):
        run_route(session, **args())
    assert session.state.reached == 0
