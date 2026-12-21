from wotlkbuddy.combat.profiles import class_profile
from wotlkbuddy.combat.rotation import DEFAULT_ROTATIONS
from wotlkbuddy.combat.character import DPS_TALENT_ORDERS
from wotlkbuddy.combat.tactics import CONTROL_RULES
from wotlkbuddy.combat.mage_hotbar import eligible_mage_actions, MAGE_ACTIONS


def test_mage_profile_is_single_policy_source():
    mage=class_profile('mage')
    assert DEFAULT_ROTATIONS['MAGE'] is mage.rotation
    assert DPS_TALENT_ORDERS['MAGE'] is mage.talents
    assert CONTROL_RULES['MAGE'] is mage.controls
    assert MAGE_ACTIONS is mage.managed_actions
    assert mage.opening.rules[0].spell_name=='Fireball'  # demo 20261221-125252
    assert [b.name for b in mage.buffs]==['Frost Armor','Arcane Intellect']
    assert mage.buffs[0].required
    assert mage.buffs[1].clear_target
    assert 'Frost Nova' not in eligible_mage_actions(9)
    assert 'Frost Nova' in eligible_mage_actions(10)


def test_other_classes_do_not_inherit_mage_profile():
    priest=class_profile('PRIEST')
    assert priest.starter_attack=='Smite'
    assert not priest.controls and not priest.buffs
    assert priest.rotation.class_token=='PRIEST'
    assert class_profile('WARRIOR') is None
    assert class_profile(None) is None
