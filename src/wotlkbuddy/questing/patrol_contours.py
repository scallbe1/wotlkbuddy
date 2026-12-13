"""Local terrain graph with hard live-threat clearance and patrol exposure cost."""
from heapq import heappop, heappush
from math import hypot, inf
from itertools import count

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elite_avoidance import patrol_path_clear
from wotlkbuddy.questing.elite_evacuation import clearance
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path

STEP=8.
EXPOSURE_YARDS=20.     # just outside an elite's range still costs extra
NEIGHBORS=((-1,0),(1,0),(0,-1),(0,1),(-1,-1),(-1,1),(1,-1),(1,1))


def exposure(path,static):
    """Penalize every yard spent near the patrol sweep, not just endpoints.

    `clearance` is yards outside the nearest elite's own range; yards within
    EXPOSURE_YARDS of that edge cost up to four times as much.
    """
    cost=0.
    for a,b in zip(path,path[1:]):
        mid=Vec3((a.x+b.x)/2,(a.y+b.y)/2,(a.z+b.z)/2)
        gap=min(clearance(p,static) for p in (a,mid,b))
        length=a.distance_to(b)
        cost+=length*(1+3*max(0.,min(1.,(EXPOSURE_YARDS-gap)/EXPOSURE_YARDS))**2)
    return cost


def local_edge(nav,map_id,a,b,guard):
    guard()
    try:
        raw=nav.find_path(map_id,a,b)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return None
    guard()
    try:
        if not raw or raw[0].distance_to(a)>2 or raw[-1].distance_to(b)>2:
            return None
        path=validate_nav_path(raw,a,b,max_step=5.,max_distance=22.)
        # Adjacent graph nodes must remain local. A native shortest-path
        # shortcut around an entire hill is not a local graph edge.
        if sum(x.distance_to(y) for x,y in zip(path,path[1:]))>1.8*a.distance_to(b)+2:
            return None
        return tuple(path)
    except LiveControlError:
        return None
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return None


def projected_neighbor(nav,map_id,origin,a,dx,dy,guard):
    desired=Vec3(origin.x+dx*STEP,origin.y+dy*STEP,a.z)
    guard()
    try:
        point=nav.nearest_point(map_id,desired)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return None
    guard()
    if (point is None or hypot(point.x-desired.x,point.y-desired.y)>3
            or abs(point.z-a.z)>7 or point.distance_to(a)<2):
        return None
    return point


def contour_route(nav,map_id,origin,dest,static,live,*,guard,log,
                  strict=True,query_limit=800,max_distance=800.):
    """Explore connected 8y navmesh cells, including lateral/backward moves.

    Static data describes where a patrol MAY be, not concurrent occupants.
    The strict search avoids the entire sweep. The watched search minimizes
    exposure to it and still enforces the unchanged live patrol exclusion.
    """
    if origin.distance_to(dest)>240:
        return None  # Local graph; distant transit uses segmented mesh routes.
    serial=count()
    start=(0,0,round(origin.z/4))
    queue=[(origin.distance_to(dest),next(serial),start)]
    nodes={start:origin}
    costs={start:0.}
    parents={}
    visited=set()
    queries=0
    reported=0
    while queue and queries<query_limit:
        if queries-reported>=160:
            log(f'Patrol contour: {queries} local cells examined, {len(queue)} frontier entries')
            reported=queries
        _,_,key=heappop(queue)
        if key in visited:
            continue
        visited.add(key)
        a=nodes[key]
        if a.distance_to(dest)<=STEP*1.8:
            edge=local_edge(nav,map_id,a,dest,guard)
            queries+=1
            if edge and valid_edge(edge,static,live,strict):
                edges=[edge]
                cursor=key
                while cursor in parents:
                    cursor,prior=parents[cursor]
                    edges.append(prior)
                path=tuple(p for segment in reversed(edges) for p in segment[:-1])+(edge[-1],)
                if sum(x.distance_to(y) for x,y in zip(path,path[1:]))<=max_distance:
                    log(f'Patrol contour route: {len(path)-1} short legs, {queries} local edges, '
                        f'{"strict sweep clearance" if strict else "live-watched minimum exposure"}')
                    return path
        for ox,oy in NEIGHBORS:
            if queries>=query_limit:
                break
            dx,dy=key[0]+ox,key[1]+oy
            # Permit a substantial retreat or lateral contour instead of
            # requiring every intermediate step to approach the destination.
            if hypot(dx*STEP,dy*STEP)>origin.distance_to(dest)+80:
                continue
            point=projected_neighbor(nav,map_id,origin,a,dx,dy,guard)
            queries+=1
            if point is None:
                continue
            nxt=(dx,dy,round(point.z/4))
            if nxt in visited:
                continue
            edge=local_edge(nav,map_id,a,point,guard)
            if not edge or not valid_edge(edge,static,live,strict):
                continue
            cost=costs[key]+exposure(edge,static)
            if cost>=costs.get(nxt,inf) or cost>max_distance*7:
                continue
            nodes[nxt]=point
            costs[nxt]=cost
            parents[nxt]=(key,edge)
            heappush(queue,(cost+(1.5 if strict else 3.)*point.distance_to(dest),next(serial),nxt))
    log(f'Patrol contour search exhausted {queries} local edges; no verified connection')
    return None


def valid_edge(edge,static,live,strict):
    return (patrol_path_clear(edge,live) and
            (not strict or patrol_path_clear(edge,static)))
