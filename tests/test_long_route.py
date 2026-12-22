"""Long trips are searched over short navmesh steps that avoid what would kill him."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.crowd_model import Crowd
from wotlkbuddy.navigation.long_route import INCOMPLETE, long_route, plan_budget, refused_tally


def open_field():
    return NS(find_path=lambda m, a, b: [a, b], nearest_point=lambda m, p: p)


class Clock:
    """A clock that advances a fixed step each reading, so budgets are exact."""

    def __init__(self, step=1.0):
        self.t, self.step = 0.0, step

    def __call__(self):
        self.t += self.step
        return self.t


def test_a_deadly_camp_on_the_straight_line_is_walked_round():
    camp = Vec3(200, 0, 0)
    refuse = lambda path: 'camp' if any(abs(p.x-camp.x) < 60 and abs(p.y-camp.y) < 60 for p in path) else None
    path, seconds = long_route(open_field(), 0, Vec3(0, 0, 0), Vec3(400, 0, 0),
                               refuse=refuse, cost=lambda path: 0.0)
    assert path[-1] == Vec3(400, 0, 0)
    assert all(not (abs(p.x-200) < 60 and abs(p.y) < 60) for p in path)
    assert seconds > 400/7


def test_no_way_round_gives_none():
    path = long_route(open_field(), 0, Vec3(0, 0, 0), Vec3(400, 0, 0),
                      refuse=lambda path: 'wall' if any(p.x > 150 for p in path) else None,
                      cost=lambda path: 0.0, max_expansions=300)
    assert path is None


def test_the_vile_fin_camp_at_lordamere_lake_is_one_he_cannot_survive():
    # Live 20261213-051047: five Vile Fins (level 18-20) that flee for help.
    crowd = Crowd(0, 19, 'Scourge', hostile=lambda t: True)
    near = [s for s in crowd.near(Vec3(1200, 380, 34), 30)
            if s[0] in (1908, 1909) and abs(s[1]-1200) < 30 and abs(s[2]-380) < 30]
    assert near and any(crowd.unwinnable(s) for s in near)
    assert crowd.cost([Vec3(s[1], s[2], s[3]) for s in near[:1]]) == float('inf')


def test_a_red_creature_alone_is_routed_round():
    # Live 20261213-152034: a level 23 Starving Mountain Lion killed level 19 Tras.
    from wotlkbuddy.game.types import Vec3 as V
    crowd = Crowd(0, 19, 'Scourge', hostile=lambda t: True)
    lions = [s for s in crowd.near(V(-100, -400, 80), 400) if s[0] == 2384]
    assert lions and all(crowd.unwinnable(s) for s in lions)


def test_a_partial_route_to_an_object_is_walked_when_it_gets_nearer():
    from wotlkbuddy.game.types import Vec3 as V
    from wotlkbuddy.questing.gameobject_quests import object_leg_end
    world, table = V(0, 0, 0), V(100, 0, 0)
    nearer = [V(0, 0, 0), V(60, 0, 0)]
    nowhere = [V(0, 0, 0), V(0, 30, 0)]
    assert object_leg_end(nearer, world, table, False) == V(60, 0, 0)
    assert object_leg_end(nowhere, world, table, False) == table


def test_a_destination_found_unreachable_is_not_searched_again():
    # Live 20261213-165915: the same 10-minute search, ending the same way,
    # ran again every cycle while Tras trod water in Lordamere Lake.
    from wotlkbuddy.navigation import route_planner
    from wotlkbuddy.game.types import Vec3
    calls=[]
    class Nav:
        def nearest_point(self,m,p): return None
        def find_path(self,m,a,b): calls.append(1); return []
    route_planner.NO_LONG_ROUTE.clear()
    route_planner.LONG_ROUTE_TIMEOUTS.clear()
    logs=[]
    for _ in range(2):
        assert route_planner.long_plan(Nav(),0,Vec3(0,0,0),Vec3(900,0,0),player_level=19,
                                       race='Scourge',crowd=None,log=logs.append) is None
    assert any('not searching again' in line for line in logs)
    assert sum('searching safe ground' in line for line in logs)==4   # one grid, three shifted ones


def test_the_plan_budget_is_a_part_of_walking_the_trip_and_never_open_ended():
    # Live 20261214-221757: 300 seconds of searching for a 302 yard hop, which
    # he could have walked in 43. A cross-zone trip keeps a wide budget, but a
    # search may never cost more than a minute of standing still.
    assert plan_budget(302) == 10.0
    assert plan_budget(700) == pytest.approx(20.0)
    assert plan_budget(5000) == 60.0
    assert plan_budget(302) < 302/7.0


def test_a_search_that_runs_out_of_time_says_so_instead_of_claiming_the_ground_is_safe():
    logs=[]
    found = long_route(open_field(), 0, Vec3(0, 0, 0), Vec3(4000, 0, 0),
                       refuse=lambda path: None, cost=lambda path: 0.0,
                       budget=3.0, now=Clock(), log=logs.append)
    assert found is INCOMPLETE
    assert any('plan budget' in line for line in logs)


def test_a_refused_camp_is_named_when_no_chain_is_found():
    # The old line counted grid points, which left an unreadable log: live
    # 20261214-221757 ended 302 yards from a camp and nothing said why.
    logs=[]
    found = long_route(open_field(), 0, Vec3(0, 0, 0), Vec3(400, 0, 0),
                       refuse=lambda path: 'Vile Fin Matriarch', cost=lambda path: 0.0,
                       log=logs.append)
    assert found is None
    failure = next(line for line in logs if 'no safe chain' in line)
    assert 'Vile Fin Matriarch' in failure and 'steps refused' in failure


def test_mesh_that_will_not_join_is_reported_as_mesh_and_not_as_a_camp():
    class NoMesh:
        def nearest_point(self, m, p): return None
        def find_path(self, m, a, b): return [a, b]
    logs=[]
    assert long_route(NoMesh(), 0, Vec3(0, 0, 0), Vec3(400, 0, 0),
                      refuse=lambda path: None, cost=lambda path: 0.0, log=logs.append) is None
    assert 'no navmesh ground here' in next(line for line in logs if 'no safe chain' in line)
    assert refused_tally({}) == 'nothing'


def test_an_unfinished_search_is_not_remembered_as_an_impossible_destination():
    # A budget that expired proves nothing: remembering it the way a finished
    # search is remembered would refuse the trip for the whole level.
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.navigation import long_route as module
    from wotlkbuddy.navigation import route_planner
    original = module.long_route
    route_planner.NO_LONG_ROUTE.clear()
    route_planner.LONG_ROUTE_TIMEOUTS.clear()
    logs=[]
    try:
        module.long_route = lambda *a, **k: INCOMPLETE
        for _ in range(2):
            assert route_planner.long_plan(NS(), 0, Vec3(0, 0, 0), Vec3(900, 0, 0),
                                           player_level=20, race='Scourge', crowd=None,
                                           log=logs.append) is None
            if _ == 0:
                assert not route_planner.NO_LONG_ROUTE
        assert route_planner.NO_LONG_ROUTE
    finally:
        module.long_route = original
        route_planner.NO_LONG_ROUTE.clear()
        route_planner.LONG_ROUTE_TIMEOUTS.clear()
    assert any('ran out of time' in line for line in logs)
