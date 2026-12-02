"""Offline local search for a reachable static firing line.

Dijkstra explores measured mesh-supported adjacent positions, not circles
centered on a moving enemy. Both movement and firing rays must be clear.
This is an offline candidate planner: native Detour and live spell checks
are still required before it may control a character.
"""
from dataclasses import dataclass
from heapq import heappush, heappop
from itertools import count
from math import ceil, hypot
from time import monotonic

from wotlkbuddy.game.types import Vec3


@dataclass(frozen=True)
class FiringAccess:
    status: str
    path: tuple
    examined: int
    cost: float | None = None


def raised(p,height):
    return Vec3(p.x,p.y,p.z+height)


def static_firing_clear(collision,map_id,origin,target):
    # Approximate torso-to-torso visibility, not server spell authorization.
    return collision.clear(map_id,raised(origin,1.6),raised(target,1.6))


def surface_points(mesh,map_id,x,y,z,*,tolerance=1.25):
    heights=mesh.heights(map_id,x,y)
    if heights is None:
        return None
    return tuple(Vec3(x,y,h) for h in heights if abs(h-z)<=tolerance)


def walk_edge(mesh,collision,map_id,a,b):
    """Require continuous walkable support, modest grade and body clearance."""
    length=hypot(b.x-a.x,b.y-a.y)
    if length<=0 or abs(b.z-a.z)>length*.60:
        return False
    steps=max(1,ceil(length/.5))
    for i in range(steps+1):
        t=i/steps
        points=surface_points(mesh,map_id,a.x+(b.x-a.x)*t,
                              a.y+(b.y-a.y)*t,a.z+(b.z-a.z)*t,tolerance=.65)
        if points is None:
            return None
        if not points:
            return False
    for height in (.55,1.65):
        result=collision.clear(map_id,raised(a,height),raised(b,height))
        if result is not True:
            return result
    return True


def key(point):
    return round(point.x,3),round(point.y,3),round(point.z,2)


def reconstruct(previous,points,last):
    route=[]
    while last is not None:
        route.append(points[last])
        last=previous[last]
    return tuple(reversed(route))


def find_firing_access(mesh,collision,map_id,start,target,*,step=2.,
                       radius=48.,min_range=7.,max_range=30.,max_nodes=3500,
                       max_seconds=None, cancelled=lambda:False,
                       accept_candidate=None, edge_allowed=None,
                       should_replan=lambda:False, max_cost=None, edge_cache=None):
    """Search nearby reachable floor cells for a static LOS candidate.

    Missing source tiles/models produce an explicit incomplete result.
    No route is ever constructed through unknown cells or collision.
    Optional edge feedback restricts traversal. A replan request discards
    the current shortest-path tree rather than reusing its invalid parents.
    """
    if not 1<=step<=3 or not 4<=radius<=80 or not 1<=max_nodes<=10000:
        raise ValueError('Invalid local search bounds')
    if not 0<min_range<max_range<=40:
        raise ValueError('Invalid firing range')
    deadline=None if max_seconds is None else monotonic()+max_seconds
    floors=surface_points(mesh,map_id,start.x,start.y,start.z,tolerance=1.)
    if not floors:
        return FiringAccess('missing_start_surface' if floors is None else 'start_floor_mismatch',(),0)
    origin=min(floors,key=lambda p:abs(p.z-start.z))
    first=key(origin)
    points={first:origin}
    previous={first:None}
    costs={first:0.}
    serial=count()
    queue=[(0.,next(serial),first)]
    examined=0
    unknown=False
    rejected=False
    while queue and examined<max_nodes:
        if cancelled():
            return FiringAccess('cancelled',(),examined)
        if deadline is not None and monotonic()>=deadline:
            return FiringAccess('time_limit',(),examined)
        cost,_,current=heappop(queue)
        if cost!=costs[current]:
            continue
        p=points[current]
        examined+=1
        if min_range<=p.distance_to(target)<=max_range:
            visible=static_firing_clear(collision,map_id,p,target)
            if visible is True:
                candidate=reconstruct(previous,points,current)
                if accept_candidate is None or accept_candidate(candidate):
                    return FiringAccess('candidate',candidate,examined,cost)
                rejected=True
                if should_replan():
                    return FiringAccess('replan',(),examined)
            unknown|=visible is None
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1),(1,1),(1,-1),(-1,1),(-1,-1)):
            x,y=p.x+dx*step,p.y+dy*step
            if hypot(x-origin.x,y-origin.y)>radius:
                continue
            candidates=surface_points(mesh,map_id,x,y,p.z,tolerance=step*.85)
            if candidates is None:
                unknown=True
                continue
            for q in candidates:
                qkey=key(q)
                total=cost+p.distance_to(q)
                if total>=costs.get(qkey,float('inf')) or (max_cost is not None and total>max_cost):
                    continue
                edge=(current,qkey)
                if edge_cache is not None and edge in edge_cache:
                    clear=edge_cache[edge]
                else:
                    clear=walk_edge(mesh,collision,map_id,p,q)
                    if edge_cache is not None:
                        edge_cache[edge]=clear
                if clear is not True:
                    unknown|=clear is None
                    continue
                if edge_allowed is not None and not edge_allowed(p,q):
                    continue
                points[qkey]=q
                costs[qkey]=total
                previous[qkey]=current
                heappush(queue,(total,next(serial),qkey))
    return FiringAccess('incomplete_geometry' if unknown else
                        'search_limit' if queue else 'native_rejected' if rejected else
                        'no_reachable_firing_position',
                        (),examined)
