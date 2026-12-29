"""Live 20261218-175956: he drank 15-20y from a Scarlet camp and a patrol walked in."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import safe_rest


def mob(x, y, entry=1540):
    return NS(guid=f'g{x}', entry=entry, position=Vec3(x, y, 0.), health=200,
              faction=67, level=10, player_faction=None)


def state(hp=100, mana=200):
    return NS(player=NS(in_combat=False, dead=False, health=hp, max_health=222, guid='p', level=13),
              resources=NS(mana=mana, max_mana=591, race_token='Scourge'))


def test_walks_back_out_of_reach_before_resting(monkeypatch):
    here = NS(map_id=0, position=Vec3(0., 0., 0.))
    walked, logs = [], []
    monkeypatch.setattr(safe_rest, 'rest_spot', lambda *a, **k: (0, Vec3(-40., 0., 0.), [here.position, Vec3(-40., 0., 0.)]))
    monkeypatch.setattr('wotlkbuddy.live.world_position.passive_creature', lambda m, race_token='': False)
    import wotlkbuddy.live.world_travel as wt
    monkeypatch.setattr(wt, 'follow_world_path', lambda path, **kw: walked.append(path) or NS(stopped_reason='complete'))
    driver = NS(rest_threats=lambda s, c, r: (mob(15, 0), mob(60, 0)), keyboard=None,
                emergency_stop_requested=lambda: False)
    safe_rest.withdraw_to_rest(state(), location=lambda: (state(), here), driver=driver,
                               nav=NS(find_path=None, segment_clear=None), log=logs.append)
    assert walked
    assert 'walking 40y back to rest out of their reach' in logs[-1]


def test_nothing_near_means_rest_in_place(monkeypatch):
    here = NS(map_id=0, position=Vec3(0., 0., 0.))
    monkeypatch.setattr('wotlkbuddy.live.world_position.passive_creature', lambda m, race_token='': False)
    monkeypatch.setattr(safe_rest, 'rest_spot', lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    driver = NS(rest_threats=lambda s, c, r: (mob(50, 0),))
    s = state()
    assert safe_rest.withdraw_to_rest(s, location=lambda: (s, here), driver=driver,
                                      nav=object(), log=lambda _: None) is s


def test_before_meal_only_when_he_will_sit_and_never_reenters():
    calls = []
    driver = NS(withdraw_before_rest=lambda s: calls.append(s))
    full = state(hp=222, mana=591)
    assert safe_rest.before_meal(full, driver, .9, .9, lambda: full) is full
    assert not calls
    low = state()
    safe_rest.before_meal(low, driver, .9, .9, lambda: low)
    assert len(calls) == 1 and driver._withdrawing_to_rest is False
    driver._withdrawing_to_rest = True
    safe_rest.before_meal(low, driver, .9, .9, lambda: low)
    assert len(calls) == 1


def test_weaker_enemies_only_matter_inside_their_own_reach(monkeypatch):
    """Live 20261220-040351: after each slave he walked 26-41 yards back to drink
    with level 11-12 Ravenclaw Slaves 13-20 yards off a level 16 mage."""
    here = NS(map_id=0, position=Vec3(0., 0., 0.))
    monkeypatch.setattr('wotlkbuddy.live.world_position.passive_creature', lambda m, race_token='': False)
    monkeypatch.setattr(safe_rest, 'rest_spot', lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    slaves = tuple(NS(guid=f's{d}', entry=1866, position=Vec3(d, 0., 0.), health=247, level=11,
                      classification='normal') for d in (19, 20, 24))
    s = NS(player=NS(in_combat=False, dead=False, health=317, max_health=317, level=16, guid='p'),
           resources=NS(mana=500, max_mana=885))
    logs = []
    assert safe_rest.withdraw_to_rest(s, location=lambda: (s, here), driver=NS(rest_threats=lambda *a: slaves),
                                      nav=object(), log=logs.append) is s
    assert 'outside their own reach' in logs[-1]
    assert safe_rest.aggro_radius(s.player, slaves[0]) < 19 - safe_rest.REACH_MARGIN + 1


def test_a_stronger_enemy_still_gets_the_full_berth():
    player = NS(level=16, health=317, max_health=317)
    elite = NS(entry=1866, level=18, classification='elite', health=3000)
    assert safe_rest.clearance(player, elite) == safe_rest.REST_CLEARANCE


def test_out_of_the_water_before_any_meal(monkeypatch):
    """Live 20261229-213958: 144 of 665 health in a pool, no meal 'until ashore', and he pulled the next one."""
    from wotlkbuddy.questing import recovery_rest
    monkeypatch.setattr('wotlkbuddy.live.world_position.passive_creature', lambda m, race_token='': False)
    now = [NS(**{**vars(state()), 'swimming': True})]
    here = NS(map_id=1, position=Vec3(0., 0., 0.))

    def swim(where, **kw):
        assert kw['read_hazards'](now[0], here.position) == (Vec3(50., 0., 0.),)
        now[0] = NS(**{**vars(state()), 'swimming': False})
    monkeypatch.setattr(recovery_rest, 'swim_to_land', swim)
    driver = NS(rest_threats=lambda s, c, r: (mob(50, 0),))
    driver.withdraw_before_rest = lambda s: safe_rest.withdraw_to_rest(
        s, location=lambda: (now[0], here), driver=driver, nav=object(), log=lambda _: None)
    assert safe_rest.withdraw_now(now[0], driver, lambda: now[0]).swimming is False
    assert driver._withdrawing_to_rest is False


def test_camp_clearing_opens_no_fight_he_is_not_rested_for(monkeypatch):
    from wotlkbuddy.combat import crowd_control, runtime
    from wotlkbuddy.questing import camp_clearing
    monkeypatch.setattr(crowd_control, 'select_exact', lambda s, *a, **k: s)
    monkeypatch.setattr(crowd_control, 'exact_hostile', lambda s, e: True)
    monkeypatch.setattr(runtime, 'selected_action', lambda s, opening: NS(name='Frostbolt', spell_id=1))
    casts, said = [], []
    driver = NS(face_combat_target=lambda s: s, cast_action_spell=lambda s, spell: casts.append(spell))
    enemy = NS(guid='g', name='Scalding Elemental', entry=10756, level=12, classification='normal', health=200,
               max_health=200, position=Vec3(20., 0., 0.))
    out = camp_clearing.pull_exact(state(hp=40, mana=500), enemy, driver=driver, fresh=lambda s, d: s, log=said.append)
    assert out[1] is False and not casts and 'not rested' in said[-1]
