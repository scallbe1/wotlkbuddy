"""Elite-aware route planning on real realm data (Silverpine, the Son of Arugal)."""
from math import hypot
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.navigation.patrol_model import (
    Patrol, Standing, aggro_radius, entry_from_guid, load_threats)
from wotlkbuddy.navigation.route_planner import plan_route, samples
from wotlkbuddy.questing import planned_route

ROAD = Vec3(987.3, 1483.8, 38.6)          # where Tras stood, live 20261212-213558
SPIDERS = Vec3(1231.6, 1892.0, 13.3)      # Skittering Blood camp past the patrol
NAV = NS(find_path=lambda m, a, b: [a, b])


def son():
    return next(t for t in load_threats()[0] if isinstance(t, Patrol) and t.entry == 2529)


def test_realm_data_has_the_son_of_arugal_loop_and_his_wandering_twins():
    loop = son()
    assert loop.level == 25 and 70 < loop.period < 90 and len(loop.points) == 13
    assert loop.position_at(0) == loop.position_at(loop.period)
    standing = [t for t in load_threats()[0] if isinstance(t, Standing) and t.entry == 2529]
    assert len(standing) == 2 and all(t.wander == 10 for t in standing)
    # AzerothCore aggro: 20 yards, one more per level he is below the elite.
    assert aggro_radius(20, 25, 19) == 26 and aggro_radius(20, 10, 40) == 5
    assert entry_from_guid('0xF130000763000ECE') == 1891


def far_enough(plan, loop, phase, level=19):
    from wotlkbuddy.navigation.patrol_model import MARGIN
    radius = loop.radius(level)-MARGIN   # his real aggro range
    return all(hypot(p.x-q.x, p.y-q.y) >= radius - .01
               for p, t in samples(plan.path)
               for q in (loop.position_at(phase+plan.wait+t),))


@pytest.mark.parametrize('seen_at', [0, 13, 26, 39, 52, 65])
def test_with_a_sighting_the_route_never_comes_inside_his_range(seen_at):
    loop = son()
    seen = loop.position_at(seen_at)
    plan = plan_route(NAV, 0, ROAD, SPIDERS, player_level=19,
                      sightings=[(2529, seen, 100.)], now=100.)
    assert plan is not None and not plan.lookout
    assert plan.path[-1] == SPIDERS
    phases = [p for p in loop.phases_near(seen)]
    assert all(far_enough(plan, loop, phase) for phase in phases)
    assert 'Son of Arugal gets no closer than' in plan.explain()


def test_without_a_sighting_he_never_enters_the_patrols_aggro_range():
    from wotlkbuddy.navigation.patrol_model import MARGIN
    loop = son()
    plan = plan_route(NAV, 0, ROAD, SPIDERS, player_level=19)
    assert plan is not None
    # Untimed: clear of every point of the loop by at least his aggro range.
    assert all(loop.clearance(p) >= loop.radius(19)-MARGIN for p, _ in samples(plan.path))


def test_a_planned_route_replaces_the_fixed_patrol_buffers():
    from time import monotonic
    from wotlkbuddy.questing.elite_avoidance import gate_realm_route
    from wotlkbuddy.questing.elite_evacuation import threat_zones
    loop = son()
    now = [monotonic()]
    driver = NS(realm_patrol_geometry={0: tuple(p for p, _, _ in loop.points)},
                elite_patrol_memory={})
    state = NS(player=NS(level=19, guid='me'))
    captures = iter([state]*5)
    plan = planned_route.plan_patrol_route(
        NAV, NS(map_id=0, position=ROAD), SPIDERS, driver, lambda: next(captures),
        lambda s: None, lambda _: None, now=lambda: now[0], wait=lambda s: None)
    assert plan and isinstance(driver.route_plan, planned_route.ActivePlan)
    # Near the loop (inside the old 50-yard buffer) but on the plan: allowed.
    point = min(plan, key=loop.clearance)
    here = NS(map_id=0, position=point)
    gate_realm_route(driver, state, here, plan[plan.index(point)+1:])
    # A live sighting inside his range of the path ahead still stops him.
    driver.elite_patrol_memory[(0, '0xF1300009E1004A65')] = (point, now[0])
    with pytest.raises(LiveControlError, match='closer than planned'):
        gate_realm_route(driver, state, here, plan[plan.index(point)+1:])
    # Evacuation uses his real range (32 yards), not 90.
    assert [round(r) for _, r in threat_zones(driver, 0)] == [32]


def test_evacuation_uses_the_elites_real_range_not_ninety_yards():
    # Live 20261213-003718: 83 yards from the Son of Arugal he evacuated 100
    # yards and then stood idle for three minutes.
    from time import monotonic
    from wotlkbuddy.questing.elite_evacuation import threat_zones, threatened_at
    driver = NS(player_level=19, elite_patrol_memory={
        (0, '0xF1300009E1004A65'): (Vec3(1227, 1822, 9), monotonic())})
    assert [round(r) for _, r in threat_zones(driver, 0)] == [32]
    assert not threatened_at(driver, Vec3(1171, 1884, 21), 0)       # 83 yards: safe
    assert threatened_at(driver, Vec3(1215, 1845, 12), 0)           # 26 yards: inside


def test_an_old_sighting_still_tells_where_the_patrol_is_now():
    from wotlkbuddy.questing.elite_avoidance import remembered_patrols
    loop = son()
    seen = loop.position_at(0.0)
    guid = '0xF130%06X000001' % loop.entry
    driver = NS(elite_patrol_memory={(0, guid): (seen, 0.0)}, elite_entries={guid: loop.entry},
                player_level=19)
    hour = 3600.0
    zones = remembered_patrols(driver, 0, now=lambda: hour)
    expected = loop.position_at(hour)
    assert zones and min(hypot(z.x-expected.x, z.y-expected.y) for z in zones) <= 12


def test_a_friendly_town_elite_is_not_avoided():
    # Live 20261213-021044: Karos Razok, the Sepulcher bat handler, blocked
    # every route out of the Sepulcher for an Undead mage.
    from wotlkbuddy.navigation.route_planner import threats_on
    sepulcher = [Vec3(549.1, 1601.4, 128.5), Vec3(473.9, 1533.9, 132.0)]
    assert 'Karos Razok' not in {t.name for t in threats_on(0, sepulcher, 19, 'Scourge')}
    assert 'Karos Razok' in {t.name for t in threats_on(0, sepulcher, 19, 'Human')}


def test_short_navmesh_answers_are_joined_into_one_route():
    # Detour stops a long query short; the next query from there goes on.
    start, goal = Vec3(0, 0, 0), Vec3(300, 0, 0)
    def find_path(m, a, b):
        end = Vec3(min(b.x, a.x+100), 0, 0)
        return [a, end]
    from wotlkbuddy.navigation.route_planner import _route
    route = _route(NS(find_path=find_path), 0, [start, goal])
    assert route[0] == start and route[-1] == goal
    stuck = NS(find_path=lambda m, a, b: [a, Vec3(50, 0, 0)])
    assert _route(stuck, 0, [start, goal]) is None


def test_a_pass_narrower_than_the_margin_is_walked_outside_aggro_range():
    # A wandering Son of Arugal by the road: aggro 26 + wander 10 + margin 6.
    from wotlkbuddy.navigation.route_planner import evaluate
    from wotlkbuddy.navigation.patrol_model import MARGIN
    son_road = next(t for t in load_threats()[0] if isinstance(t, Standing) and t.entry == 2529
                    and abs(t.position.x-714) < 30)
    gap = son_road.radius(19)-3          # inside the margin, outside his range
    c = son_road.position
    path = (Vec3(c.x-60, c.y+gap, c.z), Vec3(c.x+60, c.y+gap, c.z))
    assert evaluate(path, [son_road], 19, (), 0.0, 0.0) is None
    assert evaluate(path, [son_road], 19, (), 0.0, 0.0, MARGIN) is not None


def test_a_recording_is_walked_back_and_joined_past_a_dead_end_point():
    # Live 20261213-031527, replayed: home from the spiders the track is
    # walked backwards; its last point (1156,1805) sits on a scrap of mesh
    # that leads nowhere, so the route leaves from the next recorded point.
    from wotlkbuddy.navigation.route_planner import recorded_candidate
    island = Vec3(0, 0, 0)
    points = (Vec3(0, 100, 0), Vec3(0, 50, 0), Vec3(0, 5, 0), island)
    home = Vec3(100, -100, 0)
    def find_path(m, a, b):
        return [a, Vec3(a.x+1, a.y, a.z)] if a == island else [a, b]
    route = recorded_candidate(NS(find_path=find_path), 0, Vec3(0, 120, 0), home, points)
    assert route[-1] == home and island not in route and Vec3(0, 5, 0) in route
