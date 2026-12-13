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


def test_a_camp_whose_spawn_height_is_off_the_mesh_is_still_reached():
    # Replay of live 20261213-022844 on the realm mmaps: Detour ends the route
    # to the Skittering Blood camp (spawn z=11) on the mesh at z=21.
    from types import SimpleNamespace as NS
    from wotlkbuddy.navigation.route_planner import _route
    start, camp, on_mesh = Vec3(675.3, 1411.9, 71.1), Vec3(1154.8, 1997.9, 11.1), Vec3(1155.9, 1999.4, 21.4)
    raw = (start, Vec3(900, 1700, 40), on_mesh)
    assert validate_nav_path(raw, start, camp, max_step=18)[-1] == on_mesh
    assert _route(NS(find_path=lambda m, a, b: list(raw)), 0, [start, camp])
