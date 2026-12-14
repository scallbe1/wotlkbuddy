"""Bounded, measured ghost transit before resolving a distant corpse floor."""
from math import atan2, cos, sin, pi, hypot
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.lua_corpse_position import (
    CorpseMarkerDistant, CorpseSurfaceUnavailable, CorpseFloorAmbiguous, resolve_lua_corpse, projected_surface)
from wotlkbuddy.live.world_travel import follow_world_path, validate_nav_path


class GhostRouteExhausted(LiveControlError):
    """No verified onward route within the bounded terrain search."""


def remaining(point,marker):
    return hypot(point.x-marker.x,point.y-marker.y)


def staged_ghost_path(nav,origin,marker,*,supervise,visited=()):
    """Select a complete local route that reduces horizontal marker distance.

    A partial path to the distant corpse never authorizes movement. Local
    endpoints are separately projected and validated as actual destinations.
    """
    distance=remaining(origin,marker)
    if distance<=55:
        return None
    heading=atan2(marker.y-origin.y,marker.x-origin.x)
    for radius in (min(140.,distance-40),min(80.,distance-35),min(40.,distance-25)):
        for offset in (0.,pi/6,-pi/6,pi/3,-pi/3):
            angle=heading+offset
            for dz in (0.,15.,-15.,35.,-35.):
                supervise()
                desired=Vec3(origin.x+radius*cos(angle),origin.y+radius*sin(angle),origin.z+dz)
                point=projected_surface(nav,marker.map_id,desired)
                if (point is None or abs(point.z-desired.z)>12
                        or distance-remaining(point,marker)<15
                        or any(point.distance_to(p)<8 for p in visited)):
                    continue
                raw=nav.find_path(marker.map_id,origin,point)
                if not raw or raw[0].distance_to(origin)>3 or raw[-1].distance_to(point)>2:
                    continue
                try:
                    path=validate_nav_path(raw,origin,point,max_distance=300,max_step=9)
                except LiveControlError:
                    continue
                return path
    return None


def verified_local_path(nav,map_id,origin,point):
    """Require complete local geometry, never walk a partial route."""
    raw=nav.find_path(map_id,origin,point)
    if not raw or raw[0].distance_to(origin)>2 or raw[-1].distance_to(point)>2:
        return None
    try:
        return validate_nav_path(raw,origin,point,max_distance=300,max_step=9)
    except LiveControlError:
        return None


def switchback_ghost_path(nav,origin,marker,*,supervise,visited=()):
    """Find a verified two-leg bypass, allowing the first leg to go away.

    Look ahead before moving: a lateral or backward destination must have
    a separately validated continuation making net progress toward the body.
    """
    distance=remaining(origin,marker)
    heading=atan2(marker.y-origin.y,marker.x-origin.x)
    for radius in (25.,60.,110.):
        for offset in (pi/2,-pi/2,3*pi/4,-3*pi/4,pi,0.,pi/4,-pi/4):
            angle=heading+offset
            for dz in (0.,-25.,25.,-60.,60.):
                supervise()
                desired=Vec3(origin.x+radius*cos(angle),origin.y+radius*sin(angle),origin.z+dz)
                point=projected_surface(nav,marker.map_id,desired)
                if (point is None or abs(point.z-desired.z)>12 or point.distance_to(origin)<12
                        or any(point.distance_to(p)<10 for p in visited)):
                    continue
                first=verified_local_path(nav,marker.map_id,origin,point)
                if first is None:
                    continue
                if distance-remaining(point,marker)>=15:
                    return first
                # Search the other side of this staging point without walking
                # there yet. Cap the nested search to 75 projected positions.
                second=staged_ghost_path(nav,point,marker,supervise=supervise,
                                         visited=(*visited,origin,point))
                if second is None or distance-remaining(second[-1],marker)<15:
                    continue
                if any(p.distance_to(origin)<5 for p in second[1:]):
                    continue
                return first+second[1:]
    return None


def resolve_captured_corpse(state,position,*,known_corpse,nav,log,supervise):
    """Use the measured body floor; no Lua elevation inference needed."""
    from wotlkbuddy.live.lua_corpse_position import (
        ResolvedCorpse,reachable_surface_path,reachable_reclaim_surfaces,resolved_reclaim)
    from wotlkbuddy.questing.resurrection_site import in_reclaim_ring
    mid,x,y,z=known_corpse
    if mid!=position.map_id:
        raise LiveControlError('Captured corpse and ghost are on different maps')
    body=Vec3(x,y,z)
    origin=position.position
    if in_reclaim_ring(origin,body) or origin.distance_to(body)<=2:
        return ResolvedCorpse(mid,x,y,z)
    supervise()
    direct=reachable_surface_path(nav,mid,origin,body)
    if direct:
        for i,point in enumerate(direct[1:],1):
            if in_reclaim_ring(point,body):
                return ResolvedCorpse(mid,x,y,z,approaches=(direct[:i+1],))
        return ResolvedCorpse(mid,x,y,z)
    routes=[]
    reachable_reclaim_surfaces(nav,mid,origin,x,y,[z],supervise=supervise,paths=routes)
    resolved=resolved_reclaim(mid,x,y,z,routes)
    if resolved is not None:
        return resolved
    log('Captured corpse route unavailable; using strategic ghost recovery')
    raise CorpseSurfaceUnavailable(mid,x,y)


def corpse_direct_transit(nav,where,marker,known_corpse,*,supervise,visited):
    """Try a verified bounded prefix of the actual corpse route first."""
    from wotlkbuddy.questing.ghost_waypoints import route_to_waypoint
    origin=where.position
    distance=remaining(origin,marker)
    if distance<=55:
        return None
    heights=(known_corpse[3],) if known_corpse is not None else (
        origin.z,origin.z+40,origin.z-40,origin.z+80,origin.z-80)
    for z in heights:
        goal=Vec3(marker.x,marker.y,z)
        path,complete=route_to_waypoint(nav,where.map_id,origin,goal,supervise)
        if (path and path[-1].distance_to(origin)>=15
                and not any(path[-1].distance_to(p)<15 for p in visited)
                and (complete or distance-remaining(path[-1],marker)>=15)):
            return path
    return None


def ghost_elevator(nav,where,body,*,pid,owner,driver,travel,checked,log,ride=None):
    """Ride the elevator the corpse route needs, as CopilotBuddy does alive.

    Live 20261214-024823: the corpse was below the Undercity's elevators and
    every ghost route stopped at the shaft; staging wandered the upper ring for
    five minutes until the player rode it by hand. True once ridden.
    """
    from wotlkbuddy.questing.elevator_ride import WAIT_MARGIN, elevator_source, ride_elevator
    map_id=where.map_id
    try:
        raw=nav.find_path(map_id,where.position,body)
    except (OSError,RuntimeError,ValueError,TimeoutError):
        return False
    crossing=elevator_source(raw,where.position,body,map_id,log=log)
    if crossing is None or not pid:
        return False
    elevator=crossing.elevator
    wait_at=elevator.landing(crossing.approach,crossing.approach.z,WAIT_MARGIN)
    log(f'Ghost: the corpse route rides elevator {elevator.entry}; walking to its stop')
    if where.position.distance_to(wait_at)>1.5:
        path=validate_nav_path(nav.find_path(map_id,where.position,wait_at),where.position,wait_at,max_step=18.)
        result=travel(path,sample=checked,keyboard=driver.keyboard,
            stop_requested=driver.emergency_stop_requested,expected_quest_id=None,
            expected_map_id=map_id,max_seconds=120,ghost_only=True,
            can_traverse=lambda a,b:nav.segment_clear(map_id,a,b),progress=log)
        if result.stopped_reason!='complete':
            log(f'Ghost: walk to the elevator stopped ({result.stopped_reason})')
            return False
    seconds=elevator.period_ms/1000*4+20
    (ride or ride_elevator)(crossing=crossing,keyboard=getattr(driver,'keyboard',driver),pid=pid,
                            owner=owner,seconds=seconds,log=log,ghost=True)
    log('Ghost: elevator ridden; replanning to the corpse')
    return True


def resolve_with_ghost_staging(state,position,*,nav,sample,driver,log,supervise,
                               fast_observe=None,travel=follow_world_path,recovery_memory=None,anchors=None,known_corpse=None,
                               pid=None):
    """Explore measured ghost terrain when no complete onward route exists."""
    from functools import partial
    from wotlkbuddy.questing.ghost_exploration import terrain_interruption
    owner=state.player.guid
    map_id=position.map_id
    marker=None
    from wotlkbuddy.questing.ghost_waypoints import GhostRecoveryMemory
    memory=recovery_memory if recovery_memory is not None else GhostRecoveryMemory()
    visited=memory.visited
    explorer=memory.explorer
    def checked():
        supervise()
        snap,where=sample()
        if (snap.truncated or snap.player.guid!=owner or not snap.player.dead
                or not snap.death_state or not snap.death_state.ghost
                or where.player_guid.lower()!=owner.lower() or where.map_id!=map_id):
            raise LiveControlError('Ghost identity or map changed during staged corpse recovery')
        return snap,where
    resolver=resolve_lua_corpse if known_corpse is None else partial(resolve_captured_corpse,known_corpse=known_corpse)
    rides=0
    for stage in range(41):
        state,position=checked()
        if known_corpse is not None and rides<4 and ghost_elevator(
                nav,position,Vec3(*known_corpse[1:4]),pid=pid,owner=owner,driver=driver,
                travel=travel,checked=checked,log=log):
            rides+=1
            continue
        try:
            return resolver(state,position,nav=nav,log=log,supervise=supervise)
        except (CorpseSurfaceUnavailable, CorpseMarkerDistant) as exc:
            trusted=lambda v: not isinstance(v, CorpseMarkerDistant)
            if (marker is not None and trusted(marker) and trusted(exc) and
                    hypot(marker.x-exc.x,marker.y-exc.y)>5):
                raise LiveControlError('Lua corpse marker changed during staged ghost recovery') from exc
            marker=exc
            distance=remaining(position.position,marker)
            if isinstance(exc,CorpseFloorAmbiguous):
                if distance<=55:
                    raise GhostRouteExhausted(
                        'Corpse floor is ambiguous near the marker; use recorded --corpse-world MAP X Y Z') from exc
                log('Corpse floor ambiguous at a distance; approaching marker on verified ghost terrain before reassessing')
            memory.claim_stage(position.position)
            path=corpse_direct_transit(nav,position,marker,known_corpse,
                supervise=supervise,visited=visited)
            if path is not None:
                log('Ghost transit: using a verified prefix of the corpse-directed route')
            if path is None:
                path=staged_ghost_path(nav,position.position,marker,supervise=supervise,visited=visited)
            if path is None and distance>55:
                path=switchback_ghost_path(nav,position.position,marker,
                    supervise=supervise,visited=visited)
            if path is None:
                path=memory.waypoint_route(nav,position,marker,anchors,supervise=supervise,log=log)
            exploring=path is None
            if exploring:
                path=explorer.local_route(nav,position,marker,supervise=supervise,visited=visited)
                if path is None:
                    log('Ghost off reachable mesh or locally blocked; trying measured keyboard repositioning')
                    if explorer.probe(checked,driver,log):
                        visited.append(position.position)
                        continue
                    raise GhostRouteExhausted('Autonomous ghost recovery exhausted verified routes and local movement probes') from exc
                log('Ghost exploration: reachable local ground selected without requiring an onward corpse route')
        visited.extend((position.position,path[-1]))
        log(f'Ghost transit {memory.stages}/40: marker {distance:.1f}y away; '
            f'walking local route to ({path[-1].x:.2f},{path[-1].y:.2f},{path[-1].z:.2f})')
        _,measured=checked()
        if measured.position.distance_to(path[0])>3:
            raise LiveControlError('Ghost moved during staging plan; refreshing required')
        result=travel(path,sample=checked,keyboard=driver.keyboard,
            stop_requested=driver.emergency_stop_requested,expected_quest_id=None,
            expected_map_id=map_id,max_seconds=120,ghost_only=True,
            continuous_forward=fast_observe is not None,fast_observe=fast_observe,
            can_traverse=lambda a,b:nav.segment_clear(map_id,a,b),
            replan_path=lambda a,b:nav.find_path(map_id,a,b),progress=log,
            destination_status=getattr(driver,'set_navigation_destination',None),
            distance_status=getattr(driver,'set_navigation_distance',None))
        if result.stopped_reason!='complete':
            if not terrain_interruption(result.stopped_reason):
                raise LiveControlError('Staged ghost navigation stopped: '+result.stopped_reason)
            memory.reject_active()
            log('Ghost terrain route interrupted; retaining attempted endpoint and replanning from measured position')
            continue
        _,where=checked()
        memory.record_arrival(where.position)
        if where.position.distance_to(position.position)<2:
            log('Ghost route made no measured displacement; selecting different local terrain')
        elif exploring:
            log(f'Ghost repositioned {where.position.distance_to(position.position):.1f}y; refreshing corpse route')
    raise GhostRouteExhausted('Autonomous ghost terrain exploration budget exhausted')
