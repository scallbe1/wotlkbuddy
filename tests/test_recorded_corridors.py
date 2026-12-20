from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.recorded_corridors import recorded_corridors, verified_passage
from wotlkbuddy.questing.hunt_navigation import plan_hunt_legs, travel_hunt_legs
from wotlkbuddy.live.control import LiveControlError


class ClearMesh:
    def find_path(self, map_id, a, b):
        return (a, b)

    def segment_clear(self, map_id, a, b):
        return True


class IncompleteMesh(ClearMesh):
    def find_path(self, map_id, a, b):
        return (a,) if a.distance_to(b) > 60 else (a, b)


def passage(nav, a, b, *, map_id=0, hazards=(), check=lambda: None):
    return verified_passage(nav, map_id, a, b, hazards, check=check,
                            log=lambda _: None, max_distance=800)


def test_real_recording_preserved_in_both_directions_and_midroute():
    name, points = next(c for c in recorded_corridors(0) if c[0] == 'Silverpine recorded safe contour')
    assert 'Silverpine' in name
    assert len(points) == 86
    assert points[0] == Vec3(1156.2015380859375, 1804.731201171875, 19.452396392822266)
    assert points[-1] == Vec3(1162.90478515625, 1996.5, 18.019624710083008)
    assert passage(ClearMesh(), points[0], points[-1]) == points
    assert passage(ClearMesh(), points[-1], points[0]) == tuple(reversed(points))
    assert passage(ClearMesh(), points[10], points[50]) == points[10:51]


def test_map_and_distance_scope():
    _, points = next(c for c in recorded_corridors(0) if c[0] == 'Silverpine recorded safe contour')
    assert not passage(ClearMesh(), points[0], points[-1], map_id=1)
    assert not passage(ClearMesh(), Vec3(0, 0, 0), points[-1])


def test_patrol_or_mesh_rejection():
    _, points = next(c for c in recorded_corridors(0) if c[0] == 'Silverpine recorded safe contour')
    assert not passage(ClearMesh(), points[0], points[-1], hazards=(points[40],))
    nav = ClearMesh()
    nav.segment_clear = lambda *_: False
    assert not passage(nav, points[0], points[-1])


def test_guard_interruption_propagates():
    _, points = next(c for c in recorded_corridors(0) if c[0] == 'Silverpine recorded safe contour')
    def stop():
        raise LiveControlError('focus lost')
    with pytest.raises(LiveControlError, match='focus lost'):
        passage(ClearMesh(), points[0], points[-1], check=stop)


def test_hunt_uses_corridor_without_recovery_shortcut():
    _, points = next(c for c in recorded_corridors(0) if c[0] == 'Silverpine recorded safe contour')
    state = NS(player=NS(in_combat=False))
    world = NS(map_id=0, position=points[0])
    driver = NS(scan_hostiles=lambda *_: state, patrol_observe=lambda *_: (),
                emergency_stop_requested=lambda: False)
    nav = IncompleteMesh()
    capture = lambda: state
    guard = lambda _: None
    log = Mock()
    legs, _ = plan_hunt_legs(world, points[-1], None, False, False, False,
                             None, nav, driver, capture, guard, log)
    assert legs == points
    assert driver.hunt_recorded_corridor
    travel = Mock(return_value=NS(stopped_reason='complete'))
    travel_hunt_legs(legs, world, driver, nav, capture, guard, lambda _: (42, world),
                     travel, 42, 450, lambda: 0, 0, log, False, False,
                     192, 0, 1, False)
    assert travel.call_args.kwargs['replan_path'] is None
    assert travel.call_args.kwargs['max_recoveries'] == 0
    assert travel.call_args.kwargs['continuous_forward'] is False
    assert travel.call_args.kwargs['arrival_yards'] == 1.
    assert travel.call_args.kwargs['threat_check_yards'] == 3.


def test_hunt_without_census_falls_back():
    _, points = next(c for c in recorded_corridors(0) if c[0] == 'Silverpine recorded safe contour')
    world = NS(map_id=0, position=points[0])
    driver = NS()
    legs, _ = plan_hunt_legs(world, points[-1], None, False, False, False,
                             None, ClearMesh(), driver, Mock(), Mock(), Mock())
    assert not driver.hunt_recorded_corridor
    assert legs != points



def test_clear_native_route_is_not_overridden_by_local_recording():
    _, points = next(c for c in recorded_corridors(0) if c[0] == 'Silverpine recorded safe contour')
    world = NS(map_id=0, position=points[0])
    driver = NS(scan_hostiles=Mock(), patrol_observe=Mock())
    legs, _ = plan_hunt_legs(world, points[-1], None, False, False, False,
                             None, ClearMesh(), driver, Mock(), Mock(), Mock())
    assert legs != points
    assert not driver.hunt_recorded_corridor
    driver.patrol_observe.assert_not_called()


def test_distant_camp_does_not_redirect_to_recording():
    _, points = next(c for c in recorded_corridors(0) if c[0] == 'Silverpine recorded safe contour')
    world = NS(map_id=0, position=Vec3(points[0].x + 2000, points[0].y, points[0].z))
    driver = NS(scan_hostiles=Mock(), patrol_observe=Mock())
    nav = ClearMesh()
    nav.find_path = lambda m, a, b: (a, b)
    legs, _ = plan_hunt_legs(world, points[-1], None, False, True, False,
                             None, nav, driver, Mock(), Mock(), Mock())
    assert legs and not driver.hunt_recorded_corridor


def test_long_transit_keeps_normal_recovery():
    origin = Vec3(0, 0, 0)
    destination = Vec3(2000, 0, 0)
    corner = Vec3(0, 200, 0)
    world = NS(map_id=0, position=origin)
    driver = NS(emergency_stop_requested=lambda: False)
    nav = ClearMesh()
    nav.find_path = lambda m, a, b: (a, corner, b)
    legs, _ = plan_hunt_legs(world, destination, None, False, True, False,
                             None, nav, driver, Mock(), Mock(), Mock())
    assert corner in legs
    assert not driver.hunt_recorded_corridor
    travel = Mock(return_value=NS(stopped_reason='complete'))
    travel_hunt_legs(legs, world, driver, nav, Mock(), Mock(), Mock(),
                     travel, 42, 450, lambda: 0, 0, Mock(), False, False,
                     2000, 0, 1, True)
    # A long trip is walked like any other: it may replan and recover.
    assert travel.call_args.kwargs['replan_path'] is not None
    assert travel.call_args.kwargs['max_recoveries'] == 4
    # Operator (20261212): keep moving on long trips too; still no shortcut replans.
    assert travel.call_args.kwargs['continuous_forward'] is True


def test_already_at_the_camp_he_does_not_walk_back_to_the_corridor_start():
    from wotlkbuddy.questing.recorded_corridors import corridor_entry
    at_spiders, next_spider = Vec3(1193.05, 2002.65, 8.8), Vec3(1181.6, 2015.1, 11.1)
    assert corridor_entry(0, at_spiders, next_spider) is None
