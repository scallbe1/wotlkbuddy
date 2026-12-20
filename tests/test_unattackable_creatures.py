"""Live 20261220-212121: a caged Captive Abomination stopped two Undercity walks."""
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_position import (NearbyCreature, creature_relation, passive_creature,
                                            unattackable_entries)


def caged(entry=5687, faction=233):
    return NearbyCreature('0xF13000163701C100', entry, Vec3(1690., 300., -62.), 833, faction, 20, 5)


def test_a_creature_players_cannot_attack_is_never_an_enemy():
    assert 5687 in unattackable_entries()
    assert creature_relation(caged(), race_token='Scourge') == 'neutral'
    assert passive_creature(caged(), race_token='Scourge')


def test_quest_kill_targets_stay_attackable_even_when_they_start_immune():
    # Kill targets made attackable by their quest's script are left out of the list.
    from importlib import resources
    head = resources.files('wotlkbuddy.navigation').joinpath('unattackable_creatures.txt')
    assert head.read_text('utf-8').startswith('# Creatures a player cannot attack')
    assert 1779 not in unattackable_entries()     # Moonrage Glutton, an ordinary enemy
