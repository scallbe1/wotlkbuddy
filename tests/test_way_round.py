"""Live 20261222-174555: the climb to the Dusty Shelf, and 65 minutes outside it.

He aimed at a Rot Hide the lip of the landing hid, gave the trip up when a
target went round a corner, and stood 96 yards from the gate for 69 trips
without once walking round the two mobs in front of him.
"""
from time import monotonic
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.navigation import long_route as search
from wotlkbuddy.navigation.crowd_model import Crowd
from wotlkbuddy.questing import defense, planned_route, sight, stuck_exit, threat_scan
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.isolation import isolated_choice
from wotlkbuddy.questing.patrol_hold import CLOSED_SECONDS, note_closed

ME = Vec3(1014., 707., 70.8)
PLAYER = NS(level=20, health=367, max_health=367, in_combat=False, dead=False, guid='me', target_guid='')


def rot_hide(guid='up', at=Vec3(1016.9, 713.4, 74.1)):
    return Enemy(guid, 1943, 'Raging Rot Hide', at, 19, 'normal', 449)


@pytest.fixture
def lip(monkeypatch):
    """The edge of the landing: only a line three yards up clears it."""
    def clear(map_id, a, b):
        return a.z >= ME.z + 2.5
    sight._sight.cache_clear(); sight._shot.cache_clear()
    monkeypatch.setattr(sight, 'wall_atlas', lambda: NS(clear=clear))
    yield
    sight._sight.cache_clear(); sight._shot.cache_clear()


def test_a_mob_behind_the_lip_may_notice_him_but_is_no_target(lip):
    mob = rot_hide()
    assert not sight.walled(0, ME, mob.position)
    assert sight.no_shot(0, ME, mob.position)
    drv = NS(guard_routes={}, stationary_guards=set())
    assert isolated_choice([mob], ME, player=PLAYER, driver=drv, map_id=0) is None
    higher = Vec3(1013.7, 711., 73.4)
    assert not sight.no_shot(0, higher, mob.position)
    assert isolated_choice([mob], higher, player=PLAYER, driver=drv, map_id=0).chosen is mob


def test_unknown_ground_never_forbids_a_shot(monkeypatch):
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    assert not sight.no_shot(0, ME, rot_hide().position)


def fight(error):
    target = NS(entry_id=1943, dead=False, health=449, attackable=True)
    return NS(player=NS(guid='me', target_guid='far'), combat_target=target, ui_error=error)


def test_casts_out_of_sight_do_not_end_the_fight():
    misses, logs = 0, []
    pending = ('far', 1943, 449, 'Fireball')
    for n in range(1, 5):
        misses = defense.settle_previous_cast(fight((n, 0, 'Target not in line of sight')), pending, misses,
                                              log=logs.append)
    assert misses == 0 and all('not counted as a miss' in line for line in logs)


def test_a_missed_selection_is_tried_again_from_somewhere_else():
    aw = NS(missed={})
    threat_scan.forget_miss(aw, 'up', ME)
    aw.missed['up'] = 5.
    threat_scan.forget_miss(aw, 'up', ME)
    assert 'up' in aw.missed
    threat_scan.forget_miss(aw, 'up', Vec3(1013.7, 711.5, 73.1))
    assert 'up' not in aw.missed


def test_he_faces_the_chosen_enemy_first(monkeypatch):
    turned = []
    monkeypatch.setattr('wotlkbuddy.live.face_point.face_point',
                        lambda point, **kw: turned.append(point) or 'faced')
    mob, north = rot_hide(), 1.2
    drv = NS(keyboard=object(), combat_position=lambda s: NS(position=ME, facing_rad=drv.facing))
    drv.facing = north
    assert threat_scan.face_pick('s', 'up', [mob], drv, None, None) == 's' and not turned
    drv.facing = north + 3.
    assert threat_scan.face_pick('s', 'up', [mob], drv, None, None) == 'faced'
    assert turned == [mob.position]


def test_a_refused_camp_is_remembered_for_a_while():
    drv = NS(closed_camps=[])
    note_closed(drv, 0, [rot_hide()], now=lambda: 100.)
    assert drv.closed_camps == [(100., 0, rot_hide().position)]
    note_closed(drv, 0, [], now=lambda: 101. + CLOSED_SECONDS)
    assert drv.closed_camps == []


def crowd_with(spawn, level=18):
    crowd = Crowd(0, 20, 'Scourge', hostile=lambda t: True)
    crowd.grid = {(0, int(spawn[1]//32), int(spawn[2]//32)): [spawn]}
    return crowd


def test_a_camp_that_refused_him_is_unwinnable_whatever_the_numbers_say():
    spawn = (1940, 1018., 734., 59.)
    crowd = crowd_with(spawn)
    assert not crowd.refused(spawn)
    crowd.closed = (Vec3(1021., 730., 59.),)
    assert crowd.refused(spawn) and crowd.unwinnable(spawn)
    assert not crowd.refused((1940, 1018., 734., 85.))


class FakeCrowd:
    """One Bruiser on the straight line at x=50."""
    BRUISER = (1944, 50., 0., 0.)

    def __init__(self, *a):
        self.closed = ()

    def blocked(self, points):
        return [self.BRUISER] if any(abs(p.x-50) < 15 and abs(p.y) < 20 for p in points) else []

    def refused(self, spawn):
        return bool(self.closed)

    def cost(self, points):
        return float('inf') if self.blocked(points) else 0.


def route(driver, here=Vec3(0., 0., 0.), goal=Vec3(100., 0., 0.), **kw):
    asked = []
    way = [Vec3(0., 0., 0.), Vec3(0., 60., 0.), Vec3(20., 60., 0.), Vec3(100., 60., 0.), goal]

    def plan_route(*a, **options):
        asked.append(options)
        if options['local_only']:
            return None
        return NS(path=way, lookout=False, via='long', wait=0, seconds=40., explain=lambda: 'the way round')
    state = NS(player=NS(level=20), resources=NS(race_token='Scourge'))
    nav = NS(find_path=lambda m, a, b: [a, b])
    with patch('wotlkbuddy.navigation.crowd_model.Crowd', FakeCrowd), \
            patch('wotlkbuddy.navigation.route_planner.plan_route', plan_route):
        got = planned_route.crowd_route(nav, NS(position=here, map_id=0), goal, [here, goal], driver,
                                        lambda: state, lambda s: None, lambda m: None, **kw)
    return got, asked, way


def test_a_short_trip_goes_round_only_what_refused_him():
    got, asked, _ = route(NS())
    assert got is None and asked[0]['local_only']
    drv = NS(closed_camps=[(monotonic(), 0, Vec3(50., 0., 0.))])
    got, asked, way = route(drv)
    assert got == tuple(way) and not asked[0]['local_only'] and asked[0]['search_seconds'] == 15
    old = NS(closed_camps=[(monotonic()-700, 0, Vec3(50., 0., 0.))])
    assert route(old)[0] is None


def test_he_carries_on_along_the_way_round_after_a_fight():
    drv = NS(closed_camps=[(monotonic(), 0, Vec3(50., 0., 0.))])
    _, _, way = route(drv)
    here = Vec3(2., 38., 0.)
    got, asked, _ = route(drv, here=here)
    # The straight line from here still meets the Bruiser: no new search.
    assert not asked and got[0] == here and got[-1] == way[-1] and way[0] not in got


def test_the_grid_is_shifted_before_the_ground_is_called_closed():
    from wotlkbuddy.navigation import route_planner
    route_planner.NO_LONG_ROUTE.clear()
    tried = []

    def long_route(*a, shift, **kw):
        tried.append((shift, kw.get('max_expansions')))
        return ([Vec3(0, 0, 0), Vec3(96, 0, 0)], 20.) if len(tried) == 2 else None
    with patch('wotlkbuddy.navigation.long_route.long_route', long_route):
        plan = route_planner.long_plan(NS(), 0, Vec3(0, 0, 0), Vec3(96, 0, 0), player_level=20, race='Scourge',
                                       crowd=None, log=lambda m: None, budget=90)
    assert plan.seconds == 20. and not route_planner.NO_LONG_ROUTE
    assert tried == [((0., 0.), search.QUICK_LOOK), ((20., 20.), search.QUICK_LOOK)]


OUTSIDE = Vec3(1040., 722., 54.)


def stuck(monkeypatch, *, here=OUTSIDE, cooldown=0, quests=(NS(quest_id=461, complete=True, title='The Hidden Niche'),),
          trips=3, why='camp', ids=(461,)):
    rides, logs, deferrals = [], [], {}
    shelf = NS(steps=[NS(kind='turnin', supported=True, quest_id=i, entry=1761, npc_name='Dusty Shelf',
                         giver_type='object', world_position=Vec3(971.9, 704.9, 85.)) for i in ids])
    monkeypatch.setattr('wotlkbuddy.questing.hearth_travel.bound_anchor',
                        lambda *a: (6739, Vec3(500., 1600., 130.)))
    monkeypatch.setattr('wotlkbuddy.questing.hearth.ride_hearthstone', lambda **kw: rides.append(kw['dest']))
    drv = NS(stuck_trips={}, hearth_memory={}, emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    st = NS(player=PLAYER, quests=quests, hearth=NS(cooldown_remaining=cooldown, bind_name='The Sepulcher'))
    left = [stuck_exit.note_stuck_trip(st, LiveControlError(why), driver=drv, quest_id=ids[n % len(ids)], capture=lambda: st,
                                       log=logs.append, deferrals=deferrals, now=lambda: 0., profile=shelf,
                                       position=lambda s: (1, NS(position=here, map_id=0))) for n in range(trips)]
    return left, rides, deferrals


def test_three_stops_in_one_place_and_he_starts_over_from_the_inn(monkeypatch):
    left, rides, deferrals = stuck(monkeypatch)
    assert left == [False, False, True] and len(rides) == 1 and not deferrals


def test_an_elite_on_its_round_is_waited_out_with_other_work(monkeypatch):
    left, rides, deferrals = stuck(monkeypatch, why='No safe delivery detour: route enters known realm elite patrol')
    assert left == [False, False, True] and not rides and deferrals


def test_close_to_the_goal_he_stays(monkeypatch):
    left, rides, _ = stuck(monkeypatch, here=Vec3(980., 700., 74.), trips=6)
    assert not any(left) and not rides


def test_without_the_hearthstone_another_hand_in_goes_first(monkeypatch):
    both = (NS(quest_id=461, complete=True, title='The Hidden Niche'), NS(quest_id=493, complete=True, title='Journey'))
    left, rides, deferrals = stuck(monkeypatch, cooldown=900, quests=both)
    assert left[-1] and not rides and deferrals == {('me', 461): stuck_exit.SET_ASIDE_SECONDS}
    left, _, deferrals = stuck(monkeypatch, cooldown=900)
    assert left[-1] and deferrals              # no other hand-in: new quests go first (live 20261226-220547)


def test_no_way_to_one_goal_is_no_reason_to_leave_this_place(monkeypatch):
    """Live 20261229-001606: Freewind Post up a lift; he spent the Hearthstone and a teleport on it."""
    why = 'Navmesh route does not reach the quest destination (partial path)'
    left, rides, deferrals = stuck(monkeypatch, why=why, trips=4)
    assert left[0] and not rides and set(deferrals) == {('me', 461)}
    # Three goals he cannot get to from here: then it is the place.
    left, rides, _ = stuck(monkeypatch, why=why, trips=3, ids=(461, 493, 495))
    assert len(rides) == 1


def test_a_way_past_the_camp_is_looked_for_before_a_way_to_the_far_goal(monkeypatch):
    """Live 20261231-041716: Maggot Eye on the way to the mills. No free ground all the way there, 215 yards round him."""
    from wotlkbuddy.navigation import route_planner as planner
    start, goal, side = Vec3(0, 0, 0), Vec3(400, 0, 0), Vec3(140, 60, 0)
    in_camp = lambda p: 80 < p.x < 120 and abs(p.y) < 30
    crowd = NS(blocked=lambda points: [p for p in points if in_camp(p)], fights=lambda points: [p for p in points if in_camp(p)],
               unwinnable=lambda spawn: True, cost=lambda points: 0., closed=(1,))
    asked = []

    def long_plan(nav, map_id, origin, destination, **_):
        asked.append(destination)
        return (planner.RoutePlan((origin, side, destination), 0., 30.) if 120 <= destination.x < 200 else None)
    monkeypatch.setattr(planner, 'long_plan', long_plan)
    monkeypatch.setattr(planner, 'leaving', lambda *_: False)
    monkeypatch.setattr(planner, 'threats_on', lambda *a, **k: [])
    monkeypatch.setattr(planner, 'side_routes', lambda *a: [])
    monkeypatch.setattr(planner, 'camp_side_routes', lambda *a: [])
    nav = NS(find_path=lambda m, a, b: [a, b], nearest_point=lambda m, p: p)
    ask = lambda **how: planner.plan_route(nav, 0, start, goal, player_level=9, crowd=crowd, race='Scourge', **how)
    plan = ask()
    assert plan.via == 'way round the camp' and plan.path[-1] == goal and side in plan.path
    assert not crowd.blocked([p for p, _ in planner.samples(plan.path)]) and len(asked) == 1
    assert ask(local_only=True) is None and len(asked) == 1


def test_a_camp_that_refused_him_is_gone_round_on_a_long_trip_too(monkeypatch):
    from wotlkbuddy.navigation import crowd_model, route_planner as planner
    here, far = Vec3(0, 0, 0), Vec3(300, 0, 0)
    seen = []
    for refused in (True, False):
        crowd = NS(cost=lambda points: float('inf'), blocked=lambda points: [(1, 100., 0., 0.)], refused=lambda s, r=refused: r)
        monkeypatch.setattr(crowd_model, 'Crowd', lambda *a, c=crowd: c)
        monkeypatch.setattr(planner, 'plan_route', lambda *a, **k: seen.append(k['local_only']))
        planned_route.crowd_route(NS(find_path=lambda *a: []), NS(map_id=0, position=here), far, (here, far), NS(),
                                  lambda: NS(player=NS(level=9), resources=NS(race_token='Scourge')), lambda s: None,
                                  lambda _: None, segment_only=True)
    assert seen == [False, True]
