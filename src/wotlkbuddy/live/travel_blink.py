"""Blink along a straight open stretch of a route (see combat/blink.py)."""
from math import atan2, cos, hypot, sin

from wotlkbuddy.combat.blink import BLINK_YARDS, landing, nobody_near, ready_blink
from wotlkbuddy.live.geometry import wrap_angle

MANA_TO_SPARE = .80     # of full: near it regeneration is wasted anyway
LEFT_TO_GO = 45.        # yards: never past the end of the trip
STRAIGHT = 1.5          # yards a waypoint may lie beside the line
TRUE_AIM = .06          # radians: about a yard off after twenty
TURN_FIRST = .60        # beyond this it is a corner, not a straight
ASLEEP = 30.            # yards round the landing without an enemy
FAR_BELOW = 7           # levels: hardly notices him


def bind_travel_blink(driver):
    """Give the walking code its Blink: the key, the ground check and who is near."""
    def open_ground(state, where):
        clear, there = getattr(driver, 'direct_path_clear', None), landing(where)
        if not callable(clear):
            return False
        _, enemies, unknown = driver.awareness.survey(state, where, probe=False)
        awake = [m for m in (*enemies, *unknown)
                 if not isinstance(getattr(m, 'level', None), int) or m.level > state.player.level-FAR_BELOW]
        return nobody_near(there, awake, ASLEEP) and clear(where.position, there)
    try:
        driver.keyboard.blink = (open_ground, driver.cast_blink)
    except AttributeError:
        pass    # a stand-in without a keyboard of its own


def straight_ahead(at, waypoints, index):
    """Bearing of the next twenty yards when they are one straight line, else None."""
    far = next((p for p in waypoints[index:] if hypot(p.x-at.x, p.y-at.y) >= BLINK_YARDS+1), None)
    if far is None:
        return None
    bearing = atan2(far.y-at.y, far.x-at.x)
    for p in waypoints[index:]:
        if p is far:
            break
        if abs((p.y-at.y)*cos(bearing)-(p.x-at.x)*sin(bearing)) > STRAIGHT:
            return None
    return bearing


def blink_along(services, index, *, keyboard, notify, sample):
    """The next waypoint to walk to after a Blink, or None when he did not blink."""
    state, bound = services.state, getattr(keyboard, 'blink', None)
    now, at = state.current, state.world.position
    if (bound is None or services.blink_failed or state.cautious or now.player.in_combat
            or getattr(now, 'swimming', None) or now.resources is None
            or now.resources.mana < MANA_TO_SPARE*now.resources.max_mana or ready_blink(now) is None
            or at.distance_to(state.waypoints[index])
            + sum(a.distance_to(b) for a, b in zip(state.waypoints[index:], state.waypoints[index+1:])) < LEFT_TO_GO):
        return None
    bearing = straight_ahead(at, state.waypoints, index)
    if bearing is None:
        return None
    for _ in range(3):
        error = wrap_angle(bearing-state.world.facing_rad)
        if abs(error) <= TRUE_AIM:
            break
        if abs(error) > TURN_FIRST:
            return None
        services.pulse('turn-right' if error*services.right_sign > 0 else 'turn-left',
                       max(.03, abs(error)/services.turn_rate*.95))
        state.turns += 1
        state.current, state.world = services.checked(suppress_scan=True)
    else:
        return None
    open_ground, cast = bound
    before = state.world
    if ready_blink(state.current) is None or not open_ground(state.current, before):
        return None
    services.guard()
    cast(state.current)
    for _ in range(5):
        seen = sample()
        moved = hypot(seen[1].x-before.x, seen[1].y-before.y)
        if moved > BLINK_YARDS/3:
            break
    state.current, state.world = services.checked(observation=seen, force_scan=True)
    if moved <= BLINK_YARDS/3:
        services.blink_failed = True
        notify(f'Blink moved him {moved:.0f} yards; walking the rest of this trip')
        return None
    notify(f'Blink: {moved:.0f} yards along the way, mana {state.current.resources.mana}/'
           f'{state.current.resources.max_mana}')
    services.breadcrumbs.append(state.world.position)
    passed = index
    while passed < len(state.waypoints)-1:
        p = state.waypoints[passed]
        if (p.x-before.x)*cos(bearing)+(p.y-before.y)*sin(bearing) > moved-1:
            break
        passed += 1
    state.reached += passed-index
    return passed
