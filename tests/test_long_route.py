"""Long trips are searched over short navmesh steps that avoid what would kill him."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.long_route import long_route
from wotlkbuddy.navigation.crowd_model import Crowd


def open_field():
    return NS(find_path=lambda m, a, b: [a, b], nearest_point=lambda m, p: p)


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
    logs=[]
    for _ in range(2):
        assert route_planner.long_plan(Nav(),0,Vec3(0,0,0),Vec3(900,0,0),player_level=19,
                                       race='Scourge',crowd=None,log=logs.append) is None
    assert any('not searching again' in line for line in logs)
    assert sum('searching safe ground' in line for line in logs)==1
