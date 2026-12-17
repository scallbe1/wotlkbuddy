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


def test_the_named_approach_walks_the_corridor_to_its_end(monkeypatch):
    calls = []

    def fake_passage(nav, world, dest, driver, capture, guard, log, *, max_distance):
        calls.append(dest)
        return [world.position, dest]
    monkeypatch.setattr(rc, 'plan_recorded_passage', fake_passage)
    driver = NS(entrance_guard_path=(Vec3(2175, -499, 78), VACHON))
    world = NS(map_id=0, position=Vec3(2175.52, -499.04, 78.2))
    legs = hn.recorded_toward_named(None, world, driver, None, None, lambda _: None, float('inf'))
    assert legs[-1] == calls[0] and calls[0].y < -550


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
