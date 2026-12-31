"""Recover a blocked camp approach from the measured floor.

A spawn's Z is not the terrain height of an arbitrary standoff point.
Use actual connected mesh prefixes and projected intermediate destinations;
never interpret a partial route as arrival at the requested spawn.
"""
from math import atan2,cos,sin,pi,hypot

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.proxy import near_way
from wotlkbuddy.questing.hunt_routes import path_avoids_pack, recoverable_hunt_failure, RouteCombatInterrupted
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.rejected_encounters import rejected_route_hazards
from wotlkbuddy.live.world_travel import validate_nav_path


def terrain_access_failure(error):
    message=str(error).lower()
    return any(marker in message for marker in (
        'height/floor','different heights/floors','partial path',
        'mesh gap short','backtracked but fresh detour route unavailable',
        'no usable bounded waypoint path','no complete verified route to distant quest camp',
        'navmesh route starts away from the verified player position'))


def staging_needs_recovery(nav,where,staging):
    """A generated stand-off XY inherits spawn Z, not the ground under it."""
    try:
        raw=nav.find_path(where.map_id,where.position,staging)
        validate_nav_path(raw,where.position,staging,max_step=9)
        return False
    except LiveControlError as exc:
        if terrain_access_failure(exc):
            return True
        raise
    except (OSError,ValueError,RuntimeError,TimeoutError,AttributeError,TypeError):
        return True


def reachable_prefix(nav,map_id,origin,destination,*,guard):
    """Return only validated reachable geometry, with explicit endpoint."""
    best=()
    way=near_way(nav) if local_floor_access(origin,destination) else nav.find_path
    for smooth in (True,False):
        guard()
        try:
            raw=way(map_id,origin,destination) if smooth else nav.find_path(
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
            path=validate_nav_path(raw,origin,raw[-1],max_step=5)
        except (OSError,ValueError,RuntimeError,TimeoutError,TypeError,AttributeError):
            continue
        if path[-1].distance_to(destination)<=3:
            return path
        if not best or path[-1].distance_to(destination)<best[-1].distance_to(destination):
            best=path
    return best


STAGE_WALK=160.
DETOUR_WALK=320.   # the way up a hill can first lead away from the camp
STAGE_PROGRESS=20. # a stage this much closer is progress, not a retry
MAX_STAGES=16      # hard cap per spawn however much progress is made


def access_stage(path,center,origin,visited,hazards,walk=STAGE_WALK):
    """Choose the farthest useful bounded prefix before the camp aggro area."""
    remaining=hypot(origin.x-center.x,origin.y-center.y)
    best=None
    distance=0.
    for i,(a,p) in enumerate(zip(path,path[1:]),1):
        distance+=a.distance_to(p)
        if distance>walk or p.distance_to(center)<19:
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


def projected_relays(nav,where,center,*,guard,prefer_target_floor=False):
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
        reference_z=center.z if prefer_target_floor else origin.z
        for z in sorted(set(zs),key=lambda z:abs(z-reference_z))[:3]:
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


def local_floor_access(origin,center):
    return abs(origin.z-center.z)>8 and hypot(origin.x-center.x,origin.y-center.y)<=65


def floor_access_stage(path,center,origin,visited,hazards):
    """A short stage along a route that actually leads toward the target floor."""
    if len(path)<2:
        return ()
    end=path[-1]
    if sum(a.distance_to(b) for a,b in zip(path,path[1:]))>160:
        return ()
    # A partial route may be useful, but a surface route with favorable XY
    # is not evidence of access to a crypt below it.
    if (abs(end.z-center.z)>abs(origin.z-center.z)-3
            or end.distance_to(center)>origin.distance_to(center)+8):
        return ()
    prefix=[path[0]]
    length=0.
    best=()
    for a,b in zip(path,path[1:]):
        length+=a.distance_to(b)
        if length>10 or b.distance_to(center)<4:
            break
        prefix.append(b)
        if (origin.distance_to(b)>=2.5 and
                all(b.distance_to(old)>=2 for old in visited) and
                path_avoids_pack(prefix,hazards,radius=19)):
            best=tuple(prefix)
    return best


def plan_floor_access(nav,where,center,*,visited,hazards,guard):
    """Follow the reachable descent, even when a staircase bends away in XY."""
    origin=where.position
    direct=reachable_prefix(nav,where.map_id,origin,center,guard=guard)
    stage=floor_access_stage(direct,center,origin,visited,hazards)
    if stage:
        return stage
    ranked=[]
    for i,point in enumerate(projected_relays(nav,where,center,guard=guard,prefer_target_floor=True)):
        if i>=18:
            break
        if abs(point.z-center.z)>abs(origin.z-center.z)-3:
            continue
        path=reachable_prefix(nav,where.map_id,origin,point,guard=guard)
        stage=floor_access_stage(path,center,origin,visited,hazards)
        if stage:
            ranked.append((abs(path[-1].z-center.z),path[-1].distance_to(center),stage))
    return min(ranked,key=lambda row:row[:2])[2] if ranked else ()


def plan_camp_access(nav,where,center,*,visited,hazards,guard):
    origin=where.position
    if local_floor_access(origin,center):
        return plan_floor_access(nav,where,center,visited=visited,hazards=hazards,guard=guard)
    direct=reachable_prefix(nav,where.map_id,origin,center,guard=guard)
    stage=access_stage(direct,center,origin,visited,hazards)
    # A complete direct approach can use its actual connected standoff.
    if stage and stage[0]<=35:
        return stage[1]
    paths=[direct]
    for i,point in enumerate(projected_relays(nav,where,center,guard=guard)):
        if i>=12:
            break
        if origin.distance_to(point)<8 or any(point.distance_to(p)<5 for p in visited):
            continue
        paths.append(reachable_prefix(nav,where.map_id,origin,point,guard=guard))
    # Live 20261219-004041: below Agamand Mills, the only way up the hill
    # first runs 60 yards back west along the road, so no point within 160
    # yards of walking was any closer to the crypt and no stage was found.
    # Tras had walked that very path (road 2878,490 to the mills 2857,574).
    # When the short walk finds nothing, a longer one may.
    for walk in (STAGE_WALK,DETOUR_WALK):
        ranked=[c for c in (access_stage(path,center,origin,visited,hazards,walk=walk)
                            for path in paths) if c]
        if ranked:
            return min(ranked,key=lambda row:row[0])[1]
    return ()


def closer_by(before,after,center):
    return hypot(before.x-center.x,before.y-center.y)-hypot(after.x-center.x,after.y-center.y)


def stage_budget(routes,key):
    """Progress does not use up retries, but no spawn gets more than MAX_STAGES."""
    total=getattr(routes,'access_total',None)
    if total is None:
        total=routes.access_total={}
    if total.get(key,0)>=MAX_STAGES:
        return False
    total[key]=total.get(key,0)+1
    return True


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
        while routes.access_attempts.get(key,0)<6 and stage_budget(routes,key):
            state,where=observe()
            floor=local_floor_access(where.position,goal.position)
            hazards=[p for p,t in getattr(driver,'dangerous_hunt_positions',[]) if now()-t<90]
            if floor:
                hazards.extend(routes.terrain.failed_assault_positions(map_id,goal.entry,goal.position))
                hazards.extend(rejected_route_hazards(driver,map_id))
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
            if floor:
                log(f'Connected floor access: target z={goal.z:.2f}; short checked stage z={point.z:.2f}')
            log(f'Camp access recovery {routes.access_attempts[key]}/6: retaining objective '
                f'entry {goal.entry}; verified alternate stage {point.distance_to(goal.position):.1f}y from spawn '
                f'(stage {routes.access_total.get(key,0)}/{MAX_STAGES}; stages that gain {STAGE_PROGRESS:.0f}y+ '
                'do not use up a retry)')
            try:
                result=navigate(current,point,approach_path=path,**({'preserve_approach':True} if floor else {}))
            except LiveControlError as exc:
                from wotlkbuddy.questing.elite_evacuation import EliteEvacuation
                if isinstance(exc,EliteEvacuation):
                    raise
                if not recoverable_hunt_failure(exc) and not terrain_access_failure(exc):
                    raise
                log('Alternate camp stage interrupted; reobserving: '+str(exc))
                if not floor:
                    continue
                result=capture()
            guard(result)
            if result.player.in_combat:
                clear_remaining_aggro(result)
                return True
            _,actual=world_position(result)
            if actual.map_id!=map_id:
                raise LiveControlError('Map changed during camp approach')
            if floor and abs(actual.position.z-goal.z)<abs(where.position.z-goal.z)-2:
                routes.access_attempts[key]=0  # confirmed descent, not an exhausted retry
            if not floor and closer_by(where.position,actual.position,goal.position)>=STAGE_PROGRESS:
                # Live 20261219-004041: from Brill each stage came ~150 yards
                # closer, so the six retries were spent on progress and the
                # last stage stopped at the foot of the hill, one short.
                routes.access_attempts[key]-=1
            if actual.position.distance_to(where.position)>=(2.5 if floor else 5):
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

