from types import SimpleNamespace as NS

from wotlkbuddy.combat import mage_tactics as mt
from wotlkbuddy.questing.awareness import attacking_entry


def nova_state(reaction):
    target = NS(dead=False, attackable=True, attacks_player=True, max_health=356, reaction=reaction,
                entry_id=6492, health=300)
    return NS(truncated=False, player=NS(dead=False, in_combat=True, target_guid='g', max_health=377),
              resources=NS(class_token='MAGE'), combat_target=target, target_auras=(),
              current_cast_remaining_ms=0, fireball_cast_remaining_ms=0,
              action_spells=(NS(name='Frost Nova', usable=True, cooldown_ms=0, in_range=None, key='0'),))


def test_frost_nova_is_ready_against_a_neutral_creature_that_attacks():
    assert mt.nova_ready(nova_state(4), NS()) is not None
    assert mt.nova_ready(nova_state(5), NS()) is None


def test_a_neutral_attacker_counts_as_an_enemy_in_the_survey():
    state = nova_state(4)
    assert attacking_entry(state) == 6492
    state.player.in_combat = False
    assert attacking_entry(state) is None
