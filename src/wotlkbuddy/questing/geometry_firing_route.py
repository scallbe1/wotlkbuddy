"""Experimental collision-guided firing recovery, never raw keyboard travel."""
from functools import lru_cache
from math import ceil, hypot
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.ranged_pull import short_path_clear
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.navigation.firing_access import (
    find_firing_access, key, static_firing_clear, walk_edge)
from wotlkbuddy.navigation.realm_mesh import MeshAtlas, narrow_firing_perch
from wotlkbuddy.navigation.realm_vmap import default_vmap_atlas

MAX_ROUTE_YARDS=55.
MAX_PLANNING_SECONDS=12.
MAX_SEARCH_NODES=9000
MAX_REPLANS=8
MAX_CANDIDATES=18


@lru_cache(maxsize=2)
def collision_mesh_atlas(source):
    return MeshAtlas([source])


def static_visibility_hint(map_id, start, target):
    collision=default_vmap_atlas()
    if collision is None:
        return None
    return static_firing_clear(collision,map_id,start,target)


def passes_melee_radius(a,b,target):
    dx,dy=b.x-a.x,b.y-a.y
    length=dx*dx+dy*dy
    t=max(0.,min(1.,((target.x-a.x)*dx+(target.y-a.y)*dy)/length)) if length else 0.
    return hypot(a.x+t*dx-target.x,a.y+t*dy-target.y)>=4.5


def reject(info,reason,**details):
    info.update(reason=reason,**details)
    return None


def inspect_failed_segment(nav,map_id,a,b):
    """Locate the first rejected subsegment using the same short-ray contract."""
    detail=getattr(nav,'segment_detail',None)
    if not callable(detail):
        return {}
    dx,dy,dz=b.x-a.x,b.y-a.y,b.z-a.z
    steps=max(1,ceil(hypot(dx,dy)/2.5),ceil(abs(dz)/1.8))
    start=a
    try:
        for j in range(1,steps+1):
            point=b if j==steps else Vec3(a.x+dx*j/steps,a.y+dy*j/steps,a.z+dz*j/steps)
            report=detail(map_id,start,point)
            if not report.get('clear'):
                return dict(native_detail=report,
                            rejected_start=(start.x,start.y,start.z),
                            rejected_end=(point.x,point.y,point.z))
            start=point
    except (LiveControlError,OSError,ValueError,RuntimeError,TimeoutError,AttributeError) as exc:
        return dict(native_detail_error=str(exc))
    return dict(native_detail={'reason':'not_reproduced'})

def validate_candidate_path(nav,mesh,collision,map_id,start,target,point,raw,info,
                            *,cancelled=lambda:False):
    """Every accepted route must independently pass both geometry systems."""
    path=validate_nav_path(raw,start,point,max_distance=MAX_ROUTE_YARDS,max_step=5.)
    info['raw_cost']=sum(a.distance_to(b) for a,b in zip(raw,raw[1:]))
    info['firing_distance']=path[-1].distance_to(target)
    if hypot(path[-1].x-start.x,path[-1].y-start.y)>45.:
        return reject(info,'displacement_limit')
    if not 7.<=info['firing_distance']<=30.:
        return reject(info,'firing_range')
    if narrow_firing_perch(mesh,map_id,path[-1]):
        return reject(info,'narrow_firing_perch')
    if static_firing_clear(collision,map_id,path[-1],target) is not True:
        return reject(info,'native_endpoint_visibility')
    for index,(a,b) in enumerate(zip(path,path[1:])):
        if cancelled():
            return reject(info,'validation_interrupted')
        segment=dict(segment=index,start=(a.x,a.y,a.z),end=(b.x,b.y,b.z))
        if not short_path_clear(nav,map_id,(a,b)):
            return reject(info,'native_segment_blocked',**segment,
                              **inspect_failed_segment(nav,map_id,a,b))
        if not passes_melee_radius(a,b,target):
            return reject(info,'melee_radius',**segment)
        clear=walk_edge(mesh,collision,map_id,a,b)
        if clear is not True:
            return reject(info,'static_walk_unknown' if clear is None else
                          'static_walk_blocked',**segment)
    if cancelled():
        return reject(info,'validation_interrupted')
    info['reason']='accepted'
    return tuple(path)


def native_candidate_route(nav,mesh,collision,map_id,start,target,point,*,report=None,
                           cancelled=lambda:False):
    """First try a complete native Detour path."""
    info={} if report is None else report
    try:
        if cancelled():
            return reject(info,'validation_interrupted')
        raw=nav.find_path(map_id,start,point)
        if not raw:
            return reject(info,'empty_native_path')
        info.update(raw_nodes=len(raw),start_gap=raw[0].distance_to(start),
                    end_gap=raw[-1].distance_to(point))
        if info['start_gap']>1.0 or info['end_gap']>1.0:
            return reject(info,'native_endpoint_mismatch',
                          native_start=(raw[0].x,raw[0].y,raw[0].z),
                          native_end=(raw[-1].x,raw[-1].y,raw[-1].z))
        if raw[0].distance_to(start)>.01:
            raw=[start,*raw]
        info['raw_cost']=sum(a.distance_to(b) for a,b in zip(raw,raw[1:]))
        return validate_candidate_path(nav,mesh,collision,map_id,start,target,point,
                                       raw,info,cancelled=cancelled)
    except (LiveControlError,OSError,ValueError,RuntimeError,TimeoutError,AttributeError) as exc:
        return reject(info,'validation_error',error=str(exc))


def sampled_candidate_route(nav,mesh,collision,map_id,start,target,candidate,*,report=None,
                            cancelled=lambda:False):
    """Preserve the search bends when Detour's global route cuts a corner.

    The sampled route is never trusted by itself: all its consecutive legs
    must pass native short raycasts as well as the same static walk checks.
    """
    info={} if report is None else report
    try:
        if cancelled():
            return reject(info,'validation_interrupted')
        if len(candidate)<2 or candidate[0].distance_to(start)>.65:
            return reject(info,'sampled_start_mismatch')
        # Use actual feet at the first point; do not insert a vertical-only hop.
        raw=[start,*candidate[1:]]
        info['raw_nodes']=len(raw)
        info['raw_cost']=sum(a.distance_to(b) for a,b in zip(raw,raw[1:]))
        return validate_candidate_path(nav,mesh,collision,map_id,start,target,
                                       candidate[-1],raw,info,cancelled=cancelled)
    except (LiveControlError,OSError,ValueError,RuntimeError,TimeoutError,AttributeError) as exc:
        return reject(info,'validation_error',error=str(exc))


class NativeEdgeFeedback:
    """Learn local native restrictions within one planning session only."""
    def __init__(self,nav,map_id,start,interrupted):
        self.nav=nav
        self.map_id=map_id
        self.start=start
        self.interrupted=interrupted
        self.blocked={}
        self.checked={}

    def remember(self,report):
        if report.get('reason')!='native_segment_blocked':
            return False
        a,b=Vec3(*report['start']),Vec3(*report['end'])
        edge=(key(a),key(b))
        if edge in self.blocked:
            return False
        self.blocked[edge]=(a,b)
        self.checked[edge]=False
        return True

    def allows(self,a,b):
        if self.interrupted():
            return False
        # The search origin is mesh-snapped; native queries start at actual feet.
        if hypot(a.x-self.start.x,a.y-self.start.y)<.001 and abs(a.z-self.start.z)<=.65:
            a=self.start
        edge=(key(a),key(b))
        if edge in self.checked:
            return self.checked[edge]
        # Query the native mesh near previously rejected corridors instead of
        # making thousands of IPC calls for unrelated, static-only graph edges.
        nearby=any(p.distance_to(q)<=3.5
                   for ends in self.blocked.values() for p in (a,b) for q in ends)
        if not nearby:
            return True
        try:
            result=short_path_clear(self.nav,self.map_id,(a,b))
        except (LiveControlError,OSError,ValueError,RuntimeError,TimeoutError,AttributeError):
            result=False
        self.checked[edge]=result
        return result


def plan_collision_route(nav,mesh,collision,map_id,start,target,*,cancelled=lambda:False,diagnostics=None,search_diagnostics=None):
    """Rebuild the search tree whenever native validation discovers a bad edge."""
    direct=static_firing_clear(collision,map_id,start,target)
    if direct is not False:
        return ('unknown' if direct is None else 'already_clear'),None
    if cancelled():
        return 'cancelled',None
    deadline=monotonic()+MAX_PLANNING_SECONDS
    def interrupted():
        return cancelled() or monotonic()>=deadline
    feedback=NativeEdgeFeedback(nav,map_id,start,interrupted)
    static_cache={}
    path=None
    attempts=0
    attempted=[]
    restart=False
    nodes_left=MAX_SEARCH_NODES
    def accept(candidate):
        nonlocal path,attempts,restart
        if interrupted() or len(candidate)<2 or attempts>=MAX_CANDIDATES or len(attempted)>=6:
            return False
        point=candidate[-1]
        if any(point.distance_to(prior)<2.5 for prior in attempted):
            return False
        attempted.append(point)
        attempts+=1
        info={'candidate':(point.x,point.y,point.z),
              'offline_cost':sum(a.distance_to(b) for a,b in zip(candidate,candidate[1:])),
              'learned_edges_before':len(feedback.blocked)}
        path=native_candidate_route(nav,mesh,collision,map_id,start,target,point,
                                    report=info,cancelled=interrupted)
        if path is not None:
            info['selected_route']='native'
        elif not interrupted():
            sampled={}
            path=sampled_candidate_route(nav,mesh,collision,map_id,start,target,candidate,
                                         report=sampled,cancelled=interrupted)
            info['sampled_route']=sampled
            if path is not None:
                info['selected_route']='sampled_native_verified'
            elif feedback.remember(sampled):
                restart=True
                info['replan_requested']=True
        if diagnostics is not None:
            diagnostics.append(info)
        return path is not None

    spacings=iter((1.5,1.,2.,2.5))
    spacing=next(spacings)
    for _ in range(MAX_REPLANS+1):
        if interrupted() or nodes_left<=0 or attempts>=MAX_CANDIDATES:
            break
        attempted.clear()
        restart=False
        result=find_firing_access(mesh,collision,map_id,start,target,step=spacing,
                                 radius=45.,max_nodes=min(3000,nodes_left),
                                 max_seconds=max(.001,deadline-monotonic()),
                                 cancelled=cancelled,accept_candidate=accept,
                                 edge_allowed=feedback.allows,should_replan=lambda:restart,
                                 max_cost=MAX_ROUTE_YARDS,edge_cache=static_cache)
        nodes_left-=result.examined
        if search_diagnostics is not None:
            search_diagnostics.append(dict(step=spacing,status=result.status,
                examined=result.examined,nodes_remaining=nodes_left,
                learned_edges=len(feedback.blocked),native_checks=len(feedback.checked)))
        if cancelled():
            return 'cancelled',None
        if path is not None:
            return 'candidate',path
        if result.status=='replan':
            continue
        if result.status in ('missing_start_surface','start_floor_mismatch','cancelled','time_limit'):
            return result.status,None
        spacing=next(spacings,None)
        if spacing is None:
            return ('native_rejected' if attempts else result.status),None
    if cancelled():
        return 'cancelled',None
    if monotonic()>=deadline:
        return 'time_limit',None
    return 'search_limit',None


def local_collision_route(nav,map_id,start,target,*,cancelled=lambda:False):
    collision=default_vmap_atlas()
    if collision is None:
        return 'unknown',None
    return plan_collision_route(nav,collision_mesh_atlas(collision.source),collision,
                                map_id,start,target,cancelled=cancelled)
