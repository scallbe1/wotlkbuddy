"""Getting at a quest object that one look from one side does not do: round to another side, or down under water."""
from dataclasses import replace
from functools import wraps
from math import hypot

from wotlkbuddy.live.control import JUMP_SCANCODE, LiveControlError
from wotlkbuddy.questing.object_view import staging_points

DIVE_SCANCODE = 0x2D        # X, 'Sit/Move down': in the water he goes down while it is held
NEW_SIDE_YARDS = 2.         # a place this far from those he looked from shows another side of it
DEPTH_YARDS = 1.5           # as near above it as he dives; clicking works within three
STALLED = 4                 # looks in a row without a change of depth: the bed, or the surface


def the_row_of(goal, state):
    """The goal bound to the quest log's row that names the item he tracks.

    Live 20270101-023137, Stolen Booty: the profile lists the lens first and the log the boots, so the
    boots were looked for in the lens's row, and the quest was set aside after five tries of two seconds.
    """
    name = state.tracked_item_name.casefold()
    rows = [o for q in state.quests if q.quest_id == goal.quest_id for o in q.objectives
            if name == o.description.rpartition(':')[0].strip().casefold() or o.index == goal.objective_index
            and name in o.description.casefold()]
    if len({o.index for o in rows}) != 1:
        raise LiveControlError('GameObject item name does not match the live journal objective')
    return goal if rows[0].index == goal.objective_index else replace(goal, objective_index=rows[0].index)


def other_side(state, obj, stood, *, navigate, world_position, reachable, log):
    """(state, True) once he stands on a side of it he has not looked from yet.

    Live 20270101-023137, Samophlange: five times half a minute in front of the Fuel Control Valve, always
    in the same spot, where the mouse never found it.
    """
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    places = stood.setdefault(obj.guid, [])
    places.append(world_position(state)[1].position)
    for spot in staging_points(obj.position, places[0]):
        if any(hypot(spot.x-p.x, spot.y-p.y) < NEW_SIDE_YARDS for p in places):
            continue
        places.append(spot)
        try:
            state = navigate(state, spot)
        except EncounterRouteUnavailable:
            continue
        where = world_position(state)[1]
        if reachable(obj, where) and all(hypot(where.x-p.x, where.y-p.y) >= 1. for p in places[:-1]):
            log('The mouse does not find it from here; looking from another side')
            return state, True
    return state, False


def water_over(map_id, point):
    """Height of the water's surface over an object on the bed, or None."""
    from wotlkbuddy.navigation.realm_mesh import default_mesh_atlas
    try:
        atlas = default_mesh_atlas()
        found = atlas.water_heights(map_id, point.x, point.y) if atlas is not None else None
    except (OSError, ValueError, RuntimeError):
        return None
    return min((z for z in found or () if z > point.z+3), default=None)


def swim(state, scan, *, until, driver, world_position, fresh):
    """Hold the key until `until(height)`, or until it changes nothing any more."""
    last, still = world_position(state)[1].z, 0
    driver.keyboard.key_down(scan)
    try:
        while still < STALLED and not until(last):
            state = fresh(state, .2)
            height = world_position(state)[1].z
            still = still+1 if abs(height-last) < .1 else 0
            last = height
    finally:
        driver.keyboard.key_up(scan)
    return state


def dive(state, obj, *, driver, world_position, fresh, log):
    """Down to an object on the bed of the water he swims in, from above it."""
    where = world_position(state)[1]
    if (getattr(state, 'swimming', None) is not True or where.z-obj.position.z <= DEPTH_YARDS
            or hypot(where.x-obj.position.x, where.y-obj.position.y) > 4.5):
        return state
    log(f'Diving {where.z-obj.position.z:.0f} yards down to it')
    driver.dived = True
    return swim(state, DIVE_SCANCODE, until=lambda z: z-obj.position.z <= DEPTH_YARDS, driver=driver,
                world_position=world_position, fresh=fresh)


def comes_up_again(work):
    """Whatever the work at an object ends with, he does not stay under water."""
    @wraps(work)
    def done(*, driver, capture, pid, **kwargs):
        from time import sleep
        from wotlkbuddy.live.world_position import verified_live_position
        try:
            return work(driver=driver, capture=capture, pid=pid, **kwargs)
        finally:
            if getattr(driver, 'dived', False) is True:
                driver.dived = False
                place = kwargs.get('world_position') or (lambda s: verified_live_position(s, pid=pid))
                pause = kwargs.get('sleep', sleep)

                def fresh(_, delay):
                    pause(delay)
                    return capture()
                try:
                    if driver.wow_is_foreground():
                        swim(capture(), JUMP_SCANCODE, until=lambda z: False, driver=driver, world_position=place, fresh=fresh)
                except (LiveControlError, OSError, ValueError) as exc:
                    kwargs.get('log', lambda _: None)(f'Coming up for air ended early: {exc}')
    return done
