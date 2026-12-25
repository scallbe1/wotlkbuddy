"""Live 20261225-183755: 'order: none from here; 10 that cannot be split yet', and then 'stepping out to fight 1'. Three came.

The operator: know the position of the static and the patrolling enemies, and isolate the fights.
"""
from types import SimpleNamespace as NS

import pytest
from test_staging_and_control_regressions import mob

from wotlkbuddy.combat import crowd_control as cc
from wotlkbuddy.combat.mage_profile import POLYMORPH_RULE
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.haunts import haunt
from wotlkbuddy.questing import isolation, patrol_hold, patrol_walk, sight
from wotlkbuddy.questing.encounter import Enemy

ME = NS(level=24, guid='me', health=458, max_health=458, in_combat=False, dead=False)
MAGE_HOME, WATCHMAN = Vec3(-496.7, -1365.6, 52.6), 2261
DOOR, STEP = Vec3(-504., -1361.8, 53.9), Vec3(-504.2, -1366.4, 53.5)


@pytest.fixture(autouse=True)
def no_walls(monkeypatch):
    sight._sight.cache_clear(); sight._shot.cache_clear()
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    yield
    sight._sight.cache_clear(); sight._shot.cache_clear()


def guard(guid, at, entry=WATCHMAN, level=21):
    return Enemy(guid, entry, f'guard {guid}', at, level, 'normal', 500)


def driver(**kw):
    return NS(**{**dict(guard_routes={}, stationary_guards=set(), active_quest_entries=()), **kw})


def test_the_realm_says_who_stands_who_wanders_and_who_patrols():
    assert haunt(0, 2244, MAGE_HOME)[3] in (3., 5.)
    assert haunt(0, 2244, Vec3(-496.7, -1300., 52.6)) is None      # nobody of that name lives there
    assert haunt(None, 2244, MAGE_HOME) is None
    mage = guard('mage', MAGE_HOME, 2244)
    assert not isolation.is_patrol(driver(), 0, mage)               # no eight seconds of watching first


def test_a_step_counts_who_comes_with_the_one_that_sees_him():
    mage = guard('mage', MAGE_HOME, 2244)
    helpers = [guard('w1', Vec3(-487.5, -1366., 52.6)), guard('w2', Vec3(-496., -1375.8, 52.6), level=20)]
    far = guard('w3', Vec3(-471., -1372.8, 53.2))
    came = isolation.arrival((mage, *helpers, far), STEP, player=ME, driver=driver(), map_id=0)
    assert {m.guid for m in came} == {'mage', 'w1', 'w2'}
    assert isolation.arrival((mage,), STEP, player=ME, driver=driver(), map_id=0) == (mage,)
    assert isolation.arrival((far,), STEP, player=ME, driver=driver(), map_id=0) == ()


def test_he_does_not_step_out_of_the_door_to_three(monkeypatch):
    mage = guard('mage', MAGE_HOME, 2244)
    three = (mage, guard('w1', Vec3(-487.5, -1366., 52.6)), guard('w2', Vec3(-496., -1375.8, 52.6), level=20))
    monkeypatch.setattr(sight, 'no_shot', lambda *a: True)
    state = NS(player=ME, resources=NS(mana=1503, max_mana=1503))
    monkeypatch.setattr('wotlkbuddy.questing.fight_verdict.healing_potions', lambda s: 5)
    said = []
    out = lambda mobs: patrol_hold.round_the_corner(state, driver(), mobs, (mage,), DOOR, [STEP], 0, said.append)
    assert out(three) is False and not said
    assert out((mage,)) is True and 'stepping out to fight 1' in said[0]


def loop(*points):
    return [(a, b) for a, b in zip(points, points[1:])]


def test_a_patrol_sixty_yards_off_that_will_be_here_is_in_the_fight():
    """In the rehearsal every patrol that walked in had been 51 to 64 yards off at the pull; he looked fifty."""
    legs = loop(Vec3(60., 0., 0.), Vec3(0., 0., 0.), Vec3(0., 60., 0.))
    d, here = driver(guard_routes={(0, WATCHMAN): legs}), Vec3(0., -8., 0.)
    away = lambda x: NS(guid='p', entry=WATCHMAN, position=Vec3(x, 0., 0.))
    patrol_walk.note_distant(d, 0, [away(58.)], 0.)
    patrol_walk.note_distant(d, 0, [away(56.)], .8)     # on its way here
    target = guard('t', Vec3(0., -30., 0.))
    f = isolation.forecast(target, (target,), here, player=ME, driver=d, map_id=0)
    assert f.count == 2 and 'patrol, walks past' in f.reasons[0]
    d.patrol_headings.clear()
    patrol_walk.note_distant(d, 0, [NS(guid='g', entry=1, position=Vec3(56., 0., 0.))], 2.)
    assert d.distant_patrols == ()                       # no route of its own: no business of his


def test_the_shot_is_timed_for_when_the_neighbour_walks_away(monkeypatch):
    monkeypatch.setattr(isolation, 'home_of', lambda *a: None)
    target, clock = guard('t', Vec3(0., 0., 0.)), [100.]
    def with_neighbour(before, now):
        d = driver(patrol_headings={})
        patrol_walk.note_heading(d, guard('n', Vec3(before, 0., 0.)), clock[0]-.5)
        patrol_walk.note_heading(d, guard('n', Vec3(now, 0., 0.)), clock[0])
        mob = guard('n', Vec3(now, 0., 0.))
        monkeypatch.setattr(isolation, 'notice_yards', lambda *a: 5.)
        return isolation.by_the_time_it_lands(d, 0, mob, now=lambda: clock[0]), mob
    toward, _ = with_neighbour(18., 17.)
    away, _ = with_neighbour(12., 13.)
    assert toward[-1].x < 9. and away[-1].x > 20.
    still = isolation.by_the_time_it_lands(driver(), 0, target, now=lambda: clock[0])
    assert still == (target.position,)


def test_a_pair_that_moves_about_is_watched_until_one_stands_alone(monkeypatch):
    clock = [0.]
    pair = lambda gap: (guard('a', Vec3(25., 0., 0.)), guard('b', Vec3(25.+gap, 0., 0.)))
    shape = lambda: pair(6. if clock[0] < 4. else 20.)
    monkeypatch.setattr('wotlkbuddy.questing.fight_verdict.healing_potions', lambda s: 5)
    monkeypatch.setattr(isolation, 'on_the_move', lambda *a: True)
    monkeypatch.setattr(isolation, 'home_of', lambda d, m, mob: (mob.position.x, 0., 0., 3.))
    state = NS(player=ME, resources=NS(mana=1503, max_mana=1503), sequence=1)
    said, d = [], driver()
    d.awareness = NS(survey=lambda s, w, probe: (s, shape(), ()))

    def fresh(s, delay):
        clock[0] += delay
        return s
    patrol_hold.camp_boundary(state, driver=d, player_position=NS(position=Vec3(0., 0., 0.), map_id=0),
                              path_ahead=[Vec3(5., 0., 0.), Vec3(12., 0., 0.)], fresh=fresh, log=said.append,
                              now=lambda: clock[0])
    assert 4. <= clock[0] < 6. and '(1 in that fight)' in said[-1]


def test_with_a_wounded_mage_on_him_the_fresh_guard_is_sheeped(monkeypatch):
    """Three looks at a mage at half health, 1.5 to 2.8 seconds each, and two fresh Watchmen left alone."""
    mage, guard, sheeped = mob('mage', 9), mob('guard', 3), []
    health = {'mage': 250, 'guard': 441}

    def frame(guid):
        return NS(player=NS(target_guid=guid, in_combat=True, dead=False, level=24, health=400, max_health=458),
                  target_auras=(), action_spells=(NS(name='Polymorph', cooldown_ms=0),), truncated=False,
                  combat_target=NS(entry_id=100, attackable=True, dead=False, health=health[guid], max_health=441,
                                   reaction=2, attacks_player=True, creature_type='Humanoid'))
    monkeypatch.setattr(cc, 'control_rules', lambda *a: (POLYMORPH_RULE,))
    monkeypatch.setattr(cc, 'control_candidate', lambda *a: True)
    monkeypatch.setattr(cc, 'others_on_him', lambda *a, **k: (guard,))
    monkeypatch.setattr(cc, 'casts_at_range', lambda e: e is mage)
    monkeypatch.setattr(cc, 'exact_hostile', lambda s, e: s.player.target_guid == e.guid)
    monkeypatch.setattr(cc, 'select_exact', lambda s, e, **k: frame(e.guid))
    monkeypatch.setattr(cc, 'control_when_ready', lambda s, e, *a: (s, NS(spell_id=1)))
    monkeypatch.setattr(cc, 'reactive_cast', lambda s, first, sheep, *a, **k: sheeped.append((first, sheep)) or s)
    driver = NS(awareness=NS(survey=lambda s, w, probe: (s, (mage, guard), ())), verified_polymorph_id=118,
                combat_position=lambda s: NS(map_id=0, position=Vec3(0., 0., 0.)))
    cc.reactive_control(frame('mage'), driver=driver, fresh=lambda s, *a: s, log=lambda m: None)
    assert sheeped == [(mage, guard)]
