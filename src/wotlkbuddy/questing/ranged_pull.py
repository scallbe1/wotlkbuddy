"""Conservative long-range navigation clearance and stationary target facing."""
from math import atan2, ceil, hypot, isfinite
from time import sleep as real_sleep

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.proxy import near_way
from wotlkbuddy.live.control import LiveControlError, _MOVEMENT_SCANCODES
from wotlkbuddy.live.world_travel import _TURN_CALIBRATIONS, _angle


LOOK_DEGREES = 100.
DEFAULT_TURN_RATE = 3.


def turn_in_place(state, *, capture, driver, player_position, log=lambda _: None,
                  degrees=LOOK_DEGREES, sleep=real_sleep):
    """Rotate in place until an unseen attacker comes into frame.

    A mob biting from outside the screen defeats every verification path the
    defender has -- nameplate health, target position, spell line of sight -- so
    waiting politely means taking damage until it wanders into view. This turns a
    bounded amount and refuses to move the character, because walking blind into a
    second pack is worse than the bites being dodged.
    """
    guid = state.player.guid
    keyboard = driver.keyboard
    if not hasattr(keyboard, 'key_down') or not hasattr(keyboard, 'key_up'):
        raise LiveControlError('Look-around needs keyboard turning')
    origin = player_position(state)
    cached = _TURN_CALIBRATIONS.get(keyboard)
    rate = cached[3] if cached and cached[:2] == (guid, origin.map_id) else DEFAULT_TURN_RATE
    limit = min(1.7, max(.2, degrees) * 0.017453292519943295)
    scan = _MOVEMENT_SCANCODES['turn-right']
    facing, turned = origin.facing_rad, 0.
    for _ in range(12):
        if abs(turned) >= limit:
            break
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Look-around interrupted by focus or Escape')
        keyboard.key_down(scan)
        try:
            sleep(max(.05, min(.5, (limit - abs(turned)) / rate)))
        finally:
            keyboard.key_up(scan)
        current = capture()
        if current.truncated or current.player.dead or current.player.guid != guid:
            raise LiveControlError('Character changed while looking around')
        where = player_position(current)
        if where.map_id != origin.map_id or where.position.distance_to(origin.position) > 1.2:
            raise LiveControlError('Look-around moved the character')
        delta = _angle(where.facing_rad - facing)
        if abs(delta) < .02:
            raise LiveControlError('Look-around did not rotate the character')
        turned, facing, state = turned + delta, where.facing_rad, current
    if abs(turned) < limit * .5:
        raise LiveControlError('Look-around did not rotate the character')
    log(f'Looked around for the attacker ({abs(turned) * 57.29577951308232:.0f} degrees)')
    return state


def short_path_clear(nav, map_id, path):
    """Check real route legs using the native short-segment raycast contract."""
    for a,b in zip(path,path[1:]):
        dx,dy,dz=b.x-a.x,b.y-a.y,b.z-a.z
        steps=max(1,ceil(hypot(dx,dy)/2.5),ceil(abs(dz)/1.8))
        start=a
        for i in range(1,steps+1):
            point=b if i==steps else Vec3(a.x+dx*i/steps,a.y+dy*i/steps,a.z+dz*i/steps)
            if not nav.segment_clear(map_id,start,point):
                return False
            start=point
    return True


def ranged_approach_clear(nav, map_id, start, end):
    """A near-straight validated walk route is a geometry hint, NOT spell LOS.

    segment_clear is explicitly a <=2.6 yard sidestep check, not a ranged
    raycast. Do not apply it to the entire 27-yard Fireball corridor.
    """
    distance = start.distance_to(end)
    if not isfinite(distance) or distance > 35:
        return False
    if distance <= 2.6:
        return nav.segment_clear(map_id, start, end)
    path = near_way(nav)(map_id, start, end)
    if (len(path) < 2 or path[0].distance_to(start) > 3 or
            path[-1].distance_to(end) > 3):
        return False
    length = sum(a.distance_to(b) for a, b in zip(path, path[1:]))
    if not isfinite(length) or length > distance*1.15+1:
        return False
    dx, dy = end.x-start.x, end.y-start.y
    length2 = dx*dx+dy*dy
    if length2 < .01:
        return False
    for point in path:
        t = max(0., min(1., ((point.x-start.x)*dx+(point.y-start.y)*dy)/length2))
        if hypot(point.x-start.x-t*dx, point.y-start.y-t*dy) > 1.5:
            return False
    return True


STEP_CLIMB = 3.5     # how far up or down stairs a short combat step may end


def combat_step_clear(nav, map_id, start, end):
    """ranged_approach_clear for a short combat step, also on stairs.

    A backstep is planned at his own height; on stairs (the Undercity shop,
    live 20261221-005353) the floor behind him is a step or two higher or
    lower, so the end is first put on the walking mesh beneath or above it.
    """
    if ranged_approach_clear(nav, map_id, start, end):
        return True
    snap = getattr(nav, 'nearest_point', None)
    if not callable(snap) or start.distance_to(end) > 12:
        return False
    ground = snap(map_id, end)
    if (ground is None or abs(ground.z - start.z) > STEP_CLIMB
            or hypot(ground.x - end.x, ground.y - end.y) > 1.5):
        return False
    return ranged_approach_clear(nav, map_id, start, ground)


def firing_geometry_hint(nav,map_id,start,end):
    """Conservative walk-mesh firing hint, never proof of spell line of sight.

    Require a near-straight connected route and check the actual sight-line
    ground projection using the native short-ray contract. Missing coverage
    or a blocked ground segment means no positive hint. VMAP collision and
    live spell results are separate evidence.
    """
    from wotlkbuddy.questing.geometry_firing_route import static_visibility_hint
    try:
        if static_visibility_hint(map_id,start,end) is False:
            return False
        if not ranged_approach_clear(nav,map_id,start,end):
            return False
        return short_path_clear(nav,map_id,(start,end))
    except (OSError,ValueError,RuntimeError,TimeoutError,AttributeError):
        return False


def face_target_in_place(state, *, capture, driver, player_position,
                         target_position, log=lambda _: None, sleep=real_sleep):
    """Turn A/D only; verify facing and target identity after each pulse."""
    guid, target_guid = state.player.guid, state.player.target_guid
    keyboard = driver.keyboard
    origin = player_position(state)
    where = origin

    def guard():
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Stationary turn interrupted')

    def pulse(key, duration):
        guard()
        scan = _MOVEMENT_SCANCODES[key]
        keyboard.key_down(scan)
        try:
            sleep(duration)
        finally:
            keyboard.key_up(scan)
        guard()

    def observe():
        guard()
        current = capture()
        if (current.truncated or current.player.dead or current.player.guid != guid):
            raise LiveControlError('Character changed while facing target')
        if current.player.target_guid != target_guid or not current.combat_target or current.combat_target.dead:
            return current, None
        pos = player_position(current)
        if pos.map_id != origin.map_id or pos.position.distance_to(origin.position) > 1.2:
            raise LiveControlError('Unexpected movement during stationary turn')
        return current, pos

    cached = _TURN_CALIBRATIONS.get(keyboard)
    sign, rate = cached[2:] if cached and cached[:2] == (guid, where.map_id) else (None, None)
    stalls = 0
    for _ in range(12):
        target = target_position(state)
        dx, dy = target.x-where.x, target.y-where.y
        if hypot(dx, dy) < .3:
            return state
        delta = _angle(atan2(dy, dx)-where.facing_rad)
        if abs(delta) <= .35:
            return state
        if sign is None:
            pulse('turn-right', .12)
            state, after = observe()
            if after is None:
                return state
            measured = _angle(after.facing_rad-where.facing_rad)
            if not .07 <= abs(measured) <= 1.3:
                raise LiveControlError('Stationary turn calibration failed')
            sign = 1 if measured > 0 else -1
            rate = min(6., max(1.2, abs(measured)/.12))
            _TURN_CALIBRATIONS[keyboard] = (guid, where.map_id, sign, rate)
            where = after
            continue
        pulse('turn-right' if delta*sign > 0 else 'turn-left',
              min(.85, max(.05, abs(delta)/rate*.94)))
        state, after = observe()
        if after is None:
            return state
        measured = _angle(after.facing_rad-where.facing_rad)
        if abs(measured) < .025 or measured*delta < 0:
            # A strafing or flying target can make one pulse read as a stall
            # (no rotation, or rotation now pointing the wrong way). Re-aim at
            # the live target instead of aborting; a genuinely broken turn
            # control stalls every pulse and still fails closed.
            stalls += 1
            if stalls >= 3:
                raise LiveControlError('Stationary turn did not face selected target')
            where = after
            continue
        stalls = 0
        where = after
        log('Turning toward verified enemy without advancing')
    raise LiveControlError('Could not face verified target within stationary turn budget')
