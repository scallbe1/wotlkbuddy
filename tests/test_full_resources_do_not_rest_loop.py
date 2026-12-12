"""Live 20261212-020833: 613 'restore health and mana' refusals in a row at
full health and mana, because a pack of three needed a potion or bandage."""
from types import SimpleNamespace as NS
from wotlkbuddy.questing.threat_scan import rest_can_help


def state(hp, mana):
    return NS(player=NS(health=hp, max_health=362), resources=NS(mana=mana, max_mana=966))


def test_resting_cannot_help_at_full_health_and_mana():
    assert not rest_can_help(state(362, 954))


def test_resting_helps_when_hurt_or_low_on_mana():
    assert rest_can_help(state(200, 954))
    assert rest_can_help(state(362, 500))
    assert rest_can_help(NS(player=NS(health=362, max_health=362), resources=None))
