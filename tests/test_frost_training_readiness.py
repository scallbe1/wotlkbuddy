from argparse import Namespace
from types import SimpleNamespace as NS

from wotlkbuddy.combat.mage_hotbar import MAGE_ACTIONS, FROST_REQUIRED_LEVELS
from wotlkbuddy.questing.session_training import missing_frost_requires_check
from wotlkbuddy.questing.training import trainer_purchase_priority


def test_missing_frost_overrides_stale_empty_budget_only_in_automatic_phase():
    args=Namespace(_continuous_training_check=True)
    driver=NS(missing_frost_spells={'Frostbolt','Frost Nova'})
    assert missing_frost_requires_check(args,driver,NS(pending=()))
    assert not missing_frost_requires_check(args,driver,NS(pending=(('Frostbolt','Rank 1',100),)))
    assert not missing_frost_requires_check(args,NS(missing_frost_spells=set()),NS(pending=()))
    assert not missing_frost_requires_check(Namespace(),driver,NS(pending=()))


def test_frost_spells_prioritized_for_training_and_hotbar():
    options=[NS(name='Arcane Missiles',cost=10,index=1),
             NS(name='Frost Nova',cost=100,index=2),
             NS(name='Frostbolt',cost=100,index=3)]
    assert [v.name for v in sorted(options,key=trainer_purchase_priority)]==[
        'Frostbolt','Frost Nova','Arcane Missiles']
    assert MAGE_ACTIONS.index('Frostbolt')<MAGE_ACTIONS.index('Frost Armor')
    assert MAGE_ACTIONS.index('Frost Nova')<MAGE_ACTIONS.index('Frost Armor')
    assert not {'Conjure Water','Conjure Food'}.intersection(MAGE_ACTIONS)
    assert FROST_REQUIRED_LEVELS=={'Frostbolt':4,'Frost Nova':10}


def test_fire_blast_and_polymorph_override_stale_trainer_audit():
    from wotlkbuddy.combat.mage_hotbar import ESSENTIAL_REQUIRED_LEVELS
    assert ESSENTIAL_REQUIRED_LEVELS['Fire Blast']==6
    assert ESSENTIAL_REQUIRED_LEVELS['Polymorph']==8
    args=Namespace(_continuous_training_check=True)
    for name in ('Fire Blast','Polymorph'):
        driver=NS(missing_frost_spells=set(),missing_essential_spells={name})
        assert missing_frost_requires_check(args,driver,NS(pending=()))
    options=[NS(name='Arcane Missiles',cost=10,index=1),
             NS(name='Fire Blast',cost=100,index=2)]
    assert sorted(options,key=trainer_purchase_priority)[0].name=='Fire Blast'


def test_level_14_old_damage_ranks_override_completed_training():
    from wotlkbuddy.combat.mage_hotbar import outdated_damage_ranks
    from wotlkbuddy.questing.session_training import rank_training_due
    state=NS(player=NS(level=14),resources=NS(money_copper=1000),
             action_spells=(NS(name='Fire Blast',spell_id=2136),
                            NS(name='Frostbolt',spell_id=205),
                            NS(name='Fireball',spell_id=145)))
    assert outdated_damage_ranks(state)=={'Fire Blast':(2,2137),'Frostbolt':(3,837)}
    args=Namespace(_continuous_training_check=True)
    assert rank_training_due(args,state,NS(pending=(),level=14))
    assert not rank_training_due(args,state,NS(pending=(('Fire Blast','Rank 2',2000),
                                                        ('Frostbolt','Rank 3',2000))))
    state.action_spells=(NS(name='Fire Blast',spell_id=2137),NS(name='Frostbolt',spell_id=837))
    assert not outdated_damage_ranks(state)
    assert not rank_training_due(args,state,NS(pending=()))
    state.player.level=20
    assert outdated_damage_ranks(state)=={'Frostbolt':(4,7322)}
