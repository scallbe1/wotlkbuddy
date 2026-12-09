"""Resolve Lua's normalized corpse marker to a reachable world destination.

Map spans (yards) are from the WotLK Gatherer Astrolabe map-size data:
https://github.com/locus313/WoW-3.3.5a-Addons/blob/main/Gatherer/Astrolabe/Astrolabe.lua

3.3.5 CGWorldMap::GetWorldPosition maps world Y to map X and world X
to map Y, both with negative scale:
https://github.com/Kaev/335decomp/blob/main/WoW/Source/Ui/WorldMap.cpp

The live player's existing verified world position anchors the transform.
Lua cannot provide corpse Z. Query reachable navmesh surfaces without
reading corpse memory, guessing an elevation, or accessing the server.
"""
from math import hypot, isfinite, atan2, cos, sin, pi

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.live.world_map_catalog import zone_span


class ResolvedCorpse(tuple):
    """Four coordinates for existing callers, plus verified approach routes."""
    def __new__(cls,map_id,x,y,z,*,approaches=()):
        result=super().__new__(cls,(map_id,x,y,z))
        result.approaches=tuple(approaches)
        return result


def reachable_surface_path(nav,map_id,origin,point):
    # A nearby marker can require a long walk around hills or fences.
    # The corpse recovery walker already supports a 600-second route budget.
    if origin.distance_to(point)<=2:
        return (origin,)
    try:
        raw=nav.find_path(map_id,origin,point)
        if not raw or raw[0].distance_to(origin)>2 or raw[-1].distance_to(point)>2:
            return None
        return validate_nav_path(raw,origin,point,max_distance=2400,max_step=9)
    except (OSError,RuntimeError,ValueError,TimeoutError):
        return None


def projected_surface(nav,map_id,desired):
    point=nav.nearest_point(map_id,desired)
    if (point is not None and all(isfinite(v) for v in (point.x,point.y,point.z))
            and hypot(point.x-desired.x,point.y-desired.y)<=3):
        return point
    return None


def reachable_reclaim_surfaces(nav,map_id,origin,x,y,heights,*,supervise,paths=None):
    """Find a real route to the outer ring, not a fabricated route to the body."""
    heading=atan2(origin.y-y,origin.x-x)
    surfaces=[]
    for z in heights:
        for radius in (28.,34.):
            for offset in (0.,pi/3,-pi/3,2*pi/3,-2*pi/3,pi):
                supervise()
                desired=Vec3(x+radius*cos(heading+offset),y+radius*sin(heading+offset),z)
                point=projected_surface(nav,map_id,desired)
                if (point is None or not 18<=hypot(point.x-x,point.y-y)<=37
                        or abs(point.z-z)>8):
                    continue
                if any(point.distance_to(old)<3 for old in surfaces):
                    continue
                path=reachable_surface_path(nav,map_id,origin,point)
                if path:
                    surfaces.append(point)
                    if paths is not None:
                        paths.append(path)
    return surfaces


def fallback_corpse_surface(nav,map_id,position,x,y,exact,*,log,supervise):
    """Retain marker XY; infer Z only from a reachable, unambiguous floor."""
    origin=position.position
    routes=[]
    if exact:
        reachable=[]
        for candidate in exact:
            points=reachable_reclaim_surfaces(nav,map_id,origin,x,y,[candidate.z],
                                              supervise=supervise,paths=routes)
            if points:
                reachable.append(candidate)
        if len(reachable)>1:
            raise CorpseFloorAmbiguous(map_id,x,y)
        if reachable:
            log('Corpse itself is not reachable; verified an alternate reclaim-ring route at the marker elevation')
            return resolved_reclaim(map_id,x,y,reachable[0].z,routes)
        return None
    # No surface at the exact XY: use nearby mesh elevations as evidence,
    # but never substitute the ring point's XY for the corpse marker.
    heights=[]
    for dz in (0,-20,20,-40,40,-80,80):
        supervise()
        z=position.z+dz
        points=reachable_reclaim_surfaces(nav,map_id,origin,x,y,[z],
                                          supervise=supervise,paths=routes)
        for point in points:
            if not any(abs(point.z-old)<4 for old in heights):
                heights.append(point.z)
    if not heights:
        return None
    if max(heights)-min(heights)>8:
        raise CorpseFloorAmbiguous(map_id,x,y)
    elevation=min(heights,key=lambda z:abs(z-position.z))
    log(f'Corpse marker off navmesh; reachable reclaim-ring ground found, estimated corpse Z={elevation:.2f}; live reclaim readiness required')
    return resolved_reclaim(map_id,x,y,elevation,routes)


def resolved_reclaim(map_id,x,y,z,routes):
    """Retain exact body coordinates and only genuinely in-range endpoints."""
    body=Vec3(x,y,z)
    valid=[path for path in routes if 18<=path[-1].distance_to(body)<=37
           and abs(path[-1].z-z)<=8]
    if not valid:
        return None
    valid.sort(key=lambda path:sum(a.distance_to(b) for a,b in zip(path,path[1:])))
    return ResolvedCorpse(map_id,x,y,z,approaches=valid)


class CorpseSurfaceUnavailable(LiveControlError):
    """The marker is known but a complete local corpse route is not."""
    def __init__(self,map_id,x,y):
        super().__init__('No reachable navmesh surface at Lua corpse marker or surrounding reclaim ring')
        self.map_id,self.x,self.y=map_id,x,y


class CorpseFloorAmbiguous(CorpseSurfaceUnavailable):
    """Known horizontal marker, multiple reachable candidate floors."""
    def __init__(self,map_id,x,y):
        super().__init__(map_id,x,y)
        self.args=('Lua corpse marker has multiple reachable elevations; corpse floor is ambiguous',)


class CorpseMarkerDistant(LiveControlError):
    """The projected corpse marker lies beyond one bounded recovery route.

    Carries the projected point: the ghost walks toward it in verified legs
    and the projection is re-measured from each closer position.
    """
    def __init__(self,map_id,x,y,distance):
        super().__init__('Corpse marker exceeds bounded recovery route: '
                         f'{distance:.0f}y projected')
        self.map_id,self.x,self.y=map_id,x,y


def corpse_marker_world(state,position):
    """Convert the verified live ghost marker to world XY, without inferring Z."""
    death = state.death_state
    if (state.truncated or not state.player.dead or death is None or not death.ghost or
            death.corpse_map_name is None or death.corpse_map_x is None or
            death.corpse_map_y is None or
            position.player_guid.lower() != state.player.guid.lower()):
        raise LiveControlError('Lua corpse marker unavailable; close world map, '
                               'install updated addon and /reload')
    zone = zone_span(death.corpse_map_name)
    if zone is None or zone.map_id != position.map_id:
        raise LiveControlError('Unsupported corpse zone or mismatched world map: '
                               + death.corpse_map_name)
    map_id, width, height = zone.map_id, zone.width, zone.height
    px, py = state.player.map_x, state.player.map_y
    cx, cy = death.corpse_map_x, death.corpse_map_y
    if (not all(isfinite(v) and 0 <= v <= 1 for v in (px, py, cx, cy)) or
            (px == py == 0) or (cx == cy == 0)):
        raise LiveControlError('Invalid Lua player/corpse map marker')
    x = position.x - (cy - py) * height
    y = position.y - (cx - px) * width
    return map_id,x,y


def resolve_lua_corpse(state, position, *, nav, log=lambda _:None, supervise=lambda:None):
    map_id,x,y=corpse_marker_world(state,position)
    marker_distance=hypot(x-position.x,y-position.y)
    if marker_distance>800:
        raise CorpseMarkerDistant(map_id,x,y,marker_distance)
    # Query at multiple heights around the current ghost's elevation;
    # collapse duplicate polygons and reject genuinely ambiguous floors.
    log(f'Lua corpse marker: map {map_id}, XY ({x:.2f},{y:.2f}); ghost XYZ '
        f'({position.x:.2f},{position.y:.2f},{position.z:.2f})')
    candidates=[]
    exact=[]
    for dz in (0, -10, 10, -20, 20, -30, 30, -40, 40, -50, 50, -60, 60, -80, 80):
        supervise()
        point=projected_surface(nav,map_id,Vec3(x,y,position.z+dz))
        if point is None or any(abs(point.z-p.z)<4 for p in exact):
            continue
        exact.append(point)
        path=reachable_surface_path(nav,map_id,position.position,point)
        if path:
            candidates.append((point,path))
    if len(candidates)>1:
        raise CorpseFloorAmbiguous(map_id,x,y)
    if candidates:
        point,path=candidates[0]
        from wotlkbuddy.questing.resurrection_site import in_reclaim_ring
        for i,step in enumerate(path):
            if in_reclaim_ring(step,point):
                return ResolvedCorpse(map_id,point.x,point.y,point.z,approaches=(path[:i+1],))
        return ResolvedCorpse(map_id,point.x,point.y,point.z)
    log('No complete route to the exact corpse marker; searching reachable reclaim-ring positions')
    alternate=fallback_corpse_surface(nav,map_id,position,x,y,exact,
                                     log=log,supervise=supervise)
    if alternate is not None:
        return alternate
    raise CorpseSurfaceUnavailable(map_id,x,y)
