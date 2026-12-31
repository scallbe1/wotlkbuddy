"""Recover a failed hunt staging position without discarding the quest spawn."""
from math import atan2, cos, sin, pi, hypot

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.proxy import near_way
from wotlkbuddy.questing.hunt_routes import path_avoids_pack, recoverable_hunt_failure
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path


FLOOR_APPROACH_HEIGHT=6.


def is_height_failure(error):
    message=str(error).lower()
    return 'height/floor' in message or 'different heights/floors' in message


def floats_above(state, where, target):
    """He swims and it is deeper in the same water: no floor lies between them.

    Live 20261226-233720: Befouled Water Elementals on the lake bed, 15-27 yards
    under him, read as a lower storey, and he swam circles for a ramp down.
    """
    return getattr(state, 'swimming', None) is True and target.z < where.position.z


def firing_spot(state, where, target, awareness, reach=28.):
    """Where to go to have `target` in spell range; above one on a lake bed, on the surface."""
    dx, dy = where.position.x-target.x, where.position.y-target.y
    away = hypot(dx, dy)
    z, keep = target.z, min(32., max(12., away-3.)) if awareness else 12.
    if floats_above(state, where, target):
        z = where.position.z
        keep = min(away, max(16., reach*reach-(z-target.z)**2)**.5)
    if away < .1:
        raise LiveControlError('Target location equals player; range UI inconsistent')
    return Vec3(target.x+dx/away*keep, target.y+dy/away*keep, z)


def target_height_reachable(nav, where, target):
    """Separate a walkable hillside from an overlapping, disconnected floor."""
    origin = where.position
    if abs(origin.z-target.z) <= 4:
        return True
    if nav is None or origin.distance_to(target) > 45:
        return False
    try:
        raw = near_way(nav)(where.map_id, origin, target)
        if (not raw or raw[0].distance_to(origin) > 2.5
                or raw[-1].distance_to(target) > 2.5):
            return False
        # A complete validated mesh path establishes connectivity, not LOS.
        # segment_clear only accepts short same-floor sidesteps; using it on
        # every five-yard interpolated leg rejected legitimate hills/ramps.
        validate_nav_path(raw, origin, target, max_distance=100, max_step=5)
        return True
    except (OSError, ValueError, RuntimeError, TimeoutError, TypeError, AttributeError):
        return False


def lower_floor_approach_prefix(nav,where,target,*,include_indirect=False):
    """Walk toward a connected target floor or around a verified near-floor bend."""
    origin=where.position
    height=abs(origin.z-target.z)
    distance=origin.distance_to(target)
    if nav is None or (height<=FLOOR_APPROACH_HEIGHT and
            (not include_indirect or not 6<distance<=45)):
        return None
    try:
        raw=near_way(nav)(where.map_id,origin,target)
        if (not raw or raw[0].distance_to(origin)>2.5
                or raw[-1].distance_to(target)>2.5):
            return None
        path=validate_nav_path(raw,origin,target,max_distance=100,max_step=5)
        if height<=FLOOR_APPROACH_HEIGHT:
            length=sum(a.distance_to(b) for a,b in zip(path,path[1:]))
            # Spell range can report true across crypt walls at almost equal
            # Z. A substantial walkable detour is a reason to clear the route
            # in stages, not to assess the boss's entire room from here.
            if length<max(distance+8.,distance*1.5):
                return None
        # A fixed ten yard stub follows the straightest heading, and at the back
        # of a tower that is a flat run along the wall: live Arlan
        # 20261217-032714 logged the same 'Target height +3.2y' short prefix
        # nineteen times outside Captain Vachon while the validated route above
        # plainly rose to him. When the objective is a floor away, walk to the
        # foot of the climb so the next plan starts on the ramp.
        direction=1. if target.z>origin.z else -1.
        gained=0.
        foot=None
        for index in range(1,len(path)):
            gained+=(path[index].z-path[index-1].z)*direction
            if gained>=1.5:
                foot=index
                break
        if foot is not None and foot>=2:
            ramp=tuple(path[:foot])
            if ramp[-1].distance_to(origin)>3:
                return ramp
        prefix=[path[0]]
        length=0.
        for point in path[1:]:
            length+=prefix[-1].distance_to(point)
            prefix.append(point)
            if length>=10:
                break
        return tuple(prefix) if prefix[-1].distance_to(origin)>3 else None
    except (OSError,ValueError,RuntimeError,TimeoutError,TypeError,AttributeError):
        return None


def alternate_floor_points(nav,where,center,visited,hazards,check):
    """Sample alternate ranged approaches on both measured and spawn floors.

    Nearest-point projection is not evidence of actual arrival. A complete
    mesh path, followed by the existing live height checks, is still required.
    """
    origin=where.position
    nearest=getattr(nav,'nearest_point',None)
    if not callable(nearest):
        return []
    if hypot(origin.x-center.x,origin.y-center.y)>90:
        return []
    heading=atan2(origin.y-center.y,origin.x-center.x)
    options=[]
    for radius in (28.,18.):
        for offset in (pi/3,-pi/3,2*pi/3,-2*pi/3,0.,pi):
            for z in dict.fromkeys((origin.z,center.z)):
                check()
                desired=Vec3(center.x+radius*cos(heading+offset),
                             center.y+radius*sin(heading+offset),z)
                try:
                    point=nearest(where.map_id,desired)
                    if point is None or point.distance_to(desired)>4:
                        continue
                    if hypot(point.x-origin.x,point.y-origin.y)<8 or any(
                            hypot(point.x-p.x,point.y-p.y)<7 for p in visited):
                        continue
                    if any(point.distance_to(p)<3 for _,p in options):
                        continue
                    raw=nav.find_path(where.map_id,origin,point)
                    if not raw or raw[0].distance_to(origin)>3 or raw[-1].distance_to(point)>3:
                        continue
                    path=validate_nav_path(raw,origin,point,max_distance=180,max_step=9)
                    if not path_avoids_pack(path,hazards,radius=15):
                        continue
                    length=sum(a.distance_to(b) for a,b in zip(path,path[1:]))
                    options.append((length+2*abs(point.z-origin.z),point))
                except (OSError,ValueError,RuntimeError,TimeoutError):
                    continue
    return [point for _,point in sorted(options,key=lambda option:option[0])]


def recover_height_staging(goal,*,routes,driver,nav,capture,guard,world_position,
                           pid,map_id,navigate,now,clear_remaining_aggro,log):
    """Try up to three genuinely distinct positions per spawn per hunt."""
    key=(round(goal.x),round(goal.y),round(goal.z))
    attempted=routes.height_attempts.setdefault(key,[])
    def sample():
        current=capture()
        guard(current)
        observed_pid,where=world_position(current)
        if observed_pid!=pid or where.map_id!=map_id:
            raise LiveControlError('Map/PID changed during height recovery')
        return current,where
    def check():
        current,_=sample()
        if current.player.in_combat:
            from wotlkbuddy.questing.hunt_routes import RouteCombatInterrupted
            raise RouteCombatInterrupted('Aggro/combat detected during height recovery')
    from wotlkbuddy.questing.hunt_routes import RouteCombatInterrupted
    while len(attempted)<3:
        state,where=sample()
        if state.player.in_combat:
            clear_remaining_aggro(state)
            return True
        hazards=[p for p,t in getattr(driver,'dangerous_hunt_positions',[]) if now()-t<90]
        try:
            points=alternate_floor_points(nav,where,goal.position,
                routes.staging_visited+attempted,hazards,check)
        except RouteCombatInterrupted:
            current,_=sample()
            if current.player.in_combat:
                clear_remaining_aggro(current)
            return True
        if not points:
            return False
        point=points[0]
        attempted.append(point)
        routes.staging_visited.append(point)
        log(f'Height recovery {len(attempted)}/3: retaining spawn {goal.entry}; '
            f'trying alternate mesh firing position ({point.x:.2f},{point.y:.2f},{point.z:.2f})')
        current,measured=sample()
        if current.player.in_combat:
            clear_remaining_aggro(current)
            return True
        if measured.position.distance_to(where.position)>2:
            return True
        try:
            result=navigate(current,point)
        except LiveControlError as exc:
            from wotlkbuddy.questing.elite_evacuation import EliteEvacuation
            if isinstance(exc,EliteEvacuation) or not recoverable_hunt_failure(exc):
                raise
            log('Alternate height approach blocked: '+str(exc))
            continue
        if result.player.in_combat:
            clear_remaining_aggro(result)
        routes.force_spawn_search=False
        routes.recently_visited[key]=0
        return True
    return False
