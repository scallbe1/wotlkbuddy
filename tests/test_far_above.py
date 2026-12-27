"""Creatures four or more levels above him: out of their sight, never a pull. Sharptalon, 20261227-061327."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_position import NearbyCreature
from wotlkbuddy.navigation.route_planner import plan_route
from wotlkbuddy.questing import encounter_loot, patrol_hold, safe_rest
from wotlkbuddy.questing.elite_avoidance import (far_above, observe_dangerous_patrols, patrol_path_clear,
                                                 patrol_relevant, reject_selected_threat, remember_patrol,
                                                 remembered_patrols)
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.planned_route import elite_radius, in_the_open

import pytest

SHARPTALON, GUID = 12676, '0xF130003184003F7F'
HERE = Vec3(1973.6, -2462.9, 88.6)
ROUND = [Vec3(1958.96, -2612.58, 85.9), Vec3(1947.47, -2517.63, 78.5), Vec3(1959.17, -2512.63, 81.),
         Vec3(1971.44, -2440.1, 89.3), Vec3(1974.74, -2433.47, 89.2)]
HIM = NS(level=26, health=543, max_health=543, in_combat=False, dead=False, guid='p')


def bird(p=Vec3(1955., -2505., 84.), level=31):
    return Enemy(GUID, SHARPTALON, 'Sharptalon', p, level, 'normal', 1308)


def test_four_levels_above_is_the_line():
    assert [far_above(HIM, bird(level=n)) for n in (28, 29, 30, 31, -1, None)] == [False, False, True, True, True, False]
    assert patrol_relevant(HIM, bird(), HERE) and not patrol_relevant(HIM, bird(level=29), HERE)
    assert elite_radius(SHARPTALON, 1, 26) == 18+5+6       # what the realm says, not a guess


def test_he_does_not_stand_in_its_way_to_pull_it():
    log, went = [], []
    legs = {(1, SHARPTALON): tuple(zip(ROUND, ROUND[1:]))}
    driver = NS(guard_routes=legs, stationary_guards=set(), camp_sightings={}, player_level=26,
                withdraw_before_rest=lambda s: went.append(s) or s)
    a, b = ROUND[2], ROUND[3]
    path = iter(Vec3(a.x+(b.x-a.x)*f, a.y+(b.y-a.y)*f, a.z+(b.z-a.z)*f) for f in (.05, .1, .15, .2, .25, .3, .35))
    driver.awareness = NS(survey=lambda s, w, probe=False: (s, (bird(next(path)),), ()))
    clock = iter(range(0, 1000))
    state = NS(player=HIM)
    patrol_hold.hold_for_patrol(state, driver=driver, player_position=NS(position=HERE, map_id=1, z=88.6),
                                path_ahead=[Vec3(1974., -2475., 87.6)], fresh=lambda s, d=.5: s, log=log.append,
                                now=lambda: next(clock)/2)
    assert went and not any('pull' in line for line in log) and 'keeping out of its sight' in log[0]


def test_before_a_meal_he_goes_out_of_its_sight(monkeypatch):
    walked, log = [], []
    monkeypatch.setattr('wotlkbuddy.live.world_travel.follow_world_path',
                        lambda path, **k: walked.append((path, driver.hunt_travel_kind)) or NS(stopped_reason='complete'))
    monkeypatch.setattr('wotlkbuddy.live.world_position.passive_creature', lambda m, race_token='': False)
    monkeypatch.setattr('wotlkbuddy.questing.capture_session.smooth_walk', lambda **k: {})
    seen = NearbyCreature(GUID, SHARPTALON, Vec3(1965., -2491., 87.), 1308, 14, 31)
    driver = NS(rest_threats=lambda s, c, r: (seen,), player_level=26, guard_routes={})
    nav = NS(nearest_point=lambda m, p: p, find_path=lambda m, a, b: [a, b])
    state, where = NS(player=HIM, resources=NS(race_token='Scourge')), NS(map_id=1, position=HERE)
    safe_rest.withdraw_to_rest(state, location=lambda: (state, where), driver=driver, nav=nav, log=log.append)
    path, kind = walked[0]
    assert kind == 'elite_evacuation' and path[-1].distance_to(seen.position) > 39 and driver.hunt_travel_kind is None
    # Being selected does not stop the walk away; walking at it still is refused.
    state.combat_target, state.player = NS(entry_id=SHARPTALON, level=31, health=1308), NS(**vars(HIM), target_guid=GUID)
    driver.hunt_travel_kind = 'elite_evacuation'
    reject_selected_threat(state, driver, lambda s: seen.position, HERE, path[1:], log.append, map_id=1)
    with pytest.raises(Exception, match='stronger selected enemy'):
        reject_selected_threat(state, driver, lambda s: seen.position, HERE, [seen.position], log.append, map_id=1)


def test_no_body_is_worth_walking_into_its_sight(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.live.world_position.passive_creature', lambda m, race_token='': m.faction == 35)
    state = NS(player=HIM, resources=NS(race_token='Scourge'))
    near = lambda faction, y: lambda s, p, r: (NearbyCreature(GUID, SHARPTALON, Vec3(HERE.x, HERE.y+y, 88.), 1308, faction, 31),)
    assert encounter_loot.beside_a_strong_one(state, HERE, near(14, 20.))
    assert not encounter_loot.beside_a_strong_one(state, HERE, near(14, 40.))
    assert not encounter_loot.beside_a_strong_one(state, HERE, near(35, 5.))        # a guard of his own town


def test_it_is_in_the_way_only_while_it_is_there(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.live.world_position.passive_creature', lambda m, race_token='': False)
    driver, state = NS(player_level=26), NS(player=HIM, resources=NS(race_token='Scourge'))
    assert observe_dangerous_patrols(driver, state, NS(position=HERE, map_id=1), (bird(),))
    from time import monotonic
    way = (HERE, Vec3(1960., -2500., 85.))
    assert not patrol_path_clear(way, remembered_patrols(driver, 1))
    later = lambda: monotonic()+30.
    assert patrol_path_clear(way, remembered_patrols(driver, 1, now=later)) and not in_the_open(driver, 1, now=later)


def test_the_planner_goes_round_where_it_walks_now():
    class Open:
        nearest_point = staticmethod(lambda m, p: p)
        find_path = staticmethod(lambda m, a, b: [a, b])
    driver, a, b = NS(player_level=26), Vec3(5000., 5000., 0.), Vec3(5120., 5000., 0.)
    middle = Vec3(5060., 5000., 0.)
    remember_patrol(driver, GUID, middle, 1, entry=SHARPTALON)
    plan = plan_route(Open(), 1, a, b, player_level=26, passing=in_the_open(driver, 1))
    from wotlkbuddy.navigation.route_planner import samples
    assert min(p.distance_to(middle) for p, _ in samples(plan.path)) >= 23
    assert plan_route(Open(), 1, a, b, player_level=26).via == 'direct'
