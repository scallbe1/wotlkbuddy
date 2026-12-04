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


# map texture token: (world map ID, horizontal span, vertical span)
ZONE_SPANS = {
    'Ashenvale': (1, 5766.729, 3843.722),
    'Aszhara': (1, 5070.887, 3381.226),
    'AzuremystIsle': (530, 4070.877, 2714.564),
    'Barrens': (1, 10133.442, 6756.202),
    'BloodmystIsle': (530, 3262.536, 2174.984),
    'Darkshore': (1, 6550.071, 4366.635),
    'Darnassis': (1, 1058.344, 705.724),
    'Desolace': (1, 4495.883, 2997.895),
    'Durotar': (1, 5287.556, 3524.975),
    'Dustwallow': (1, 5250.057, 3499.975),
    'Felwood': (1, 5750.063, 3833.306),
    'Feralas': (1, 6950.075, 4633.300),
    'Moonglade': (1, 2308.360, 1539.572),
    'Mulgore': (1, 5137.556, 3424.976),
    'Ogrimmar': (1, 1402.619, 935.410),
    'Silithus': (1, 3483.372, 2322.901),
    'StonetalonMountains': (1, 4883.386, 3256.227),
    'Tanaris': (1, 6900.075, 4599.967),
    'Teldrassil': (1, 5091.720, 3393.726),
    'TheExodar': (530, 1056.783, 704.683),
    'ThousandNeedles': (1, 4400.047, 2933.312),
    'ThunderBluff': (1, 1043.761, 695.829),
    'UngoroCrater': (1, 3700.040, 2466.649),
    'Winterspring': (1, 7100.077, 4733.299),
    'Alterac': (0, 2799.999, 1866.674),
    'Arathi': (0, 3600.000, 2400.009),
    'Badlands': (0, 2487.501, 1658.340),
    'BlastedLands': (0, 3349.999, 2233.342),
    'BurningSteppes': (0, 2929.167, 1952.091),
    'DeadwindPass': (0, 2499.999, 1666.674),
    'DunMorogh': (0, 4925.001, 3283.346),
    'Duskwood': (0, 2699.999, 1800.007),
    'EasternPlaguelands': (0, 4031.249, 2687.510),
    'Elwynn': (0, 3470.833, 2314.592),
    'EversongWoods': (530, 4925.003, 3283.346),
    'Ghostlands': (530, 3300.002, 2200.009),
    'Hilsbrad': (0, 3199.999, 2133.342),
    'Hinterlands': (0, 3849.999, 2566.677),
    'Ironforge': (0, 790.625, 527.607),
    'LochModan': (0, 2758.333, 1839.589),
    'Redridge': (0, 2170.833, 1447.922),
    'SearingGorge': (0, 2231.250, 1487.505),
    'SilvermoonCity': (530, 1211.459, 806.774),
    'Silverpine': (0, 4199.999, 2800.011),
    'Stormwind': (0, 1737.501, 1158.338),
    'Stranglethorn': (0, 6381.248, 4254.183),
    'Sunwell': (530, 3327.081, 2218.758),
    'SwampOfSorrows': (0, 2293.751, 1529.174),
    'Tirisfal': (0, 4518.748, 3012.512),
    'Undercity': (0, 959.375, 640.107),
    'WesternPlaguelands': (0, 4300.000, 2866.678),
    'Westfall': (0, 3500.000, 2333.343),
    'Wetlands': (0, 4135.416, 2756.261),
    'BladesEdgeMountains': (530, 5424.971, 3616.554),
    'Hellfire': (530, 5164.556, 3443.642),
    'Nagrand': (530, 5524.971, 3683.218),
    'Netherstorm': (530, 5574.971, 3716.551),
    'ShadowmoonValley': (530, 5499.971, 3666.552),
    'ShattrathCity': (530, 1306.243, 870.806),
    'TerokkarForest': (530, 5399.972, 3599.888),
    'Zangarmarsh': (530, 5027.057, 3351.979),
    'BoreanTundra': (571, 5764.582, 3843.765),
    'CrystalsongForest': (571, 2722.917, 1814.590),
    'Dalaran': (571, 830.015, 553.342),
    'Dragonblight': (571, 5608.332, 3739.598),
    'GrizzlyHills': (571, 5249.999, 3500.014),
    'HrothgarsLanding': (571, 3677.083, 2452.094),
    'HowlingFjord': (571, 6045.832, 4031.265),
    'IcecrownGlacier': (571, 6270.833, 4181.267),
    'LakeWintergrasp': (571, 2974.999, 1983.341),
    'SholazarBasin': (571, 4356.250, 2904.178),
    'TheStormPeaks': (571, 7112.498, 4741.685),
    'ZulDrak': (571, 4993.749, 3329.180),
}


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


def reachable_surface(nav,map_id,origin,point):
    return bool(reachable_surface_path(nav,map_id,origin,point))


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
    zone = ZONE_SPANS.get(death.corpse_map_name)
    if zone is None or zone[0] != position.map_id:
        raise LiveControlError('Unsupported corpse zone or mismatched world map: '
                               + death.corpse_map_name)
    map_id, width, height = zone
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
        from wotlkbuddy.horde.resurrection_site import in_reclaim_ring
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
