"""Bounded multi-relay search over verified Detour paths."""
from heapq import heappop, heappush
from math import atan2, cos, sin, pi, hypot

from wotlkbuddy.game.types import Vec3


def distance_xy(point,a,b):
    dx,dy=b.x-a.x,b.y-a.y
    t=max(0.,min(1.,((point.x-a.x)*dx+(point.y-a.y)*dy)/max(1e-9,dx*dx+dy*dy)))
    return hypot(point.x-a.x-t*dx,point.y-a.y-t*dy)


def relay_points(nav,map_id,origin,dest,hazards,patrols,direct,guard,limit=48):
    """Cover blockers along the whole path, not just the first 100 yards."""
    corridor=direct or (origin,dest)
    candidates=[]
    ranked=[]
    for points,radius in ((hazards,28.),(patrols,68.)):
        for p in points:
            distance=min(distance_xy(p,a,b) for a,b in zip(corridor,corridor[1:]))
            if distance<=radius+40:
                ranked.append((distance,p,radius))
    centers=[]
    for _,p,radius in sorted(ranked,key=lambda item:item[0]):
        if any(hypot(p.x-q.x,p.y-q.y)<radius*.8 for q,_ in centers):
            continue
        centers.append((p,radius))
        if len(centers)>=12:
            break
    if not centers:
        # A mesh seam, wrong floor or blocked direct corridor can exist
        # without a known creature hazard. Explore both flanks at intervals.
        for fraction in (.15,.35,.55,.75,.9):
            centers.append((Vec3(origin.x+(dest.x-origin.x)*fraction,
                origin.y+(dest.y-origin.y)*fraction,origin.z+(dest.z-origin.z)*fraction),35.))
    heading=atan2(dest.y-origin.y,dest.x-origin.x)
    for p,radius in centers:
        for offset in (pi/2,-pi/2,pi,-pi/3,pi/3,0):
            guard()
            desired=Vec3(p.x+radius*cos(heading+offset),p.y+radius*sin(heading+offset),p.z)
            try:
                candidate=nav.nearest_point(map_id,desired)
            except (OSError,ValueError,RuntimeError,TimeoutError):
                continue
            guard()
            if (candidate is None or candidate.distance_to(desired)>6 or
                    candidate.distance_to(origin)<5 or
                    any(candidate.distance_to(q)<8 for q in candidates)):
                continue
            candidates.append(candidate)
            if len(candidates)>=limit:
                return candidates
    return candidates


def multi_relay_route(nav,map_id,origin,dest,hazards,patrols,direct,
                      route,acceptable,guard,max_distance,log):
    """A* over mesh-validated edges; no line-of-sight shortcut is commanded."""
    points=[origin,dest,*relay_points(nav,map_id,origin,dest,hazards,patrols,direct,guard)]
    queue=[(origin.distance_to(dest),0.,0)]
    best={0:0.}
    paths={0:(origin,)}
    queries=0
    while queue and queries<112:
        _,cost,i=heappop(queue)
        if cost!=best[i]:
            continue
        if i==1:
            log(f'Multi-relay Detour verified: {cost:.1f}y across {queries} mesh edge queries')
            return paths[i]
        nearby=sorted((j for j in range(2,len(points)) if j!=i),
                      key=lambda j:points[i].distance_to(points[j]))[:10]
        for j in (1,*nearby):
            if queries>=112:
                break
            estimate=cost+points[i].distance_to(points[j])
            if estimate>=best.get(j,float('inf')) or estimate+points[j].distance_to(dest)>max_distance:
                continue
            guard()
            queries+=1
            edge=route(points[i],points[j])
            if not edge:
                continue
            joined=paths[i]+tuple(edge[1:])
            if not acceptable(joined):
                continue
            length=cost+sum(a.distance_to(b) for a,b in zip(edge,edge[1:]))
            if length>=best.get(j,float('inf')):
                continue
            best[j]=length
            paths[j]=joined
            heappush(queue,(length+points[j].distance_to(dest),length,j))
    log(f'Multi-relay Detour exhausted {queries} verified edge queries; no safe connection yet')
    return None
