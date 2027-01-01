"""Live 20261227-172153, Between a Rock and a Thistlefur: two deaths in the one knot of a scattered camp."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import fight_verdict, hunt_engagement, loners
from wotlkbuddy.questing.encounter import Enemy, PullPlan
from wotlkbuddy.questing.guard_watch import load_routes
from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase

SPAWNS = Path(__file__).resolve().parents[1]/'datadb'/'CreatureSpawns.db'
SHAMAN, AVENGER, PATHFINDER = 3924, 3925, 3926
HERE = NS(map_id=1, position=Vec3(3407., -349., 135.4))         # where the first death began


@pytest.fixture(scope='module')
def realm():
    if not SPAWNS.is_file():
        pytest.skip('no realm spawns here')
    with CreatureSpawnDatabase(SPAWNS) as db:
        yield db, load_routes(SPAWNS, lambda _: None)


def state(health=523, mana=1705):
    return NS(player=NS(guid='me', level=26, health=health, max_health=523, dead=False, in_combat=False, target_guid=''),
              resources=NS(race_token='Scourge', class_token='MAGE', mana=mana, max_mana=1705), truncated=False,
              potion_inventory=None)


def hunt(realm, *entries):
    driver = NS(guard_routes=realm[1])
    loners.hunt_loners(driver, realm[0], entries, NS(recently_visited={}, failed_navigation={}))
    return driver


def mob(entry, x, y, z, guid=None, level=24):
    return Enemy(guid or f'{entry}@{x}', entry, 'Thistlefur', Vec3(x, y, z), level, 'normal', 600)


KNOT = [mob(AVENGER, 3443., -364., 134.), mob(SHAMAN, 3445., -381., 136.), mob(SHAMAN, 3453., -366., 135.),
        mob(PATHFINDER, 3440., -388., 136.)]


def test_the_knot_is_left_alone_while_others_stand_apart(realm):
    driver, logs = hunt(realm, AVENGER), []
    assert loners.loners_only(driver, state(), HERE, KNOT[:1], KNOT, logs.append) == []
    assert 'stands apart' in logs[0]
    alone = mob(AVENGER, 3411., -355., 135.)
    assert loners.loners_only(driver, state(), HERE, [*KNOT[:1], alone], [*KNOT, alone], logs.append) == [alone]


def test_the_places_he_hunts_at_have_little_company(realm):
    driver = hunt(realm, SHAMAN)
    loners.loners_only(driver, state(), HERE, [], [], print)
    everywhere = [s for s in realm[0].find(SHAMAN, 1, 100) if s.position.distance_to(HERE.position) <= 360]
    first = loners.lone_sites(driver, state(), everywhere, lambda _: None)
    company = driver.loners
    assert 3 <= len(first) < len(everywhere)
    assert all(company.company(state(), 1, s.entry, s.position) <= 1 for s in first)


def test_an_empty_place_is_not_gone_to_again_for_a_while(realm):
    clock = [1000.]
    driver = hunt(realm, AVENGER)
    company = driver.loners
    company.now = lambda: clock[0]
    at = NS(map_id=1, position=Vec3(3411., -350., 135.))
    company.note(at, [])
    assert all(s.position.distance_to(at.position) > 30 for s in company.left(state(), at))
    clock[0] += 301.
    assert any(s.position.distance_to(at.position) < 10 for s in company.left(state(), at))


def test_with_only_the_knot_left_he_hunts_there(realm):
    driver = hunt(realm, AVENGER)
    company = driver.loners
    company.sites = lambda where: [s for s in realm[0].find(AVENGER, 1, 100) if round(s.x) == 3443]
    assert loners.loners_only(driver, state(), HERE, KNOT[:1], KNOT, print) == KNOT[:1]
    assert not loners.one_at_a_time(driver, state(), HERE, AVENGER)


def test_no_pair_while_others_stand_apart(realm, monkeypatch):
    monkeypatch.setattr(fight_verdict, 'limit_now', lambda s, g: 2)
    pair = [mob(SHAMAN, 3445., -381., 136.), mob(PATHFINDER, 3440., -388., 136.)]
    where = NS(map_id=1, position=Vec3(3420., -381., 136.))
    driver = hunt(realm, SHAMAN)
    assert fight_verdict.decide(state(), pair[0], pair, where, driver).kind != 'take'
    driver.loners = None
    assert fight_verdict.decide(state(), pair[0], pair, where, driver).kind == 'take'


def test_he_does_not_step_nearer_while_others_would_come():
    """'2 would come ... waiting for the patrol', and he walked 13 yards nearer to wait."""
    moved = []
    for reason in ('fight check: 2 would come (at most 1): 10639 (patrol, walks past 15y away in 20s); waiting for the '
                   'patrol (1/2) (independent pull window changed; reobserve)',):
        plan = PullPlan(False, tuple(KNOT[1:3]), reason)
        _, again = hunt_engagement.retry_local_pair(state(), plan, KNOT[1].guid, SHAMAN, routes=NS(local_pull_attempts={}),
            driver=NS(), guard=print, reposition=lambda *a, **k: moved.append(a), world_position=lambda s: (1, HERE),
            clear_remaining_aggro=None, capture=None, log=print)
        assert not again and not moved


def test_the_guard_pulled_first_needs_full_bars_too(monkeypatch):
    """Opened on a Shaman with a Pathfinder beside it at 87% health and 63% mana."""
    from wotlkbuddy.questing.isolation import Forecast
    first = Forecast(KNOT[1], (KNOT[3],), ('beside it',))
    monkeypatch.setattr(fight_verdict, 'isolated_choice', lambda *a, **k: first)
    monkeypatch.setattr(fight_verdict, 'limit_now', lambda s, g: 2)
    monkeypatch.setattr(fight_verdict, 'forecast', lambda *a, **k: Forecast(KNOT[0], tuple(KNOT[1:3]), ('a', 'b')))
    said = fight_verdict.decide(state(457, 1069), KNOT[0], KNOT, HERE, NS())
    assert said.kind == 'rest' and '90%' in said.reason
    assert fight_verdict.decide(state(), KNOT[0], KNOT, HERE, NS()).kind == 'clear_first'


def test_the_sister_beside_the_level_40_sentinels_is_left_for_the_twenty_others(realm):
    """Live 20261227-212924: 25 minutes and 511 refusals at that one, none at the rest."""
    sister, here = 4054, NS(map_id=1, position=Vec3(2346., -1678., 134.))
    driver, spawns = hunt(realm, sister), [s for s in realm[0].find(sister, 1, 100)]
    beside = min(spawns, key=lambda s: s.position.distance_to(Vec3(2378., -1686., 149.)))
    loners.loners_only(driver, state(), here, [], [], lambda _: None)
    order = loners.lone_sites(driver, state(), sorted(spawns, key=lambda s: s.position.distance_to(here.position)), lambda _: None)
    assert len(order) >= 15 and beside not in order
    seen = mob(sister, 2378., -1686., 149., level=25)
    assert loners.loners_only(driver, state(), here, [seen], [seen], lambda _: None) == []


def test_a_plan_keeps_as_far_from_the_sentinels_as_the_live_check_wants(realm):
    """Live 20261227-232053: planned past them at 33 yards, stopped at 37, and the same again."""
    from wotlkbuddy.navigation.crowd_model import Crowd
    from wotlkbuddy.questing.planned_route import elite_radius
    crowd = Crowd(1, 27, 'Scourge')
    assert crowd.radius(crowd.templates[8015]) == elite_radius(8015, 1, 27)
    assert crowd.blocked([Vec3(2407., -1672., 144.)])
    driver = hunt(realm, 4054)
    next_door = mob(4054, 2425., -1670., 139., level=25)        # 38 yards from one: no room to fight there
    assert loners.loners_only(driver, state(), NS(map_id=1, position=Vec3(2378., -1665., 142.)), [next_door], [next_door],
                              lambda _: None) == []


def test_the_next_one_is_one_with_a_clear_way_and_not_the_nearest_past_the_sentinels(realm):
    """Live 20261227-234220: 73 yards along the ledge below them, and back, and again."""
    ledge = NS(map_id=1, position=Vec3(2378., -1665., 142.))

    class Nav:
        asked = 0

        def find_path(self, map_id, a, b):
            Nav.asked += 1
            by = [Vec3(2407., -1672., 146.)] if b.y > -1690 and b.x < 2500 else [Vec3(2380., -1560., 126.), Vec3(2520., -1560., 140.)]
            return [a, *by, b]
    driver, logs = NS(guard_routes=realm[1]), []
    loners.hunt_loners(driver, realm[0], (4054,), NS(recently_visited={}, failed_navigation={}), Nav())
    seen = mob(4054, 2445., -1670., 135., level=25)
    assert loners.loners_only(driver, state(), ledge, [seen], [seen], logs.append) == [] and 'safe way' in logs[0]
    spawns = sorted(realm[0].find(4054, 1, 100), key=lambda s: s.position.distance_to(ledge.position))
    order, asked = loners.lone_sites(driver, state(), spawns, logs.append), Nav.asked
    assert order and all(not (s.y > -1690 and s.x < 2500) for s in order)
    loners.lone_sites(driver, state(), spawns, logs.append)
    assert Nav.asked == asked       # looked up once from one place


def test_a_harpy_up_on_a_ledge_is_not_sixteen_yards_away(realm):
    """Live 20261231-174856, Drygulch Ravine: 15 minutes below one that no way leads up to, eight others in
    the ravine beside him, and 25 seconds of looking for a lift or a jump up to a ledge every few steps."""
    witch, below = 3118, NS(map_id=1, position=Vec3(1087.2, -4720.3, 15.8))

    class Nav:
        def find_path(self, map_id, a, b):
            raise AssertionError('no lifts and ledges for a place round the corner')

        def plain_path(self, map_id, a, b):
            return [a, Vec3(b.x, b.y, min(b.z, 28.))]       # the ravine's floor
    driver, logs = NS(guard_routes=realm[1]), []
    loners.hunt_loners(driver, realm[0], (witch,), NS(recently_visited={}, failed_navigation={}), Nav())
    up, down = mob(witch, 1100.9, -4713.3, 31.5+4, level=11), mob(witch, 1104., -4698., 17., level=11)
    him = state()
    him.player.level = 14
    assert loners.loners_only(driver, him, below, [up, down], [up, down], logs.append) == [down]
    places = loners.lone_sites(driver, him, realm[0].find(witch, 1, 60), logs.append)
    assert places and all(s.z < 34. for s in places)
    # None that can be walked up to: he takes what he can shoot at.
    driver.loners.clear_sites = lambda *_: {}
    assert loners.loners_only(driver, him, below, [up], [up], logs.append) == [up]


def test_those_outside_before_those_in_the_mine(realm, monkeypatch):
    """Live 20270101-202856, Miner's Fortune: killed by three in a house, with 19 of them standing outside."""
    from wotlkbuddy.questing import sight
    ENFORCER, OVERSEER = 3283, 3286
    me = state()
    me.player.level = 19
    at = NS(map_id=1, position=Vec3(1343., -3560., 93.))
    monkeypatch.setattr(sight, 'roofed', lambda map_id, p: p.y > -3545)
    driver = hunt(realm, ENFORCER, OVERSEER)
    loners.loners_only(driver, me, at, [], [], print)
    everywhere = [s for e in (ENFORCER, OVERSEER) for s in realm[0].find(e, 1, 100)]
    assert all(s.y <= -3545 for s in loners.lone_sites(driver, me, everywhere, lambda _: None))
    for s in everywhere:                            # nobody is left outside: now into the mine
        if s.y <= -3545:
            driver.loners.empty[loners._key(s)] = driver.loners.now()
    assert all(s.y > -3545 for s in loners.lone_sites(driver, me, everywhere, lambda _: None))
    monkeypatch.setattr(sight, 'roofed', lambda map_id, p: True)
    assert driver.loners.indoors(1, at.position) == 0                   # all of them are inside: as ever
