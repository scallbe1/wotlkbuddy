from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.recorded_corridors import recorded_corridors, verified_passage
from wotlkbuddy.horde.hunt_navigation import plan_hunt_legs, travel_hunt_legs
from wotlkbuddy.live.control import LiveControlError


class ClearMesh:
    def find_path(self, map_id, a, b):
        return (a, b)

    def segment_clear(self, map_id, a, b):
        return True


def passage(nav, a, b, *, map_id=0, hazards=(), check=lambda: None):
    return verified_passage(nav, map_id, a, b, hazards, check=check,
                            log=lambda _: None, max_distance=800)


def test_real_recording_preserved_in_both_directions_and_midroute():
    name, points = recorded_corridors(0)[0]
    assert 'Silverpine' in name
    assert len(points) == 86
    assert points[0] == Vec3(1156.2015380859375, 1804.731201171875, 19.452396392822266)
    assert points[-1] == Vec3(1162.90478515625, 1996.5, 18.019624710083008)
    assert passage(ClearMesh(), points[0], points[-1]) == points
    assert passage(ClearMesh(), points[-1], points[0]) == tuple(reversed(points))
    assert passage(ClearMesh(), points[10], points[50]) == points[10:51]


def test_map_and_distance_scope():
    _, points = recorded_corridors(0)[0]
    assert not passage(ClearMesh(), points[0], points[-1], map_id=1)
    assert not passage(ClearMesh(), Vec3(0, 0, 0), points[-1])


def test_patrol_or_mesh_rejection():
    _, points = recorded_corridors(0)[0]
    assert not passage(ClearMesh(), points[0], points[-1], hazards=(points[40],))
    nav = ClearMesh()
    nav.segment_clear = lambda *_: False
    assert not passage(nav, points[0], points[-1])


def test_guard_interruption_propagates():
    _, points = recorded_corridors(0)[0]
    def stop():
        raise LiveControlError('focus lost')
    with pytest.raises(LiveControlError, match='focus lost'):
        passage(ClearMesh(), points[0], points[-1], check=stop)


def test_hunt_uses_corridor_without_recovery_shortcut():
    _, points = recorded_corridors(0)[0]
    state = NS(player=NS(in_combat=False))
    world = NS(map_id=0, position=points[0])
    driver = NS(scan_hostiles=lambda *_: state, patrol_observe=lambda *_: (),
                emergency_stop_requested=lambda: False)
    nav = ClearMesh()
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
    _, points = recorded_corridors(0)[0]
    world = NS(map_id=0, position=points[0])
    driver = NS()
    legs, _ = plan_hunt_legs(world, points[-1], None, False, False, False,
                             None, ClearMesh(), driver, Mock(), Mock(), Mock())
    assert not driver.hunt_recorded_corridor
    assert legs != points
