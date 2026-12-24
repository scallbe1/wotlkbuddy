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
from wotlkbuddy.questing.combat import next_kill_objective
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
    run = lambda: rc.clear_for_quest(services, NS(quests=(spec,)), 516, next_kill_objective, driver=scene.driver, nav=scene.clear.nav,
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


def test_the_cave_route_keeps_away_from_the_gully_that_has_no_way_out():
    """Live 20261223-162310: the route led to a Drudger down there; he could not walk out again."""
    route = rc.route_past(0, [GUARDIAN])
    assert route.hole and route.out
    gap = min(s.point.distance_to(h) for s in route for h in route.hole)
    assert gap >= 4.
    clear = rc.Clear(route, driver=NS(), nav=None, travel=None, sample=None, sleep=None, log=None)
    assert clear.in_the_hole(Vec3(-308.16, 967.10, 127.09)) and clear.in_the_hole(Vec3(-301.87, 968.68, 128.21))
    assert not any(clear.in_the_hole(s.point) for s in route) and not clear.in_the_hole(route.out[-1])


class Ledge:
    """A keyboard and a hole: W walks where he last faced, and only a jump gets him over the edge."""

    def __init__(self, me, edge):
        self.me, self.edge, self.aim, self.down, self.jumped = me, edge, me, set(), False
        self.events = []

    def key_down(self, scan):
        self.down.add(scan)
        self.events.append(scan)

    def key_up(self, scan):
        self.down.discard(scan)

    def sleep(self, seconds):
        from wotlkbuddy.live.control import JUMP_SCANCODE, _MOVEMENT_SCANCODES
        self.jumped = self.jumped or JUMP_SCANCODE in self.down
        if _MOVEMENT_SCANCODES['forward'] in self.down:
            there = self.me.step_towards(self.aim, min(7. * seconds, self.me.distance_to(self.aim)))
            self.me = there if there.x <= self.edge or self.jumped else Vec3(self.edge, self.me.y, self.me.z)


def in_a_hole(monkeypatch):
    route = rc.Route([rc.Stop(Vec3(30., 0., 2.)), rc.Stop(Vec3(34., 0., 2.))])
    route.hole = tuple(Vec3(2. * i, 0., 0.) for i in range(11))
    route.out = (Vec3(0., 0., 0.), Vec3(10., 0., 0.), Vec3(18., 0., 0.), Vec3(26., 0., 2.))
    game = Ledge(Vec3(3., 0., 0.), 20.5)
    seq = [0]

    def sample():
        seq[0] += 1
        return NS(sequence=seq[0], player=NS(in_combat=False)), NS(position=game.me, map_id=0)

    def face(point, **k):
        game.aim = point
    monkeypatch.setattr('wotlkbuddy.live.face_point.face_point', face)
    driver = NS(keyboard=game, combat_position=None, emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True)
    return game, rc.Clear(route, driver=driver, nav=None, travel=None, sample=sample, sleep=game.sleep,
                          log=lambda m: None)


def test_he_walks_to_the_ledge_and_jumps_out(monkeypatch):
    game, clear = in_a_hole(monkeypatch)
    clear.climb_out(game.me)
    assert game.me.x > 22. and not clear.in_the_hole(game.me) and not game.down


def test_a_ledge_he_cannot_jump_is_said_so_and_no_key_stays_down(monkeypatch):
    game, clear = in_a_hole(monkeypatch)
    monkeypatch.setattr(clear, 'jump_to', lambda point: None)
    with pytest.raises(LiveControlError, match='jump out'):
        clear.climb_out(game.me)
    assert not game.down


def test_running_at_a_wall_ends_the_climb_and_not_the_evening(monkeypatch):
    """The walk breaks off a few yards on, again and again; each looked like progress."""
    scene = Scene(monkeypatch, [], route=CORRIDOR)
    walks = []

    def shuffle(path, **k):
        walks.append(1)
        scene.me = Vec3(8. + len(walks) % 2 * 3., 0., 0.)
        return NS(stopped_reason='Backtracked but fresh Detour route unavailable')
    scene.clear.travel = shuffle
    with pytest.raises(LiveControlError, match='no further'):
        scene.clear.run(0)
    assert len(walks) <= rc.STUCK_WALKS + 3
