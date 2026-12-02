"""Experimental collision-guided firing recovery, never raw keyboard travel."""
from functools import lru_cache
from math import hypot

from wotlkbuddy.horde.ranged_pull import short_path_clear
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.navigation.firing_access import (
    find_firing_access, static_firing_clear, walk_edge)
from wotlkbuddy.navigation.realm_mesh import MeshAtlas, narrow_firing_perch
from wotlkbuddy.navigation.realm_vmap import default_vmap_atlas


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


def native_candidate_route(nav,mesh,collision,map_id,start,target,point):
    """Use native complete paths, not the offline sampled search route."""
    try:
        raw=nav.find_path(map_id,start,point)
        if not raw or raw[0].distance_to(start)>1.0 or raw[-1].distance_to(point)>1.0:
            return None
        if raw[0].distance_to(start)>.01:
            raw=[start,*raw]
        path=validate_nav_path(raw,start,point,max_distance=45.,max_step=5.)
        if not 7.<=path[-1].distance_to(target)<=30.:
            return None
        if narrow_firing_perch(mesh,map_id,path[-1]):
            return None
        if static_firing_clear(collision,map_id,path[-1],target) is not True:
            return None
        if not short_path_clear(nav,map_id,path):
            return None
        for a,b in zip(path,path[1:]):
            if (not passes_melee_radius(a,b,target)
                    or walk_edge(mesh,collision,map_id,a,b) is not True):
                return None
        return tuple(path)
    except (LiveControlError,OSError,ValueError,RuntimeError,TimeoutError,AttributeError):
        return None


def plan_collision_route(nav,mesh,collision,map_id,start,target,*,cancelled=lambda:False):
    """Return an explicit status; unknown coverage never authorizes a route."""
    direct=static_firing_clear(collision,map_id,start,target)
    if direct is not False:
        return ('unknown' if direct is None else 'already_clear'),None
    if cancelled():
        return 'cancelled',None
    path=None
    attempted=[]
    def accept(candidate):
        nonlocal path
        if cancelled() or len(candidate)<2 or len(attempted)>=6:
            return False
        point=candidate[-1]
        if any(point.distance_to(prior)<2.5 for prior in attempted):
            return False
        attempted.append(point)
        path=native_candidate_route(nav,mesh,collision,map_id,start,target,point)
        return path is not None

    result=find_firing_access(mesh,collision,map_id,start,target,step=1.5,
                             radius=45.,max_nodes=1800,max_seconds=8.,
                             cancelled=cancelled,accept_candidate=accept)
    if cancelled():
        return 'cancelled',None
    if path is not None:
        return 'candidate',path
    if attempted:
        return 'native_rejected',None
    return result.status,None



def local_collision_route(nav,map_id,start,target,*,cancelled=lambda:False):
    collision=default_vmap_atlas()
    if collision is None:
        return 'unknown',None
    return plan_collision_route(nav,collision_mesh_atlas(collision.source),collision,
                                map_id,start,target,cancelled=cancelled)
