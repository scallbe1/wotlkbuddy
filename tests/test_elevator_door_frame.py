"""Live 20261218-174923: stuck on the right frame of the Undercity lift door."""
from math import cos, sin
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import elevator_ride
from wotlkbuddy.questing.elevator_ride import RideIO, step_to


class Frame:
    """Forward is blocked while he stands right of the doorway axis (y < -.3)."""

    def __init__(self):
        self.p, self.facing, self.t, self.keys = Vec3(0., -.8, 0.), 0., 0., set()

    def step(self, dt):
        self.t += dt
        x, y = self.p.x, self.p.y
        if 0x1E in self.keys:
            self.facing += 3.14159*dt
        if 0x20 in self.keys:
            self.facing -= 3.14159*dt
        if 0x11 in self.keys and not (x > 1.5 and y < -.3):
            x, y = x+7*dt*cos(self.facing), y+7*dt*sin(self.facing)
        if 0x1F in self.keys:
            x -= 7*dt*cos(self.facing)
        if 0x10 in self.keys:
            y += 7*dt
        if 0x12 in self.keys:
            y -= 7*dt
        self.p = Vec3(x, y, 0.)

    def io(self):
        kb = NS(key_down=self.keys.add, key_up=self.keys.discard)
        return RideIO(pose=lambda: None, position=lambda: (self.p, self.facing),
                      guard=lambda: None, keyboard=kb, now=lambda: self.t, sleep=self.step)


def test_snag_backs_off_and_side_steps_through_the_doorway():
    frame, logs = Frame(), []
    assert step_to(frame.io(), Vec3(6., -.2, 0.), arrive=1.0, deadline=30, log=logs.append)
    assert any('backing off a step and side-stepping left' in line for line in logs)
