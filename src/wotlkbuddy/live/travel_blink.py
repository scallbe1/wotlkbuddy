"""Blink along a straight open stretch of a route (see combat/blink.py)."""
from dataclasses import replace
from math import atan2, cos, hypot, sin
from types import SimpleNamespace

from wotlkbuddy.combat.blink import BLINK_YARDS, landing, nobody_near, ready_blink
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.geometry import wrap_angle

MANA_TO_SPARE = .50     # of full; below it he would have to drink before the next fight
LEFT_TO_GO = 24.        # yards: never past the end of the trip
STRAIGHT = 3.           # yards a waypoint may lie beside the line
TRUE_AIM = .08          # radians: a yard and a half off after twenty
TURN_FIRST = .60        # beyond this it is a corner, not a straight
ASLEEP = 25.            # yards round the landing without an enemy
FAR_BELOW = 7           # levels: hardly notices him
WORTH_IT = 14.          # yards the realm must let him move; on a slope 20 along the ground are 16 or 17
STEP, CLIMB, KNEE = 2., 2.65, .5        # the realm looks every two yards: how much higher, and for what at his knees
COOLDOWN, COST = 15., 88
RETRY = 5.              # seconds after one that did nothing


def reach(map_id, at, bearing):
    """Where a Blink from here would set him down, by the rule of the realm (AzerothCore TARGET_DEST_CASTER_FRONT_LEAP).

    Every two yards it stops at ground more than 2.65 yards higher and at anything between two steps at knee
    height, and it counts the twenty yards along the ground. Without the realm's files: all of it.
    """
    from wotlkbuddy.navigation.realm_terrain import default_atlas
    from wotlkbuddy.questing.sight import wall_atlas
    ground, walls = default_atlas(), wall_atlas()
    if type(map_id) is not int or ground is None:
        return landing(SimpleNamespace(position=at, facing_rad=bearing))
    here, along = at, 0.
    for i in range(1, int(BLINK_YARDS/STEP)+1):
        x, y = at.x+i*STEP*cos(bearing), at.y+i*STEP*sin(bearing)
        z = ground.height(map_id, x, y)
        if z is None or z < here.z-25:
            z = here.z          # a bridge, or ground no one knows
        there = Vec3(x, y, z)
        knee = lambda p: Vec3(p.x, p.y, p.z+KNEE)
        if z-here.z > CLIMB or walls is not None and walls.clear(map_id, knee(here), knee(there)) is False:
            return here
        along += hypot(STEP, z-here.z)
        if along > BLINK_YARDS+.1:
            return here
        here = there
    return here


def bind_travel_blink(driver):
    """Give the walking code its Blink: the key, the ground check, who is near, and the bare key while he runs."""
    def open_ground(state, where):
        from wotlkbuddy.questing.sight import roofed
        clear, map_id, at = getattr(driver, 'direct_path_clear', None), getattr(where, 'map_id', None), where.position
        if not callable(clear) or roofed(map_id, at):
            return False
        there = reach(map_id, at, where.facing_rad)     # on the ground there: up a hill is no wall
        if hypot(there.x-at.x, there.y-at.y) < WORTH_IT:
            return False
        _, enemies, unknown = driver.awareness.survey(state, where, probe=False)
        awake = [m for m in (*enemies, *unknown)
                 if not isinstance(getattr(m, 'level', None), int) or m.level > state.player.level-FAR_BELOW]
        return nobody_near(there, awake, ASLEEP) and clear(at, there)
    try:
        driver.keyboard.blink = (open_ground, driver.cast_blink)
    except AttributeError:
        pass    # a stand-in without a keyboard of its own


def place_ahead(at, waypoints, index):
    """A place twenty yards along the way when the way there is as good as straight, else None."""
    far = next((p for p in waypoints[index:] if hypot(p.x-at.x, p.y-at.y) >= BLINK_YARDS+1), None)
    if far is None:
        return None
    bearing = atan2(far.y-at.y, far.x-at.x)
    for p in waypoints[index:]:
        if p is far:
            break
        if abs((p.y-at.y)*cos(bearing)-(p.x-at.x)*sin(bearing)) > STRAIGHT:
            return None
    return far


def passed_by(at, bearing, moved, waypoints, index):
    """The waypoint he walks to next, `moved` yards along the bearing."""
    while index < len(waypoints)-1:
        p = waypoints[index]
        if (p.x-at.x)*cos(bearing)+(p.y-at.y)*sin(bearing) > moved-1:
            break
        index += 1
    return index


class InStride:
    """Blink while he runs, as often as it is ready.

    The operator 20270101: 'maximize the distance and frequency of blink casting to maximize travel speed when there
    are no hostile enemies around'. It had been looked at only when he stopped for a full reading, every twelve
    seconds, so a spell ready after 15 was cast every 26; and he stood for each one.
    """

    def __init__(self, keyboard, snapshot, *, observe, now, sleep, notify, least=MANA_TO_SPARE):
        self.keyboard, self.snapshot, self.observe = keyboard, snapshot, observe
        self.now, self.sleep, self.notify = now, sleep, notify
        self.failed, self.yards, self.mana = False, 0., getattr(snapshot.resources, 'mana', 0) or 0
        self.cleared, self.least = None, least
        action = next((a for a in snapshot.action_spells if a.name == 'Blink' and 1 <= a.slot <= 10), None)
        self.at = None if action is None or not action.usable else max(
            now()+action.cooldown_ms/1000., getattr(keyboard, 'blink_rest', 0.))

    def __call__(self, pos, waypoints, index):
        """None; or the place to steer for first; or (position, waypoint) after one."""
        if (self.at is None or self.now() < self.at
                or self.mana < self.least*(getattr(self.snapshot.resources, 'max_mana', 0) or 1)):
            return None
        far = place_ahead(pos.position, waypoints, index)
        bearing = None if far is None else atan2(far.y-pos.y, far.x-pos.x)
        error = None if far is None else abs(wrap_angle(bearing-pos.facing_rad))
        open_ground, cast = self.keyboard.blink
        if far is None or error > TURN_FIRST or (far is not self.cleared or error <= TRUE_AIM) and not open_ground(
                self.snapshot, SimpleNamespace(position=pos.position, map_id=pos.map_id, facing_rad=bearing)):
            self.at, self.cleared = self.now()+.5, None
            return None
        if error > TRUE_AIM:
            self.cleared = far
            return far
        return self.leap(pos, pos.facing_rad, waypoints, index, cast)

    def leap(self, before, bearing, waypoints, index, cast):
        began = self.now()
        cast(ready_again(self.snapshot))
        moved = 0.
        for _ in range(8):
            self.sleep(.06)
            pos, hazard = self.observe(self.snapshot, 35.)
            moved = hypot(pos.x-before.x, pos.y-before.y)-8*(self.now()-began)      # what he ran meanwhile taken off
            if moved > BLINK_YARDS/3:
                break
        else:
            self.failed, self.at, self.keyboard.blink_rest = True, None, self.now()+RETRY
            self.notify(f'Blink moved him {max(0., moved):.0f} yards; walking on, again in a moment')
            return None
        self.mana -= COST
        self.at, self.cleared = began+COOLDOWN, None
        whole = hypot(pos.x-before.x, pos.y-before.y)
        self.yards += whole
        self.notify(f'Blink: {whole:.0f} yards along the way, without stopping')
        return pos, passed_by(before, bearing, whole, waypoints, index)


def ready_again(snapshot):
    """The last full reading, in which Blink may still have been on cooldown."""
    return replace(snapshot, action_spells=tuple(
        replace(a, cooldown_ms=0) if a.name == 'Blink' else a for a in snapshot.action_spells))


def blink_along(services, index, *, keyboard, notify, sample):
    """The next waypoint to walk to after a Blink, or None when he did not blink."""
    state, bound = services.state, getattr(keyboard, 'blink', None)
    now, at = state.current, state.world.position
    if (bound is None or services.now() < getattr(keyboard, 'blink_rest', 0.) or state.cautious or now.player.in_combat
            or getattr(now, 'swimming', None) or now.resources is None
            or now.resources.mana < MANA_TO_SPARE*now.resources.max_mana or ready_blink(now) is None
            or at.distance_to(state.waypoints[index])
            + sum(a.distance_to(b) for a, b in zip(state.waypoints[index:], state.waypoints[index+1:])) < LEFT_TO_GO):
        return None
    far = place_ahead(at, state.waypoints, index)
    if far is None:
        return None
    bearing = atan2(far.y-at.y, far.x-at.x)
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
        keyboard.blink_rest = services.now()+RETRY
        spent = 'the key was not taken' if ready_blink(state.current) is not None else 'something is in the way'
        notify(f'Blink moved him {moved:.0f} yards ({spent}); walking on, again in a moment')
        return None
    notify(f'Blink: {moved:.0f} yards along the way, mana {state.current.resources.mana}/'
           f'{state.current.resources.max_mana}')
    services.breadcrumbs.append(state.world.position)
    passed = passed_by(before, bearing, moved, state.waypoints, index)
    state.reached += passed-index
    return passed
