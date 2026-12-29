"""The operator 20261222: time attacks and plan encounters as he does, and reach the Dusty Shelf.

Shapes from his Fenris Keep climb (demo 20261221-182902): walls decide who
joins, a decided pull is made at once, a corner is stepped round, and a pair
he needs a potion for sends him to buy one.
"""
from time import monotonic
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import defense, fight_verdict, isolation, sight
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.patrol_hold import camp_boundary, hold_for_patrol
from wotlkbuddy.questing.threat_scan import planned_step

HERE = Vec3(0., 0., 60.)
PLAYER = NS(level=20, health=367, max_health=367, in_combat=False, dead=False, guid='me')


class Wall:
    """A wall along x = 12, tall enough for every eye height, open beyond y = 8."""

    def __init__(self):
        self.rays = 0

    def clear(self, map_id, a, b):
        self.rays += 1
        if (a.x - 12.) * (b.x - 12.) >= 0:
            return True
        t = (12. - a.x) / (b.x - a.x)
        return a.y + t * (b.y - a.y) > 8.


@pytest.fixture
def wall(monkeypatch):
    built = Wall()
    sight._sight.cache_clear()
    sight._shot.cache_clear()
    monkeypatch.setattr(sight, 'wall_atlas', lambda: built)
    yield built
    sight._sight.cache_clear()
    sight._shot.cache_clear()


def hide(guid, x, y=0., z=60., level=18, entry=1942):
    return Enemy(guid, entry, 'Rot Hide Savage', Vec3(x, y, z), level, 'normal', 417)


def driver(enemies=(), **kw):
    d = NS(guard_routes={}, stationary_guards=set(), active_quest_entries=(), camp_sightings={},
           potion_need={}, **kw)
    d.awareness = NS(survey=lambda s, w, probe=False: (s, tuple(enemies), ()))
    return d


def state(potions=2, mana=1231):
    stacks = tuple(NS(item=929, quantity=potions) for _ in range(1 if potions else 0))
    return NS(player=PLAYER, resources=NS(mana=mana, max_mana=1231),
              potion_inventory=NS(stacks=stacks, complete=True))


def boundary(d, s, ahead):
    logs, clock = [], iter(range(0, 10000, 5))
    camp_boundary(s, driver=d, player_position=NS(position=HERE, map_id=0, z=60.), path_ahead=ahead,
                  fresh=lambda st, delay=.1: st, log=logs.append, now=lambda: next(clock))
    return logs


def potions(monkeypatch, count):
    monkeypatch.setattr(fight_verdict, 'healing_potions', lambda s: count)


def test_mobs_behind_the_wall_do_not_join(wall):
    target = hide('t', 9.)
    behind = [hide('w1', 14.), hide('w2', 15., 3.), hide('w3', 16., -4.)]
    f = isolation.forecast(target, (target, *behind), HERE, player=PLAYER, driver=driver(), map_id=0)
    assert f.count == 1
    # Without wall data the same map says four, and he refused.
    f = isolation.forecast(target, (target, *behind), HERE, player=PLAYER, driver=driver(), map_id=None)
    assert f.count == 4


def test_a_friend_on_the_same_side_still_joins(wall):
    target, friend = hide('t', 9.), hide('f', 10., 1.)
    f = isolation.forecast(target, (target, friend), HERE, player=PLAYER, driver=driver(), map_id=0)
    assert f.count == 2


def test_a_patrol_behind_the_wall_is_not_counted_until_it_comes_round(wall):
    target, patrol = hide('t', 9.), hide('p', 25.)
    d = driver()
    d.camp_sightings = {'p': (monotonic(), Vec3(40., 0., 60.), True)}
    count = lambda p: isolation.forecast(target, (target, p), HERE, player=PLAYER, driver=d, map_id=0).count
    assert count(patrol) == 1
    assert count(hide('p', 14., 20.)) == 2


def test_no_target_is_chosen_through_a_wall(wall):
    d = driver()
    assert isolation.isolated_choice((hide('w', 14.),), HERE, player=PLAYER, driver=d, map_id=0) is None
    assert isolation.isolated_choice((hide('o', 11.),), HERE, player=PLAYER, driver=d, map_id=0) is not None


def test_a_missing_tile_is_unknown_and_read_once(monkeypatch):
    reads = []
    sight._sight.cache_clear()
    sight._shot.cache_clear()
    monkeypatch.setattr(sight, '_unreadable', set())
    monkeypatch.setattr(sight, 'wall_atlas', lambda: NS(clear=lambda *a: reads.append(a)))
    assert sight.sight(0, HERE, Vec3(5., 0., 60.)) is None
    assert not sight.walled(0, HERE, Vec3(6., 0., 60.)) and len(reads) == 1
    sight._sight.cache_clear()
    sight._shot.cache_clear()


def test_a_shot_over_a_gap_is_clear_but_a_hill_is_left_to_the_mesh(wall):
    refuses = lambda a, b: False
    assert sight.shot_clear(0, HERE, Vec3(10., 0., 62.), refuses)
    assert not sight.shot_clear(0, HERE, Vec3(10., 0., 75.), refuses)
    assert not sight.shot_clear(0, HERE, Vec3(20., 0., 60.), None)


def test_he_steps_round_the_corner_to_a_fight_he_takes(wall, monkeypatch):
    potions(monkeypatch, 2)
    d = driver([hide('w', 16., 5.)])
    logs = boundary(d, state(), [Vec3(8., 12., 60.), Vec3(14., 12., 60.)])
    assert 'round the corner' in logs[-1] and 'stepping out to fight 1' in logs[-1]
    assert d.corner_step == ('w',)
    assert planned_step(d, [], None, ()) == ([], [])


def test_he_does_not_step_out_in_front_of_three(wall, monkeypatch):
    potions(monkeypatch, 2)
    d = driver([hide('a', 16., 5.), hide('b', 17., 6.), hide('c', 16., 7.)])
    with pytest.raises(LiveControlError, match='no pull'):
        boundary(d, state(), [Vec3(8., 12., 60.), Vec3(14., 12., 60.)])


def test_the_pull_the_boundary_chose_is_not_judged_again():
    d = NS(camp_pull_pending='g')
    mob = hide('g', 20.)
    rows = [(20., 'g', 1942), (25., 'h', 1942)]
    assert planned_step(d, rows, 'g', (mob,)) == ([rows[0]], [mob.position])
    assert planned_step(NS(camp_pull_pending=None), rows, 'g', (mob,)) is None


def test_the_gate_pair_without_a_potion_asks_for_potions(monkeypatch):
    pair = [hide('a', 22.), hide('b', 22., 9.)]
    ahead = [Vec3(8., 4., 60.), Vec3(14., 4., 60.)]
    potions(monkeypatch, 2)
    d = driver(pair)
    assert 'pulling Rot Hide Savage from here (2 in that fight)' in boundary(d, state(), ahead)[-1]
    assert not d.potion_need
    potions(monkeypatch, 0)
    d = driver(pair)
    with pytest.raises(LiveControlError, match='no pull of 1'):
        boundary(d, state(), ahead)
    assert fight_verdict.potions_wanted(state(), d)


def test_three_he_would_not_fight_anyway_do_not_send_him_shopping(monkeypatch):
    potions(monkeypatch, 0)
    d = driver([hide('a', 22.), hide('b', 22., 5.), hide('c', 22., -5.)])
    with pytest.raises(LiveControlError):
        boundary(d, state(), [Vec3(8., 4., 60.), Vec3(14., 4., 60.)])
    assert not d.potion_need


@pytest.mark.parametrize('bought,left', [(3, False), (0, True)])
def test_the_potion_trip_is_part_of_the_goal(monkeypatch, bought, left):
    from wotlkbuddy.questing.session_inventory import SessionInventory
    held, trips = [0], []
    monkeypatch.setattr(fight_verdict, 'healing_potions', lambda s: held[0])
    d = driver()
    d.potion_need['me'] = 0.
    me = object.__new__(SessionInventory)

    def shop(**kw):
        trips.append(kw)
        held[0] = bought
    me.replenish_potions = shop
    for _ in range(2):      # the second pass finds potions, or waits 15 minutes
        me.potions_for_a_fight(cap=state, driver=d, log=lambda _: None, nav=None)
    assert len(trips) == 1 and trips[0]['start'] and trips[0]['town']
    assert ('me' in d.potion_need) is left


def test_a_weaker_patrol_is_not_waited_for():
    patrol = hide('p', 38.)
    d = driver([patrol])
    d.camp_sightings = {'p': (monotonic(), Vec3(60., 0., 60.), True)}
    logs = []
    hold_for_patrol(state(), driver=d, player_position=NS(position=HERE, map_id=0),
                    path_ahead=[Vec3(10., 0., 60.), Vec3(20., 0., 60.)],
                    fresh=lambda s, delay=.1: s, log=logs.append)
    assert not logs


def test_the_enemy_he_opened_on_is_his_fight_before_it_swings():
    guid = '0xF13000079600ABCD'
    snap = NS(player=NS(target_guid=guid),
              combat_target=NS(entry_id=0x796, attackable=True, dead=False, health=300))
    d = NS()
    assert not defense.proven_fight_attacker(snap, d)
    defense.note_opened(d, guid)
    assert defense.proven_fight_attacker(snap, d)
    d.opened_on = (guid, monotonic() - 60)
    assert not defense.proven_fight_attacker(snap, d)


def test_the_shelf_is_not_cleared_through_walls(wall, monkeypatch):
    from wotlkbuddy.questing import gameobject_quests as g
    from wotlkbuddy.questing.camp_clearing import camp_guards
    monkeypatch.setattr(g, 'can_clear', lambda d: True)
    at = lambda x: NS(position=Vec3(x, 0., 60.), map_id=0)
    shelf = Vec3(20., 0., 60.)
    assert not g.camp_here(None, at(0.), shelf, 0) and g.camp_here(None, at(15.), shelf, 0)
    near, outside = hide('n', 18.), hide('o', 9.)
    assert camp_guards((near, outside), shelf, 20, 0) == [near]


def thule(x=20.):
    from wotlkbuddy.questing.elite_threats import Zone
    return Zone(x, 0., 60., 30., 'Thule Ravenclaw', 0)


def test_a_standing_elite_behind_a_wall_does_not_close_the_way(wall):
    """Live 20261222-135258: refused 66 times inside the keep for Thule, 27 yards off."""
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear, route_patrol_offenders
    from wotlkbuddy.questing.elite_threats import gap
    past = (HERE, Vec3(4., -6., 60.), Vec3(9., -10., 60.))
    assert patrol_path_clear(past, [thule()]) and not route_patrol_offenders(past, [thule()])
    assert gap(HERE, [thule()]) == float('inf')
    # Round the end of the wall, into his sight: refused, as before.
    into = (HERE, Vec3(9., 9., 60.), Vec3(14., 10., 60.))
    assert not patrol_path_clear(into, [thule()])
    assert gap(Vec3(14., 0., 60.), [thule()]) < 0


def test_a_patrolling_elite_behind_a_wall_still_counts(wall):
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear
    from wotlkbuddy.questing.elite_threats import Zone
    walker = Zone(20., 0., 60., 30., 'Son of Arugal')
    assert not patrol_path_clear((HERE, Vec3(4., -6., 60.)), [walker])


def test_the_route_planner_uses_the_same_rule(wall):
    from wotlkbuddy.navigation.patrol_model import Standing
    stands = Standing(1, 1947, 0, 'Thule', 24, 20., Vec3(20., 0., 60.), 0.)
    assert stands.clearance(HERE) == float('inf') and stands.clearance(Vec3(14., 0., 60.)) == 6.
    roams = Standing(1, 1947, 0, 'Thule', 24, 20., Vec3(20., 0., 60.), 8.)
    assert roams.clearance(HERE) == 20.


def test_a_melee_mob_with_a_curse_is_not_a_caster_to_control():
    """Live 20261222-135258: 'focus the uncontrolled healer' with two Rot Hides on him."""
    from wotlkbuddy.combat import mob_roles
    for rot_hide in (1939, 1940, 1942):
        assert not mob_roles.casts_at_range(rot_hide) and not mob_roles.holds_nova_for_casts(rot_hide)
    for real in (1538, 1539, 1867):     # Scarlet Friar and Neophyte, Dalaran mage
        assert mob_roles.casts_at_range(real)
    # How many he fights at once goes by mob_roles.role_of, which is unchanged.
    assert mob_roles.role_of(1942) == 'caster'


def test_he_rests_where_he_is_when_a_wall_hides_the_neighbours(wall, monkeypatch):
    """Live 20261222-135258: 51 yards back out of the keep for two mobs behind walls."""
    from wotlkbuddy.questing import safe_rest
    looked = []
    monkeypatch.setattr(safe_rest, 'rest_spot', lambda *a, **k: looked.append(a))
    s = NS(player=PLAYER, resources=NS(race_token='Scourge'))
    rows = [hide('w', 14.)]
    d = driver(rest_threats=lambda st, p, reach: rows)
    rest = lambda log: safe_rest.withdraw_to_rest(s, location=lambda: (s, NS(position=HERE, map_id=0)),
                                        driver=d, nav=NS(), log=log)
    logs = []
    assert rest(logs.append) is s and not looked
    rows[:] = [hide('o', 10.)]          # on his side of the wall: too close to sit down
    rest(logs.append)
    assert looked and 'live hostile(s) within' in logs[-1]


def test_he_walks_on_to_a_lone_enemy_he_could_not_open_on(wall, monkeypatch):
    """Live 20261229-205838: a Boiling Elemental behind a rise; the wall data has no hills."""
    potions(monkeypatch, 2)
    behind_the_rise = driver([hide('h', 11.)], camp_pull_failures={'h': (3, 0.)})
    logs = boundary(behind_the_rise, state(), [Vec3(4., 0., 60.), Vec3(8., 0., 60.)])
    assert 'stepping out to fight 1' in logs[-1] and behind_the_rise.corner_step == ('h',)
    three = driver([hide(g, 11., y) for g, y in (('a', 0.), ('b', 1.), ('c', 2.))],
                   camp_pull_failures={g: (3, 0.) for g in 'abc'})
    with pytest.raises(LiveControlError, match='no pull'):
        boundary(three, state(), [Vec3(4., 0., 60.), Vec3(8., 0., 60.)])
