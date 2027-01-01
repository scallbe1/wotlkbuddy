from math import atan2
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.perimeter_search import PerimeterSearch, perimeter_reposition


class HouseMesh:
    """Synthetic square house. Only the east wall has a doorway."""
    def nearest_point(self, map_id, point):
        return point

    def find_path(self, map_id, a, b):
        return a,b

    def segment_clear(self, map_id, a, b):
        # Segments used by walking must stay outside the house.
        return all(max(abs(a.x+(b.x-a.x)*i/20),
                       abs(a.y+(b.y-a.y)*i/20))>=8 for i in range(21))


def test_consecutive_sectors_find_doorway_from_south(monkeypatch):
    from wotlkbuddy.questing import perimeter_search
    monkeypatch.setattr(perimeter_search,'firing_perch_risky',lambda *_:False)
    nav=HouseMesh()
    target=Vec3(0,0,0)
    origin=Vec3(0,-24,0)
    search=PerimeterSearch(visited=[origin],target=target)
    positions=[origin]
    for _ in range(3):
        path=search.route(nav,0,positions[-1],target,check=lambda:None)
        assert path
        positions.append(path[-1])
        search.visited.append(path[-1])
    assert all(a.distance_to(target)>b.distance_to(target)
               for a,b in zip(positions,positions[1:]))
    assert search.direction==1
    assert abs(atan2(positions[-1].y,positions[-1].x))<.01
    assert positions[-1].x>8
    # The planner has found the east-facing sector, not proven spell LOS.


def test_blocked_side_reverses_and_does_not_repeat_visited_sector(monkeypatch):
    from wotlkbuddy.questing import perimeter_search
    monkeypatch.setattr(perimeter_search,'firing_perch_risky',lambda *_:False)
    class Mesh(HouseMesh):
        def nearest_point(self, map_id, point):
            return None if point.x>0 else point
    origin=Vec3(0,-24,0)
    search=PerimeterSearch(visited=[origin])
    path=search.route(Mesh(),0,origin,Vec3(0,0,0),check=lambda:None)
    assert path and path[-1].x<0 and search.direction==-1
    search.visited.append(path[-1])
    second=search.route(Mesh(),0,path[-1],Vec3(0,0,0),check=lambda:None)
    assert second and second[-1].distance_to(origin)>=3


def test_perimeter_walk_reacquires_target_after_corridor_guard_clear(monkeypatch):
    from wotlkbuddy.questing import perimeter_search
    monkeypatch.setattr(perimeter_search,'firing_perch_risky',lambda *_:False)
    origin=Vec3(0,-24,0)
    current=[origin]
    state=NS(player=NS(target_guid='required',in_combat=False),
             combat_target=NS(entry_id=42,dead=False,fireball_in_range=True))
    other=NS(player=NS(target_guid='guard',in_combat=False),combat_target=None)
    calls=[]
    def walk(s,point,*,approach_path):
        assert approach_path[0]==origin
        calls.append('guard-aware travel')
        current[0]=point
        return other
    def acquire(s,guid,entry):
        assert s is other and (guid,entry)==('required',42)
        calls.append('reacquire')
        return state
    def position(_):
        p=current[0]
        return 1,NS(map_id=0,position=p,x=p.x,y=p.y,z=p.z)
    result,moved=perimeter_reposition(state,'required',42,0,
        driver=NS(awareness=NS(acquire=acquire)),nav=HouseMesh(),navigate=walk,
        world_position=position,target_xyz=lambda _:Vec3(0,0,0),
        capture=lambda:state,guard=lambda _:None,searches={},log=lambda _:None)
    assert result is state and moved
    assert calls==['guard-aware travel','reacquire']


def test_live_perimeter_prefers_collision_route_and_preserves_guard_clear(monkeypatch):
    from wotlkbuddy.questing import perimeter_search as perimeter
    origin=Vec3(0,-24,0)
    target=Vec3(0,0,0)
    point=Vec3(12,0,0)
    route=(origin,Vec3(12,-24,0),point)
    current=[origin]
    calls=[]
    state=NS(player=NS(target_guid='required',in_combat=False),
             combat_target=NS(entry_id=42,dead=False,fireball_in_range=True))
    other=NS(player=NS(target_guid='guard',in_combat=False),combat_target=None)

    def plan(*args,cancelled):
        assert not cancelled()
        calls.append('collision planner')
        return 'candidate',route
    monkeypatch.setattr(perimeter,'local_collision_route',plan)
    monkeypatch.setattr(perimeter,'static_visibility_hint',lambda *a:True)

    def walk(s,p,*,approach_path,preserve_approach):
        assert preserve_approach and approach_path==route
        calls.append('guard-aware verified route')
        current[0]=p
        return other
    def position(_):
        p=current[0]
        return 1,NS(map_id=0,position=p,x=p.x,y=p.y,z=p.z)
    def acquire(s,guid,entry):
        assert s is other and (guid,entry)==('required',42)
        calls.append('reacquire')
        return state
    result,moved=perimeter_reposition(state,'required',42,0,
        driver=NS(awareness=NS(acquire=acquire)),nav=HouseMesh(),navigate=walk,
        world_position=position,target_xyz=lambda _:target,capture=lambda:state,
        guard=lambda _:None,searches={},log=lambda _:None)
    assert result is state and moved
    assert calls==['collision planner','guard-aware verified route','reacquire']


def test_exhausted_static_search_is_not_repeated_without_movement(monkeypatch):
    from wotlkbuddy.questing import perimeter_search as perimeter
    target=Vec3(0,0,0)
    origin=Vec3(0,-24,0)
    where=NS(map_id=0,position=origin)
    search=PerimeterSearch(target=target)
    calls=[]
    def plan(*args,**kwargs):
        calls.append('static')
        return 'native_rejected',None
    monkeypatch.setattr(perimeter,'local_collision_route',plan)
    monkeypatch.setattr(perimeter.PerimeterSearch,'route',lambda *a,**k:None)
    for _ in range(3):
        assert perimeter.choose_perimeter_route(search,HouseMesh(),where,target,
                    check=lambda:None,log=lambda _:None)==(None,False)
    assert calls==['static']
    where.position=Vec3(0,-21,0)
    perimeter.choose_perimeter_route(search,HouseMesh(),where,target,
                                    check=lambda:None,log=lambda _:None)
    assert calls==['static','static']


class DoorHouse:
    """A house 5 yards from centre each way with one door on the east side (|y|<=1.2)."""
    def nearest_point(self, map_id, point):
        return point

    def find_path(self, map_id, a, b):
        return (a, Vec3(14., 0., 0.), Vec3(5., 0., 0.), b)   # round to the door, then in

    def segment_clear(self, map_id, a, b):
        def inside(p):
            return abs(p.x) < 5 and abs(p.y) < 5
        for i in range(21):
            p = Vec3(a.x+(b.x-a.x)*i/20, a.y+(b.y-a.y)*i/20, 0.)
            q = Vec3(a.x+(b.x-a.x)*(i+1)/20, a.y+(b.y-a.y)*(i+1)/20, 0.) if i < 20 else p
            if inside(p) != inside(q) and not (abs(p.y) <= 1.2 and abs(q.y) <= 1.2 and p.x >= 4):
                return False
        return True


def test_a_target_indoors_is_reached_through_the_door_not_round_the_walls():
    """Live 20261220-040351: he circled Ivar's house at seven yards, wall between."""
    from wotlkbuddy.questing.perimeter_search import doorway_route
    nav = DoorHouse()
    path = doorway_route(nav, 0, Vec3(-3., 20., 0.), Vec3(0., 0., 0.))
    assert path is not None
    stand = path[-1]
    from wotlkbuddy.questing.ranged_pull import short_path_clear
    assert stand.x > 5                                   # outside, looking in through the door
    assert short_path_clear(nav, 0, [stand, Vec3(0., 0., 0.)])
    assert not any(short_path_clear(nav, 0, [p, Vec3(0., 0., 0.)])
                   for p in path[:-1] if p.distance_to(path[0]) >= 3)   # the first such spot


def test_no_walk_in_when_already_clear_or_out_of_range():
    from wotlkbuddy.questing.perimeter_search import doorway_route
    nav = DoorHouse()
    assert doorway_route(nav, 0, Vec3(12., 0., 0.), Vec3(0., 0., 0.)) is None   # already sees it


def test_he_goes_to_where_he_sees_it_before_he_casts(monkeypatch):
    """Live 20270101-191358: two Fireballs into the wall of Tinkerer Sniggles' building before he looked for the door."""
    from wotlkbuddy.questing import sight
    from wotlkbuddy.questing.hunt_attack import TargetReassessment
    from wotlkbuddy.questing.perimeter_search import into_view
    place = [Vec3(0., 30., 0.)]
    monkeypatch.setattr(sight, 'no_shot', lambda m, a, b: a.y > 15.)
    state = NS(player=NS(target_guid='sniggles', in_combat=False))
    settled = []

    def go(reposition, log=lambda _: None):
        return into_view(state, 3471, lambda s: (1, NS(map_id=1, position=place[0])), lambda s: Vec3(0., 0., 0.),
                         settled.append, log, reposition)

    def walk(s, guid, entry, attempt):
        place[0] = Vec3(0., 13., 0.)
        return s, True
    said = []
    with pytest.raises(TargetReassessment, match='judging the fight from here'):
        go(walk, said.append)
    assert said == ['A wall stands between him and the target; walking in to where he can see it']
    assert go(lambda *a: pytest.fail('he sees it')) is state

    def attacked(s, guid, entry, attempt):
        s.player.in_combat = True
        return s, False
    place[0] = Vec3(0., 30., 0.)
    with pytest.raises(TargetReassessment, match='fought'):
        go(attacked)
    assert settled == [state]
    state.player.in_combat = False
    assert go(lambda s, *a: (s, False)) is state            # no way in: cast and see
