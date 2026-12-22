"""The operator 20261221: Fireball is a level 18-19 tactic; at 20 he gets other spells."""
from wotlkbuddy.combat.bolt_choice import harder_bolt, improved_frostbolt_points


def test_the_bolts_leapfrog_with_his_ranks():
    assert harder_bolt((145, 837), 16) == 'Frostbolt'      # demo 20261219-222115: Frostbolt chain
    assert harder_bolt((3140, 837), 19) == 'Fireball'      # demo 20261221-125252: Fireball
    assert harder_bolt((3140, 7322), 20) == 'Frostbolt'    # Frostbolt rank 4 at 20
    assert harder_bolt((8400, 7322), 24) == 'Fireball'     # Fireball rank 5 at 24
    assert harder_bolt((8400, 8406), 26) == 'Frostbolt'
    assert harder_bolt((3140,), 19) is None


def test_improved_frostbolt_comes_first_in_the_talent_plan():
    assert improved_frostbolt_points(9) == 0
    assert improved_frostbolt_points(12) == 3
    assert improved_frostbolt_points(19) == 5


def test_the_rotation_follows_the_harder_bolt():
    from types import SimpleNamespace as NS
    from wotlkbuddy.combat.rotation import Ability
    from wotlkbuddy.combat.runtime import harder_bolt_first
    from wotlkbuddy.combat.mage_profile import MAGE
    fire, frost = Ability(3140, 'Fireball', '2', in_range=True), Ability(7322, 'Frostbolt', '5', in_range=True)
    at20 = harder_bolt_first(MAGE.rotation, (fire, frost), 20)
    top = min((r for r in at20.rules if r.spell_name in ('Fireball', 'Frostbolt')), key=lambda r: r.priority)
    assert top.spell_name == 'Frostbolt'
    old = Ability(837, 'Frostbolt', '5', in_range=True)
    assert harder_bolt_first(MAGE.rotation, (fire, old), 19) is MAGE.rotation
    opening = harder_bolt_first(MAGE.opening, (fire, frost), 20)
    assert min(opening.rules, key=lambda r: r.priority).spell_name == 'Frostbolt'
