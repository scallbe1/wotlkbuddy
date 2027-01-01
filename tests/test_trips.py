"""The operator 20270101: 'maximize the use of hearthstones and flights to minimize time traveling'."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import trips

RAPTORS, TAURAJO, CROSSROADS = Vec3(-2027, -3258, 92), Vec3(-2380, -1890, 96), Vec3(-440, -2600, 96)


@pytest.fixture(autouse=True)
def known(monkeypatch):
    yards = TAURAJO.distance_to(CROSSROADS)
    cost = 7*(25+yards/28)
    monkeypatch.setattr(trips, '_now', NS(map_id=1, home=None, hops=(
        (TAURAJO, CROSSROADS, cost), (CROSSROADS, TAURAJO, cost))))


def test_a_flight_counts_as_the_yards_he_would_run_meanwhile():
    assert trips.yards(CROSSROADS, TAURAJO) < 750 < CROSSROADS.distance_to(TAURAJO)
    assert trips.yards(RAPTORS, TAURAJO) == RAPTORS.distance_to(TAURAJO)
    with trips.on_foot():
        assert trips.yards(CROSSROADS, TAURAJO) == CROSSROADS.distance_to(TAURAJO)
    assert trips.way(CROSSROADS, TAURAJO)[1] == ((CROSSROADS, CROSSROADS), (TAURAJO, TAURAJO))


def test_first_to_taurajo_and_on_by_air():
    """Live 20270101-202856: Jorn Skyseer and Stolen Silver, both level 18; he walked to the Crossroads first."""
    stops = {3261: (TAURAJO, 18), 3281: (CROSSROADS, 18)}
    assert trips.first_stop(RAPTORS, stops, 400.) == 3261
    trips._now.home = CROSSROADS                    # the Hearthstone is ready: there first, and the flight after it
    assert trips.first_stop(RAPTORS, stops, 400.) == 3281
    trips._now.home = None
    assert trips.first_stop(RAPTORS, {**stops, 3281: (CROSSROADS, 16)}, 400.) == 3281       # two levels lower


def test_what_he_can_fly_is_learned_from_the_realms_flights(monkeypatch):
    node = lambda at: NS(position=at, map_id=1, supports=lambda team: True)
    network = NS(nodes={1: node(TAURAJO), 2: node(CROSSROADS), 3: node(RAPTORS)}, direct_options=lambda n, *a, reserve: (
        NS(destination=3-n, yards=2000.),) if n < 3 else ())
    state = NS(resources=NS(money_copper=900, race_token='Scourge'), hearth=NS(cooldown_remaining=60))
    driver = NS(flight_memo={'catalog': (network, None), 'db': object(), 'known': {1, 2}})
    trips.learn(state, NS(map_id=1, position=RAPTORS), driver=driver, spawns=None)
    assert [h[2] for h in trips._now.hops] == [7*(25+2000/28)]*2 and trips._now.home is None
    trips.learn(state, NS(map_id=1, position=RAPTORS), driver=NS(), spawns=None)
    assert trips._now.hops == ()
