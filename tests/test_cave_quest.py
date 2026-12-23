"""Beren's Peril, live 20261223-153853: he stood at the foot of the hill, 36 yards under the Guardian he wanted.

It stands in a cave whose mouth is on the other side. The point 32 yards short
of it was inside the rock, so every route was refused.
"""
from types import SimpleNamespace as NS

import pytest

from test_recorded_clear import CORRIDOR, Scene, mob
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import recorded_clear as rc, sight
from wotlkbuddy.questing.hunt_retry import in_the_open

GUARDIAN = Vec3(-290.4, 1044.4, 116.1)


@pytest.fixture(autouse=True)
def no_walls(monkeypatch):
    sight._sight.cache_clear(); sight._shot.cache_clear()
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    yield
    sight._sight.cache_clear(); sight._shot.cache_clear()


def test_a_standoff_inside_the_rock_becomes_the_spawn_itself():
    rock = Vec3(-262., 1060., 116.1)
    nav = lambda path, ground=GUARDIAN: NS(find_path=lambda m, a, b: path, nearest_point=lambda m, p: ground)
    assert in_the_open(nav([]), 0, rock, GUARDIAN) == GUARDIAN
    # On the hill above, joined only by the long way round to the mouth.
    assert in_the_open(nav([rock, Vec3(-450., 940., 100.), GUARDIAN]), 0, rock, GUARDIAN) == GUARDIAN
    assert in_the_open(nav([rock, GUARDIAN]), 0, rock, GUARDIAN) == rock
    # A spawn that is on no ground either says nothing: as before.
    assert in_the_open(nav([], None), 0, rock, GUARDIAN) == rock


def test_the_cave_route_goes_in_at_the_mouth_and_past_every_guardian():
    route = rc.route_past(0, [Vec3(-321.88, 1051.01, 118.25), Vec3(-288.23, 1024.13, 115.02)])
    assert route and route[0].point.distance_to(Vec3(-452., 944., 99.)) < 3.
    assert all(a.point.distance_to(b.point) <= 6. for a, b in zip(route, route[1:]))
    assert not rc.route_past(1, [GUARDIAN]) and not rc.route_past(0, [])
    assert not rc.route_past(0, [GUARDIAN, Vec3(500., 1600., 126.)])


def hunt(monkeypatch, scene, needed):
    """The quest's own counting: `needed` of whatever dies."""
    monkeypatch.setattr(rc, 'routes', lambda: (CORRIDOR,))
    spec = NS(quest_id=516, objectives=(NS(kind='KillMob', entry=1943, count=needed, hotspots=(Vec3(50., 0., 0.),)),))
    sample = scene.sample

    def capture():
        state = sample()[0]
        n = min(needed, len(scene.shots))
        state.quests = (QuestRecord(516, 21, n == needed, "Beren's Peril",
                                    (QuestObjective(1, n == needed, 'monster', f'Raging Rot Hide slain: {n}/{needed}'),)),)
        state.truncated, state.player.guid, state.player.dead = False, 'me', False
        return state
    walks = []

    def navigate(state, dest, camp_transit):
        walks.append(dest)
        scene.me = dest
    telemetry = NS(capture=capture, guid='me', log=lambda m: None, sleep=scene.wait,
                   now=lambda: scene.clock)
    services = NS(telemetry=telemetry, navigate=navigate, clear_remaining_aggro=scene.fight)
    run = lambda: rc.clear_for_kills(services, NS(quests=(spec,)), 516, driver=scene.driver, nav=scene.clear.nav,
                                     travel=scene.travel, world_position=lambda s: (1, sample()[1]))
    return services, walks, run


def test_he_walks_to_the_start_clears_and_stops_when_the_quest_has_enough(monkeypatch):
    scene = Scene(monkeypatch, [mob('a', 40.), mob('b', 65.), mob('c', 90.)], route=CORRIDOR)
    services, walks, run = hunt(monkeypatch, scene, needed=2)
    scene.me = Vec3(0., 300., 0.)
    run()
    assert walks == [CORRIDOR[0].point]
    assert [guid for guid, _ in scene.shots] == ['a', 'b']
    assert scene.me.x < 65.         # not one step further


def test_with_no_way_to_the_start_the_ordinary_hunt_goes_on(monkeypatch):
    scene = Scene(monkeypatch, [], route=CORRIDOR)
    services, _, run = hunt(monkeypatch, scene, needed=2)
    scene.me = Vec3(0., 300., 0.)

    def refuse(*a, **k):
        raise LiveControlError('Navmesh route does not reach the quest destination (partial path)')
    services.navigate = refuse
    run()

    def escape(*a, **k):
        raise LiveControlError('Escape pressed or WoW no longer has focus')
    services.navigate = escape
    with pytest.raises(LiveControlError):
        run()
