"""The operator 20270101: 'why are we walking 1613 yards to Makaba Flathoof?'"""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import crowd_model
from wotlkbuddy.questing.hearth_travel import DEATH_SECONDS, RUN_YARDS_PER_SECOND, route_danger


@pytest.mark.parametrize('camp,dies', [(20., False), (350., True), (690., False)])
def test_the_camp_he_stands_in_is_no_death_on_the_way_out(monkeypatch, camp, dies):
    spawn = (11913, camp, 0., 0.)

    class Camp:
        def __init__(self, *a):
            pass

        def fights(self, points):
            return {spawn}

        def unwinnable(self, s):
            return True
    monkeypatch.setattr(crowd_model, 'Crowd', Camp)
    cost = route_danger(NS(player=NS(level=20), resources=NS(race_token='Scourge')), 1)
    way = [Vec3(0., 0., 0.), Vec3(700., 0., 0.)]
    assert (cost(way) >= DEATH_SECONDS*RUN_YARDS_PER_SECOND) is dies
