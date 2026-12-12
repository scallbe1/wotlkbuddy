from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import npc_visit, planned_route


def test_npc_trip_takes_the_planned_side_route(monkeypatch):
    start, dest = Vec3(0, 0, 0), Vec3(300, 0, 0)
    direct = (start, Vec3(150, 0, 0), dest)
    side = (start, Vec3(150, 40, 0), dest)
    monkeypatch.setattr(planned_route, 'crowd_route', lambda *a, **k: side)
    world = NS(map_id=0, position=start)
    path = npc_visit.planned_npc_path(direct, world, dest, NS(), NS(), lambda: None, lambda _: None)
    assert max(p.y for p in path) > 30


def test_npc_trip_keeps_its_path_when_the_planner_has_nothing_better(monkeypatch):
    start, dest = Vec3(0, 0, 0), Vec3(300, 0, 0)
    direct = (start, Vec3(150, 0, 0), dest)
    monkeypatch.setattr(planned_route, 'crowd_route', lambda *a, **k: None)
    world = NS(map_id=0, position=start)
    assert npc_visit.planned_npc_path(direct, world, dest, NS(), NS(), lambda: None,
                                      lambda _: None) == direct
