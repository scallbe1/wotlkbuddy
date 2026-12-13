"""Live: the Skittering Blood camp was planned 34y from the Son of Arugal's
patrol loop, so every route into it was refused."""
from types import SimpleNamespace as NS
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_search import outside_patrols

LOOP = [Vec3(x, y, 10) for x, y in ((1242.8, 1844.2), (1219.9, 1855.7), (1228.7, 1865.9), (1209.5, 1789.2))]


def site(x, y):
    return NS(position=Vec3(x, y, 12))


def test_sites_inside_the_patrol_are_dropped():
    # Each elite by its own range (bare points: an unknown elite, 28 yards at 20).
    inside, near, far = site(1205.0, 1868.0), site(1221.1, 1887.7), site(1300.4, 1957.1)
    logs = []
    assert outside_patrols([inside, near, far], LOOP, logs.append) == [far]
    assert '2 of 3 sites' in logs[0]


def test_all_sites_inside_are_kept_so_the_refusal_still_explains_itself():
    inside = site(1191.7, 1875.2)
    assert outside_patrols([inside], LOOP) == [inside]
    assert outside_patrols([inside], ()) == [inside]
