"""He turns to face an object before probing the screen for it."""
from math import atan2
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.face_point import face_point
from wotlkbuddy.live.world_mouse import world_mouse_probe_points


class Keys:
    def __init__(self, body):
        self.body, self.down = body, None

    def key_down(self, scan):
        self.down = scan

    def key_up(self, scan):
        from wotlkbuddy.live.control import _MOVEMENT_SCANCODES
        turn = 1 if scan == _MOVEMENT_SCANCODES['turn-left'] else -1
        self.body.facing += turn * 3.0 * self.body.last


def test_he_turns_until_the_point_is_ahead():
    # Live 20261213-223711: the Cantation sat beside him and every probe missed.
    body = NS(facing=0.0, last=0.0)
    keys = Keys(body)

    def sleep(s):
        body.last = s
    state = NS(player=NS(guid='p', dead=False))
    where = lambda s: NS(map_id=0, x=0., y=0., position=Vec3(0, 0, 0), facing_rad=body.facing)
    target = Vec3(0, 3, 0)
    face_point(target, capture=lambda: state, keyboard=keys, position=where,
               stop_requested=lambda: False, sleep=sleep)
    assert abs(body.facing - atan2(3, 0)) < .15


def test_the_probe_looks_down_the_centre_line_first():
    points = world_mouse_probe_points()
    assert (.5, .78) in points[:30] and len(points) == len(set(points))


def test_every_probe_point_is_inside_the_safe_scan_area():
    # Live 20261213-225924: the new centre column reached y=0.90 and the
    # mouse guard (0.16..0.84) stopped the run.
    assert all(.12 <= x <= .88 and .16 <= y <= .84 for x, y in world_mouse_probe_points())
