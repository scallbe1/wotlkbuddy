from types import SimpleNamespace as NS
import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.patrol_contours import contour_route
from wotlkbuddy.questing.elite_avoidance import gate_realm_route, patrol_path_clear
from wotlkbuddy.questing.patrol_route_policy import patrol_aware_bypass
from wotlkbuddy.live.control import LiveControlError


class WallMesh:
    """A wall blocks the direct route: go laterally and around its end."""
    def nearest_point(self,map_id,p):
        if 14<p.x<26 and abs(p.y)<24:
            return None
        return p
    def find_path(self,map_id,a,b):
        if any(14<a.x+(b.x-a.x)*t/20<26 and abs(a.y+(b.y-a.y)*t/20)<24
               for t in range(21)):
            return (a,)  # Native path ends short of the obstruction.
        return (a,b)


def test_contour_follows_wall_end_instead_of_direct_route():
    origin,dest=Vec3(0,0,0),Vec3(40,0,0)
    path=contour_route(WallMesh(),0,origin,dest,(),(),guard=lambda:None,log=lambda _:None)
    assert path and path[-1]==dest
    assert max(abs(p.y) for p in path)>=24
    assert all(a.distance_to(b)<=5.01 for a,b in zip(path,path[1:]))


def test_watched_patrol_search_cannot_cross_live_exclusion():
    origin,dest=Vec3(0,0,0),Vec3(40,0,0)
    live=(Vec3(40,0,0),)
    assert not contour_route(WallMesh(),0,origin,dest,(),live,
        guard=lambda:None,log=lambda _:None,strict=False,query_limit=150)


def test_static_sweep_not_simultaneous_occupancy():
    origin,dest=Vec3(0,0,0),Vec3(40,0,0)
    static=(Vec3(40,-20,0),Vec3(40,0,0),Vec3(40,20,0))
    state=NS(player=NS(in_combat=False,level=15,max_health=252),resources=None)
    driver=NS(realm_patrol_geometry={0:static},patrol_observe=lambda *_:())
    world=NS(map_id=0,position=origin)
    path=patrol_aware_bypass(WallMesh(),world,dest,driver,lambda:state,
        lambda _:None,lambda _:None,max_distance=800)
    assert path and path[-1]==dest and not patrol_path_clear(path,static)
    assert max(abs(p.y) for p in path)>=24


def test_watched_crossing_requires_fresh_census_and_stops_for_son():
    origin=Vec3(0,0,0)
    where=NS(map_id=0,position=origin)
    state=NS(player=NS(level=15,max_health=252),resources=None)
    static=(Vec3(30,0,0),)
    driver=NS(realm_patrol_geometry={0:static},hunt_patrol_watch=True,
              patrol_observe=lambda *_:())
    gate_realm_route(driver,state,where,(Vec3(4,0,0),))
    driver.patrol_observe=lambda *_:(NS(entry=2529,guid='son',position=Vec3(74,0,0),
                                        level=24,health=2097),)
    with pytest.raises(LiveControlError,match='live elite entered'):
        gate_realm_route(driver,state,where,(Vec3(4,0,0),))
    del driver.patrol_observe
    with pytest.raises(LiveControlError,match='requires live census'):
        gate_realm_route(driver,state,where,(Vec3(4,0,0),))


def test_planning_guard_interruption_is_not_swallowed():
    def stop():
        raise LiveControlError('focus lost')
    with pytest.raises(LiveControlError,match='focus lost'):
        contour_route(WallMesh(),0,Vec3(0,0,0),Vec3(40,0,0),(),(),
                      guard=stop,log=lambda _:None)


def test_a_catalogued_patrol_that_closes_the_road_is_offered_to_the_detour():
    # Live: 'route enters known realm elite patrol' followed by 'blocking
    # encounter has no verified positions'. The road was closed by data loaded at
    # startup, but the detour planner only steers around things that attacked,
    # so the walk was abandoned instead of routed around a marked patrol.
    static = (Vec3(60, 0, 0), Vec3(900, 900, 0))
    driver = NS(realm_patrol_geometry={0: static}, hunt_patrol_watch=False,
                dangerous_hunt_positions=[], elite_patrol_memory={})
    state = NS(player=NS(level=15, max_health=317), resources=None)
    where = NS(map_id=0, position=Vec3(0, 0, 0))
    with pytest.raises(LiveControlError, match='known realm elite patrol'):
        gate_realm_route(driver, state, where, (Vec3(30, 0, 0), Vec3(60, 0, 0)))
    remembered = [position for position, _ in driver.dangerous_hunt_positions]
    assert remembered == [Vec3(60, 0, 0)]
