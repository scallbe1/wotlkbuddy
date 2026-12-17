"""A route that starts uphill still starts where he is standing.

Live Arlan 20261217-022945: below Maggot Eye's house door the start check
used straight-line distance, so a mesh surface a few yards above the reported
position failed it -- 28 rejections in three minutes. The destination check in
the same function has always measured horizontally, because camp heights sit
well off the mesh.
"""
import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.live.control import LiveControlError


def route(*points):
    return validate_nav_path([Vec3(*p) for p in points], Vec3(0., 0., 30.),
                             Vec3(30., 0., 30.))


def test_a_start_up_the_slope_is_the_same_place():
    assert route((1., 0., 38.), (15., 0., 38.), (30., 0., 30.))


def test_a_start_a_storey_above_is_still_a_different_floor():
    with pytest.raises(LiveControlError) as seen:
        route((1., 0., 45.), (15., 0., 45.), (30., 0., 45.))
    assert 'starts away' in str(seen.value)


def test_a_start_beside_him_but_further_away_is_still_refused():
    with pytest.raises(LiveControlError) as seen:
        route((9., 0., 31.), (15., 0., 31.), (30., 0., 30.))
    assert 'starts away' in str(seen.value)
