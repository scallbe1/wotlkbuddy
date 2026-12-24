"""Live 20261224-192410, Durnholde Keep: up and down the only ramp for two minutes."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat import mage_tactics as mt
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.hunt_retry import STRAIGHT_TRIES, HuntRouteState, straight_on


def state(*killed):
    return NS(recent_kills=tuple((i, guid, 'Syndicate Watchman') for i, guid in enumerate(killed)))


def test_he_goes_straight_on_until_that_brings_nothing():
    routes, logs = HuntRouteState(), []
    go = lambda s, d: straight_on(s, routes, 'marlgen', d, logs.append)
    assert [go(state(), 70) for _ in range(STRAIGHT_TRIES + 1)] == [True] * STRAIGHT_TRIES + [False]
    assert go(state(), 70)                              # one look for another way, then again
    assert len(logs) == STRAIGHT_TRIES + 1


def test_a_kill_or_ground_gained_starts_the_count_again():
    routes = HuntRouteState()
    go = lambda s, d: straight_on(s, routes, 'marlgen', d, lambda _: None)
    for step in range(12):
        assert go(state(*(str(i) for i in range(step))), 70)
    routes = HuntRouteState()
    assert all(go(state(), 100 - 6 * step) for step in range(12))
    routes = HuntRouteState()                           # falling back and coming again is no progress
    assert [go(state(), d) for d in (70, 80, 70, 80)] == [True, True, True, False]


def mob(guid, x, on_him=True):
    return Enemy(guid, 2261, guid, Vec3(x, 0, 0), 21, 'normal', 500, on_him=on_him)


@pytest.mark.parametrize('others,cast', [((), False), ((mob('rogue', 5),), True), ((mob('idle', 5, False),), False)])
def test_with_two_more_on_him_nova_does_not_wait_for_the_sheep(monkeypatch, others, cast):
    sheep, watchman = mob('sheep', 3, False), mob('watchman', 3)
    me = NS(guid='me', target_guid='watchman', health=100, max_health=412)
    driver = NS(combat_position=lambda _: NS(position=Vec3(0, 0, 0)), awareness=NS(
        survey=lambda s, where, probe=False: (s, (watchman, sheep, *others), ())),
        linked_fight=mt.LinkedFight(watchman, sheep, None, mt.monotonic() + 20))
    assert bool(mt.emergency_nova(NS(player=me, combat_target=NS(entry_id=2261)), driver)) is cast
