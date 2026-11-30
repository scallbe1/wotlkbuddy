"""Choose home travel or measured reverse ground before expensive vendor detours."""
from wotlkbuddy.horde.hearth import (
    HearthRideUnavailable, bind_matches_inn, verified_innkeepers,
    ride_hearthstone, stone_slot, RIDE_MIN_DISTANCE,
)
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path


def home_inn(state,where,spawns,driver):
    hearth=getattr(state,'hearth',None)
    if hearth is None or hearth.cooldown_remaining!=0 or stone_slot(state) is None:
        return None
    memory=getattr(driver,'hearth_memory',None)
    remembered=memory.get('bind_entry') if isinstance(memory,dict) else None
    for entry,_ in verified_innkeepers():
        # A same-map bind alone does not identify a town. Use the live
        # known inn name or an exact remembered inn with matching map.
        if not (bind_matches_inn(hearth,entry) or
                (remembered==entry and memory.get('bind_map')==where.map_id
                 and hearth.bind_map_id==where.map_id)):
            continue
        points=spawns.find(entry,where.map_id,100)
        if points and all(p.position.distance_to(points[0].position)<=10 for p in points):
            return entry,points[0].position
    return None


def vendor_hearth(*,state,where,options,catalog,spawns,driver,capture,world_position,log,blocked=False):
    if (getattr(driver,'vendor_hearth_attempted',False) is True or
            state.player.in_combat or state.player.dead):
        return False
    hearth=getattr(state,'hearth',None)
    inn=home_inn(state,where,spawns,driver)
    if inn is None:
        log('Vendor Hearthstone skipped: '+('no hearth telemetry' if hearth is None else
            f'bind={hearth.bind_name!r}, cooldown={hearth.cooldown_remaining}, slot={stone_slot(state)}; ready verified home required'))
        return False
    entry,point=inn
    home_options=catalog(point,where.map_id)
    if not home_options or home_options[0].distance>140:
        log('Vendor Hearthstone skipped: no verified merchant within 140y of home')
        return False
    # Prefer nearby ordinary vendors; choose home for a long or failed
    # walking trip, independently of whether its original vendor is near home.
    if not blocked and options and options[0].distance<RIDE_MIN_DISTANCE:
        return False
    if where.position.distance_to(point)<75:
        return False
    if driver.emergency_stop_requested() or not driver.wow_is_foreground():
        raise LiveControlError('Escape pressed or WoW lost focus before vendor Hearthstone')
    memory={'bind_entry':entry,'bind_map':where.map_id}
    driver.vendor_hearth_attempted=True
    log(f'Inventory priority: considering Hearthstone to verified home inn {entry}')
    try:
        ride_hearthstone(dest=point,memory=memory,capture=capture,driver=driver,
                        world_position=world_position,log=log,blocked_route=True)
    except HearthRideUnavailable as exc:
        log(f'Vendor Hearthstone unavailable: {exc}')
        return False
    terrain=getattr(driver,'hunt_terrain',None)
    if terrain is not None and hasattr(terrain,'anchors'):
        terrain.anchors.clear()
    return True


def reverse_ingress_path(nav,where,dest,anchors,hazards,guard):
    """Try measured prior terrain, not a guessed compass direction.

    Validate both legs. The first leg is a short escape with live threat
    checks; the remainder still needs ordinary encounter supervision.
    """
    from wotlkbuddy.horde.hunt_routes import path_avoids_pack
    origin=where.position
    for map_id,point in reversed(anchors[-24:]):
        if map_id!=where.map_id or not 18<=origin.distance_to(point)<=100:
            continue
        guard()
        try:
            raw=nav.find_path(map_id,origin,point)
            if not raw or raw[0].distance_to(origin)>2.5:
                continue
            first=validate_nav_path(raw,origin,point,max_step=9,max_distance=140)
            if not path_avoids_pack(first,hazards,radius=18):
                continue
            raw=nav.find_path(map_id,point,dest)
            if not raw or raw[0].distance_to(point)>2.5:
                continue
            second=validate_nav_path(raw,point,dest,max_step=18,max_distance=800)
            joined=first+second[1:]
            if path_avoids_pack(joined,hazards,radius=18):
                return joined
        except (RuntimeError,OSError,ValueError,TimeoutError):
            continue
    return None


def remember_travel_observer(driver,observe):
    def remember(state,radius):
        where,hazard=observe(state,radius)
        terrain=getattr(driver,'hunt_terrain',None)
        if (terrain is not None and not hazard and not state.player.in_combat
                and not state.player.dead and where.player_guid.lower()==state.player.guid.lower()):
            terrain.remember(where)
        return where,hazard
    return remember
