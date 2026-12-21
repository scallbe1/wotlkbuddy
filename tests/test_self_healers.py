"""Self-healing casters above his level are not fights he can win yet (live 20261221-043443)."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat.mob_roles import heals_itself
from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy


def test_healing_wave_heals_itself_a_ward_does_not():
    assert heals_itself(1908)          # Vile Fin Oracle: Healing Wave
    assert not heals_itself(1909)      # Vile Fin Lakestalker: Healing Ward
    assert not heals_itself(1889)      # Dalaran Wizard: no heal


def test_an_oracle_above_his_level_is_avoided_at_or_below_it_is_not():
    player = NS(level=18, max_health=307)
    oracle = lambda level: NS(entry=1908, level=level, classification='normal', health=433)
    assert unwinnable_enemy(player, oracle(20))
    assert unwinnable_enemy(player, oracle(19))
    assert not unwinnable_enemy(player, oracle(18))
    assert not unwinnable_enemy(player, NS(entry=1909, level=19, classification='normal', health=404))


def test_a_small_healer_above_his_level_is_still_a_fight():
    # Scarlet Friars (90 health) are sheeped or burned down at level 8.
    player = NS(level=8, max_health=162)
    assert not unwinnable_enemy(player, NS(entry=1538, level=9, classification='normal', health=90))
