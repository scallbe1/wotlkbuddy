"""Choose home travel or measured reverse ground before expensive vendor detours."""
from wotlkbuddy.questing.hearth import (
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
    if not blocked and options and 2*options[0].distance<where.position.distance_to(point):
        # Live 20261228-074748: five times he went home from the Razormane camp to sell,
        # 5200 yards, and back again, with a merchant 1300 yards from the camp.
        log(f'Selling at a merchant {options[0].distance:.0f} yards away; from home it would be '
            f'{where.position.distance_to(point):.0f} yards back')
        return False
    if driver.emergency_stop_requested() or not driver.wow_is_foreground():
        raise LiveControlError('Escape pressed or WoW lost focus before vendor Hearthstone')
    memory={'bind_entry':entry,'bind_map':where.map_id}
    driver.vendor_hearth_attempted=True
    log(f'Inventory priority: considering Hearthstone to verified home inn {entry}')
    try:
        ride_hearthstone(dest=point,memory=memory,capture=capture,driver=driver,
                        world_position=world_position,log=log,blocked_route=True,
                        why=f'only {state.resources.free_bag_slots} bag slots free, and a merchant is at the inn')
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
    from wotlkbuddy.questing.hunt_routes import path_avoids_pack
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
            second=validate_nav_path(raw,point,dest,max_step=18)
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


def local_escape_path(nav,where,hazards,guard):
    """Small verified reverse-and-sideways route in the observed facing frame."""
    from math import cos,sin,pi
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.hunt_routes import path_avoids_pack
    start=where.position
    angle=where.facing_rad
    def offset(point,heading,distance):
        return Vec3(point.x+distance*cos(heading),point.y+distance*sin(heading),point.z)
    def project(point):
        guard()
        nearest=nav.nearest_point(where.map_id,point)
        if nearest is None or nearest.distance_to(point)>1.5 or abs(nearest.z-start.z)>1.5:
            return None
        return nearest
    try:
        back=project(offset(start,angle+pi,3))
        if back is None or not nav.segment_clear(where.map_id,start,back):
            return None
        for distance in (6.,8.):
            for side in (-1,1):
                end=project(offset(back,angle+side*pi/2,distance))
                if end is None or not nav.segment_clear(where.map_id,back,end):
                    continue
                path=(start,back,end)
                if path_avoids_pack(path,hazards,radius=18):
                    return path
    except LiveControlError:
        raise
    except (RuntimeError,OSError,ValueError,TimeoutError):
        return None
    return None


def walk_local_escape(driver,nav,where,dest,hazards,guard,walk,supervise,log):
    """Execute just the short escape, then recalculate from real arrival."""
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable,unsafe_route_encounter
    from wotlkbuddy.questing.npc_visit import verified_npc_route
    attempts=getattr(driver,'vendor_escape_origins',None)
    if not isinstance(attempts,list) or len(attempts)>=3:
        return None
    if any(p.distance_to(where.position)<4 for p in attempts):
        return None
    path=local_escape_path(nav,where,hazards,guard)
    if path is None:
        return None
    attempts.append(where.position)
    guard()
    log('Vendor egress: short measured retreat and lateral bypass; replan after movement')
    result=walk(path,30.)
    if result.stopped_reason!='complete':
        if unsafe_route_encounter(result.stopped_reason):
            raise EncounterRouteUnavailable('Local vendor escape blocked by fresh encounter')
        raise LiveControlError('Local vendor escape stopped: '+result.stopped_reason)
    _,arrived=supervise()
    if arrived.position.distance_to(path[-1])>2.5 or arrived.position.distance_to(where.position)<4:
        raise EncounterRouteUnavailable('Local vendor escape did not reach verified staging point')
    log('Vendor egress: lateral bypass reached; replanning from measured position')
    return verified_npc_route(nav.find_path(arrived.map_id,arrived.position,dest),
        arrived.position,dest,map_id=arrived.map_id)
