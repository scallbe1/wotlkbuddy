"""Generic elevators: game data, matrix pose, and a simulated ride."""
from math import cos, hypot, sin
from types import SimpleNamespace

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.elevator import (
    Elevator, PlatformPose, Stop, attached, elevator_crossings, first_crossing,
    load_doors, load_elevators, pose_from_matrix, to_world)
from wotlkbuddy.questing import elevator_ride
from wotlkbuddy.questing.elevator_ride import (
    ElevatorFailed, RideIO, elevator_source, ride_crossing, walk_with_elevator)
from wotlkbuddy.questing.npc_visit import verified_npc_route

UP = Vec3(1596.09, 279.55, 55.34)
MID = Vec3(1596.14, 292.63, 7.04)
DOWN = Vec3(1596.15, 304, -41.42)


def test_game_data_has_elevators_outside_undercity():
    elevators = load_elevators()
    maps = {e.map_id for e in elevators}
    assert {0, 1} <= maps                      # Eastern Kingdoms and Kalimdor
    lift = next(e for e in elevators if e.entry == 20649)
    assert [round(s.z, 2) for s in lift.stops] == [-40.78, 55.72]
    assert all(4000 <= s.hold_ms <= 6000 for s in lift.stops)
    assert lift.half_x > 7 and lift.period_ms == 16667
    assert any(d.entry == 20651 for d in load_doors())
    # Doors and gates do not travel far enough to be elevators.
    assert not any(e.entry in (20650, 20651) for e in elevators)


@pytest.mark.parametrize('reverse', [False, True])
def test_mid_shaft_vertices_are_one_ride_on_the_right_elevator(reverse):
    route = [UP, MID, DOWN][::-1 if reverse else 1]
    crossing = elevator_source(route, route[0], route[-1], 0)
    assert crossing.elevator.entry == 20649
    assert (crossing.start.z > crossing.end.z) is not reverse
    assert verified_npc_route(route, route[0], route[-1], map_id=0) == tuple(route)
    assert elevator_source(route, route[0], route[-1], 1) is None
    assert elevator_source(route[:1], route[0], route[0], 0) is None


def test_other_shaft_matches_its_own_elevator():
    upper, lower = Vec3(1555.60, 240.71, 55.36), Vec3(1532.10, 240.73, -41.24)
    crossing = first_crossing([upper, lower], 0)
    assert crossing.elevator.entry == 20655
    unknown = [Vec3(0, 0, 100), Vec3(1, 0, 0)]
    assert elevator_crossings(unknown, 0) == [None]


def test_waiting_and_exit_points_clear_platform_and_doors():
    crossing = first_crossing([UP, MID, DOWN], 0)
    lift = crossing.elevator
    upper = lift.landing(UP, UP.z, elevator_ride.WAIT_MARGIN)
    lower = lift.landing(DOWN, DOWN.z, elevator_ride.EXIT_MARGIN)
    # Outside the 7.8-yard platform, and past the doors at y 282.7 / 302.4.
    assert upper.y < 282.74-1 and abs(upper.x-lift.x) < 1
    assert lower.y > 302.40+1
    # A door of another shaft far along the same line is ignored.
    assert upper.y > 270


def test_matrix_pose_accepts_either_layout_and_rejects_garbage():
    lift = next(e for e in load_elevators() if e.entry == 20655)
    row = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, lift.x, lift.y, 10.0, 1]
    assert pose_from_matrix(row, lift).position == Vec3(lift.x, lift.y, 10.0)
    column = [1, 0, 0, lift.x, 0, 1, 0, lift.y, 0, 0, 1, 10.0, 0, 0, 0, 1]
    assert pose_from_matrix(column, lift).z == 10.0
    assert pose_from_matrix([0.0]*16, lift) is None
    assert pose_from_matrix(row[:14]+[500.0, 1], lift) is None


def test_platform_frame_converts_back_to_world():
    pose = PlatformPose(1596.15, 291.8, 55.72, 1.5708)
    local = Vec3(4.0, 0.0, -.46)
    assert attached(local, pose) and not attached(Vec3(1590, 290, 55), pose)
    point, facing = to_world(local, 0.0, pose)
    assert abs(point.x-1596.15) < .01 and abs(point.y-295.8) < .01
    assert abs(point.z-55.26) < .01 and abs(facing-1.5708) < 1e-6


class Shaft:
    """A simulated elevator: holds at each stop, travels between them."""

    def __init__(self, lift, travel=3.3, offset=0.0, readable=True):
        self.lift, self.travel, self.t, self.readable = lift, travel, offset, readable
        self.keys, self.on = set(), False
        self.player = None
        self.facing = 0.0

    def z_at(self, t):
        stops = self.lift.stops
        period = sum(s.hold_ms/1000+self.travel for s in stops)
        t %= period
        for index, stop in enumerate(stops):
            if t < stop.hold_ms/1000:
                return stop.z
            t -= stop.hold_ms/1000
            if t < self.travel:
                nxt = stops[(index+1) % len(stops)]
                return stop.z+(nxt.z-stop.z)*t/self.travel
            t -= self.travel
        return stops[0].z

    def pose(self):
        if not self.readable:
            return None
        return PlatformPose(self.lift.x, self.lift.y, self.z_at(self.t), self.lift.orientation)

    def inside(self, point):
        return hypot(point.x-self.lift.x, point.y-self.lift.y) <= self.lift.half_x

    def step(self, seconds):
        for _ in range(max(1, int(seconds/.01))):
            dt = seconds/max(1, int(seconds/.01))
            self.t += dt
            z = self.z_at(self.t)
            p = self.player
            if 0x1E in self.keys:
                self.facing += 3.14159*dt
            if 0x20 in self.keys:
                self.facing -= 3.14159*dt
            if 0x11 in self.keys:
                p = Vec3(p.x+7*dt*cos(self.facing), p.y+7*dt*sin(self.facing), p.z)
            if self.on:
                p = Vec3(p.x, p.y, z+.5)
                if not self.inside(p):
                    self.on = False
            elif self.inside(p):
                if abs(p.z-.5-z) <= 1:
                    self.on = True
                else:
                    p = Vec3(p.x, p.y, -500.0)      # walked into an empty shaft
            self.player = p

    def position(self):
        if not self.on:
            return self.player, self.facing
        pose = self.pose()
        c, s = cos(-pose.yaw), sin(-pose.yaw)
        dx, dy = self.player.x-pose.x, self.player.y-pose.y
        return Vec3(dx*c-dy*s, dx*s+dy*c, self.player.z-pose.z), self.facing-pose.yaw

    def io(self):
        shaft = self
        keyboard = SimpleNamespace(key_down=lambda k: shaft.keys.add(k),
                                   key_up=lambda k: shaft.keys.discard(k))
        return RideIO(pose=self.pose, position=self.position, guard=lambda: None,
                      keyboard=keyboard, now=lambda: shaft.t, sleep=self.step)


@pytest.mark.parametrize('offset', [0.0, 2.0, 4.5, 7.0, 11.0])
@pytest.mark.parametrize('downward', [True, False])
def test_simulated_ride_boards_rides_and_steps_off(offset, downward):
    route = [UP, MID, DOWN] if downward else [DOWN, MID, UP]
    crossing = first_crossing(route, 0)
    shaft = Shaft(crossing.elevator, offset=offset)
    shaft.player = crossing.elevator.landing(crossing.approach, crossing.start.z+.5, elevator_ride.WAIT_MARGIN)
    shaft.facing = 1.0
    logs = []
    exit_at = ride_crossing(shaft.io(), crossing, seconds=90, log=logs.append)
    assert not shaft.on and abs(shaft.player.z-.5-crossing.end.z) < .01
    assert hypot(shaft.player.x-exit_at.x, shaft.player.y-exit_at.y) <= 1.3
    assert any('boarding' in line for line in logs)


def test_unreadable_platform_fails_without_moving():
    crossing = first_crossing([UP, MID, DOWN], 0)
    shaft = Shaft(crossing.elevator, readable=False)
    shaft.player = crossing.elevator.landing(UP, UP.z, elevator_ride.WAIT_MARGIN)
    start = shaft.player
    with pytest.raises(ElevatorFailed, match='not readable'):
        ride_crossing(shaft.io(), crossing, seconds=30, log=lambda _: None)
    assert shaft.player == start


def test_route_walks_to_the_stop_rides_and_replans_to_destination():
    lift = Elevator(1, 7, 0.0, 0.0, 0.0, 0.0, 3.0, 3.0, 10000,
                    (Stop(0.0, 5000), Stop(50.0, 5000)))
    import wotlkbuddy.questing.elevator_ride as module
    original = module.first_crossing
    module.first_crossing = lambda path, map_id: original(path, map_id, (lift,))
    try:
        start, top, bottom = Vec3(-20, 0, 50), Vec3(-4, 0, 50), Vec3(4, 0, 0)
        destination = Vec3(30, 0, 0)
        current, actions = [start], []
        snap = SimpleNamespace(truncated=False, player=SimpleNamespace(
            guid='me', dead=False, in_combat=False))

        def sample():
            p = current[0]
            return snap, SimpleNamespace(position=p, x=p.x, y=p.y, z=p.z, map_id=7)

        def walk(path, budget):
            current[0] = path[-1]
            actions.append(('walk', round(path[-1].x, 1)))
            return SimpleNamespace(stopped_reason='complete')

        def ride(*, crossing, **kw):
            actions.append(('ride', crossing.start.z, crossing.end.z))
            current[0] = Vec3(7, 0, 0)

        nav = SimpleNamespace(find_path=lambda m, a, b: [a, b])
        result = walk_with_elevator([start, top, bottom, destination], sample=sample, walk=walk,
                                    nav=nav, destination=destination, map_id=7, keyboard=None,
                                    pid=1, owner='me', remaining=300, log=lambda _: None,
                                    ride=ride, now=lambda: 0)
    finally:
        module.first_crossing = original
    assert result.stopped_reason == 'complete'
    assert actions == [('walk', -7.0), ('ride', 50.0, 0.0), ('walk', 30.0)]


def test_steep_edge_with_no_elevator_in_data_is_refused():
    route = [Vec3(0, 0, 100), Vec3(1, 0, 0)]
    with pytest.raises(LiveControlError, match='not in the elevator data'):
        walk_with_elevator(route, sample=None, walk=None, nav=None, destination=route[-1],
                           map_id=0, keyboard=None, pid=1, owner='me', remaining=300,
                           log=lambda _: None)


def lift_walk(stops):
    """The way to the lift, 200 yards: each stop is (yards further on, why he stopped)."""
    from wotlkbuddy.questing.elevator_ride import walk_delivery_legs
    here, tries, logs = [Vec3(0, 0, 0)], [], []
    snap = SimpleNamespace(truncated=False, player=SimpleNamespace(guid='me', dead=False, in_combat=False))

    def walk(path, budget):
        tries.append(path[0].x)
        if stops:
            yards, why, kind = stops.pop(0)
            here[0] = Vec3(here[0].x+yards, 0, 0)
            return SimpleNamespace(stopped_reason=why, interruption=kind)
        here[0] = path[-1]
        return SimpleNamespace(stopped_reason='complete')

    def straight(map_id, a, b):
        steps = max(1, int(a.distance_to(b)//10))
        return [Vec3(a.x+(b.x-a.x)*k/steps, 0, 0) for k in range(steps+1)]
    result = walk_delivery_legs(
        SimpleNamespace(find_path=straight), 1, here[0], Vec3(200, 0, 0), walk=walk, owner='me',
        sample=lambda: (snap, SimpleNamespace(position=here[0], x=here[0].x, y=0, z=0, map_id=1)),
        deadline=300, now=lambda: 0, log=logs.append, phase='Pre-elevator')
    return result.stopped_reason, tries


HERB = 'Threat scan changed player position; fresh Detour replan is required'


def test_a_herb_or_a_fight_on_the_way_to_the_lift_does_not_end_the_trip():
    # Live 20261228-190055: The Sacred Flame started over five times on the way to Thunder Bluff.
    turn = 'Turn key did not rotate toward waypoint'
    assert lift_walk([(40, HERB, None), (30, turn, 'turn'), (30, HERB, None)]) == ('complete', [0, 40, 70, 100])


def test_it_still_ends_when_he_gets_no_nearer_or_something_else_is_wrong():
    reason, tries = lift_walk([(0, HERB, None)]*50)
    assert reason == HERB and len(tries) < 6
    assert lift_walk([(40, 'Escape pressed', None)]) == ('Escape pressed', [0])


def test_a_step_down_beside_the_shaft_is_off_the_lift():
    """Live 20261230-174404: off the platform into a dip six yards lower, and he pushed at its wall for 110 seconds."""
    crossing = first_crossing([UP, MID, DOWN], 0)
    shaft = Shaft(crossing.elevator)
    shaft.player = crossing.elevator.landing(crossing.approach, crossing.start.z+.5, elevator_ride.WAIT_MARGIN)
    step = shaft.step

    def into_the_dip(seconds):
        before = shaft.player
        step(seconds)
        if not shaft.on and abs(before.z-crossing.end.z) < 8:
            low = crossing.end.z-6
            shaft.player = Vec3(before.x, before.y, low) if before.z == low else Vec3(shaft.player.x, shaft.player.y, low)
    shaft.step = into_the_dip
    ride_crossing(shaft.io(), crossing, seconds=130, log=lambda _: None)
    assert not shaft.on and shaft.player.z == crossing.end.z-6 and shaft.t < 45
