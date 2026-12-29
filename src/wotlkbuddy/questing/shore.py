"""Choose a reachable landing with room to recover, away from nearby enemies."""
from math import cos, hypot, pi, sin

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.questing.resurrection_site import clearance, notices, MIN_CLEARANCE

ROUTE_ERRORS = (OSError, RuntimeError, ValueError, TimeoutError, LiveControlError)


def safe_crossing(path, hazards):
    """Check closest approach on each segment, including between waypoints."""
    for h in hazards:
        limit = min(getattr(h, 'reach', MIN_CLEARANCE), hypot(path[0].x-h.x, path[0].y-h.y))
        for a, b in zip(path, path[1:]):
            dx, dy = b.x-a.x, b.y-a.y
            t = max(0., min(1., ((h.x-a.x)*dx+(h.y-a.y)*dy)/max(.0001, dx*dx+dy*dy)))
            if abs(a.z+t*(b.z-a.z)-h.z) <= 8 and hypot(a.x+t*dx-h.x, a.y+t*dy-h.y) < limit-.25:
                return False
    return True


def dry_bank(point, wet):
    # Allow for the walker's arrival tolerance and avoid stopping on the lip.
    return not wet(point) and all(not wet(Vec3(point.x+dx, point.y+dy, point.z))
                                  for dx, dy in ((1.5,0),(-1.5,0),(0,1.5),(0,-1.5)))


def shore_path(nav, where, point):
    start, m = where.position, where.map_id
    try:
        raw = nav.find_path(m, start, point)
        if raw and raw[-1].distance_to(point) <= 2:
            return validate_nav_path(raw, start, point, max_step=5, max_distance=150)
    except ROUTE_ERRORS:
        pass
    # Some water starts have no connected path. Only use a direct approach
    # when the navigation service verifies every short segment.
    if not callable(getattr(nav, 'segment_clear', None)):
        return None
    path = validate_nav_path((start,point), start, point, max_step=5, max_distance=100)
    if all(nav.segment_clear(m,a,b) for a,b in zip(path,path[1:])):
        return path


BANK_HEIGHTS = (2., 10., 20., 32.)   # above him: under water the shore is overhead


def bank_point(nav, map_id, start, radius, angle):
    """The walkable point nearest a probe this far out, at his height or above."""
    for lift in BANK_HEIGHTS:
        probe = Vec3(start.x+radius*cos(angle), start.y+radius*sin(angle), start.z+lift)
        try:
            point = nav.nearest_point(map_id, probe)
        except ROUTE_ERRORS:
            continue
        if point is not None and point.distance_to(probe) <= 6:
            return point
    return None


def land_route(nav, where, hazards=(), *, rejected=(), guard=lambda: None):
    from wotlkbuddy.questing.resurrection_site import water_check
    from wotlkbuddy.navigation.realm_mesh import default_mesh_atlas, surface_supported
    m, start = where.map_id, where.position
    wet, atlas = water_check(m), default_mesh_atlas()
    hazards = tuple(hazards)
    best = None
    for radius in (6., 12., 20., 30., 45., 60., 78., 96.):
        for i in range(16):
            guard()
            angle = 2*pi*i/16
            # Under water the bank is well above him: live 20261220-045740
            # sank to z 24 by the Corpse Laden Boat with the shore at z 45-50,
            # every probe at his own height found nothing, and he drowned.
            point = bank_point(nav, m, start, radius, angle)
            try:
                if (point is None or point.distance_to(start)<3
                        or any(point.distance_to(p)<5 for p in rejected)
                        or any(notices(h,point) for h in hazards) or not dry_bank(point, wet)):
                    continue
                support = surface_supported(atlas, m, point)
                if support is False or (support is None and point.z < start.z+1):
                    continue
                path = shore_path(nav, where, point)
                if not path or not dry_bank(path[-1],wet) or any(notices(h,path[-1]) for h in hazards):
                    continue
                if not safe_crossing((start, *path), hazards):
                    continue
            except ROUTE_ERRORS:
                continue
            length = sum(a.distance_to(b) for a,b in zip(path,path[1:]))
            score = length - .8*min(45.,clearance(path[-1],hazards))
            if best is None or score < best[0]:
                best = (score, path)
        if best and (not hazards or clearance(best[1][-1], hazards)>=40):
            break
    return best[1] if best else None
