from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import hunt_navigation as hn
from wotlkbuddy.questing import recorded_corridors as rc

VACHON = Vec3(2146.47, -528.42, 81.78)


def test_the_tower_circuit_serves_captain_vachon_from_its_south_end():
    name, end = rc.corridor_end_near(0, VACHON)
    assert 'tower circuit' in name
    assert end.y < -550  # south of the tower, past the back-of-tower group
    passage = rc.nearby_passage(dict(rc.recorded_corridors(0))[name], Vec3(2175.52, -499.04, 78.2), end)
    assert len(passage) > 60 and max(p.x for p in passage) > 2190  # all the way round the east side


class LineNav:
    def find_path(self, map_id, a, b):
        return [a, b]


def test_the_named_approach_walks_the_corridor_to_its_end():
    driver = NS(entrance_guard_path=(Vec3(2175, -499, 78), VACHON))
    world = NS(map_id=0, position=Vec3(2175.52, -499.04, 78.2))
    legs = hn.recorded_toward_named(LineNav(), world, driver, None, None, lambda _: None, float('inf'))
    _, end = rc.corridor_end_near(0, VACHON)
    assert legs[-1] == end and driver.hunt_recorded_corridor is True
    assert max(p.x for p in legs) > 2190  # round the east side, not across the back


def test_from_the_north_he_joins_the_corridor_at_its_start_not_its_far_end():
    # Live 20261217-220439: matched against the camp centre, the far (south)
    # end was taken as the start and walked to in a straight line.
    driver = NS(entrance_guard_path=(), named_objective=(1664, NS(find=lambda e, m, limit: (NS(position=VACHON),))))
    north = Vec3(2172.4, -421.96, 71.4)
    name, track = rc.track_toward(0, north, VACHON, hn.NAMED_CORRIDOR_REACH)
    points = dict(rc.recorded_corridors(0))[name]
    assert track[0] == points[0] and track[-1].distance_to(VACHON) < 30
    legs = hn.recorded_toward_named(LineNav(), NS(map_id=0, position=north), driver,
                                    None, None, lambda _: None, float('inf'))
    assert legs[0] == north and max(p.x for p in legs) > 2190


def test_a_kill_objective_with_one_spawn_is_named_and_many_are_not():
    from wotlkbuddy.questing.combat import remember_named_objective
    one = NS(find=lambda entry, map_id, limit: (NS(position=VACHON),))
    many = NS(find=lambda entry, map_id, limit: (NS(position=VACHON), NS(position=VACHON)))
    driver = NS(entrance_guard_path=())
    remember_named_objective(driver, one, (1664,))
    assert hn.named_target(driver, 0) == VACHON
    remember_named_objective(driver, many, (1537,))
    assert hn.named_target(driver, 0) is None
    remember_named_objective(driver, one, (1537, 1538))
    assert hn.named_target(driver, 0) is None


def test_at_the_corridor_end_he_carries_on_by_mesh():
    _, end = rc.corridor_end_near(0, VACHON)
    driver = NS(entrance_guard_path=(end, VACHON))
    world = NS(map_id=0, position=end)
    assert hn.recorded_toward_named(None, world, driver, None, None, lambda _: None, float('inf')) is None


def test_past_the_corridor_end_toward_the_creature_he_is_not_sent_back():
    _, end = rc.corridor_end_near(0, VACHON)
    driver = NS(entrance_guard_path=(end, VACHON))
    closer = Vec3(2147.0, -540.0, 81.0)
    world = NS(map_id=0, position=closer)
    assert hn.recorded_toward_named(None, world, driver, None, None, lambda _: None, float('inf')) is None


def test_two_friars_twenty_yards_apart_are_two_pulls_and_a_pair_is_not():
    from wotlkbuddy.questing.threat_scan import guards_stand_apart
    a = NS(guid='a', position=Vec3(2143.3, -554.6, 81.6))
    b = NS(guid='b', position=Vec3(2165.2, -556.7, 79.3))
    assert guards_stand_apart([a, b], [a, b])
    c = NS(guid='c', position=Vec3(2149.3, -513.4, 81.8))
    d = NS(guid='d', position=Vec3(2149.5, -508.7, 81.8))
    assert not guards_stand_apart([c], [c, d])
