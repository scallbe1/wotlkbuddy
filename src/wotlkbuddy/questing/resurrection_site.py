"""Find secluded reclaim positions away from the original death location."""
from dataclasses import dataclass
from math import atan2, cos, sin, pi, hypot, isfinite, sqrt

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.navigation.proxy import ahead, near_way

# AzerothCore CORPSE_RECLAIM_RADIUS is 39 yards in 3D. Plan slightly
# inside it for movement drift; live retrieve readiness remains mandatory.
MIN_OFFSET = 18.0
MAX_OFFSET = 39.0
TARGET_OFFSET = 37.5
MIN_CLEARANCE = 26.0
MAX_RECLAIM_THREATS = 0
FALLBACK_CLEARANCE = 18.0
APPROACH_DISTANCE = 42.0
MEAL_SECONDS = 35.
WANDER = 2.0                    # they shift about a little while he gets up and eats
LONE_SECONDS = 4.               # that long he waits for a single one he beats to move off
LAST_RESORT = 'last resort'     # the quietest place there is, whoever stands there


@dataclass(frozen=True, slots=True)
class Hazard(Vec3):
    """An enemy's place, with how close he may come before it notices him.

    Live 20261223-060120: he died inside Fenris Keep and stayed a ghost for
    five hours. Someone was always within 26 yards, behind a wall or a floor
    away. Only one that would see him there matters.
    """
    reach: float = MIN_CLEARANCE
    map_id: int | None = None
    mob: str = ''
    weak: bool = False      # an ordinary one, not above his level


def hazards_of(player, map_id, mobs, driver=None):
    """Where each stands now, and where a patrol will walk while he gets up and eats."""
    from wotlkbuddy.questing.patrol_walk import walk_ahead
    from wotlkbuddy.questing.safe_rest import aggro_radius, weaker
    found = []
    for m in mobs:
        reach = min(MIN_CLEARANCE, aggro_radius(player, m) + WANDER)
        places = [m.position, *(p for way in walk_ahead(driver, map_id, m, MEAL_SECONDS)
                                for i, (_, p) in enumerate(way) if i and i % 6 == 0)]
        found += [Hazard(p.x, p.y, p.z, reach, map_id, getattr(m, 'guid', ''), weaker(player, m)) for p in places]
    return tuple(found)


def hazards_around(state, where, corpse, *, driver, scan):
    from wotlkbuddy.questing.isolation import note_positions
    centers = (where.position,) if where.position.distance_to(corpse) < 2 else (where.position, corpse)
    mobs = tuple({m.guid: m for center in centers for m in scan(center)}.values())
    note_positions(driver, mobs)        # who walks, and which way
    return hazards_of(state.player, where.map_id, mobs, driver)


def notices(hazard, point):
    from wotlkbuddy.questing.sight import walled
    return (abs(point.z-hazard.z) <= 8
            and hypot(point.x-hazard.x, point.y-hazard.y) < getattr(hazard, 'reach', MIN_CLEARANCE)
            and not walled(getattr(hazard, 'map_id', None), point, hazard))


def clearance(point, hazards):
    # Ignore only clearly separated floors; uncertainty is conservative.
    return min((hypot(point.x-h.x,point.y-h.y) for h in hazards
                if abs(point.z-h.z) <= 8), default=float('inf'))


def nearby_threats(point, hazards):
    """Count individual potentially aggressive living units on nearby floors."""
    near = [h for h in hazards if notices(h, point)]
    # A patrol stands in the list once for every place it will walk past: that is one enemy.
    seen = {getattr(h, 'mob', '') or h: h for h in reversed(near)}
    return tuple(h for h in near if seen.get(getattr(h, 'mob', '') or h) is h)


def one_he_beats(local):
    """A single ordinary enemy not above his level: no reason to stay a ghost.

    Live 20270101-043841: 40 seconds beside his body for one weak enemy 20 yards away.
    """
    return len(local) == 1 and getattr(local[0], 'weak', False)


def in_reclaim_ring(point, corpse):
    return MIN_OFFSET <= point.distance_to(corpse) <= MAX_OFFSET


def local_reclaim_threats(nav, map_id, point, hazards):
    """Map nearby potential attackers to the actual terrain around a site.

    A validated long detour is evidence of separated terrain, not spell LOS.
    Close creatures, incomplete navmesh results and failed queries remain
    threats. Do not infer a wall merely from a failed path query.
    """
    local = []
    ahead(nav,map_id,ways=[(point,e) for e in nearby_threats(point,hazards) if point.distance_to(e)>10])
    for enemy in nearby_threats(point,hazards):
        distance = point.distance_to(enemy)
        if distance <= 10:
            local.append(enemy)
            continue
        try:
            path = near_way(nav)(map_id,point,enemy)
            if (len(path)>=2 and path[0].distance_to(point)<=2 and
                    path[-1].distance_to(enemy)<=2):
                length = sum(a.distance_to(b) for a,b in zip(path,path[1:]))
                if isfinite(length) and length >= max(35.,distance*2.5):
                    # A mob on the other side of a large walkable detour
                    # is less likely to join immediate melee aggro.
                    continue
        except (OSError,RuntimeError,ValueError,TimeoutError,LiveControlError,TypeError):
            pass
        local.append(enemy)
    return tuple(local)


def acceptable_site(point, corpse, hazards):
    return (in_reclaim_ring(point,corpse) and
            (len(near := nearby_threats(point,hazards)) <= MAX_RECLAIM_THREATS or one_he_beats(near)))


def reclaim_window_ok(nav,map_id,point,hazards,*,fallback=False):
    local=local_reclaim_threats(nav,map_id,point,hazards)
    if not local or fallback == LAST_RESORT or one_he_beats(local):
        return True
    return (fallback and len(local)==1 and clearance(point,local)>=FALLBACK_CLEARANCE)


def reclaim_escape_path(nav,map_id,point,hazards,*,route_hints=()):
    """Only accept a fallback with a real outward route to zero threats."""
    if not reclaim_window_ok(nav,map_id,point,hazards,fallback=True):
        return None
    if not local_reclaim_threats(nav,map_id,point,hazards):
        return ()
    path=plan_rest_site(nav,map_id,point,hazards,route_hints=route_hints)
    if not path or local_reclaim_threats(nav,map_id,path[-1],hazards):
        return None
    if any(clearance(b,hazards)<clearance(point,hazards)-1 for b in path[1:]):
        return None
    return path


def watch_reclaim_window(*, sample, read_hazards, corpse, nav, map_id,
                         sleep, now, log=lambda _:None,
                         patrol_seconds=10, reclaim_seconds=60, fallback=False):
    """Wait for a stable zero-attacker opening without moving the ghost.

    Do not abandon a usable spot merely because a patrol passes once.
    Require two safe observations in a row (four for a fallback).
    """
    state, pos = sample()
    if not in_reclaim_ring(pos.position,corpse):
        return None
    wet = water_check(map_id)
    origin = pos.position
    began = now()
    deadline = began+reclaim_seconds
    crowded = stable = 0
    previous_count = None
    for _ in range(int(reclaim_seconds/.5)+1):
        if (not state.player.dead or not state.death_state.ghost or
                pos.map_id!=map_id or pos.position.distance_to(origin)>1.8 or
                not in_reclaim_ring(pos.position,corpse)):
            return None
        if getattr(state, 'swimming', None) is True or wet(pos.position):
            log('Reclaim position is in water; checking another site')
            return None
        hazards = tuple(read_hazards(state,corpse))
        local = local_reclaim_threats(nav,map_id,pos.position,hazards)
        count = len(local)
        if count != previous_count:
            distances = ', '.join(f'{pos.position.distance_to(p):.1f}y' for p in local)
            log(f'Reclaim watch: {count} nearby potential attackers'
                + (f' ({distances})' if distances else ''))
            previous_count = count
        eligible=count==0 or now()-began>=LONE_SECONDS and one_he_beats(local) or (fallback and count==1 and clearance(pos.position,local)>=FALLBACK_CLEARANCE)
        if eligible and state.death_state.retrieve_ready:
            stable += 1
            if stable >= (4 if fallback else 2):
                return pos.position
        else:
            stable = 0
        if not eligible:
            crowded += 1
            if crowded >= int(patrol_seconds/.5):
                break
        else:
            crowded = 0
        if now() >= deadline:
            break
        sleep(.5)
        state,pos=sample()
    return None


def approach_path(nav, map_id, origin, corpse):
    """Follow the previously proven corpse route only to the vicinity.

    Creatures cannot engage a ghost in normal outdoor WotLK. Do not apply
    resurrection-site clearance rules to this approach.
    """
    if origin.distance_to(corpse) <= APPROACH_DISTANCE:
        return ()
    raw = nav.find_path(map_id,origin,corpse)
    path = validate_nav_path(raw,origin,corpse,max_step=9)
    for i, point in enumerate(path[1:],1):
        if point.distance_to(corpse) <= APPROACH_DISTANCE:
            return path[:i+1]
    raise LiveControlError('Corpse route never reaches reclaim vicinity')


def alternate_approach_path(nav, map_id, origin, corpse, *, failed_points=(), excluded_ends=(), log=lambda _:None):
    """Find a complete ghost route to a different reclaim-side position.

    Local mesh staging points permit an initial move away from a fence.
    Neither a partial route nor a straight line through a fence is accepted.
    """
    if origin.distance_to(corpse)<=APPROACH_DISTANCE:
        return ()
    def project(desired):
        try:
            point=nav.nearest_point(map_id,desired)
            if point is not None and point.distance_to(desired)<=3:
                return point
        except (OSError,RuntimeError,ValueError,TimeoutError,LiveControlError,TypeError):
            pass
        return None
    def route(start,end):
        try:
            raw=nav.find_path(map_id,start,end)
            if not raw or raw[0].distance_to(start)>2.5 or raw[-1].distance_to(end)>2:
                return None
            return validate_nav_path(raw,start,end,max_step=9)
        except (OSError,RuntimeError,ValueError,TimeoutError,LiveControlError,TypeError):
            return None
    def avoids_failed(path):
        # Ignore the actual starting point, which may itself be beside a
        # fence. Reject routes that return to a previous failed location.
        return not any(point.distance_to(f)<3 for point in path[1:]
                       for f in failed_points if f.distance_to(origin)>3)
    def length(path):
        return sum(a.distance_to(b) for a,b in zip(path,path[1:]))
    heading=atan2(origin.y-corpse.y,origin.x-corpse.x)
    ends=[]
    for offset in (0,pi/3,-pi/3,2*pi/3,-2*pi/3,pi):
        angle=heading+offset
        point=project(Vec3(corpse.x+33*cos(angle),corpse.y+33*sin(angle),corpse.z))
        if (point is not None and in_reclaim_ring(point,corpse) and
                not any(point.distance_to(end)<8 for end in excluded_ends)):
            ends.append(point)
    # Try the alternative ring endpoints directly, then explicitly search
    # for a reachable local staging point and a complete onward route.
    candidates=[]
    for end in ends:
        path=route(origin,end)
        if path and avoids_failed(path):
            candidates.append(path)
    if candidates:
        best=min(candidates,key=length)
        log(f'Alternate corpse approach: complete route to {best[-1].distance_to(corpse):.1f}y from body')
        return best
    heading=atan2(corpse.y-origin.y,corpse.x-origin.x)
    for radius in (8.,16.):
        for offset in (pi/2,-pi/2,pi,pi/4,-pi/4,3*pi/4,-3*pi/4,0):
            angle=heading+offset
            point=project(Vec3(origin.x+radius*cos(angle),origin.y+radius*sin(angle),origin.z))
            if point is None or point.distance_to(origin)<4:
                continue
            if any(point.distance_to(f)<4 for f in failed_points):
                continue
            first=route(origin,point)
            if not first or not avoids_failed(first):
                continue
            # Limit expensive onward queries. The corpse itself is a valid
            # goal only when a complete route exists; stop at reclaim range.
            for end in [corpse]+ends[:3]:
                second=route(first[-1],end)
                if not second:
                    continue
                joined=first+second[1:]
                if not avoids_failed(joined):
                    continue
                for index,p in enumerate(joined[1:],1):
                    if (in_reclaim_ring(p,corpse) and
                            not any(p.distance_to(end)<8 for end in excluded_ends)):
                        try:
                            verified=validate_nav_path(joined[:index+1],origin,p,max_step=9)
                        except LiveControlError:
                            break
                        log(f'Alternate corpse approach via staging XYZ ({point.x:.2f},{point.y:.2f},{point.z:.2f}); '
                            f'complete route to reclaim vicinity')
                        return verified
    raise LiveControlError('No complete alternative corpse approach found from measured position')


def reclaim_probe_positions(origin, corpse):
    """Sample the 3D reclaim shell, with extra detail at the ghost's floor."""
    heading = atan2(origin.y-corpse.y, origin.x-corpse.x)
    heights = (0., -5., 5., -12., 12., -22., 22., -28., 28., -34., 34., -37., 37.)
    current_dz = origin.z-corpse.z
    # Retain the original inner-ring coverage on the body floor; at other
    # elevations sample horizontal radii obtained from the sphere equation.
    for dz in dict.fromkeys((current_dz, *heights)):
        if abs(dz) >= MAX_OFFSET:
            continue
        radii = (TARGET_OFFSET, 35., 30., 24., 19.) if abs(dz)<=5 else (TARGET_OFFSET, 34.)
        for radius in radii:
            if abs(dz)>radius:
                continue
            horizontal = sqrt(radius*radius-dz*dz)
            count = 12 if abs(dz)<=5 or dz==current_dz else 8
            for i in range(count):
                angle = heading+2*pi*i/count
                yield Vec3(corpse.x+horizontal*cos(angle),
                           corpse.y+horizontal*sin(angle),corpse.z+dz)


def project_reclaim_probe(nav, map_id, desired):
    """Do not accept a probe snapped to a different level of the crypt."""
    try:
        point = nav.nearest_point(map_id,desired)
        if (point is not None and abs(point.z-desired.z)<=3.5 and
                hypot(point.x-desired.x,point.y-desired.y)<=2.5):
            return point
    except (OSError,RuntimeError,ValueError,TimeoutError,LiveControlError,TypeError):
        pass
    return None


def reclaim_route_samples(path, corpse):
    """Keep route waypoints and interpolate crossings of the outer shell.

    Interpolation stays on a validated Detour segment, never through a wall.
    A path may enter the sphere on the surface before it descends to the body.
    """
    for a,b in zip(path,path[1:]):
        yield a
        if (a.distance_to(corpse)>TARGET_OFFSET) == (b.distance_to(corpse)>TARGET_OFFSET):
            continue
        outside,inside = (a,b) if a.distance_to(corpse)>TARGET_OFFSET else (b,a)
        for _ in range(12):
            mid=Vec3((inside.x+outside.x)/2,(inside.y+outside.y)/2,(inside.z+outside.z)/2)
            if mid.distance_to(corpse)>TARGET_OFFSET:
                outside=mid
            else:
                inside=mid
        yield inside
    if path:
        yield path[-1]


FLOOR_CHANGE_YARDS = 6.  # a height difference beyond a ramp step is another floor


def reclaim_site_rank(point, origin, corpse, hazards, *, spawn_hints=(), threat_count=None):
    """Prefer clear outer-ring positions, avoiding unnecessary floor changes."""
    count = len(nearby_threats(point,hazards)) if threat_count is None else threat_count
    # Live 20261214-024823: with no threats anywhere, a site 19 yards below the
    # corpse in the Undercity ranked level with the corpse's own floor; the
    # ghost ran past the body and 187 yards round to the lower floor.
    other_floor = abs(point.z-corpse.z) > FLOOR_CHANGE_YARDS
    return (count, other_floor, -min(50.,clearance(point,hazards)), -min(35.,clearance(point,spawn_hints)),
            point.distance_to(corpse)<34., origin.distance_to(point),
            -point.distance_to(corpse))


def water_check(map_id):
    """A predicate for points under water on this map (False without mesh data).

    Live 20261214-042432: the ghost resurrected in the Undercity canal (ghosts
    walk on water) and sat two minutes unable to eat or drink.
    """
    from wotlkbuddy.navigation.deep_water import deep
    from wotlkbuddy.navigation.realm_mesh import default_mesh_atlas, under_water
    atlas = default_mesh_atlas()
    return lambda point: under_water(atlas, map_id, point) is True or deep(map_id, point)


def plan_resurrection_sites(nav, map_id, origin, corpse, hazards, *, spawn_hints=(),
                            route_points=(), scout=False, dry=True):
    """Rank reachable outer-ring navmesh points; never fall back to the body."""
    points = []
    wet = water_check(map_id) if dry else lambda point: False
    def add(point):
        if (point is not None and all(isfinite(v) for v in (point.x,point.y,point.z))
                and in_reclaim_ring(point,corpse) and not wet(point)
                and (scout or acceptable_site(point,corpse,hazards))
                and not any(point.distance_to(other)<2 for other in points)):
            points.append(point)
    add(origin)
    # The known corpse route already supplies reachable terrain samples,
    # including cave floors where nearest_point probes at corpse Z fail.
    for point in route_points:
        add(point)
    probes = tuple(reclaim_probe_positions(origin,corpse))
    ahead(nav,map_id,probes)
    for desired in probes:
        add(project_reclaim_probe(nav,map_id,desired))
    # Static spawn positions include friendly, neutral and dead creatures.
    # Use them to rank sites, never as a veto on the ghost's travel.
    points.sort(key=lambda p: reclaim_site_rank(p,origin,corpse,hazards,spawn_hints=spawn_hints))
    ahead(nav,map_id,ways=[(origin,p) for p in points[:24]])
    near = near_way(nav)
    for way,some in ((near,24),(nav.find_path,6))[:1 if near == nav.find_path else 2]:  # the second gets off a ledge, slowly
        sites = reachable_sites(way,map_id,origin,corpse,points[:some],wet,12 if scout else 6)
        if sites:
            break
    return sites


def reachable_sites(way,map_id,origin,corpse,points,wet,enough):
    sites = []
    for point in points:
        if origin.distance_to(point) <= 1.5 and in_reclaim_ring(origin,corpse):
            sites.append((point, ()))
            continue
        try:
            raw = way(map_id,origin,point)
            if not raw or raw[0].distance_to(origin)>2.5 or raw[-1].distance_to(point)>2:
                continue
            path = validate_nav_path(raw,origin,point,max_step=9)
            if not in_reclaim_ring(path[-1],corpse) or wet(path[-1]):
                continue
        except (OSError,RuntimeError,ValueError,TimeoutError,LiveControlError):
            continue
        sites.append((point,path))
        if len(sites)>=enough:
            break
    return sites


def plan_rest_site(nav,map_id,origin,hazards,*,route_hints=(),short=False):
    """Prefer a zero-threat retreat; otherwise make a measurable safer step.

    Use previously traversed ghost waypoints and local mesh samples. Avoid
    adding any new nearby potential attackers along the retreat.
    """
    hazards=tuple(hazards)
    wet = water_check(map_id)
    initial=local_reclaim_threats(nav,map_id,origin,hazards)
    if not initial:
        return ()
    initial_clearance=clearance(origin,initial)
    points=list(route_hints)
    radii=(5.,8.,12.,16.,22.) if short else (8.,14.,22.,32.,44.)
    ahead(nav,map_id,[Vec3(origin.x+r*cos(2*pi*i/12),origin.y+r*sin(2*pi*i/12),origin.z+dz)
                      for r in radii for i in range(12) for dz in (0.,-4.,4.)])
    for radius in radii:
        for i in range(12):
            angle=2*pi*i/12
            for dz in (0.,-4.,4.):
                desired=Vec3(origin.x+radius*cos(angle),origin.y+radius*sin(angle),origin.z+dz)
                try:
                    point=nav.nearest_point(map_id,desired)
                    if point is not None and point.distance_to(desired)<=3:
                        points.append(point)
                except (OSError,RuntimeError,ValueError,TimeoutError,LiveControlError):
                    continue
    ranked=[]
    seen=[]
    for point in points:
        if (wet(point) or not 4<=origin.distance_to(point)<=(23 if short else 50) or abs(point.z-origin.z)>10
                or any(point.distance_to(other)<2 for other in seen)):
            continue
        seen.append(point)
        # Cheap geometric rank limits expensive path queries.
        ranked.append((len(nearby_threats(point,hazards)),
                       -min(27. if short else 45.,clearance(point,hazards)),origin.distance_to(point),point))
    ranked.sort(key=lambda item:item[:3])
    candidates=[]
    for _,_,_,point in ranked[:36]:
        try:
            local=local_reclaim_threats(nav,map_id,point,hazards)
            if len(local)>len(initial) or any(h not in initial for h in local):
                continue
            if local and clearance(point,local)<initial_clearance+5:
                continue
            raw=nav.find_path(map_id,origin,point)
            if not raw or raw[-1].distance_to(point)>2:
                continue
            path=validate_nav_path(raw,origin,point,max_distance=85,max_step=5)
            if wet(path[-1]):
                continue
            # Sample every route leg, never enter a new estimated aggro zone.
            if any(h not in initial for p in path[1:]
                   for h in local_reclaim_threats(nav,map_id,p,hazards)):
                continue
            length=sum(a.distance_to(b) for a,b in zip(path,path[1:]))
            if short and length>26:
                continue
            candidates.append((len(local),-min(26. if short else 40.,clearance(point,hazards)),length,path))
            if not local and len(candidates)>=3:
                break
        except (OSError,RuntimeError,ValueError,TimeoutError,LiveControlError):
            continue
    return min(candidates,key=lambda x:x[:3])[3] if candidates else None
