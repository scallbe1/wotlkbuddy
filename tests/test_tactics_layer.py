"""Tactical planner selection is ability-first, class label is fallback."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat.tactics import (POLYMORPH_RULE, control_rules,
                                       declared_intents)


def _state(actions=(), token=''):
    return NS(action_spells=[NS(name=a) for a in actions],
              resources=NS(class_token=token))


def test_bound_ability_selects_rule_without_class_label():
    state = _state(actions=('Polymorph', 'Frostbolt'), token='PRIEST')
    assert control_rules(state) == (POLYMORPH_RULE,)


def test_verified_cast_proves_ability_even_with_empty_bindings():
    state = _state()
    driver = NS(verified_polymorph_id=118)
    assert control_rules(state, driver) == (POLYMORPH_RULE,)


def test_class_token_only_falls_back_for_older_telemetry():
    assert control_rules(_state(token='MAGE')) == (POLYMORPH_RULE,)


def test_class_without_abilities_inherits_nothing():
    assert control_rules(_state(token='PRIEST')) == ()


def test_declared_intents_name_outcomes_not_buttons():
    intents = declared_intents(_state(actions=('Polymorph',)))
    assert 'control the healer or highest-risk caster' in intents
    assert 'damage the uncontrolled attacker first' in intents
    assert not any('/' in intent or 'polymorph' in intent.lower()
                   for intent in intents)


def test_control_rules_legacy_class_view_still_importable():
    from wotlkbuddy.combat.crowd_control import CONTROL_RULES
    assert CONTROL_RULES['MAGE'] == (POLYMORPH_RULE,)
