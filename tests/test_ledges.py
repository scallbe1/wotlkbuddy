"""Off a scrap of navmesh, roads he can climb, and no arrival where he never went."""
from math import hypot
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import ledges
from wotlkbuddy.navigation.ledges import Ledges, walkable
from wotlkbuddy.navigation.roads import roads, stretch
from wotlkbuddy.questing import gameobject_quests as gq, teleport as tp
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable

HERE, GOAL = Vec3(0., 0., 10.), Vec3(900., 0., 10.)


class Ground:
    """Good ground everywhere but for a scrap, 3 yards round him, that no search gets off."""
    def __init__(self, height=lambda x, y: 10.): self.height, self.asked = height, 0

    @staticmethod
    def scrap(p): return hypot(p.x, p.y) < 3

    def find(self, a, b):
        self.asked += 1
        return [a, b] if self.scrap(a) == self.scrap(b) else [a, Vec3(2., 0., a.z)] if self.scrap(a) else [a, Vec3(4., 0., a.z)]

    def nearest(self, p): return p


def off(ground, start=HERE, goal=GOAL, ledge=None):
    return (ledge or Ledges()).off(ground.find, ground.nearest, ground.height, start, goal, ground.find(start, goal))


def test_from_a_scrap_he_walks_over_to_the_ground_beside_it():
    path = off(Ground())
    assert path[0] == HERE and path[-1] == GOAL and 3 <= ledges.beside(HERE, path[1]) <= 5
    assert off(Ground(), goal=Vec3(20., 0., 10.))[-1].x == 20.


def test_he_takes_the_side_he_can_climb():
    path = off(Ground(lambda x, y: 10.+(3*x if x > 0 else 0)))      # a bank on one side
    assert path[1].x < .1


def test_a_way_off_that_did_not_work_is_not_shown_again():
    clock = [0.]
    ledge, ground = Ledges(lambda: clock[0]), Ground()
    first = off(ground, ledge=ledge)[1]
    clock[0] = 5.
    assert off(ground, ledge=ledge)[1] == first
    clock[0] = 60.
    assert ledges.beside(off(ground, ledge=ledge)[1], first) > 2


def test_good_ground_is_left_alone_and_costs_nothing():
    ground = Ground()
    start = Vec3(50., 0., 10.)
    assert off(ground, start=start) == [start, GOAL] and ground.asked == 1
    # On good ground he does not jump off it for something close that the mesh does not reach.
    near = Ground()
    near.find = lambda a, b: [a, b] if ledges.beside(a, b) > 60 else [a, a]
    assert off(near, start=start, goal=Vec3(80., 0., 10.)) == [start, start]


def test_a_place_with_a_long_way_or_no_way_off_is_not_searched_again():
    """Live 20261227-172153: nine trial points nobody can reach, six seconds each, before every walk."""
    clock = [0.]
    ledge, ground = Ledges(now=lambda: clock[0]), Ground()
    ledge.settle(HERE)
    asked = ground.asked
    assert off(ground, ledge=ledge)[-1] != GOAL and ground.asked == asked+1
    clock[0] = 61.
    assert off(ground, ledge=ledge)[-1] == GOAL


def test_steep_ground_and_deep_falls():
    a, b = Vec3(0., 0., 0.), Vec3(10., 0., 0.)
    assert walkable(lambda x, y: .9*x, a, b) and not walkable(lambda x, y: 1.3*x, a, b)
    assert walkable(lambda x, y: -8. if x > 5 else 0., a, b) and not walkable(lambda x, y: -15. if x > 5 else 0., a, b)
    assert not walkable(lambda x, y: None, a, b)


def test_only_the_place_he_stands_at_is_helped():
    ledges.stands_at(1, HERE)
    assert ledges.stands(1, Vec3(1., 0., 10.)) and not ledges.stands(1, GOAL) and not ledges.stands(0, HERE)


def test_the_roads_still_join_all_the_towns():
    every = roads(1)
    ends = [(i, k) for i, r in enumerate(every) for k in (0, len(r)-1)]
    assert len(every) == 4 and all(stretch(1, ends[0], e) for e in ends[1:])
    # The bank beside the road west where three trips ended.
    assert all(hypot(p.x-2518, p.y+753) > 20 for r in every for p in r)


def test_part_of_the_way_is_not_an_arrival():
    goal, world = NS(x=2000., y=0.), NS(x=0., y=0.)
    assert gq.ended_there(NS(x=1990., y=0.), world, goal)
    assert not gq.ended_there(NS(x=300., y=0.), world, goal)       # nearer: on from there
    with pytest.raises(EncounterRouteUnavailable):
        gq.ended_there(NS(x=2., y=0.), world, goal)


def test_the_teleport_leaves_another_stuck_place_but_not_the_same_one_twice(monkeypatch):
    spell = NS(map_id=1, landing=Vec3(1470., -4220., 59.), name='Teleport: Orgrimmar')
    monkeypatch.setattr(tp, 'castable', lambda s: [spell])
    monkeypatch.setattr(tp, '_go', lambda *a, **k: True)
    driver, log = NS(hearth_memory={}), []

    def leave(x, at):
        return tp.leave_stuck_place(None, NS(map_id=1, position=Vec3(x, 0., 0.)), driver=driver, now=lambda: at, log=log.append)
    assert leave(2500., 0.) and not leave(2510., 600.) and leave(3000., 700.) and leave(2500., 4000.)
