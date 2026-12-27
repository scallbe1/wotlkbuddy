"""Run 20261227-040901: Thunder Bluff three times, with the Hearthstone ready and a road to Orgrimmar."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import roads
from wotlkbuddy.questing import session_training as st, trainer_eligibility as te

ASTRANAAR, INN = Vec3(2607.7, -458.1, 106.6), Vec3(2341, -2566, 102)
PEPHREDO, URSYN, JENEU = Vec3(1473.6, -4218.6, 43.3), Vec3(-948.7, 248.4, 97.2), Vec3(3355, 1033, 6)


class Mesh:
    """Short straight steps; the way up to Thunder Bluff is a lift."""
    def raw(self, a, b):
        if b.distance_to(URSYN) < 200:
            return [a, Vec3(-1314.9, 181.9, 68.8), Vec3(-1307.4, 177.7, 130.3), b]
        return [a, b] if a.distance_to(b) <= 400 else [a]

    def find_path(self, map_id, a, b, *, smooth=True):
        return roads.along_road(map_id, a, b, self.raw) or self.raw(a, b)


def state(cooldown=0):
    return NS(player=NS(level=26, guid='me'), resources=NS(race_token='Scourge', money_copper=1),
              hearth=NS(cooldown_remaining=cooldown, bind_name='x'))


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.hearth_travel.bound_anchor', lambda *a: (1, INN))
    monkeypatch.setattr('wotlkbuddy.questing.teleport.castable', lambda s: ())
    return NS(position=ASTRANAAR, map_id=1)


def trainer(name, where):
    return NS(name=name, entry=1, position=where)


@pytest.mark.parametrize('cooldown', [0, 900])
def test_the_trainer_he_can_get_to(world, cooldown):
    ursyn, pephredo = trainer('Ursyn', URSYN), trainer('Pephredo', PEPHREDO)
    known, rest = te.by_travel_time((ursyn, pephredo), state=state(cooldown), where=world, nav=Mesh(),
                                    driver=NS(hearth_memory={}), spawns=None)
    assert known == (pephredo,) and rest == ()


def test_one_trip_over_two_roads():
    way = Mesh().find_path(1, JENEU, PEPHREDO)
    assert way[-1] == PEPHREDO and 9000 < roads.yards(way) < 12000
    assert min(p.distance_to(Vec3(2310.5, -2554.7, 102.2)) for p in way) < 300      # by the crossing outside it
    assert max(a.distance_to(b) for a, b in zip(way[1:], way[2:-1])) < 120
    from wotlkbuddy.live.world_travel import validate_nav_path
    assert validate_nav_path(way, JENEU, PEPHREDO, max_step=18.)


def test_roads_that_do_not_meet_give_nothing(monkeypatch):
    line = lambda y: tuple(Vec3(x, y, 0) for x in range(0, 2000, 15))
    monkeypatch.setattr(roads, 'roads', lambda m: (line(0), line(500)))
    assert roads.along_road(987, Vec3(0, 0, 0), Vec3(1990, 500, 0), Mesh().raw) is None


@pytest.mark.parametrize('ready,first', [('Je\'neu', True), (None, False)])
def test_a_nearer_hand_in_comes_before_the_trainer(monkeypatch, world, ready, first):
    monkeypatch.setattr(te, 'widening_trainers', lambda **k: ((), (trainer('Pephredo', PEPHREDO),)))
    asked = []
    monkeypatch.setattr(st, 'nearer_hand_in', lambda a, p, l, distance: asked.append(distance) or ready)
    assert st.hand_in_first(NS(), quest_profile=None, profiles_root=None, location=lambda: (state(), world),
                            cap=state, driver=NS(), nav=None, db=None, goal=None, log=lambda _: None) is first
    assert 3500 < asked[0] < 4500
