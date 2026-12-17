from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.structured_approach import mesh_approaches, plan_approach


class TowerMesh:
    def find_path(self, map_id, start, end):
        # Entrance is on the far side of the tower's south-facing wall.
        if start.x==50:
            return (start,end)
        return (start,Vec3(0,35,0),Vec3(50,35,0),end)

    def segment_clear(self,map_id,start,end):
        return (start.distance_to(end)<=2.6 and start.x==50 and end.x==50)


def test_firing_stage_follows_entrance_instead_of_wall():
    world=NS(map_id=0,position=Vec3(0,0,0))
    goal=NS(entry=1662,position=Vec3(50,0,0))
    options=mesh_approaches(TowerMesh(),world,goal.position,
        hazards=[goal.position],visited=[],guard=lambda:None)
    assert options
    # The updated fixture has an unobstructed doorway line at x=50.
    # Its walkable firing corridor includes y=20, unlike the old
    # mock that arbitrarily rejected any ray starting below y=25.
    assert all(p.x==50 and p.y>0 for _,p in options)
    from wotlkbuddy.questing.ranged_pull import firing_geometry_hint
    assert not firing_geometry_hint(TowerMesh(),0,Vec3(25,0,0),goal.position)
    assert all(p.distance_to(goal.position)>=19 for _,p in options)


def test_partial_mesh_is_not_an_entrance():
    class Partial(TowerMesh):
        def find_path(self,map_id,start,end):
            return (start,Vec3(5,0,0))
    world=NS(map_id=0,position=Vec3(0,0,0))
    assert not mesh_approaches(Partial(),world,Vec3(50,0,0),
        hazards=[],visited=[],guard=lambda:None)


def test_linked_objective_prefers_isolated_guard():
    class OpenMesh:
        def find_path(self,map_id,start,end):
            return (start,end)
        def segment_clear(self,map_id,start,end):
            return start.distance_to(end)<=2.6
    world=NS(map_id=0,position=Vec3(0,0,0))
    boss=NS(entry=1662,guid='boss',position=Vec3(75,0,0))
    escort=NS(entry=1537,guid='escort',position=Vec3(80,0,0))
    guard=NS(entry=1536,guid='guard',position=Vec3(40,0,0))
    route=plan_approach(OpenMesh(),world,boss,[boss,escort,guard],[],
        visited=[],guard=lambda:None)
    assert route and route.guard and route.guid=='guard'
    assert route.point.distance_to(guard.position)>=19


def test_blocked_firing_geometry_allows_safe_entrance_prefix():
    class Blocked(TowerMesh):
        def segment_clear(self,*args):
            return False
    world=NS(map_id=0,position=Vec3(0,0,0))
    goal=NS(entry=1662,position=Vec3(50,0,0))
    route=plan_approach(Blocked(),world,goal,[],[],
        visited=[],guard=lambda:None)
    assert route and route.point.y>0
    assert route.point.distance_to(goal.position)>=20


def test_geometry_hint_uses_only_short_native_rays():
    from wotlkbuddy.questing.ranged_pull import firing_geometry_hint
    calls=[]
    class NativeContract:
        def find_path(self,map_id,start,end):
            return (start,end)
        def segment_clear(self,map_id,start,end):
            calls.append((start,end))
            return start.distance_to(end)<=2.6
    start,end=Vec3(0,0,0),Vec3(30,0,0)
    assert firing_geometry_hint(NativeContract(),0,start,end)
    assert len(calls)==12
    assert calls[0][0]==start and calls[-1][1]==end


def test_geometry_hint_rejects_bend_and_obstructed_segment():
    from wotlkbuddy.questing.ranged_pull import firing_geometry_hint
    start,end=Vec3(0,0,0),Vec3(30,0,0)
    class Bend:
        def find_path(self,map_id,start,end):
            return (start,Vec3(15,12,0),end)
        def segment_clear(self,*args):
            raise AssertionError('must reject a bent approach before raycasts')
    class Blocked:
        def find_path(self,map_id,start,end):
            return (start,end)
        def segment_clear(self,map_id,a,b):
            return not (a.x<15<=b.x)
    assert not firing_geometry_hint(Bend(),0,start,end)
    assert not firing_geometry_hint(Blocked(),0,start,end)


def test_blocked_caster_cannot_be_treated_as_clear_travel_corridor(monkeypatch):
    from wotlkbuddy.questing.threat_scan import blocked_caster_hazards
    from wotlkbuddy.combat import mob_roles
    monkeypatch.setattr(mob_roles,'is_caster',lambda entry:entry==10)
    monkeypatch.setattr(mob_roles,'detection_yards',lambda entry:18.)
    origin=Vec3(0,0,0)
    caster=NS(entry=10,guid='healer',position=Vec3(0,24,0))
    blocked=[(24.,'healer')]
    assert blocked_caster_hazards([caster],blocked,origin,[Vec3(0,8,0)])==[caster.position]
    assert not blocked_caster_hazards([caster],blocked,origin,[Vec3(0,-8,0)])
    assert not blocked_caster_hazards([caster],blocked,origin,[Vec3(8,0,0)])
    assert not blocked_caster_hazards([caster],[],origin,[Vec3(0,8,0)])
    caster.entry=11
    assert not blocked_caster_hazards([caster],blocked,origin,[Vec3(0,8,0)])


def test_caster_pair_requires_common_firing_range_and_retreat_runway(monkeypatch):
    from wotlkbuddy.questing.structured_approach import linked_firing_stages
    from wotlkbuddy.combat import mob_roles
    monkeypatch.setattr(mob_roles,'is_caster',lambda entry:entry==20)
    class Open:
        def find_path(self,map_id,start,end):
            return (start,end)
        def segment_clear(self,map_id,start,end):
            return start.distance_to(end)<=2.6
    world=NS(map_id=0,position=Vec3(0,0,0))
    primary=Vec3(60,0,0)
    healer=NS(entry=20,position=Vec3(64,0,0))
    far=Vec3(30,0,0)
    stage=Vec3(38,0,0)
    options=[(30.,far),(38.,stage)]
    assert linked_firing_stages(Open(),world,primary,(healer,),options,
        [primary,healer.position],lambda:None)==[(38.,stage)]
    class WallBehind(Open):
        def segment_clear(self,map_id,start,end):
            return end.x>=start.x and super().segment_clear(map_id,start,end)
    assert not linked_firing_stages(WallBehind(),world,primary,(healer,),options,
        [primary,healer.position],lambda:None)
    assert not linked_firing_stages(Open(),world,primary,(healer,),options,
        [primary,healer.position,Vec3(20,0,0)],lambda:None)


def test_identical_template_spawns_are_still_distinct_linked_enemies():
    from wotlkbuddy.questing.structured_approach import linked_neighbors
    primary=NS(entry=20,guid='first',position=Vec3(60,0,0))
    escort=NS(entry=20,guid='second',position=Vec3(62,0,0))
    assert linked_neighbors(primary,primary.position,[primary,escort])==(escort,)


class HouseMesh:
    """The objective is inside: the ground mesh reaches the door but not her."""

    def find_path(self, map_id, start, end):
        if end.x >= 70:
            return (start, Vec3(55, 0, 0))
        return (start, end)

    def segment_clear(self, map_id, start, end):
        return start.distance_to(end) <= 2.6


def _outside_objective(enemies, player):
    world = NS(map_id=0, position=Vec3(0, 0, 0))
    goal = NS(entry=1655, guid='nissa', position=Vec3(80, 0, 0))
    return plan_approach(HouseMesh(), world, goal, enemies, [],
                         visited=[], guard=lambda: None, player=player)


def test_guards_outside_the_door_are_cleared_when_they_are_beatable():
    """Live Arlan 20261217-025505 at Nissa Agamand: the objective stood inside
    a house with patrols outside that this mage could kill easily, and 94
    routes were rejected for hostile clearance. Each guard was vetoed by the
    other guard standing thirteen yards away."""
    player = NS(level=10, health=177, max_health=177)
    near = NS(entry=1525, guid='near', position=Vec3(40, 0, 0),
              level=10, classification='normal', health=110, max_health=110)
    far = NS(entry=1525, guid='far', position=Vec3(45, 6, 0),
             level=10, classification='normal', health=110, max_health=110)
    route = _outside_objective([near, far], player)
    assert route is not None and route.guard
    assert route.guid == 'near'


def test_an_unbeatable_companion_still_keeps_the_door_guard():
    player = NS(level=10, health=177, max_health=177)
    ordinary = NS(entry=1525, guid='near', position=Vec3(40, 0, 0),
                  level=10, classification='normal', health=110, max_health=110)
    elite = NS(entry=1536, guid='elite', position=Vec3(45, 6, 0),
               level=13, classification='elite', health=900, max_health=900)
    assert _outside_objective([ordinary, elite], player) is None
