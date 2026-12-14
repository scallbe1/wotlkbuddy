from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.resurrection_site import reclaim_site_rank


def test_a_site_on_the_corpse_floor_beats_one_a_floor_below():
    corpse = Vec3(1413.8, 361.2, -66.0)
    origin = Vec3(1449.1, 339.1, -60.9)
    same_floor = Vec3(1447.0, 345.0, -62.0)
    lower = Vec3(1429.9, 387.0, -84.9)
    ranked = sorted([lower, same_floor], key=lambda p: reclaim_site_rank(p, origin, corpse, ()))
    assert ranked[0] == same_floor
