"""Destination-agnostic travel comparison using the verified home bind."""
from math import isfinite
from time import monotonic, sleep

from wotlkbuddy.questing.hearth import (
    HearthRideUnavailable, bind_matches_inn, ride_hearthstone,
    stone_slot, verified_innkeepers)
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path

RUN_YARDS_PER_SECOND=7.
HEARTH_SECONDS=15.
# Allow for small errors in the inn-spawn landing estimate.
# The Hearthstone is a 30-minute resource that also abandons the current spot.
# At 5 s it was spent to save 36 s, leaving a half-cleared camp whose objective
# was deferred for only two minutes.
MIN_SAVING_SECONDS=120.


def bound_anchor(state,world,memory,spawns):
    hearth=getattr(state,'hearth',None)
    name=(getattr(hearth,'bind_name','') or '').strip().casefold()
    if not name:
        return None
    if (getattr(hearth,'bind_map_id',None) is not None
            and hearth.bind_map_id!=world.map_id):
        return None
    if (memory.get('anchor_name')==name and memory.get('anchor_map')==world.map_id
            and memory.get('anchor_position') is not None):
        return memory.get('anchor_entry'),memory['anchor_position']
    if spawns is None:
        return None
    entries=[entry for entry,_ in verified_innkeepers()
             if bind_matches_inn(hearth,entry)
             or (entry==memory.get('bind_entry') and name==memory.get('observed_bind_name'))]
    if len(entries)!=1:
        return None
    entry=entries[0]
    try:
        points=[s.position for s in spawns.find(entry,world.map_id,100)]
    except (AttributeError,TypeError,ValueError,OSError,RuntimeError):
        return None
    if not points or any(p.distance_to(points[0])>40. for p in points):
        return None
    point=points[0]
    memory.update(anchor_name=name,anchor_map=world.map_id,
                  anchor_position=point,anchor_entry=entry)
    return entry,point


def walking_cost(nav,map_id,start,destination):
    if start.distance_to(destination)<1.:
        return 0.
    try:
        raw=nav.find_path(map_id,start,destination)
        if not raw or raw[0].distance_to(start)>3 or raw[-1].distance_to(destination)>3:
            return None
        path=validate_nav_path(raw,start,destination,max_distance=6000.,max_step=18.)
        return sum(a.distance_to(b) for a,b in zip(path,path[1:]))
    except (LiveControlError,OSError,ValueError,RuntimeError,TimeoutError,AttributeError):
        return None


def travel_saving(nav,map_id,origin,anchor,destination):
    """Return estimated time saving, or None when no comparison is justified."""
    direct=walking_cost(nav,map_id,origin,destination)
    onward=walking_cost(nav,map_id,anchor,destination)
    if onward is None:
        return None
    if direct is None:
        # Only use the shortcut if even the straight-line lower bound wins.
        direct=origin.distance_to(destination)
    saving=(direct-onward)/RUN_YARDS_PER_SECOND-HEARTH_SECONDS
    return saving if isfinite(saving) else None


def flight_instead(initial,world,destination,**kw):
    """No Hearthstone shortcut: a known flight path may still beat walking."""
    if not isinstance(getattr(kw.get('driver'),'flight_memo',None),dict):
        return initial,world
    from wotlkbuddy.questing.flight_travel import consider_flight
    return consider_flight(initial,world,destination,**kw)


def consider_hearth(initial,world,destination,*,spawns=None,capture,driver,nav,
                    world_position,pid,log,now=monotonic,sleep=sleep):
    """Compare routes before any strategic movement; return fresh origin."""
    memory=getattr(driver,'hearth_memory',None)
    hearth=getattr(initial,'hearth',None)
    if (not isinstance(memory,dict) or hearth is None or initial.truncated
            or initial.player.dead or initial.player.in_combat
            or hearth.cooldown_remaining!=0 or stone_slot(initial) is None
            or now()-memory.get('last_ride',-1e9)<60.):
        return flight_instead(initial,world,destination,capture=capture,driver=driver,
            nav=nav,world_position=world_position,pid=pid,log=log)
    if driver.emergency_stop_requested() or not driver.wow_is_foreground():
        raise LiveControlError('Escape or focus loss before strategic travel')
    # A short direct distance alone is not proof of a short route.
    resolved=bound_anchor(initial,world,memory,spawns)
    if resolved is None:
        return flight_instead(initial,world,destination,capture=capture,driver=driver,
            nav=nav,world_position=world_position,pid=pid,log=log)
    entry,anchor=resolved
    saving=travel_saving(nav,world.map_id,world.position,anchor,destination)
    if saving is None or saving<=MIN_SAVING_SECONDS:
        return flight_instead(initial,world,destination,capture=capture,driver=driver,
            nav=nav,world_position=world_position,pid=pid,log=log)
    current=capture()
    actual,where=world_position(current)
    if (actual!=pid or where.map_id!=world.map_id or current.truncated
            or current.player.guid!=initial.player.guid or current.player.dead
            or current.player.in_combat):
        raise LiveControlError('Player state changed during strategic travel planning')
    if where.position.distance_to(world.position)>2.:
        return current,where
    current_name=(getattr(current.hearth,'bind_name','') or '').strip().casefold()
    if current_name!=memory.get('anchor_name'):
        return current,where
    memory.update(bind_entry=entry,bind_map=world.map_id)
    log(f'Strategic travel: Hearthstone via {current_name} saves estimated {saving:.0f}s; original destination retained')
    try:
        state=ride_hearthstone(dest=anchor,memory=memory,capture=capture,
            driver=driver,world_position=world_position,log=log,now=now,
            sleep=sleep,blocked_route=True,planned_bind=current_name)
    except HearthRideUnavailable as exc:
        log(f'Strategic travel: Hearthstone skipped: {exc}')
        state=capture()
    actual,where=world_position(state)
    if (actual!=pid or where.map_id!=world.map_id or state.truncated
            or state.player.guid!=initial.player.guid or state.player.dead
            or state.player.in_combat):
        raise LiveControlError('Unsafe or changed player state after Hearthstone check')
    return state,where
