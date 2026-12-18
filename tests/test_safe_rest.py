"""Live 20261218-175956: he drank 15-20y from a Scarlet camp and a patrol walked in."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import safe_rest


def mob(x, y, entry=1540):
    return NS(guid=f'g{x}', entry=entry, position=Vec3(x, y, 0.), health=200,
              faction=67, level=10, player_faction=None)


def state(hp=100, mana=200):
    return NS(player=NS(in_combat=False, dead=False, health=hp, max_health=222, guid='p'),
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
