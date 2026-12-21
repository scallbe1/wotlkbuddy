"""Live 20261221-171500: a step back put Arlan beside a big tree on a scrap of
navmesh cut off by the trunk; every route from there was partial."""
from math import hypot
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.gameobject_quests import (
    pocket_exit, travel_or_reach, waypoints_or_pocket_exit)
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable

HERE = Vec3(800., 702., 54.)
SHELF = Vec3(971.9, 704.9, 85.)


class Nav:
    """The pocket: everything within 3 yards east of the tree trunk at x=805."""
    def in_pocket(self, p):
        return p.x > 797 and abs(p.y - 702) < 3

    def find_path(self, map_id, start, end):
        if self.in_pocket(start):
            return [start, Vec3(803., 701.8, 54.)]
        return [start, Vec3(850., 700., 54.), end]

    def nearest_point(self, map_id, p):
        return p

    def segment_clear(self, map_id, a, b):
        return b.x < a.x          # the trunk is east of him: only westward rays are clear


def test_a_step_out_of_the_pocket_is_found_toward_open_ground():
    point = pocket_exit(Nav(), 0, HERE, SHELF)
    assert point is not None and point.x < HERE.x and not Nav().in_pocket(point)
    assert hypot(point.x - HERE.x, point.y - HERE.y) <= 10.5


def test_no_exit_when_nothing_nearby_has_a_route_on():
    nav = Nav()
    nav.find_path = lambda m, a, b: [a, Vec3(803., 701.8, 54.)]
    assert pocket_exit(nav, 0, HERE, SHELF) is None


def test_a_partial_route_turns_into_a_step_out(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.gameobject_quests.object_waypoints',
                        lambda *a, **k: (_ for _ in ()).throw(LiveControlError(
                            'Navmesh route does not reach the quest destination (partial path)')))
    world = NS(position=HERE, map_id=0)
    logs = []
    endpoint, route, waypoints, escaping = waypoints_or_pocket_exit(
        [], world, SHELF, False, logs.append, None, Nav(), lambda: None, 0)
    assert escaping and waypoints[0] == HERE and waypoints[-1].x < HERE.x
    assert 'Navmesh pocket' in logs[-1]
    with pytest.raises(LiveControlError):       # two tries, then it gives up
        waypoints_or_pocket_exit([], world, SHELF, False, logs.append, None, Nav(), lambda: None, 2)


def test_a_blocked_short_leg_short_of_the_object_is_not_forced():
    calls = []

    def segment(trust=False):
        calls.append(trust)
        raise EncounterRouteUnavailable('Short GameObject route blocked by navmesh geometry')
    world = NS(position=HERE)
    with pytest.raises(EncounterRouteUnavailable):
        travel_or_reach(SHELF, world, print, segment, final=False)
    assert calls == [False]
