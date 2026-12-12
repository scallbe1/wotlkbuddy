"""The retry planner uses the operator's recorded track before its own detours."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import elite_avoidance, hunt_retry

# The Son of Arugal's loop north of the Silverpine track (CreaturePatrols, guid 2529).
LOOP = [Vec3(1242.8, 1844.2, 9.4), Vec3(1244.0, 1816.5, 11.0), Vec3(1219.9, 1786.6, 14.5),
        Vec3(1209.5, 1789.2, 16.9), Vec3(1212.1, 1817.1, 14.0), Vec3(1214.5, 1839.8, 13.7)]


def test_retry_heads_for_the_recorded_track_from_where_tras_stood(monkeypatch):
    monkeypatch.setattr(elite_avoidance, 'route_patrols', lambda driver, map_id: LOOP)
    world = NS(map_id=0, position=Vec3(987.3, 1483.8, 38.6))
    spiders = Vec3(1231.6, 1892.0, 13.3)
    nav = NS(find_path=lambda m, a, b: [a, Vec3((a.x+b.x)/2, (a.y+b.y)/2, (a.z+b.z)/2), b])
    logs = []
    legs = hunt_retry.recorded_corridor_legs(nav, world, spiders, NS(), None, None, logs.append)
    assert legs and legs[0] == world.position
    entry = legs[-1]
    assert abs(entry.x-1156) < 15 and abs(entry.y-1805) < 15     # start of the recorded track
    assert any('recorded corridor' in line for line in logs)
