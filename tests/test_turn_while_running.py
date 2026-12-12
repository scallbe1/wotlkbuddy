"""Living travel keeps W held through bends, turning as it runs."""
from math import atan2, cos, sin
from types import SimpleNamespace

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES
from wotlkbuddy.live.travel_forward import ghost_route_burst

FWD = _MOVEMENT_SCANCODES['forward']
LEFT, RIGHT = _MOVEMENT_SCANCODES['turn-left'], _MOVEMENT_SCANCODES['turn-right']


class Runner:
    def __init__(self, facing=0.0):
        self.t, self.x, self.y, self.facing = 0., 0., 0., facing
        self.keys, self.forward_time = set(), 0.

    def key_down(self, key):
        self.keys.add(key)

    def key_up(self, key):
        self.keys.discard(key)

    def sleep(self, seconds):
        self.t += seconds
        if LEFT in self.keys:
            self.facing += 3.*seconds
        if RIGHT in self.keys:
            self.facing -= 3.*seconds
        if FWD in self.keys:
            self.forward_time += seconds
            self.x += 7*seconds*cos(self.facing)
            self.y += 7*seconds*sin(self.facing)

    def observe(self, *args):
        return SimpleNamespace(position=Vec3(self.x, self.y, 0), x=self.x, y=self.y, z=0.,
                               facing_rad=self.facing, map_id=0, player_guid='me'), False

    def burst(self, path):
        return ghost_route_burst(self.observe()[0], path, 1, None, guard=lambda: None,
                                 fast_observe=self.observe, expected_map_id=0, guid='me',
                                 now=lambda: self.t, travel_input=self, arrival_yards=1.8,
                                 right_sign=-1, turn_rate=3., sleep=self.sleep, living=True)


def test_living_runner_starts_and_rounds_a_45_degree_bend_without_stopping():
    runner = Runner()
    path = (Vec3(0, 0, 0), Vec3(20, 20, 0), Vec3(40, 20, 0), Vec3(60, 40, 0))
    index, steering, reason = runner.burst(path)
    assert not reason and steering > 0
    assert index >= 3                      # passed two bends with W held
    assert runner.forward_time > 0.9*runner.t
    assert not runner.keys


def test_living_runner_still_stops_for_a_hairpin():
    runner = Runner(facing=atan2(1, 0)+2.5)
    assert runner.burst((Vec3(0, 0, 0), Vec3(0, 30, 0))) is None
