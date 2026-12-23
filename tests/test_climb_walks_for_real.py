"""The recorded climb through the real follow_world_path.

Live 20261223-151837: the climb asked for a look round every 2 yards, the
walking code takes 3 to 20, and the run ended after the first fight. Every other
test of the climb walks with a stand-in, which took any number.
"""
from types import SimpleNamespace as NS

import pytest

from test_fast_quest_navigation_v052 import ContinuousGame
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_travel import follow_world_path
from wotlkbuddy.questing import recorded_clear as rc, sight
from wotlkbuddy.questing.encounter import Enemy

WAY = tuple(rc.Stop(Vec3(12. + 4. * i, 18., 140.)) for i in range(10))


@pytest.fixture
def climb(monkeypatch):
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    sight._sight.cache_clear()
    game = ContinuousGame()
    game.enemies = ()
    driver = NS(keyboard=game, guard_routes={}, emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True, on_aggro=lambda s: s, combat_position=lambda s: game.sample()[1],
                awareness=NS(survey=lambda s, w, probe: (s, game.enemies, ())))
    game.looks = []
    clear = rc.Clear(WAY, driver=driver, nav=NS(find_path=lambda m, a, b: [a, b]), travel=follow_world_path,
                     sample=game.sample, sleep=game.sleep, log=lambda m: None, now=lambda: game.time)
    yield game, clear
    sight._sight.cache_clear()


@pytest.mark.parametrize('someone_ahead', (False, True))
def test_the_walking_code_takes_what_the_climb_asks_for(climb, someone_ahead):
    game, clear = climb
    if someone_ahead:       # near enough to notice him: he looks round more often
        game.enemies = (Enemy('g', 1943, 'Raging Rot Hide', Vec3(50., 22., 140.), 49, 'normal', 417),)
    path = [s.point for s in WAY]
    every = clear.look_every(path)

    def on_threat(state, where, legs):
        game.looks.append(where.x)
        return state
    assert clear.walk(path, 0, on_threat, every) == 'complete'
    assert abs(game.x - WAY[-1].point.x) <= 2.5
    assert len(game.looks) >= (7 if someone_ahead else 4)
    assert (every < 5.) is someone_ahead


def test_the_walk_back_to_eat_is_accepted_too(climb):
    game, clear = climb
    assert clear.walk([s.point for s in WAY[:4]], 0) == 'complete'
