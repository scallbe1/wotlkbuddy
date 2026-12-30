"""Run 20261227-013107: the way to Zoram'gar, planning time, cast pace and needless waits."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import route_planner as rp
from wotlkbuddy.navigation.patrol_model import load_threats, Patrol
from wotlkbuddy.navigation.roads import by_road, mostly_road, roads

JENEU, INN, ASTRANAAR = Vec3(3355, 1033, 6), Vec3(2310, -2555, 102), Vec3(2700, -430, 107)


def road_west():
    return next(r for r in roads(1) if r[0].distance_to(INN) < 40 and r[-1].distance_to(JENEU) < 40)


def protector():
    return next(t for t in load_threats()[1] if t.name == 'Wandering Protector' and isinstance(t, Patrol)
                and min(t.clearance(p) for p in road_west()) < t.radius(26))


def straight(nav_map, a, b):
    steps = max(1, int(a.distance_to(b)//8))
    return [Vec3(a.x+(b.x-a.x)*k/steps, a.y+(b.y-a.y)*k/steps, a.z+(b.z-a.z)*k/steps) for k in range(steps+1)]


def test_the_road_goes_round_astranaar():
    road = road_west()
    assert min(p.distance_to(ASTRANAAR) for p in road) > 100
    assert max(a.distance_to(b) for a, b in zip(road, road[1:])) < 40
    assert mostly_road(1, road) and by_road(1, road[50]) and not by_road(1, ASTRANAAR)


def test_an_elite_on_a_long_round_does_not_close_the_road():
    road, elite = tuple(road_west()), protector()
    assert rp.evaluate(road, [elite], 26, (), 0., 0.) is not None
    # Seen on the way a moment ago, he is in it.
    there = min((elite.position_at(t) for t in range(0, int(elite.period), 2)), key=lambda q: min(q.distance_to(p) for p in road))
    met = min(road, key=there.distance_to)
    assert rp.evaluate((met, Vec3(met.x+1, met.y, met.z)), [elite], 26, ((elite.entry, there, 100.),), 100., 0.) is None


def test_the_realm_zones_leave_the_road_open_too():
    from wotlkbuddy.questing.elite_threats import static_zones
    zones = [z for z in static_zones(1, 26, 'Scourge') if z.name == 'Wandering Protector']
    assert all((z.x-p.x)**2+(z.y-p.y)**2 >= z.radius**2 for z in zones for p in road_west())


def test_the_faster_distance_to_a_round_is_the_same():
    elite = protector()
    points = [p for p, _, _ in elite.points]
    for q in road_west()[::40]:
        slow = min(min(((q.x-a.x-(b.x-a.x)*k/50)**2+(q.y-a.y-(b.y-a.y)*k/50)**2)**.5 for k in range(51))
                   for a, b in zip(points, points[1:]+points[:1]))
        assert elite.clearance(q) <= slow+1e-6 and elite.clearance(q) > slow-1.5
        if elite.clearance(q) <= 51:
            assert not elite.out_of_sight(q)


GUARD = (6087, 2637.4, -451.8, 107.0)


@pytest.mark.parametrize('towards,free', [(Vec3(2520, -500, 107), True), (Vec3(2700, -430, 107), False)])
def test_he_may_walk_away_from_guards_he_stands_beside(towards, free):
    assert rp.leaving(straight(1, Vec3(2607.7, -458.1, 106.7), towards), GUARD) is free


def test_one_position_read_per_frame():
    from wotlkbuddy.questing.combat_awareness import per_frame
    clock, reads = [0.], []

    def read(state):
        reads.append(state.sequence)
        return len(reads)
    where = per_frame(read, now=lambda: clock[0])
    frame = lambda n, target='t': NS(sequence=n, player=NS(guid='me', target_guid=target))
    assert [where(frame(1)) for _ in range(5)] == [1]*5
    assert where(frame(2)) == 2 and where(frame(2, 'other')) == 3
    clock[0] = 5.
    assert where(frame(2, 'other')) == 4


@pytest.mark.parametrize('health,potions,waits', [(513, 2, False), (513, 0, True), (200, 2, True)])
def test_bandage_wait_only_without_another_heal(monkeypatch, health, potions, waits):
    from wotlkbuddy.combat.controlled_recovery import waits_for_first_aid
    monkeypatch.setattr('wotlkbuddy.questing.fight_verdict.healing_potions', lambda s: potions)
    state = NS(recently_bandaged=True, player=NS(in_combat=False, health=health, max_health=513))
    assert waits_for_first_aid(state) is waits
    state.recently_bandaged = False
    assert not waits_for_first_aid(state)


def test_a_road_that_first_leads_away_is_progress(monkeypatch):
    """Splintertree to Orgrimmar goes through the Barrens: the first leg gains no ground on the trainer."""
    from wotlkbuddy.questing import service_travel as st
    stops = iter([Vec3(0, 0, 0), Vec3(-400, 0, 0), Vec3(-400, 700, 0), Vec3(1900, 0, 0)])
    here = [next(stops)]
    monkeypatch.setattr(st, '_verified_spawn', lambda *a, **k: Vec3(2000, 0, 0))
    monkeypatch.setattr('wotlkbuddy.questing.hearth_travel.consider_hearth',
                        lambda state, where, dest, **k: (state, where))
    monkeypatch.setattr(st, 'after_town_service', lambda result, **k: result)
    state = NS(player=NS(guid='me', dead=False, in_combat=False), truncated=False, sequence=1)
    monkeypatch.setattr(st, 'guard_defense', lambda *a, **k: None)

    def transit(s, dest, **k):
        here[0] = next(stops)
        return s
    done = st.visit_service_npc(
        npc_name='Pephredo', npc_id=5882, pid=1, capture=lambda: state, driver=NS(), nav=None, spawns=None,
        visit=lambda **k: 'there', destination_hint=None, log=lambda _: None, transit=transit,
        world_position=lambda s: (1, NS(position=here[0], map_id=1)))
    assert done == 'there'


def test_a_way_past_a_long_round_is_open_until_the_elite_is_seen():
    """Live 20261230-190338: Rok'Alim is near the only way up to Darkcloud Pinnacle for half a minute in nineteen."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear, patrol_relevant, remember_patrol, route_patrols
    rokalim = next(t for t in load_threats()[1] if t.name == "Rok'Alim the Pounder")
    up = (Vec3(-5155.7, -1863.2, -46.6), Vec3(-5153., -1849., -48.), Vec3(-5164.5, -1844.8, -54.9))
    assert min(rokalim.clearance(p) for p in up) < rokalim.radius(31)
    driver = NS(player_level=31, player_race='Scourge')
    assert patrol_path_clear(up, route_patrols(driver, 1), level=31)
    here = min((p for p, _, _ in rokalim.points), key=lambda p: p.distance_to(up[1]))
    seen = NS(entry=4499, classification='elite', level=30, health=5000, position=here, guid='0x1')
    assert patrol_relevant(NS(level=31, max_health=688), seen, up[0])           # from up the slope as well
    remember_patrol(driver, '0x1', here, 1, entry=4499)
    assert not patrol_path_clear(up, route_patrols(driver, 1), level=31)


def test_a_patrol_that_is_there_most_of_the_time_still_closes_the_way():
    from wotlkbuddy.questing.elite_threats import static_zones
    short = [t for t in load_threats()[1] if isinstance(t, Patrol) and t.yards < 200 and t.name in
             {z.name for z in static_zones(1, 31, 'Scourge')}]
    assert len(short) > 20
