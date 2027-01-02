"""The one fight check: every live scene the old separate checks were built for."""
from time import monotonic
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import isolation
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.fight_verdict import PATIENCE, decide, note_wait


def foe(guid, x, y, entry=1540, level=10, name='Scarlet Vanguard', rank='normal', health=200):
    return Enemy(guid, entry, name, Vec3(x, y, 120.), level, rank, health)


SPOT = Vec3(3000., -540., 120.)
WHERE = NS(position=SPOT, map_id=0)
GUARD = foe('guard', 3018., -540.)                       # 18y away, alone
NEOPHYTE = foe('neo', 3045., -540., 1539, name='Scarlet Neophyte')
PATROL_A = foe('pa', 2995., -568., 1538, name='Scarlet Friar')  # walking, 28y off
PATROL_B = foe('pb', 3010., -515., 1538, name='Scarlet Friar')
FAR = foe('far', 3090., -480., 1538, name='Scarlet Friar')


def state(level=13, health=1., mana=1., top=222):
    return NS(player=NS(level=level, health=int(top * health), max_health=top, in_combat=False),
              resources=NS(mana=int(591 * mana), max_mana=591))


def driver(moving=()):
    d = NS(guard_routes={}, stationary_guards=set())
    d.camp_sightings = {g: (monotonic(), Vec3(0, 0, 0), True, 99.) for g in moving}
    return d


def verdict(chosen, census, *, s=None, d=None, unknown=()):
    return decide(s or state(), chosen, census, WHERE, d or driver(), unknown=unknown)


def test_melrache_guard_with_patrols_walking_past_clears_a_patrol_first():
    """Live 20261218-175956: a guard pull approved while two patrols walked in."""
    d = driver(moving=('pa', 'pb'))
    v = verdict(GUARD, (GUARD, NEOPHYTE, PATROL_A, PATROL_B), d=d)
    assert v.kind == 'clear_first' and v.first.guid in ('pa', 'pb')
    assert isolation.current_choice(d) == v.first.guid
    assert v.plan().reason.startswith('isolation: ')       # the hunt pulls the named enemy


def test_a_lone_guard_a_pair_and_gray_adds_are_taken():
    assert verdict(GUARD, (GUARD, NEOPHYTE, FAR)).kind == 'take'
    mate = foe('mate', 3022., -538.)
    assert verdict(GUARD, (GUARD, mate, FAR)).kind == 'take'
    gray = foe('gray', 3020., -541., level=5)
    v = verdict(GUARD, (GUARD, gray, FAR))
    assert v.kind == 'take' and len(v.group) == 2   # it answers the guard's call for help


def test_three_close_to_his_level_are_too_many_and_nothing_smaller_is_avoided():
    mate, third = foe('mate', 3022., -538.), foe('third', 3016., -544.)
    v = verdict(GUARD, (GUARD, mate, third))
    assert v.kind == 'avoid' and '3 would come (at most 2)' in v.reason


def test_ivar_and_his_two_slaves_are_taken_when_rested():
    """Live 20261220-022244: three checks said yes, the camp check said no."""
    ivar = foe('ivar', 3018., -540., 1971, 13, 'Ivar the Foul', health=273)
    s1 = foe('s1', 3020., -548., 1866, 12, 'Ravenclaw Slave', health=247)
    s2 = foe('s2', 3026., -536., 1866, 11, 'Ravenclaw Slave', health=222)
    v = verdict(ivar, (ivar, s1, s2), s=state(16, top=317))
    assert v.kind == 'take' and len(v.group) == 3
    v = verdict(ivar, (ivar, s1, s2), s=state(16, mana=.5, top=317))
    assert v.kind == 'rest' and '65% mana' in v.reason


def test_a_fourth_slave_means_clearing_one_first_not_giving_up():
    ivar = foe('ivar', 3018., -540., 1971, 13, 'Ivar the Foul', health=273)
    near = (foe('s1', 3020., -548., 1866, 12, 'Ravenclaw Slave', health=247),
            foe('s2', 3026., -536., 1866, 11, 'Ravenclaw Slave', health=222),
            foe('s3', 3012., -546., 1866, 12, 'Ravenclaw Slave', health=247))
    lone = foe('lone', 2985., -520., 1866, 11, 'Ravenclaw Slave', health=222)
    v = verdict(ivar, (ivar, *near, lone), s=state(16, top=317))
    assert v.kind in ('clear_first', 'take')        # never 'avoid' with winnable enemies around
    if v.kind == 'clear_first':
        assert v.first.guid != 'ivar'


def test_elites_are_avoided_and_unclassified_neighbours_mean_look_again():
    elite = foe('elite', 3022., -538., rank='elite', level=12)
    assert verdict(GUARD, (GUARD, elite)).kind == 'avoid'
    odd = foe('odd', 3024., -540.)
    assert verdict(GUARD, (GUARD,), unknown=(odd,)).kind == 'wait'


def test_a_patrol_is_waited_for_twice_then_stops_counting(monkeypatch):
    """Live 20261218-001901 and 20261217-230938: patience spent on a patrol."""
    from wotlkbuddy.questing import fight_verdict
    monkeypatch.setattr(fight_verdict, 'isolated_choice', lambda *a, **kw: None)
    mate = foe('mate', 3022., -538.)
    walker = foe('walker', 3000., -565., 1538, name='Scarlet Friar')
    d = driver(moving=('walker',))
    v = verdict(GUARD, (GUARD, mate, walker), d=d)
    assert v.kind == 'wait' and 'waiting for the patrol (1/2)' in v.reason
    assert 'independent pull window changed' in v.plan().reason
    for _ in range(PATIENCE):
        note_wait(d, GUARD, v)
    v = verdict(GUARD, (GUARD, mate, walker), d=d)
    assert v.kind == 'take' and len(v.group) == 2


def test_a_pair_with_one_above_his_level_is_not_taken():
    big = foe('big', 3022., -538., level=15)
    v = verdict(GUARD, (GUARD, big))
    assert v.kind != 'take'


def test_never_four_at_once_even_far_below_him():
    pack = tuple(foe(g, 3018. + i, -540. + i, level=9, health=140) for i, g in enumerate('abcd'))
    assert verdict(pack[0], pack).kind == 'avoid'
    assert verdict(pack[0], pack[:3]).kind == 'take'


def test_three_who_run_for_help_are_not_three():
    # Live 20270102-000545: three Grimtotem (14-15, he 20) taken as 'three in that fight'; seven came.
    pack = tuple(foe(g, 3018. + i, -540. + i, entry=e, level=14, health=300) for i, (g, e) in
                 enumerate((('a', 11911), ('b', 11910), ('c', 11910))))
    him = state(level=20, top=377)
    assert verdict(pack[0], pack, s=him).kind == 'avoid'
    assert verdict(pack[0], pack[:2], s=him).kind == 'take'
    ancestors = tuple(foe(g, 3018. + i, -540. + i, entry=1534, level=14, health=300) for i, g in enumerate('abc'))
    assert verdict(ancestors[0], ancestors, s=him).kind == 'take'


def test_a_rank_the_client_did_not_report_or_a_tough_member_is_not_a_trio():
    pack = tuple(foe(g, 3018. + i, -540. + i, level=9) for i, g in enumerate('abc'))
    odd = pack[:2] + (foe('c', 3020., -538., level=10, rank='unknown'),)
    assert verdict(odd[0], odd).kind != 'take'        # unreported rank needs four levels
    tough = pack[:2] + (foe('c', 3020., -538., level=9, health=400),)
    assert verdict(tough[0], tough, s=state()).kind != 'take'


def test_two_ordinary_enemies_at_his_level_are_a_pull_not_a_wait():
    a, b = foe('a', 3018., -540., level=13), foe('b', 3022., -538., level=13)
    assert verdict(a, (a, b)).kind == 'take'
    assert verdict(a, (a, b), s=state(health=.7)).kind == 'rest'


def test_no_shot_into_an_elite_patrol_zone():
    from unittest.mock import patch
    from wotlkbuddy.questing.elite_threats import Zone
    zone = Zone(3010., -540., 120., 20, 'Thule Ravenclaw')
    with patch('wotlkbuddy.questing.elite_avoidance.route_patrols', return_value=(zone,)):
        v = verdict(GUARD, (GUARD,))
    assert v.kind == 'wait' and 'elite patrol' in v.reason


def test_the_keep_gate_savage_pair_is_a_pull():
    # The operator 20261221: two Rot Hide Savages (18, 417 each) at the Fenris keep
    # gate, level 19 with 312 health; pull them, do not look elsewhere.
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.fight_verdict import too_much_health
    me = NS(level=19, max_health=312)
    savage = NS(level=18, health=417)
    assert not too_much_health(me, (savage, savage))
    assert too_much_health(me, (NS(level=19, health=417), savage))


def test_two_at_once_needs_a_healing_potion(monkeypatch):
    # The operator 20261221 (demo 20261221-125252): 'if I am fighting 2 at once then
    # I need a potion or I'll die'.
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import fight_verdict as fv
    me = NS(level=19, max_health=312)
    pair = (NS(level=17, health=386, classification='normal'), NS(level=18, health=377, classification='normal'))
    monkeypatch.setattr(fv, 'healing_potions', lambda state: 0)
    assert fv.pair_needs_potion(NS(player=me), me, pair)     # no Polymorph
    assert not fv.pair_needs_potion(NS(player=me), me, pair[:1])
    monkeypatch.setattr(fv, 'healing_potions', lambda state: 2)
    assert not fv.pair_needs_potion(None, me, pair)
    monkeypatch.setattr(fv, 'healing_potions', lambda state: None)   # bags not read: no claim
    assert not fv.pair_needs_potion(None, me, pair)


def test_camp_clearing_skips_a_guard_pair_without_a_potion(monkeypatch):
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import fight_verdict as fv
    from wotlkbuddy.questing.camp_clearing import potion_safe_guards
    me = NS(level=19, max_health=312)
    a = NS(guid='a', name='Rot Hide Savage', level=18, health=417, classification='normal', position=Vec3(0, 0, 0))
    b = NS(guid='b', name='Rot Hide Savage', level=18, health=417, classification='normal', position=Vec3(5, 0, 0))
    c = NS(guid='c', name='Rot Hide Brute', level=17, health=386, classification='normal', position=Vec3(60, 0, 0))
    logs = []
    monkeypatch.setattr(fv, 'healing_potions', lambda state: 0)
    assert potion_safe_guards(NS(player=me), [a, b, c], [a, b, c], logs.append) == [c]
    monkeypatch.setattr(fv, 'healing_potions', lambda state: 1)
    assert potion_safe_guards(NS(player=me), [a, b, c], [a, b, c], logs.append) == [a, b, c]


def test_two_that_die_quickly_are_taken_without_a_potion(monkeypatch):
    """The operator 20261230, at two level 3 spiders: 'we could pull 2 and win if we wanted'."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import fight_verdict as fv, loners
    monkeypatch.setattr(fv, 'healing_potions', lambda state: 0)
    me = NS(level=4, max_health=87, health=87)

    def spiders(*of):
        return tuple(NS(level=level, health=health, classification='normal', entry=1505) for level, health in of)
    assert fv.limit_now(NS(player=me), spiders((3, 71), (3, 71))) == 2
    assert fv.limit_now(NS(player=me), spiders((5, 80), (3, 71))) == 1      # one above his level
    assert fv.limit_now(NS(player=me), spiders((4, 100), (4, 100))) == 1    # too long a fight
    assert not fv.fits(me, spiders((3, 71), (3, 71), (3, 71)))
    pair = (foe('one', 3018., -540.), foe('two', 3021., -540.))
    monkeypatch.setattr(loners, 'one_at_a_time', lambda *a: True)           # others of its kind stand apart
    monkeypatch.setattr(fv, 'quick_pair', lambda player, group: True)
    assert verdict(pair[0], pair).kind == 'take'
