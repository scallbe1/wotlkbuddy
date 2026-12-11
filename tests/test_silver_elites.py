"""Only gold-dragon elites are avoided on sight; silver portraits are fought."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy

PLAYER = NS(level=18, max_health=362)


def mob(classification, level=14, health=900):
    return NS(entry=1971, classification=classification, level=level, health=health)


def test_silver_elites_are_winnable_at_questing_level():
    assert not unwinnable_enemy(PLAYER, mob('rareelite'))   # Ivar the Foul
    assert not unwinnable_enemy(PLAYER, mob('rare'))


def test_gold_elites_and_bosses_are_still_avoided():
    assert unwinnable_enemy(PLAYER, mob('elite'))
    assert unwinnable_enemy(PLAYER, mob('worldboss'))


def test_a_silver_elite_still_fails_the_level_and_health_checks():
    assert unwinnable_enemy(PLAYER, mob('rareelite', level=21))
    assert unwinnable_enemy(PLAYER, mob('rareelite', health=1200))
