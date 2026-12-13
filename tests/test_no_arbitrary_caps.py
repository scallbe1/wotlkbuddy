"""Trip length is never capped; time limits come from the trip itself."""
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_travel import trip_watchdog_seconds, validate_nav_path


def test_a_long_trip_is_a_valid_path():
    points = tuple(Vec3(x, 0, 0) for x in range(0, 3001, 9))
    path = validate_nav_path(points, points[0], points[-1], max_step=9)
    assert path[-1] == points[-1]


def test_the_watchdog_always_allows_the_trip_itself():
    path = (Vec3(0, 0, 0), Vec3(2100, 0, 0))
    assert trip_watchdog_seconds(path) >= 2100/7
