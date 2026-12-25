"""Room to get away from a rooted enemy in a tight place.

Live 20261222-170712, Fenris Keep: Frost Nova landed with a wall behind him,
the retreat was 'skipped' and he died beside the two enemies he had rooted.
Twelve clear yards lay to his left. Two mistakes: enemies on the floors above
and below counted as standing in the way, and only a straight step back or a
full-length sidestep was ever tried.

escape() looks all the way round him and at every length, and picks the way
that puts him out of reach soonest, counting the turn before it and the turn
back to the target after it.
"""
from dataclasses import dataclass
from math import atan2, cos, hypot, pi, sin
from time import monotonic

from wotlkbuddy.game.types import Vec3

RUN_SPEED = 7.
KEYS = (('backward', pi, 4.5), ('strafe-left', pi / 2, RUN_SPEED),
        ('strafe-right', -pi / 2, RUN_SPEED), ('forward', 0., RUN_SPEED))
TURN_RATE = 3.          # radians a second on the turn keys
SMALL_TURN = .12        # not worth a key press
TURN_OVERHEAD = .25     # reading the new facing back
CAST_CONE = .35         # facing the target this closely needs no turn to cast
LENGTHS = (2., 3., 4., 5., 6., 7.5, 9., 10.5)
MIN_GAIN = 1.5          # yards of distance worth moving for
OUT_OF_REACH = 6.       # a rooted enemy cannot hit him from here
MAX_SECONDS = 4.5       # half of the eight-second root is left to cast in
NEW_ENEMY = 7.          # never step this close to an enemy that is not rooted
NOTICE = 15.
# Every length of every heading was measured, one after the other: live
# 20261225-174857 he stood 13 seconds beside a Rogue without a cast, and at
# 21% health after it.
LOOK_SECONDS = .5


@dataclass(frozen=True)
class Escape:
    key: str
    turn: float          # radians to turn before moving, left positive
    length: float
    seconds: float
    point: Vec3
    separation: float


def in_play(map_id, mob, *points):
    """It could reach, or be reached from, one of these places: no wall or floor between."""
    from wotlkbuddy.questing.isolation import apart
    from wotlkbuddy.questing.sight import walled
    return any(not apart(mob.position, p) and not walled(map_id, mob.position, p) for p in points)


def _angle(value):
    return (value + pi) % (2 * pi) - pi


def _flat(a, b):
    return hypot(a.x - b.x, a.y - b.y)


def escape(where, target, enemies, clear, spacing, *, rooted_radius):
    """The quickest way out of reach of everything rooted beside him, or None."""
    origin, facing = where.position, where.facing_rad
    near = [m for m in enemies if in_play(getattr(where, 'map_id', None), m, origin)]
    rooted = [target, *(m.position for m in near if m.position.distance_to(origin) <= rooted_radius)]
    others = [m.position for m in near if m.position.distance_to(origin) > rooted_radius]
    now_gap = min(_flat(origin, p) for p in rooted)
    options = []
    for step in range(24):
        heading = _angle(step * pi / 12)
        ux, uy = cos(facing + heading), sin(facing + heading)
        for length in LENGTHS:
            dest = Vec3(origin.x + length * ux, origin.y + length * uy, origin.z)
            gap = min(_flat(dest, p) for p in rooted)
            if gap < now_gap + MIN_GAIN:
                continue
            company = [_flat(dest, p) for p in others]
            if any(d < NEW_ENEMY for d in company):
                continue
            noticed = sum(d < NOTICE and d < _flat(origin, p) for d, p in zip(company, others))
            for key, key_angle, speed in KEYS:
                turn = _angle(heading - key_angle)
                if abs(turn) <= SMALL_TURN:
                    turn = 0.
                back = abs(_angle(atan2(target.y - dest.y, target.x - dest.x) - facing - turn))
                seconds = ((abs(turn) / TURN_RATE + TURN_OVERHEAD if turn else 0.) + length / speed
                           + max(0., back - CAST_CONE) / TURN_RATE)
                if seconds > MAX_SECONDS:
                    continue
                short = max(0., OUT_OF_REACH - gap)       # still in its reach: barely worth it
                cost = seconds + 2. * short + .3 * max(0., spacing - gap) + 2. * noticed
                options.append((cost, Escape(key, turn, length, seconds, dest, gap)))
            if gap >= spacing:
                break
    options.sort(key=lambda o: o[0])
    shut, started = {}, monotonic()     # heading -> the shortest length known to be blocked
    for _, way in options:
        heading = round(atan2(way.point.y - origin.y, way.point.x - origin.x), 2)
        if way.length >= shut.get(heading, 99.):
            continue
        if clear(origin, way.point):
            return way
        shut[heading] = way.length
        if monotonic() - started > LOOK_SECONDS:
            return None
    return None


def describe(way):
    turn = f'turning {abs(way.turn) * 180 / pi:.0f} degrees {"left" if way.turn > 0 else "right"}, then ' \
        if way.turn else ''
    return f'{turn}{way.length:.0f} yards {way.key.replace("strafe-", "sideways ")}'


def take_escape(state, way, *, driver, fresh, log, sleep, still):
    """Turn if needed, move once, and report the measured distance."""
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    from wotlkbuddy.live.control import LiveControlError
    from wotlkbuddy.live.face_point import face_point
    where = driver.combat_position(state)
    if way.turn:
        aim = where.facing_rad + way.turn
        point = Vec3(where.position.x + 10 * cos(aim), where.position.y + 10 * sin(aim), where.position.z)
        try:
            state = face_point(point, capture=lambda: fresh(state, .05), keyboard=driver.keyboard,
                               position=driver.combat_position, sleep=sleep,
                               stop_requested=lambda: (driver.emergency_stop_requested()
                                                       or not driver.wow_is_foreground()))
        except LiveControlError as exc:
            if driver.emergency_stop_requested() or not driver.wow_is_foreground():
                raise
            log(f'Frost retreat: the turn did not complete ({exc}); fighting from here')
            return fresh(state, .05)
        if not still(state):
            return state
    speed = next(s for k, _, s in KEYS if k == way.key)
    backward_pulse(driver, sleep, way.length / speed, way.key)
    state = fresh(state, .12)
    after = driver.combat_position(state)
    log(f'Frost retreat: moved {after.position.distance_to(where.position):.1f}y, {describe(way)}')
    return state
