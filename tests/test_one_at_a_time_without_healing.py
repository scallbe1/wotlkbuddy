"""Live 20261212-071509: 7 of 8 deaths were 2-3 enemies pulled together after
the potions and bandages were gone."""
from types import SimpleNamespace as NS
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy, one_at_a_time


def state(bandages=0):
    return NS(player=NS(level=18), mage_supplies=NS(bandage_totals=(bandages,)+(0,)*13),
              potion_inventory=NS(stacks=()))


def moonrage(guid, level=13):
    return Enemy(guid, 1782, 'Moonrage Darksoul', Vec3(0, 0, 0), level, 'normal', 273)


def test_two_enemies_wait_when_nothing_heals():
    notes = []
    assert one_at_a_time(state(), (moonrage('a'), moonrage('b')), notes.append)
    assert 'no potion or bandage left' in notes[0]


def test_one_enemy_or_a_bandage_or_gray_adds_still_fight():
    assert not one_at_a_time(state(), (moonrage('a'),))
    assert not one_at_a_time(state(bandages=3), (moonrage('a'), moonrage('b')))
    assert not one_at_a_time(state(), (moonrage('a'), moonrage('b', level=12)))
