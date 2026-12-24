"""Keep turned to the enemy while a cast runs.

The operator 20261224: he should always be facing whoever he is fighting. He
turned only before each cast, so an enemy that ran off during those two
seconds was beside or behind him when the bolt was due. Turning on the spot
does not interrupt a cast; stepping would.
"""
from math import atan2, hypot
from time import sleep as real_sleep

FACED = .35         # radians, as before a cast
PULSE_SECONDS = .3  # at most, so that the end of the cast is not missed


def keep_facing(state, driver, *, sleep=real_sleep):
    """One short turn toward his living target if it is off to the side; True when he turned."""
    from wotlkbuddy.live.control import _MOVEMENT_SCANCODES
    from wotlkbuddy.live.world_travel import _TURN_CALIBRATIONS, _angle
    target = getattr(state, 'combat_target', None)
    locate, target_at = getattr(driver, 'combat_position', None), getattr(driver, 'target_position', None)
    keyboard = getattr(driver, 'keyboard', None)
    if (target is None or target.dead or state.player.dead or keyboard is None
            or not callable(locate) or not callable(target_at)):
        return False
    try:
        where, at = locate(state), target_at(state)
        cached = _TURN_CALIBRATIONS.get(keyboard)
    except (OSError, ValueError, RuntimeError, TimeoutError, TypeError):
        return False
    if not cached or cached[:2] != (state.player.guid, where.map_id):
        return False        # the turn before the next cast measures it
    dx, dy = at.x - where.x, at.y - where.y
    delta = _angle(atan2(dy, dx) - where.facing_rad)
    if hypot(dx, dy) < .5 or abs(delta) <= FACED:
        return False
    if driver.emergency_stop_requested() or not driver.wow_is_foreground():
        return False
    sign, rate = cached[2:]
    scan = _MOVEMENT_SCANCODES['turn-right' if delta * sign > 0 else 'turn-left']
    keyboard.key_down(scan)
    try:
        sleep(min(PULSE_SECONDS, max(.04, abs(delta) / rate * .94)))
    finally:
        keyboard.key_up(scan)
    return True
