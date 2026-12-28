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


def test_he_keeps_clear_of_a_silver_elite_he_cannot_win():
    """Live 20261228-190055: Sister Riven, 54 yards from the harpy he opened on, joined and killed him."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.elite_avoidance import patrol_relevant
    him = NS(level=29, max_health=683)

    def seen(health, rank='unknown'):
        return NS(entry=5930, level=28, health=health, classification=rank, position=Vec3(54, 0, 0))
    assert patrol_relevant(him, seen(2196), Vec3(0, 0, 0)) and patrol_relevant(him, seen(2196, 'rareelite'), Vec3(0, 0, 0))
    assert not patrol_relevant(him, seen(1500, 'rareelite'), Vec3(0, 0, 0))     # one he can win is a target
