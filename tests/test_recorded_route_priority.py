"""A demonstrated corridor has to beat a direct line through a refused pack.

Live 20261217-110002: the navmesh returned a complete route to Captain Vachon
twenty-nine times, a corridor the operator had recorded ran thirteen yards from
where he stood, and nothing swapped, because recorded passages were only asked
about when the direct route failed to validate.
"""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_navigation import prefer_recorded_over_pack_line


def _driver(pack_at, now=0.0):
    return NS(dangerous_hunt_positions=[(Vec3(*pack_at), now)],
                entrance_approach_guid='0xF13000068000086D')


def test_a_route_that_walks_into_the_refused_group_asks_for_the_recorded_way():
    legs = [Vec3(0, 0, 0), Vec3(0, -18, 0), Vec3(0, -40, 0)]
    assert prefer_recorded_over_pack_line(legs, _driver((0, -20, 0)))


def test_a_route_around_the_group_is_left_alone():
    legs = [Vec3(90, 0, 0), Vec3(95, -20, 0), Vec3(100, -40, 0)]
    assert not prefer_recorded_over_pack_line(legs, _driver((0, -20, 0)))


def test_no_memory_means_the_direct_route_is_not_second_guessed():
    legs = [Vec3(0, 0, 0), Vec3(0, -20, 0)]
    assert not prefer_recorded_over_pack_line(legs, NS(dangerous_hunt_positions=[],
                                                       entrance_approach_guid=None))
    assert not prefer_recorded_over_pack_line([], _driver((0, -20, 0)))


def test_an_ordinary_kill_objective_keeps_its_direct_route():
    """Circling is for a named individual, not for a kill count of foxes."""
    legs = [Vec3(0, 0, 0), Vec3(0, -18, 0), Vec3(0, -40, 0)]
    assert not prefer_recorded_over_pack_line(
        legs, NS(dangerous_hunt_positions=[(Vec3(0, -20, 0), 0.0)], entrance_approach_guid=None))
