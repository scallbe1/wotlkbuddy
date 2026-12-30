"""Ride any elevator in the game data: CopilotBuddy's HandleElevator loop.

CopilotBuddy (Styx/Logic/Pathing/MeshNavigator.cs) waits at the start of the
elevator link until the transport is level with it and has stopped, walks onto
it, waits until it has stopped level with the far end, then walks off and
replans. This module does the same with data from live/elevator.py, so no
shaft, floor or city is named here. The stop hold times from
TransportAnimation.dbc decide whether there is still time to board.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from math import atan2, cos, hypot, pi, sin
from types import SimpleNamespace
from typing import Callable

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.elevator import attached, first_crossing, to_world
from wotlkbuddy.live.transport_route import transport_edges
from wotlkbuddy.live.world_travel import MAX_PATH_POINTS, validate_nav_path

OFF_YARDS = 12.0         # stepped off into a dip beside the shaft: he is off all the same, and the way goes on
LEVEL_YARDS = 2.0        # CopilotBuddy: within 2 yards of the link height
STILL_YARDS = .05        # platform moved less than this between samples
SAMPLE_SECONDS = .2      # CopilotBuddy samples every 400 ms; boarding windows are short
WAIT_MARGIN = 4.0        # wait this far outside the footprint (clear of shaft doors)
EXIT_MARGIN = 3.0        # step this far past the footprint when leaving
RUN_YARDS = 7.0          # run speed, yards per second
TURN_RATE = pi           # keyboard turn speed, radians per second
RIDE_TRIES = 2
MAX_RIDES = 4            # elevators chained on one route
KEY_FORWARD, KEY_LEFT, KEY_RIGHT = 0x11, 0x1E, 0x20
KEY_BACK, KEY_STRAFE_LEFT, KEY_STRAFE_RIGHT = 0x1F, 0x10, 0x12
SNAG_YARDS = .25         # less than this over three forward pulses is a snag
SNAG_TRIES = 4


class ElevatorFailed(LiveControlError):
    """The elevator could not be boarded, ridden or left safely."""


@dataclass
class RideIO:
    """Live hooks; tests replace them with a simulated platform."""
    pose: Callable[[], object]          # PlatformPose or None
    position: Callable[[], tuple]       # (Vec3, facing) as the client reports them
    guard: Callable[[], None]           # raises when combat, death or focus loss
    keyboard: object
    now: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


def _world(io, pose):
    raw, facing = io.position()
    if pose is not None and attached(raw, pose):
        point, facing = to_world(raw, facing, pose)
        return point, facing, True
    return raw, facing, False


def _pulse(io, key, seconds):
    io.keyboard.key_down(key)
    try:
        io.sleep(max(.01, seconds))
    finally:
        io.keyboard.key_up(key)


def step_to(io, target, *, arrive, deadline, stop_when=lambda pose, on: False, log=lambda _: None):
    """Turn and run toward a world point; True on arrival, False if stopped.

    A forward run that makes no ground is a snag on the door frame, not a
    reason to keep pressing W: live 20261218-174923 stood against the right
    frame of the Undercity lift for both boarding windows. Back off a step,
    side-step (left first, then right) and try again.
    """
    pushes, last_gap, snags = 0, None, 0
    while io.now() < deadline:
        io.guard()
        pose = io.pose()
        point, facing, on = _world(io, pose)
        if stop_when(pose, on):
            return False
        dx, dy = target.x-point.x, target.y-point.y
        gap = hypot(dx, dy)
        if gap <= arrive:
            return True
        error = atan2(sin(atan2(dy, dx)-facing), cos(atan2(dy, dx)-facing))
        if abs(error) > .3:
            _pulse(io, KEY_LEFT if error > 0 else KEY_RIGHT, min(.25, abs(error)/TURN_RATE))
            continue
        if last_gap is None or last_gap-gap >= SNAG_YARDS:
            pushes, last_gap = 0, gap
        elif pushes >= 3 and snags < SNAG_TRIES:
            snags += 1
            side = KEY_STRAFE_LEFT if snags % 2 else KEY_STRAFE_RIGHT
            log(f'Snagged {gap:.1f}y short (door frame?); backing off a step and side-stepping '
                f'{"left" if side == KEY_STRAFE_LEFT else "right"} ({snags}/{SNAG_TRIES})')
            _pulse(io, KEY_BACK, .3)
            _pulse(io, side, .25)
            pushes, last_gap = 0, None
            continue
        elif pushes >= 6:
            return False            # nothing helps: live 20261230-174404 he pushed at a wall for 110 seconds
        pushes += 1
        _pulse(io, KEY_FORWARD, min(.3, gap/RUN_YARDS))
    return False


def wait_for_stop(io, stop, *, deadline, need_ms=0):
    """Wait until the platform is level with a stop and still; returns its pose.

    need_ms: time still needed after the wait. A stop seen too late in its
    hold (from the data) is skipped for the next one.
    """
    previous, still_since = None, None
    while io.now() < deadline:
        io.guard()
        pose = io.pose()
        if pose is None:
            raise ElevatorFailed('Elevator platform not readable from client memory')
        level = abs(pose.z-stop.z) <= LEVEL_YARDS
        still = previous is not None and abs(pose.z-previous.z) < STILL_YARDS
        if level and still:
            if still_since is None:
                still_since = io.now()
            if (io.now()-still_since)*1000+need_ms <= stop.hold_ms:
                return pose
        elif not still:
            still_since = None
        previous = pose
        io.sleep(SAMPLE_SECONDS)
    raise ElevatorFailed(f'Elevator did not stop at z {stop.z:.1f} in time')


def _board(io, crossing, deadline, log):
    elevator, start = crossing.elevator, crossing.start
    # Square up on the doorway axis first: the walk to the stop ends within
    # a yard or two of it, and a diagonal run from there clips the frame.
    wait_at = elevator.landing(crossing.approach, start.z, WAIT_MARGIN)
    step_to(io, wait_at, arrive=.5, deadline=min(deadline, io.now()+8), log=log)
    here, _, _ = _world(io, None)
    centre = Vec3(elevator.x, elevator.y, start.z)
    need = (hypot(here.x-centre.x, here.y-centre.y)/RUN_YARDS+1.)*1000
    pose = wait_for_stop(io, start, deadline=deadline, need_ms=need)
    log(f'Elevator level at z {pose.z:.1f}; boarding')
    # Walk to the middle of the platform, not just onto its edge: stopping
    # the moment he was 'on' left him at the doorway, where the moving car
    # did not carry him (live 20261213-231616: 'Not on the elevator when it
    # reached the far stop'). Stop early only when the car leaves.
    gone = lambda p, on: p is None or abs(p.z-start.z) > 1
    step_to(io, Vec3(pose.x, pose.y, start.z), arrive=1.0, deadline=deadline, stop_when=gone, log=log)
    pose = io.pose()
    point, _, on = _world(io, pose)
    if on:
        return True
    if abs(point.z-start.z) > LEVEL_YARDS*2:
        raise ElevatorFailed(f'Left the landing without boarding (z {point.z:.1f})')
    log('Elevator left before boarding; waiting for the next stop')
    return False


def _leave(io, crossing, exit_at, deadline, log):
    end = crossing.end
    pose = wait_for_stop(io, end, deadline=deadline)
    _, _, on = _world(io, pose)
    if not on:
        raise ElevatorFailed('Not on the elevator when it reached the far stop')
    log(f'Elevator stopped at z {pose.z:.1f}; stepping off')
    moving = lambda p, on: p is None or (on and abs(p.z-end.z) > 1)
    step_to(io, exit_at, arrive=1.2, deadline=deadline, stop_when=moving, log=log)
    point, _, on = _world(io, io.pose())
    return not on and abs(point.z-end.z) <= OFF_YARDS


def ride_crossing(io, crossing, *, seconds, log):
    """Board, ride and leave one elevator; returns the exit point."""
    elevator = crossing.elevator
    exit_at = elevator.landing(crossing.destination, crossing.destination.z, EXIT_MARGIN)
    deadline = io.now()+seconds
    for attempt in range(1, RIDE_TRIES+1):
        if not _board(io, crossing, deadline, log):
            continue
        for _ in range(RIDE_TRIES):
            if _leave(io, crossing, exit_at, deadline, log):
                log(f'Elevator ride complete (try {attempt})')
                return exit_at
            log('Elevator moved before stepping off; riding the next cycle')
    raise ElevatorFailed(f'Elevator {elevator.entry} not ridden after {RIDE_TRIES} tries')


def safe_rider(snap, ghost):
    """A living character out of combat, or (for a corpse run) a released ghost."""
    if ghost:
        return bool(snap.player.dead and snap.death_state and snap.death_state.ghost)
    return not snap.player.dead and snap.player.health > 0 and not snap.player.in_combat


def ride_elevator(*, crossing, keyboard, pid, owner, seconds, log, ghost=False):
    """Open client memory and the telemetry monitor, then ride (alive, or as a ghost)."""
    import mss
    from wotlkbuddy.game.win32 import ProcessMemory
    from wotlkbuddy.live.capture import look_at
    from wotlkbuddy.live.elevator import read_platform
    from wotlkbuddy.live.world_position import observe_world_position

    with mss.mss() as screen, ProcessMemory(pid, writable=False) as memory:
        if len(screen.monitors) < 2:
            raise LiveControlError('Elevator telemetry monitor unavailable')
        region = screen.monitors[1]

        def guard():
            snap = look_at(screen, region)
            if (keyboard.emergency_stop_requested() or not keyboard.wow_is_foreground()
                    or snap.truncated or snap.player.guid != owner or not safe_rider(snap, ghost)):
                raise LiveControlError('Unsafe character state during elevator ride')

        def position():
            world = observe_world_position(memory, expected_guid=owner)
            return Vec3(world.x, world.y, world.z), world.facing_rad

        io = RideIO(pose=lambda: read_platform(memory, crossing.elevator),
                    position=position, guard=guard, keyboard=keyboard)
        return ride_crossing(io, crossing, seconds=seconds, log=log)


def elevator_source(raw, start, destination, map_id, *, log=lambda _: None,
                    elevators=None):
    """The first elevator crossing on a route, or None.

    A route that stops at a recorded lift is still the way up. Requiring the
    walk to finish within six yards of the destination discarded it: Detour
    ends the path inside the shaft, so the crossing for a lift in the known
    table never counted. Live Arlan 20261217-043811 sat below Anastasia
    Hartwell refusing to move, with 'Route requires unverified vertical
    transport' repeated, while the same elevator (20655) had carried him down
    earlier in the day. The ride is one hop; the session replans on the
    landing.
    """
    if not raw or not 2 <= len(raw) <= MAX_PATH_POINTS:
        return None
    if raw[0].distance_to(start) > 6:
        return None
    crossing = first_crossing(raw, map_id, elevators)
    if crossing is not None:
        e = crossing.elevator
        log(f'Route rides elevator {e.entry} at ({e.x:.0f},{e.y:.0f}): '
            f'z {crossing.start.z:.1f} to {crossing.end.z:.1f}')
    return crossing


def _walk_to(point, *, sample, walk, nav, map_id, owner, deadline, now, log, long_delivery, phase):
    _, world = sample()
    if world.position.distance_to(point) <= 1.5:
        return SimpleNamespace(stopped_reason='complete')
    if long_delivery:
        return walk_delivery_legs(nav, map_id, world.position, point, sample=sample, walk=walk,
                                  owner=owner, deadline=deadline, now=now, log=log, phase=phase)
    path = validate_nav_path(nav.find_path(map_id, world.position, point),
                             world.position, point, max_step=18.)
    return walk(path, deadline-now())


def walk_with_elevator(route, *, sample, walk, nav, destination, map_id,
                       keyboard, pid, owner, remaining, log, ride=ride_elevator,
                       now=time.monotonic, long_delivery=False, rides=0):
    """Walk to the elevator, ride it, then replan to the original destination."""
    crossing = first_crossing(route, map_id)
    if crossing is None:
        if transport_edges(route):
            raise LiveControlError('Route needs a vertical transport that is not in the elevator data')
        return walk(route, remaining)
    if rides >= MAX_RIDES:
        raise LiveControlError('Route keeps asking for elevators; giving up')
    deadline = now()+remaining
    elevator = crossing.elevator
    wait_at = elevator.landing(crossing.approach, crossing.approach.z, WAIT_MARGIN)
    log(f'Elevator {elevator.entry}: walking to its stop at z {crossing.start.z:.1f}')
    result = _walk_to(wait_at, sample=sample, walk=walk, nav=nav, map_id=map_id, owner=owner,
                      deadline=deadline, now=now, log=log, long_delivery=long_delivery,
                      phase='Pre-elevator')
    if result.stopped_reason != 'complete':
        return result
    ride_time = elevator.period_ms/1000*RIDE_TRIES*2+20
    if deadline-now() < ride_time+15:
        raise LiveControlError('Insufficient remaining time for elevator traversal')
    ride(crossing=crossing, keyboard=keyboard, pid=pid, owner=owner, seconds=ride_time, log=log)
    snap, arrived = sample()
    if (snap.truncated or snap.player.guid != owner or snap.player.dead
            or snap.player.in_combat or arrived.map_id != map_id
            or abs(arrived.z-crossing.end.z) > OFF_YARDS):
        raise LiveControlError('Elevator destination landing not verified')
    log('Elevator exit verified; replanning to original destination')
    if deadline-now() < 15:
        raise LiveControlError('NPC travel time exhausted after elevator')
    if arrived.position.distance_to(destination) <= 1.8:
        return SimpleNamespace(stopped_reason='complete')
    onward = tuple(nav.find_path(map_id, arrived.position, destination))
    if first_crossing(onward, map_id) is None:
        if long_delivery:
            return walk_delivery_legs(nav, map_id, arrived.position, destination, sample=sample,
                                      walk=walk, owner=owner, deadline=deadline, now=now, log=log,
                                      phase='Post-elevator')
        onward = validate_nav_path(onward, arrived.position, destination, max_step=18.)
    return walk_with_elevator(onward, sample=sample, walk=walk, nav=nav, destination=destination,
                              map_id=map_id, keyboard=keyboard, pid=pid, owner=owner,
                              remaining=deadline-now(), log=log, ride=ride, now=now,
                              long_delivery=long_delivery, rides=rides+1)


def walk_delivery_legs(nav, map_id, origin, destination, *, sample, walk, owner, deadline, now, log, phase):
    """Walk a long way on the ground in segments; a fight or a herb beside it only means a fresh route.

    Live 20261228-190055: The Sacred Flame, 4600 yards to the Thunder Bluff lift.
    Three herbs, a fight and a turn that did not take each started the trip over.
    """
    from wotlkbuddy.questing.height_recovery import HeightRecovery
    progress = HeightRecovery(origin, destination)
    while True:
        result = _walk_segments(nav, map_id, origin, destination, sample=sample, walk=walk, owner=owner,
                                deadline=deadline, now=now, log=log, phase=phase)
        if not _only_a_new_route(result):
            return result
        state, measured = sample()
        if (state.truncated or state.player.guid != owner or state.player.dead or state.player.in_combat
                or measured.map_id != map_id or not progress.record(measured.position)):
            return result
        log(f'{phase} delivery: going on from here; {result.stopped_reason}')
        origin = measured.position


def _only_a_new_route(result):
    from wotlkbuddy.live.world_travel import report_needs_replan
    from wotlkbuddy.questing.return_turnin import encounter_route_failure
    return (result.stopped_reason not in ('complete', 'NPC travel time exhausted')
            and (report_needs_replan(result) or encounter_route_failure(result.stopped_reason)))


def _walk_segments(nav, map_id, origin, destination, *, sample, walk, owner, deadline, now, log, phase):
    from wotlkbuddy.questing.return_turnin import delivery_legs, fresh_delivery_route
    continuation = fresh_delivery_route(nav, map_id, origin, destination)
    if transport_edges(continuation):
        raise LiveControlError('Route requires unverified vertical transport')
    legs = delivery_legs(continuation)
    length = sum(a.distance_to(b) for a, b in zip(continuation, continuation[1:]))
    log(f'{phase} delivery: {length:.1f}y over {len(legs)} travel segment(s)')
    result = SimpleNamespace(stopped_reason='complete')
    for index, leg in enumerate(legs):
        if deadline-now() < 15:
            return SimpleNamespace(stopped_reason='NPC travel time exhausted')
        if index:
            state, measured = sample()
            if (state.truncated or state.player.guid != owner or state.player.dead
                    or state.player.in_combat or measured.map_id != map_id):
                raise LiveControlError('Unsafe player state before elevator delivery segment')
            offset = measured.position.distance_to(leg[0])
            if offset > 7:
                return SimpleNamespace(stopped_reason='Elevator segment endpoint not confirmed')
            if offset > 3:
                leg = validate_nav_path(nav.find_path(map_id, measured.position, leg[-1]),
                                        measured.position, leg[-1], max_step=18.)
                if transport_edges(leg):
                    raise LiveControlError('Route requires unverified vertical transport')
        result = walk(leg, min(600, deadline-now()))
        if result.stopped_reason != 'complete':
            return result
    return result
