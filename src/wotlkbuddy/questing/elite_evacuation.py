"""A dangerous patrol terminates hunt work and triggers geographic evacuation."""
from math import atan2,cos,sin,pi,hypot
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elite_avoidance import remembered_patrols,patrol_path_clear
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable, recoverable_hunt_failure
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path


class EliteEvacuation(EncounterRouteUnavailable):
    """Defer the affected objective; never retry its local camp approach."""


def clearance(point,patrols):
    """Yards outside the nearest elite zone (negative inside), each by its own range."""
    from wotlkbuddy.questing.elite_threats import gap
    return gap(point,patrols)


# Leave an elite's range by this much before calling the evacuation done.
EVACUATED_MARGIN=10.


def threat_zones(driver,map_id):
    """(position, radius) per remembered live elite: its range for his level."""
    from wotlkbuddy.questing.elite_threats import player_level, radius_of
    level=player_level(driver)
    return tuple((zone,radius_of(zone,level)) for zone in remembered_patrols(driver,map_id))


def threatened_at(driver,point,map_id):
    from wotlkbuddy.questing.elite_threats import behind_wall
    return any(hypot(point.x-p.x,point.y-p.y)<radius and not behind_wall(p,point)
               for p,radius in threat_zones(driver,map_id))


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
        if not patrol_path_clear((origin,*path),hazards):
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
        if not patrol_path_clear(path,patrols):
            continue
        gap=clearance(path[-1],patrols)
        if gap>=EVACUATED_MARGIN:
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
