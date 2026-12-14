"""Where in a crowd a mob stands, which decides whether it can be fought alone."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.live_hunt_density import ALONE_YARDS, nearest_ally_yards


def mob(guid, x, y=0, z=0):
    return NS(guid=guid, position=Vec3(x, y, z))


STATE = NS(player=NS(race='f', faction=0), party_guids=(), pet_guid=None)


def test_a_mob_standing_alone_has_the_largest_gap():
    assert nearest_ally_yards(mob('solo', 30), [mob('solo', 30)], STATE) == ALONE_YARDS


def test_the_gap_is_measured_to_the_closest_other_hostile():
    rows = [mob('edge', 40), mob('middle', 32), mob('deep', 30)]
    assert nearest_ally_yards(rows[0], rows, STATE) == 8.
    assert nearest_ally_yards(rows[2], rows, STATE) == 2.


def test_a_mob_on_another_floor_is_not_the_neighbour_that_counts():
    # A drudger two yards away but nine yards up cannot be pulled apart from a
    # shot on this floor, so it does not decide which mob is the exposed one.
    rows = [mob('here', 30), mob('terrace', 32, z=9)]
    assert nearest_ally_yards(rows[0], rows, STATE) == ALONE_YARDS
