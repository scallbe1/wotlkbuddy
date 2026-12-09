"""Bounded, verified egress from an NPC approach blocked by a hostile pack."""
from math import atan2, cos, sin, pi
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable, path_avoids_pack, unsafe_route_encounter
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path


def hazards_changed(previous, current, *, threshold=4.):
    # Bidirectional matching: appeared, disappeared, or genuinely moved.
    return (any(not any(p.distance_to(q)<threshold for q in current) for p in previous)
            or any(not any(p.distance_to(q)<threshold for q in previous) for p in current))


def escape_path(nav, where, hazards, guard):
    origin = where.position
    nearby = [p for p in hazards if abs(p.z-origin.z)<=6 and p.distance_to(origin)<=35]
    if not nearby:
        return None
    closest = min(nearby,key=origin.distance_to)
    angle = atan2(origin.y-closest.y,origin.x-closest.x)
    for length in (12.,20.):
        for offset in (0.,pi/3,-pi/3,pi):
            guard()
            desired=Vec3(origin.x+length*cos(angle+offset),origin.y+length*sin(angle+offset),origin.z)
            try:
                end=nav.nearest_point(where.map_id,desired)
                if end is None or end.distance_to(desired)>3 or abs(end.z-origin.z)>3:
                    continue
                # All currently nearby hostiles must be farther away at
                # the staging point; do not trade one close pack for another.
                if min(end.distance_to(p)-origin.distance_to(p) for p in nearby)<3:
                    continue
                guard()
                raw=nav.find_path(where.map_id,origin,end)
                guard()
                if not raw or raw[0].distance_to(origin)>1.5 or raw[-1].distance_to(end)>1.5:
                    continue
                route=validate_nav_path(raw,origin,end,max_step=9,max_distance=35)
                if path_avoids_pack(route,hazards,radius=24):
                    return route
            except LiveControlError:
                raise
            except (OSError,ValueError,RuntimeError,TimeoutError):
                continue
    return None


def retreat_from_blocked_visit(driver,nav,where,hazards,guard,walk,supervise,log):
    route=escape_path(nav,where,hazards,guard)
    if route is None:
        return False
    guard()
    prior=getattr(driver,'hunt_travel_kind',None)
    driver.hunt_travel_kind='retreat'
    try:
        log('NPC approach blocked: attempting short verified retreat before deferring visit')
        result=walk(route,30.)
    finally:
        driver.hunt_travel_kind=prior
    if result.stopped_reason!='complete':
        if unsafe_route_encounter(result.stopped_reason):
            raise EncounterRouteUnavailable('NPC retreat blocked by fresh encounter; defer visit')
        raise LiveControlError('NPC retreat stopped: '+result.stopped_reason)
    _,arrived=supervise()
    if (arrived.position.distance_to(route[-1])>3
            or arrived.position.distance_to(where.position)<5):
        raise EncounterRouteUnavailable('NPC retreat did not reach verified staging point')
    log('NPC retreat reached; releasing blocked quest giver to reassess active work')
    raise EncounterRouteUnavailable('Blocked quest giver deferred after verified retreat')
