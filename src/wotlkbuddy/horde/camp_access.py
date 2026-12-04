"""Recover a blocked camp approach from the measured floor.

A spawn's Z is not the terrain height of an arbitrary standoff point.
Use actual connected mesh prefixes and projected intermediate destinations;
never interpret a partial route as arrival at the requested spawn.
"""
from math import atan2,cos,sin,pi,hypot

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.hunt_routes import path_avoids_pack, recoverable_hunt_failure, RouteCombatInterrupted
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path


def terrain_access_failure(error):
    message=str(error).lower()
    return any(marker in message for marker in (
        'height/floor','different heights/floors','partial path',
        'mesh gap short','backtracked but fresh detour route unavailable',
        'no usable bounded waypoint path','no complete verified route to distant quest camp',
        'navmesh route starts away from the verified player position'))


def reachable_prefix(nav,map_id,origin,destination,*,guard):
    """Return only validated reachable geometry, with explicit endpoint."""
    best=()
    for smooth in (True,False):
        guard()
        try:
            raw=nav.find_path(map_id,origin,destination) if smooth else nav.find_path(
                map_id,origin,destination,smooth=False)
        except (OSError,ValueError,RuntimeError,TimeoutError,TypeError,AttributeError):
            continue
        guard()
        try:
            if (not raw or len(raw)<2 or raw[0].distance_to(origin)>3
                    or abs(raw[0].z-origin.z)>2):
                continue
            # Long queries can be partial; their verified prefix is useful
            # but the endpoint is never mislabeled as the desired location.
            path=validate_nav_path(raw,origin,raw[-1],max_distance=6000,max_step=5)
        except (OSError,ValueError,RuntimeError,TimeoutError,TypeError,AttributeError):
            continue
        if path[-1].distance_to(destination)<=3:
            return path
        if not best or path[-1].distance_to(destination)<best[-1].distance_to(destination):
            best=path
    return best


def access_stage(path,center,origin,visited,hazards):
    """Choose the farthest useful bounded prefix before the camp aggro area."""
    remaining=hypot(origin.x-center.x,origin.y-center.y)
    best=None
    distance=0.
    for i,(a,p) in enumerate(zip(path,path[1:]),1):
        distance+=a.distance_to(p)
        if distance>160 or p.distance_to(center)<19:
            break
        gap=hypot(p.x-center.x,p.y-center.y)
        if remaining-gap<8 or origin.distance_to(p)<8:
            continue
        if any(p.distance_to(old)<5 for old in visited):
            continue
        prefix=path[:i+1]
        if not path_avoids_pack(prefix,hazards,radius=19):
            continue
        if best is None or gap<best[0]:
            best=gap,prefix
    return best


def projected_relays(nav,where,center,*,guard):
    """Sample both sides of the failed corridor on actual realm/native floors."""
    from wotlkbuddy.navigation.realm_mesh import default_mesh_atlas
    from wotlkbuddy.navigation.realm_terrain import default_atlas
    atlas=default_mesh_atlas()
    ground=default_atlas()
    origin=where.position
    distance=hypot(center.x-origin.x,center.y-origin.y)
    heading=atan2(center.y-origin.y,center.x-origin.x)
    if distance>85:
        radius=min(100.,distance*.55)
        samples=[(origin.x+radius*cos(heading+angle),origin.y+radius*sin(heading+angle))
                 for angle in (pi/4,-pi/4,0.,pi/2,-pi/2)]
    else:
        heading+=pi
        samples=[(center.x+radius*cos(heading+angle),center.y+radius*sin(heading+angle))
                 for radius in (28.,22.) for angle in (pi/3,-pi/3,2*pi/3,-2*pi/3,0.)]
    for x,y in samples:
        guard()
        heights=atlas.heights(where.map_id,x,y) if atlas is not None else None
        terrain=ground.height(where.map_id,x,y) if ground is not None else None
        zs=list(heights or ())
        if terrain is not None:
            zs.append(terrain)
        zs.extend((origin.z,center.z))
        seen=[]
        for z in sorted(set(zs),key=lambda z:abs(z-origin.z))[:3]:
            guard()
            try:
                point=nav.nearest_point(where.map_id,Vec3(x,y,z))
                if (point is None or hypot(point.x-x,point.y-y)>4 or
                        abs(point.z-z)>6 or any(point.distance_to(old)<3 for old in seen)):
                    continue
                seen.append(point)
                yield point
            except (OSError,ValueError,RuntimeError,TimeoutError,TypeError,AttributeError):
                continue


def plan_camp_access(nav,where,center,*,visited,hazards,guard):
    origin=where.position
    direct=reachable_prefix(nav,where.map_id,origin,center,guard=guard)
    stage=access_stage(direct,center,origin,visited,hazards)
    # A complete direct approach can use its actual connected standoff.
    if stage and stage[0]<=35:
        return stage[1]
    ranked=[stage] if stage else []
    for i,point in enumerate(projected_relays(nav,where,center,guard=guard)):
        if i>=12:
            break
        if origin.distance_to(point)<8 or any(point.distance_to(p)<5 for p in visited):
            continue
        path=reachable_prefix(nav,where.map_id,origin,point,guard=guard)
        candidate=access_stage(path,center,origin,visited,hazards)
        if candidate:
            ranked.append(candidate)
    return min(ranked,key=lambda row:row[0])[1] if ranked else ()


def recover_camp_access(goal,*,routes,driver,nav,capture,guard,world_position,pid,map_id,
                        navigate,now,clear_remaining_aggro,log):
    """Try alternative measured terrain before declaring a spawn unreachable."""
    key=(round(goal.x),round(goal.y),round(goal.z))
    def observe():
        state=capture()
        guard(state)
        observed_pid,where=world_position(state)
        if observed_pid!=pid or where.map_id!=map_id:
            raise LiveControlError('Map/PID changed during camp access recovery')
        if state.player.in_combat:
            raise RouteCombatInterrupted('Combat during camp access planning')
        return state,where
    try:
        while routes.access_attempts.get(key,0)<6:
            state,where=observe()
            hazards=[p for p,t in getattr(driver,'dangerous_hunt_positions',[]) if now()-t<90]
            path=plan_camp_access(nav,where,goal.position,visited=routes.staging_visited,
                                  hazards=hazards,guard=observe)
            if not path:
                return False
            routes.access_attempts[key]=routes.access_attempts.get(key,0)+1
            point=path[-1]
            routes.staging_visited.append(point)
            current,measured=observe()
            if measured.position.distance_to(where.position)>2:
                return True
            log(f'Camp access recovery {routes.access_attempts[key]}/6: retaining objective '
                f'entry {goal.entry}; verified alternate stage {point.distance_to(goal.position):.1f}y from spawn')
            try:
                result=navigate(current,point,approach_path=path)
            except LiveControlError as exc:
                from wotlkbuddy.horde.elite_evacuation import EliteEvacuation
                if isinstance(exc,EliteEvacuation):
                    raise
                if not recoverable_hunt_failure(exc) and not terrain_access_failure(exc):
                    raise
                log('Alternate camp stage interrupted; reobserving: '+str(exc))
                continue
            guard(result)
            if result.player.in_combat:
                clear_remaining_aggro(result)
                return True
            _,actual=world_position(result)
            if actual.position.distance_to(where.position)>=5:
                routes.recently_visited[key]=0
                routes.force_spawn_search=False
                return True
    except RouteCombatInterrupted:
        current=capture()
        guard(current)
        if current.player.in_combat:
            clear_remaining_aggro(current)
        return True
    return False
