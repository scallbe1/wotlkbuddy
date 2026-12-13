"""Turn in place (A/D only) until a world point is straight ahead.

The object click probes the screen for the object's tooltip. A small object
off to the side of where he happens to face is easy to miss: live
20261213-223711 the Cantation of Manifestation sat 1.2 yards away beside
three Chests of Containment Coffers and every probe missed it. Facing it
first puts it in the middle of the screen, where the probes look first.
"""
from math import atan2, hypot
from time import sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError, _MOVEMENT_SCANCODES
from wotlkbuddy.live.world_travel import _TURN_CALIBRATIONS, _angle

FACED = .12        # radians: close enough to straight ahead


def face_point(point, *, capture, keyboard, position, stop_requested, sleep=real_sleep):
    """Turn toward `point`; returns the latest telemetry. Movement is never pressed."""
    state = capture()
    guid = state.player.guid
    where = position(state)
    origin = where.position
    cached = _TURN_CALIBRATIONS.get(keyboard)
    sign, rate = cached[2:] if cached and cached[:2] == (guid, where.map_id) else (None, None)

    def pulse(key, seconds):
        if stop_requested():
            raise LiveControlError('Turn interrupted')
        scan = _MOVEMENT_SCANCODES[key]
        keyboard.key_down(scan)
        try:
            sleep(seconds)
        finally:
            keyboard.key_up(scan)
        sleep(.12)
        latest = capture()
        if latest.player.guid != guid or latest.player.dead:
            raise LiveControlError('Character changed while turning')
        after = position(latest)
        if after.position.distance_to(origin) > 1.2:
            raise LiveControlError('Unexpected movement while turning in place')
        return latest, after

    for _ in range(10):
        dx, dy = point.x - where.x, point.y - where.y
        if hypot(dx, dy) < .3:
            return state
        delta = _angle(atan2(dy, dx) - where.facing_rad)
        if abs(delta) <= FACED:
            return state
        if sign is None:
            state, after = pulse('turn-right', .12)
            measured = _angle(after.facing_rad - where.facing_rad)
            if not .05 <= abs(measured) <= 1.3:
                raise LiveControlError('Turn calibration failed')
            sign, rate = (1 if measured > 0 else -1), min(6., max(1.2, abs(measured) / .12))
            _TURN_CALIBRATIONS[keyboard] = (guid, where.map_id, sign, rate)
            where = after
            continue
        state, where = pulse('turn-right' if delta * sign > 0 else 'turn-left',
                             min(.85, max(.04, abs(delta) / rate * .94)))
    return state
