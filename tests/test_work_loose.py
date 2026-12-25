"""Live 20261225-194753: three minutes against a young pine until he died, and his ghost at the next one."""
from math import cos, hypot, pi, sin
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import JUMP_SCANCODE, _MOVEMENT_SCANCODES
from wotlkbuddy.live.travel_backtrack import backtrack_and_replan, work_loose
from wotlkbuddy.live.travel_motion import movement_pulse

TURN = {'backward': pi, 'strafe-left': pi/2, 'strafe-right': -pi/2, 'forward': 0.}


class Pine:
    """He faces it. `free` lists the ways out by key; `jump`: only with a jump."""

    def __init__(self, free=(), jump=False, dead=False, fight_after=None):
        self.free, self.jump, self.pressed, self.facing = free, jump, [], 0.
        self.me, self.fight_after = Vec3(0., 0., 0.), fight_after
        self.player = NS(dead=dead, in_combat=False)
        self.state = NS(current=NS(player=self.player), world=self.world(), moves=0, turns=0, strafes=0, recoveries=0,
                        waypoints=(Vec3(0., 0., 0.), Vec3(6., 0., 0.)), cautious=False, next_waypoint_index=1)

    def world(self):
        return NS(x=self.me.x, y=self.me.y, z=self.me.z, facing_rad=self.facing, position=self.me)

    def pulse(self, key, seconds, jump=False):
        self.pressed.append((key, jump))
        if key in TURN and (key in self.free or hypot(self.me.x, self.me.y) > .3) and (jump or not self.jump):
            a, d = self.facing+TURN[key], 7.*seconds
            self.me = Vec3(self.me.x+d*cos(a), self.me.y+d*sin(a), 0.)
        if self.fight_after and len(self.pressed) >= self.fight_after:
            self.player.in_combat = True
        return seconds

    def checked(self, *, observation=None, **_):
        return NS(player=self.player), self.world()

    def loose(self, **kw):
        self.said = []
        return work_loose(self.state, origin=Vec3(0., 0., 0.), pulse=self.pulse, sample=lambda: None,
                          checked=self.checked, guard=lambda: None, notify=self.said.append, sleep=lambda s: None,
                          right_sign=-1, **kw)


@pytest.mark.parametrize('way', ['backward', 'strafe-left', 'strafe-right'])
@pytest.mark.parametrize('jump', [False, True])
def test_whichever_way_is_free_he_finds_it(way, jump):
    pine = Pine((way,), jump)
    assert pine.loose() is True and hypot(pine.me.x, pine.me.y) >= 1.5
    assert way in pine.said[-1] and ('with a jump' in pine.said[-1]) is jump


def test_with_no_way_at_all_he_blinks_and_a_ghost_does_not(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.combat.blink.ready_blink', lambda state: 'ready')

    def blink(state):
        pine.me = Vec3(-20., 0., 0.)
    pine = Pine()
    assert pine.loose(blink=(None, blink)) is True and 'Blink' in pine.said[-1]
    pine = Pine(dead=True)
    assert pine.loose(blink=(None, blink)) is False and 'still stuck' in pine.said[-1]


def test_an_attack_ends_it_at_once():
    pine = Pine(fight_after=2)
    assert pine.loose() is False and len(pine.pressed) == 2


def test_the_walking_mesh_does_not_keep_him_at_the_tree():
    """It said no to every step, for he stood half a yard off it."""
    pine = Pine(('backward',))
    fresh = (Vec3(0., 0., 0.), Vec3(6., 3., 0.))
    said = []
    assert backtrack_and_replan(
        pine.state, 'no forward progress', replan_path=lambda a, b: (a, b), can_traverse=lambda a, b: False,
        max_recoveries=4, guard=lambda: None, recovery_locations=[], blocked_waypoints=[], blocked_edges=[],
        breadcrumbs=[Vec3(0., 0., 0.)], notify=said.append, right_sign=-1, turn_rate=3., pulse=pine.pulse,
        sample=lambda: (None, pine.world()), checked=pine.checked, destination=Vec3(6., 0., 0.), arrival_yards=1.8,
        validate_nav_path=lambda raw, a, b, max_step: fresh, route_reuses_collision=lambda *a: False,
        alternate_wall_route=Mock(return_value=None), sleep=lambda s: None) is True
    assert pine.me.x <= -1.5 and any('backward: loose' in m for m in said)


def test_the_jump_is_pressed_while_the_way_is_held():
    keys, clock = [], [0.]
    held = NS(key_down=lambda k: keys.append(('down', k)), key_up=lambda k: keys.append(('up', k)))

    def sleep(s):
        clock[0] += s
    movement_pulse('backward', .2, guard=lambda: None, now=lambda: clock[0], sleep=sleep, travel_input=held, jump=True)
    back = _MOVEMENT_SCANCODES['backward']
    assert keys == [('down', back), ('down', JUMP_SCANCODE), ('up', JUMP_SCANCODE), ('up', back)]
