"""A dangerous patrol terminates hunt work and triggers geographic evacuation."""
from math import atan2,cos,sin,pi,hypot
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elite_avoidance import (
    EVACUATION_CLEARANCE,remembered_patrols,patrol_path_clear)
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable, recoverable_hunt_failure
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path


class EliteEvacuation(EncounterRouteUnavailable):
    """Defer the affected objective; never retry its local camp approach."""


def clearance(point,patrols):
    return min((hypot(point.x-p.x,point.y-p.y) for p in patrols),default=float('inf'))


# An elite that stands still only bites inside its aggro range (about 20y).
# Live 20261212-034226: the Son of Arugal standing at his spawn 64y from the
# recorded safe corridor made the 90y patrol buffer evacuate the camp twice
# and defer both quests, though he never moved.
STATIONARY_CLEARANCE=45.


def threat_zones(driver,map_id):
    """(position, radius) per remembered elite: 90y once it has moved."""
    remembered_patrols(driver,map_id)  # prunes stale memory
    memory=getattr(driver,'elite_patrol_memory',None)
    if not isinstance(memory,dict):
        return ()
    moved={key[0] for (_,key) in memory if isinstance(key,tuple)}
    plan=getattr(driver,'route_plan',None)
    from time import monotonic
    level=getattr(driver,'player_level',None)
    if isinstance(level,int):
        # The elite's real range for his level (AzerothCore aggro plus margin), not
        # a fixed 90 yards: live 20261213-003718 evacuated 100 yards from 83 yards out.
        from wotlkbuddy.questing.planned_route import elite_radius
        from wotlkbuddy.navigation.patrol_model import entry_from_guid
        return tuple((pos,elite_radius(entry_from_guid(key[0] if isinstance(key,tuple) else key),
                                       map_id,level))
                     for (seen_map,key),(pos,_) in memory.items()
                     if seen_map is None or map_id is None or seen_map==map_id)
    if plan is not None and getattr(plan,'map_id',None)==map_id and getattr(plan,'expires',0)>monotonic():
        # On a planned route, an elite is a threat inside its real range, not 90 yards.
        from wotlkbuddy.questing.planned_route import elite_radius
        from wotlkbuddy.navigation.patrol_model import entry_from_guid
        return tuple((pos,elite_radius(entry_from_guid(key[0] if isinstance(key,tuple) else key),
                                       map_id,plan.player_level))
                     for (seen_map,key),(pos,_) in memory.items()
                     if seen_map is None or seen_map==map_id)
    return tuple((pos,EVACUATION_CLEARANCE if isinstance(key,tuple) or key in moved
                  else STATIONARY_CLEARANCE)
                 for (seen_map,key),(pos,_) in memory.items()
                 if seen_map is None or map_id is None or seen_map==map_id)


def threatened_at(driver,point,map_id):
    return any(hypot(point.x-p.x,point.y-p.y)<radius for p,radius in threat_zones(driver,map_id))


def threatened(driver,where):
    return threatened_at(driver,where.position,where.map_id)


def patrol_scan_gate(driver,player,enemies,unknown,origin,path,log,*,map_id):
    from wotlkbuddy.questing.threat_scan import reject_unsafe_corridor
    escaping=reject_unsafe_corridor(driver,player,enemies,unknown,origin,path,log,map_id=map_id)
    hazards=remembered_patrols(driver,map_id)
    evacuating=getattr(driver,'hunt_travel_kind',None)=='elite_evacuation'
    if threatened_at(driver,origin,map_id):
        if not evacuating and getattr(driver,'hunt_evacuation_enabled',False) is True:
            raise EliteEvacuation('Unsafe encounter: elite evacuation required before further hunting')
        if not patrol_path_clear((origin,*path),hazards,radius=EVACUATION_CLEARANCE):
            raise EliteEvacuation('Unsafe encounter: elite evacuation route closes on patrol')
        return True
    return escaping or evacuating


def evacuation_path(nav,where,patrols,*,guard,anchors=()):
    origin=where.position
    closest=min(patrols,key=lambda p:clearance(origin,(p,)))
    heading=atan2(origin.y-closest.y,origin.x-closest.x)
    # Try previously traversed ground first, then radial endpoints. Prefer
    # an actual exit from the broad patrol region over a short local detour.
    points=[p for mid,p in reversed(anchors) if mid==where.map_id]
    for radius in (100.,140.,65.,40.):
        for offset in (0.,pi/4,-pi/4,pi/2,-pi/2,3*pi/4,-3*pi/4,pi):
            angle=heading+offset
            points.append(Vec3(origin.x+radius*cos(angle),origin.y+radius*sin(angle),origin.z))
    best=None
    for desired in points[:56]:
        guard()
        if desired.distance_to(origin)<12 or desired.distance_to(origin)>180:
            continue
        if clearance(desired,patrols)<clearance(origin,patrols)+10:
            continue
        try:
            point=nav.nearest_point(where.map_id,desired)
            if point is None or hypot(point.x-desired.x,point.y-desired.y)>5:
                continue
            raw=nav.find_path(where.map_id,origin,point)
            if not raw or raw[0].distance_to(origin)>2 or raw[-1].distance_to(point)>2:
                continue
            path=validate_nav_path(raw,origin,point,max_distance=250,max_step=9)
        except (OSError,ValueError,RuntimeError,TimeoutError):
            continue
        guard()
        if not patrol_path_clear(path,patrols,radius=EVACUATION_CLEARANCE):
            continue
        gap=clearance(path[-1],patrols)
        if gap>=EVACUATION_CLEARANCE:
            return path
        if gap>=clearance(origin,patrols)+10 and (best is None or gap>best[0]):
            best=gap,path
    return best[1] if best else None


def evacuate_hunt(*,driver,nav,capture,guard,world_position,move,log,anchors=()):
    """Travel outward before permitting the next objective; no ordinary pulls."""
    previous=getattr(driver,'hunt_travel_kind',None)
    driver.hunt_travel_kind='elite_evacuation'
    try:
        for _ in range(4):
            state=capture()
            guard(state)
            _,where=world_position(state)
            hazards=remembered_patrols(driver,where.map_id)
            if not threatened(driver,where):
                log('Elite evacuation complete: out of the elite\'s range; pausing the hunt briefly')
                raise EliteEvacuation('Unsafe encounter: elite patrol area evacuated; defer quest')
            if state.player.in_combat:
                raise EliteEvacuation('Unsafe encounter: combat interrupted elite evacuation')
            def check():
                current=capture()
                guard(current)
                if current.player.in_combat:
                    raise EliteEvacuation('Unsafe encounter: combat began during elite evacuation planning')
            path=evacuation_path(nav,where,hazards,guard=check,anchors=anchors)
            if not path:
                break
            log(f'Elite evacuation: moving {where.position.distance_to(path[-1]):.1f}y away from patrol; quest suspended')
            try:
                move(state,path)
            except LiveControlError as exc:
                if not recoverable_hunt_failure(exc):
                    raise
                log('Elite evacuation route interrupted; rechecking measured location')
        raise EliteEvacuation('Unsafe encounter: elite evacuation incomplete; defer hunt rather than pull nearby mobs')
    finally:
        driver.hunt_travel_kind=previous


def hunt_move_with_evacuation(state,*,driver,nav,capture,guard,world_position,move,escape_move,log,anchors=()):
    """Intercept patrol interruptions at the movement boundary, before camp retries."""
    guard(state)
    _,where=world_position(state)
    prior=getattr(driver,'hunt_evacuation_enabled',False)
    driver.hunt_evacuation_enabled=True
    try:
        if not state.player.in_combat and threatened(driver,where):
            evacuate_hunt(driver=driver,nav=nav,capture=capture,guard=guard,
                world_position=world_position,move=escape_move,log=log,anchors=anchors)
        try:
            return move(state)
        except LiveControlError as exc:
            if not recoverable_hunt_failure(exc):
                raise
            current=capture()
            guard(current)
            _,actual=world_position(current)
            if not current.player.in_combat and threatened(driver,actual):
                log('Elite patrol interrupted quest route; abandoning camp approach for evacuation')
                evacuate_hunt(driver=driver,nav=nav,capture=capture,guard=guard,
                    world_position=world_position,move=escape_move,log=log,anchors=anchors)
            raise
    finally:
        driver.hunt_evacuation_enabled=prior
