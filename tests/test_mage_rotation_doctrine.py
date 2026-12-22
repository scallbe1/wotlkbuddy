"""Mage combat doctrine (The operator, 20261129 debrief): Frostbolt opens to slow,
Fireball is the filler, Fire Blast executes — and the slow re-applies only
after it drops.  Run 20261129-172314 proved the old table wrong: an
unconditional Frostbolt at priority 10 beat Fireball at 20, so a full-HP
melee fight was fought entirely in Frostbolt and no Fireball ever fired."""
import unittest

from wotlkbuddy.combat.rotation import (
    Ability, CombatContext, DEFAULT_ROTATIONS, choose_ability,
)

FROST = Ability(205, 'Frostbolt', '7', in_range=True)
FIREBALL = Ability(113, 'Fireball', '2', in_range=True)
FIREBLAST = Ability(2136, 'Fire Blast', '3', in_range=True)
FULL_BAR = (FROST, FIREBALL, FIREBLAST)


def context(*, target_health=0.80, debuffs=frozenset()):
    return CombatContext('MAGE', .90, 500, .85, target_health, True, True,
                         True, False, frozenset(), debuffs)


def chosen(abilities=FULL_BAR, **kw):
    action = choose_ability(DEFAULT_ROTATIONS['MAGE'], abilities, context(**kw))
    assert action is not None
    return action.name


class MageDoctrineTests(unittest.TestCase):
    def test_fireball_opens_a_fresh_melee_target(self):
        # The operator's demo 20261221-125252.
        self.assertEqual(chosen(), 'Fireball')

    def test_fireball_is_the_filler_while_the_slow_holds(self):
        # The exact gap from run 20261129-172314: with the slow verified on
        # the target, the filler must be the harder hitter, not a third
        # Frostbolt.
        self.assertEqual(chosen(debuffs=frozenset(('Frostbolt',))), 'Fireball')

    def test_fire_blast_executes_a_nearly_dead_target(self):
        self.assertEqual(
            chosen(target_health=0.20, debuffs=frozenset(('Frostbolt',))),
            'Fire Blast')

    def test_fireball_stays_the_filler_after_the_slow_drops(self):
        self.assertEqual(chosen(debuffs=frozenset()), 'Fireball')

    def test_frostbolt_covers_unusable_fireball(self):
        # A Fire Blast that does not kill only spends the finisher's cooldown.
        slow_fireball = Ability(113, 'Fireball', '2', usable=False, in_range=True)
        self.assertEqual(
            chosen(abilities=(FROST, slow_fireball, FIREBLAST),
                   debuffs=frozenset(('Frostbolt',))), 'Frostbolt')

    def test_fire_blast_is_last_resort_when_no_cast_is_usable(self):
        slow_fireball = Ability(113, 'Fireball', '2', usable=False, in_range=True)
        slow_frost = Ability(116, 'Frostbolt', '5', usable=False, in_range=True)
        self.assertEqual(
            chosen(abilities=(slow_frost, slow_fireball, FIREBLAST),
                   debuffs=frozenset(('Frostbolt',))), 'Fire Blast')

    def test_frostbolt_fallback_when_fireball_and_blast_are_out(self):
        slow_fireball = Ability(113, 'Fireball', '2', usable=False, in_range=True)
        cooling_blast = Ability(2136, 'Fire Blast', '3', cooldown_ms=5000,
                      in_range=True)
        self.assertEqual(
            chosen(abilities=(FROST, slow_fireball, cooling_blast),
                   debuffs=frozenset(('Frostbolt',))), 'Frostbolt')

    def test_untargeted_state_casts_nothing_from_the_rotation(self):
        # Pulls target before rotating; the rotation itself stays silent
        # until a live hostile exists (unchanged foundation contract).
        empty = CombatContext('MAGE', .90, 500, .85, 1.0, False, False,
                              True, False, frozenset(), frozenset())
        self.assertIsNone(
            choose_ability(DEFAULT_ROTATIONS['MAGE'], FULL_BAR, empty))


if __name__ == '__main__':
    unittest.main()


def test_rank_aware_execute_and_fast_cleanup():
    from wotlkbuddy.combat.runtime import finishing_action
    rank2=Ability(2137,'Fire Blast','3',in_range=True)
    slow=Ability(2136,'Fire Blast','3',cooldown_ms=5000,in_range=True)
    assert finishing_action((FROST,FIREBALL,rank2),context(target_health=.26),57)==rank2
    assert finishing_action(FULL_BAR,context(target_health=.12),24)==FIREBLAST
    assert finishing_action((FROST,FIREBALL,slow),context(target_health=.03),6)==FROST
    assert finishing_action((FROST,FIREBALL,rank2),context(target_health=.8),180) is None
