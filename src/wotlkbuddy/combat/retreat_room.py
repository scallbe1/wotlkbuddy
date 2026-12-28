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


ROOM = 10.              # yards from every one of them when he stops running
FARTHEST = 26.          # under four seconds on foot; the root holds eight


def way_along(origin, rooted, others, find_path, prefer=None):
    """The shortest walk on the mesh, bends included, to a place out of reach of all of them; None without one.

    `prefer`: the place he shoots from while he guards somebody, when that is far enough from them.
    """
    best, started = None, monotonic()
    if prefer is not None and min(_flat(prefer, p) for p in rooted) >= ROOM:
        path = tuple(find_path(origin, prefer) or ())
        if len(path) > 1 and sum(a.distance_to(b) for a, b in zip(path, path[1:])) <= FARTHEST+4.:
            return path
    for radius in (14., 20.):
        for k in range(16):
            if monotonic() - started > LOOK_SECONDS:
                break
            goal = Vec3(origin.x + radius * cos(k * pi / 8), origin.y + radius * sin(k * pi / 8), origin.z)
            path = [p for p in find_path(origin, goal) or ()]
            if len(path) < 2:
                continue
            length, end = sum(a.distance_to(b) for a, b in zip(path, path[1:])), path[-1]
            if (length <= FARTHEST and min(_flat(end, p) for p in rooted) >= ROOM
                    and all(_flat(q, p) >= min(NEW_ENEMY, _flat(origin, p)) for q in path for p in others)
                    and _flat(end, goal) <= radius
                    and (best is None or length < best[0])):
                best = length, tuple(path)
        if best:
            break
    return best and best[1]


def run_clear(state, *, driver, fresh, log, sleep, still):
    """Turn round and run where backing up in a straight line gets him nowhere. None when he cannot.

    Live 20261228-221810, beside Piznik in the end of a tunnel: rock behind him and to both
    sides, four in front of him. The Nova held them, he got two yards away and died there.
    The operator: 'He needs to freeze them then get out of range of the 4 melee attackers.'
    """
    from wotlkbuddy.combat.mage_tactics import NOVA_RADIUS, backward_pulse
    from wotlkbuddy.live.control import LiveControlError
    from wotlkbuddy.live.face_point import face_point
    find_path = getattr(driver, 'combat_way', None)
    if not callable(find_path) or getattr(driver, 'keyboard', None) is None:
        return None
    try:
        where = driver.combat_position(state)
        _, enemies, unknown = driver.awareness.survey(state, where, probe=False)
        near = [m.position for m in (*enemies, *unknown) if in_play(getattr(where, 'map_id', None), m, where.position)]
        rooted = [p for p in near if p.distance_to(where.position) <= NOVA_RADIUS]
        if not rooted:
            return None
        from wotlkbuddy.questing.escort_post import his_post
        path = way_along(where.position, rooted, [p for p in near if p not in rooted], find_path, his_post())
    except (OSError, ValueError, RuntimeError, TimeoutError):
        return None
    if path is None:
        return None
    halted = lambda: driver.emergency_stop_requested() or not driver.wow_is_foreground()
    log(f'Frost retreat: running {sum(a.distance_to(b) for a, b in zip(path, path[1:])):.0f} yards out of their reach')
    for point in path[1:]:
        here = driver.combat_position(state).position
        if _flat(here, point) < 1.5:
            continue
        try:
            state = face_point(point, capture=lambda: fresh(state, .05), keyboard=driver.keyboard,
                               position=driver.combat_position, sleep=sleep, stop_requested=halted)
        except LiveControlError:
            if halted():
                raise
            break
        if not still(state):
            break
        backward_pulse(driver, sleep, _flat(here, point) / RUN_SPEED, 'forward')
        state = fresh(state, .05)
        if not still(state):
            break
    # His back is to them now. Live 20261228-234349: a Blizzard on the empty floor ahead of
    # him, six seconds long, while they beat him from 600 health to 155.
    face = getattr(driver, 'face_combat_target', None)
    return face(state) if callable(face) and state.player.in_combat and not state.player.dead else state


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
