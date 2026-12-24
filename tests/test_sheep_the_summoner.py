"""Live 20261223-215429: a Dalaran Conjuror and its Voidwalker at 22, with no healing potion."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import fight_verdict as fv
from wotlkbuddy.questing.encounter import Enemy, PullPlan, open_with_control

CONJUROR = Enemy('conjuror', 1915, 'Dalaran Conjuror', Vec3(26, 0, 0), 18, 'normal', 354)
VOIDWALKER = Enemy('void', 1860, 'Voidwalker', Vec3(26, 2, 0), 18, 'unknown', 528)
WARDER = Enemy('warder', 1913, 'Dalaran Warder', Vec3(26, 4, 0), 16, 'normal', 356)


def me(selected=CONJUROR, *, mana=1365, health=397, polymorph=0, aura=(), combat=False):
    kind = 'Demon' if selected is VOIDWALKER else 'Humanoid'
    spells = () if polymorph is None else (
        NS(name='Polymorph', spell_id=12824, usable=True, in_range=True, cooldown_ms=polymorph),)
    return NS(player=NS(guid='me', target_guid=selected.guid, level=22, health=health, max_health=397,
                        dead=False, in_combat=combat),
              resources=NS(class_token='MAGE', mana=mana, max_mana=1365), action_spells=spells,
              combat_target=NS(entry_id=selected.entry, attackable=True, dead=False, health=selected.health,
                               max_health=selected.health, reaction=2, classification='normal',
                               level=selected.level, creature_type=kind, attacks_player=combat),
              target_auras=aura, recent_kills=(), current_cast_remaining_ms=0)


@pytest.fixture
def potions(monkeypatch):
    bag = [0]
    monkeypatch.setattr(fv, 'healing_potions', lambda state: bag[0])
    return bag


def verdict(state, *enemies):
    return fv.decide(state, CONJUROR, enemies, NS(position=Vec3(0, 0, 0)), NS()).kind


def test_without_a_potion_he_takes_the_pair_only_rested_and_with_polymorph(potions):
    pair = (CONJUROR, VOIDWALKER)
    assert verdict(me(), *pair) == 'take'
    assert verdict(me(mana=1050), *pair) == 'rest'          # 77%, as in the fight that cost the potion
    assert verdict(me(polymorph=None), *pair) == 'avoid'
    assert verdict(me(polymorph=4000), *pair) == 'avoid'
    assert verdict(me(), *pair, WARDER) == 'avoid'          # three at once is still no


def test_any_other_pair_still_needs_a_potion(potions):
    assert verdict(me(), CONJUROR, WARDER) == 'avoid'


def opened(frames, **state):
    pressed, said = [], []
    frames = iter(frames)
    driver = NS(chat=pressed.append, cast_action_spell=lambda s, i: pressed.append(i), potion_need={},
                target_objective_name=lambda name: pressed.append(name) or True,
                awareness=NS(_fresh=lambda _: next(frames), names={}))
    plan = PullPlan(True, (CONJUROR, VOIDWALKER), 'fight check: take')
    # Not a quest target and not on a corridor: the sheep is tried all the same.
    _, result = open_with_control(me(**state), plan, CONJUROR, plan.enemies, driver=driver,
                                  awareness=driver.awareness, quest_entries=(), log=said.append)
    return pressed, result, driver


def test_the_conjuror_is_sheeped_and_the_voidwalker_killed_first(potions):
    pressed, result, driver = opened([me(), me(aura=('Polymorph',)), me(VOIDWALKER)])
    assert result.allowed and pressed == ['/stopattack', 12824, 'Voidwalker']
    assert driver.linked_fight.primary.guid == 'void' and driver.linked_fight.secondary.guid == 'conjuror'


def test_no_sheep_no_fight_and_a_potion_is_wanted(potions):
    pressed, result, driver = opened([me()]*60)
    assert not result.allowed and driver.potion_need == {'me': 0.}


def test_with_a_potion_a_failed_sheep_does_not_stop_him(potions):
    potions[0] = 1
    _, result, driver = opened([me()]*60)
    assert result.allowed and not driver.potion_need


def test_he_rests_as_far_as_the_pull_he_was_sent_back_for(potions, monkeypatch):
    from wotlkbuddy.questing import sustain
    from wotlkbuddy.questing.hunt_telemetry import HuntTelemetry
    driver = NS()
    tired = me(mana=905)
    assert fv.decide(tired, CONJUROR, (CONJUROR, VOIDWALKER), NS(position=Vec3(0, 0, 0)), driver).kind == 'rest'
    goals = []

    def drink(**k):
        goals.append((k['health_goal'], k['mana_goal']))
        return me()
    monkeypatch.setattr(sustain, 'maintain_mage_supplies', drink)
    telemetry = object.__new__(HuntTelemetry)
    telemetry.__dict__.update(driver=driver, capture=None, sleep=None, log=lambda _: None,
                              started=0., max_seconds=100., now=lambda: 0.)
    telemetry.rest(tired)
    telemetry.rest(tired)
    assert goals == [(.95, .90), (.70, .45)]      # once for that pull, then the ordinary rest


def test_a_missed_opening_sheep_is_tried_again_from_where_the_conjuror_casts(monkeypatch):
    # Live 20261223-233932: it stood 32 yards off, beyond the 25-yard look, and killed him.
    from dataclasses import replace
    from wotlkbuddy.combat import crowd_control as cc
    far = replace(CONJUROR, position=Vec3(32, 0, 0))
    near = replace(VOIDWALKER, classification='normal', position=Vec3(2, 0, 0))
    seen = []
    monkeypatch.setattr(cc, 'reactive_healer_pull',
                        lambda s, primary, candidates, rules, **k: seen.append([c.guid for c in candidates]) or s)
    fighting = me(near, combat=True)
    for missed in (None, 'conjuror'):
        driver = NS(awareness=NS(survey=lambda s, w, probe: (s, (near, far), ())), missed_sheep=missed,
                    combat_position=lambda s: NS(position=Vec3(0, 0, 0)))
        cc.reactive_control(fighting, driver=driver, fresh=lambda s: s, log=lambda _: None)
    assert seen == [['conjuror']]
