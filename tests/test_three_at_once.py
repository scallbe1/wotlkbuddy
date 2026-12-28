"""Live 20261228-000131: Rocklance (17, rare elite) and his two Kolkar beat a level 27 mage to death.

The operator: 'could have used blizzard, blink, cone of cold ... instead he facepulled
the 3 mobs and let them pound on him'.
"""
from itertools import count
from math import pi
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat import blizzard, blink, cone_of_cold as cone, mage_tactics
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import isolation
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.patrol_hold import hold_for_patrol, whole_fight

ROCKLANCE, BLOODCHARGER, MARAUDER = 5841, 3397, 3275


def pack(x, y=0.):
    return (Enemy('rock', ROCKLANCE, 'Rocklance', Vec3(x, y, 0), 17, 'rareelite', 1158, on_him=True),
            Enemy('blood', BLOODCHARGER, 'Kolkar Bloodcharger', Vec3(x, y+2, 0), 15, 'normal', 256, on_him=True),
            Enemy('maraud', MARAUDER, 'Kolkar Marauder', Vec3(x, y-2, 0), 15, 'normal', 328, on_him=True))


def scene(enemies, *, level=27, mana=1500, works=True, facing=0., auras=()):
    said = []
    world = NS(mana=mana, auras=auras, busy=0)

    def state(_=None, wait=0):
        world.busy = max(0, world.busy-150)
        return NS(player=NS(guid='me', target_guid='rock', in_combat=True, dead=False, health=504, max_health=642,
                            level=level),
                  resources=NS(mana=world.mana, max_mana=1800), truncated=False, target_auras=world.auras,
                  combat_target=NS(entry_id=ROCKLANCE, attacks_player=True, dead=False, health=1033, max_health=1158),
                  current_cast_remaining_ms=0, fireball_cast_remaining_ms=None,
                  action_spells=(NS(name='Frostbolt', cooldown_ms=world.busy),))

    def chat(text):
        assert not world.busy, 'the global cooldown would have swallowed it'
        said.append(text)
        if works:
            world.mana -= 170
    driver = NS(combat_position=lambda _: NS(position=Vec3(0, 0, 0), map_id=1, facing_rad=facing), chat=chat,
                awareness=NS(survey=lambda s, where, probe=False: (s, enemies, ())), linked_fight=None)
    return state, driver, said, world


def fire(state, driver, clock=lambda: 100.):
    logs = []
    cone.cone_of_cold(state(), driver=driver, fresh=state, log=logs.append, now=clock)
    return logs


def test_three_in_front_of_him_get_a_cone_of_cold():
    state, driver, said, world = scene(pack(3))
    world.busy = 900
    assert fire(state, driver) == ['Cone of Cold on 3 attackers'] and said == ['/cast Cone of Cold']
    assert not fire(state, driver) and len(said) == 1           # ten seconds of cooldown


@pytest.mark.parametrize('change', [
    {'level': 25}, {'mana': 100}, {'facing': pi}, {'auras': ('Frost Nova',)}])
def test_no_cone_when_it_would_do_nothing_or_harm(change):
    state, driver, said, _ = scene(pack(3), **change)
    assert not fire(state, driver) and not said


def test_no_cone_for_one_enemy_or_over_his_sheep():
    state, driver, said, _ = scene(pack(3)[:1])
    fire(state, driver)
    state, driver, more, _ = scene(pack(3))
    driver.linked_fight = NS(secondary=NS(guid='blood'))
    fire(state, driver)
    assert not said and not more


def test_a_spell_he_has_not_learned_is_dropped():
    state, driver, said, _ = scene(pack(3), works=False)
    clock = count(100, 20)
    for _ in range(6):
        fire(state, driver, lambda: next(clock))
    assert len(said) == cone.UNKNOWN_AFTER


def test_the_chat_allowlist_takes_it():
    from pathlib import Path
    from wotlkbuddy.questing import interaction
    assert "'/cast Cone of Cold'" in Path(interaction.__file__).read_text()


def test_with_three_on_him_the_nova_comes_before_any_sheep(monkeypatch):
    """The addon names Blizzard only once his target is rooted; the button he knows is enough."""
    monkeypatch.setitem(blizzard.BAR_SLOT, 'me', 11)
    order = []
    for name in ('reactive_control', 'frost_kite', 'haste_pair_opener'):
        monkeypatch.setattr(mage_tactics, name, lambda s, *_, _name=name, **__: order.append(_name) or s)
    monkeypatch.setattr(mage_tactics, 'nova_ready', lambda s, d: object())
    state, driver, *_ = scene(pack(3))
    mage_tactics.reactive_control_and_kite(state(), driver=driver, fresh=state, log=lambda _: None)
    assert order[:2] == ['haste_pair_opener', 'frost_kite']


@pytest.mark.parametrize('level,held', [(15, False), (27, True)])
def test_a_far_weaker_enemy_does_not_hold_his_blink(monkeypatch, level, held):
    monkeypatch.setattr(blink, 'ready_blink', lambda s: object())
    idle = Enemy('idle', MARAUDER, 'Kolkar Marauder', Vec3(34, 0, 0), level, 'normal', 328, on_him=False)
    state, driver, _, _ = scene((*pack(3), idle), auras=('Frostbolt',))
    driver.direct_path_clear, driver.keyboard = (lambda a, b: True), None
    driver.cast_blink = lambda s: pressed.append(1)
    monkeypatch.setattr('wotlkbuddy.questing.defense.seen_attackers', lambda d: {'rock', 'blood', 'maraud'})
    pressed, logs = [], []
    try:
        blink.blink_past(state(), driver=driver, fresh=state, log=logs.append)
    except AttributeError:
        pass            # past the decision: the turn back needs a real client
    assert any('near the landing' in line for line in logs) is held and bool(pressed) is not held


def test_his_gray_companions_count_before_he_walks_up_to_a_patrol():
    here, clock, logs, calls = Vec3(0, 0, 0), iter(range(1000)), [], []
    frames = [pack(40.), pack(30.), pack(21.)]
    from time import monotonic
    driver = NS(guard_routes={}, stationary_guards=set(),
                camp_sightings={'rock': (monotonic(), Vec3(-50, 0, 0), True)},
                withdraw_before_rest=lambda s: calls.append(1) or s)
    driver.awareness = NS(survey=lambda s, w, probe=False: (s, frames.pop(0) if len(frames) > 1 else frames[0], ()))
    player = NS(in_combat=False, level=27, health=642, max_health=642)
    fight = whole_fight(pack(17.)[0], pack(17.), here, player=player, driver=driver, map_id=1)
    assert fight.count == 3
    hold_for_patrol(NS(player=player), driver=driver, player_position=NS(position=here, map_id=1, z=0.),
                    path_ahead=[Vec3(15, 0, 0), Vec3(30, 0, 0)], fresh=lambda s, delay=.15: s, log=logs.append,
                    now=lambda: next(clock))
    assert calls and 'stepping back' in logs[-1] and isolation.current_choice(driver) is None
