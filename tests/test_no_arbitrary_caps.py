"""Trip length is never capped; time limits come from the trip itself."""
from math import inf

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_travel import trip_watchdog_seconds, validate_nav_path
from wotlkbuddy.questing.quest_priority import fits_in_pause


def test_a_long_trip_is_a_valid_path():
    points = tuple(Vec3(x, 0, 0) for x in range(0, 3001, 9))
    path = validate_nav_path(points, points[0], points[-1], max_step=9)
    assert path[-1] == points[-1]


def test_the_watchdog_always_allows_the_trip_itself():
    path = (Vec3(0, 0, 0), Vec3(2100, 0, 0))
    assert trip_watchdog_seconds(path) >= 2100/7


def test_other_work_fills_a_pause_only_when_he_is_back_in_time():
    assert fits_in_pause(200, 119)          # 57 s there and back
    assert not fits_in_pause(1800, 119)     # 8.5 minutes
    assert not fits_in_pause(inf, 1e9)
