"""Skirting crowds: side routes win when they save time counting fights."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.crowd_model import Crowd, Template
from wotlkbuddy.navigation.route_planner import plan_route

NAV = NS(find_path=lambda m, a, b: [a, b], nearest_point=lambda m, p: p)
A, B = Vec3(5000, 5000, 0), Vec3(5300, 5000, 0)      # empty test ground, no elites


def crowd_in_middle(count, *, level=15):
    crowd = Crowd(999, 19, 'Scourge', hostile=lambda t: True)
    crowd.map_id = 999
    crowd.templates = {1: Template(1, level, level, 14, 0, 20.)}
    spots = [(1, 5150.0+6*k, 5000.0+(k % 3-1)*5, 0.0) for k in range(count)]
    crowd.grid = {}
    for spot in spots:
        crowd.grid.setdefault((999, int(spot[1]//64), int(spot[2]//64)), []).append(spot)
    return crowd


def test_crowded_middle_is_skirted_along_a_side():
    plan = plan_route(NAV, 999, A, B, player_level=19, crowd=crowd_in_middle(6))
    assert plan.via.endswith('side') and plan.fights == 0
    assert 'no fights expected' in plan.explain()


def test_a_short_step_aside_beats_one_fight_but_not_a_long_detour():
    plan = plan_route(NAV, 999, A, B, player_level=19, crowd=crowd_in_middle(1))
    assert plan.via.endswith('side') and plan.seconds-300/7 < 2      # ~10 yards extra
    # Make every side route long: a fight is cheaper than 100+ extra yards.
    from wotlkbuddy.navigation import route_planner
    saved = route_planner.SIDE_OFFSETS
    route_planner.SIDE_OFFSETS = (160.0,)
    try:
        plan = plan_route(NAV, 999, A, B, player_level=19, crowd=crowd_in_middle(1))
    finally:
        route_planner.SIDE_OFFSETS = saved
    assert plan.via == 'direct' and plan.fights == 1


def test_gray_mobs_still_notice_him_up_close():
    # Live 20261213-003718: level 11-12 bears, worgs and Moonrage attacked him.
    crowd = crowd_in_middle(6, level=11)
    assert crowd.radius(crowd.templates[1]) == 12          # 20 - (19 - 11)
    plan = plan_route(NAV, 999, A, B, player_level=19, crowd=crowd)
    assert plan.via.endswith('side') and plan.fights == 0


def test_real_silverpine_data_loads_with_hostility_from_the_realm_catalog():
    crowd = Crowd(0, 19, 'Scourge')
    apprentice = crowd.templates[1867]                # Dalaran Apprentice
    assert crowd.radius(apprentice) is not None
    assert crowd.radius(crowd.templates[2529]) is None   # gold elite: the patrol planner's job
