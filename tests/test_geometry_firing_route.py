"""Static geometry is advisory until a complete native route is verified."""
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.geometry_firing_route import (
    native_candidate_route, plan_collision_route, sampled_candidate_route)
from wotlkbuddy.questing import hunt_firing, ranged_pull
from wotlkbuddy.navigation.firing_access import static_firing_clear
from test_offline_vmap_visibility import Flat, Static, house


class HouseNav:
    def find_path(self,map_id,start,end):
        return (start,Vec3(12,-16,0),Vec3(12,end.y,0),end)

    def segment_clear(self,map_id,start,end):
        return True


def test_native_route_rounds_wall_and_retains_firing_access():
    mesh,collision=Flat(),Static(house())
    start,target=Vec3(0,-16,0),Vec3(0,0,0)
    point=Vec3(12,0,0)
    assert static_firing_clear(collision,0,start,target) is False
    path=native_candidate_route(HouseNav(),mesh,collision,0,start,target,point)
    assert path and path[0]==start and path[-1]==point
    assert static_firing_clear(collision,0,path[-1],target) is True


def test_native_straight_wall_crossing_rejected():
    class ThroughWall(HouseNav):
        def find_path(self,map_id,start,end):
            return (start,Vec3(0,0,0),end)
    assert native_candidate_route(ThroughWall(),Flat(),Static(house()),0,
        Vec3(0,-16,0),Vec3(0,0,0),Vec3(12,0,0)) is None


def test_missing_coverage_and_cancelled_search():
    class Unknown:
        def clear(self,*args):
            return None
    start,target=Vec3(0,-16,0),Vec3(0,0,0)
    assert plan_collision_route(HouseNav(),Flat(),Unknown(),0,start,target)==('unknown',None)
    assert plan_collision_route(HouseNav(),Flat(),Static(house()),0,start,target,
                                cancelled=lambda:True)==('cancelled',None)


def test_known_wall_does_not_fall_back_to_blind_steps(monkeypatch):
    from types import SimpleNamespace
    start=Vec3(0,-16,0)
    where=SimpleNamespace(map_id=0,position=start,x=start.x,y=start.y,z=start.z)
    monkeypatch.setattr(hunt_firing,'local_collision_route',
                        lambda *a,**k:('native_rejected',None))
    assert hunt_firing.plan_firing_route(nav=object(),player_pos=where,
        mob_pos=Vec3(0,0,0),dx=0,dy=16,old_distance=16,attempt=0,
        log=lambda msg:None)==(None,False,0.)


def test_known_wall_vetoes_ground_projection_hint(monkeypatch):
    from wotlkbuddy.questing import geometry_firing_route
    monkeypatch.setattr(geometry_firing_route,'static_visibility_hint',lambda *a:False)
    assert not ranged_pull.firing_geometry_hint(object(),0,Vec3(0,-16,0),Vec3(0,0,0))


def test_native_rejection_reports_endpoint_mismatch():
    class Partial(HouseNav):
        def find_path(self,map_id,start,end):
            return (start,Vec3(0,-12,0))
    report={}
    assert native_candidate_route(Partial(),Flat(),Static(house()),0,
        Vec3(0,-16,0),Vec3(0,0,0),Vec3(12,0,0),report=report) is None
    assert report['reason']=='native_endpoint_mismatch'
    assert report['end_gap']>1


def test_native_rejection_reports_segment_blocked():
    class Blocked(HouseNav):
        def segment_clear(self,map_id,start,end):
            return False
    report={}
    assert native_candidate_route(Blocked(),Flat(),Static(house()),0,
        Vec3(0,-16,0),Vec3(0,0,0),Vec3(12,0,0),report=report) is None
    assert report['reason']=='native_segment_blocked'
    assert report['segment']==0


def test_preserved_sampled_bends_recover_from_native_corner_cut(monkeypatch):
    from wotlkbuddy.questing import geometry_firing_route as geometry
    from wotlkbuddy.navigation.firing_access import FiringAccess

    class CornerCut(HouseNav):
        def find_path(self,map_id,start,end):
            return (start,Vec3(0,0,0),end)

    start,target=Vec3(0,-16,0),Vec3(0,0,0)
    candidate=(start,Vec3(12,-16,0),Vec3(12,0,0))
    def replay(*args,accept_candidate,**kwargs):
        assert accept_candidate(candidate)
        return FiringAccess('candidate',candidate,1,28.)
    monkeypatch.setattr(geometry,'find_firing_access',replay)
    diagnostics=[]
    status,path=plan_collision_route(CornerCut(),Flat(),Static(house()),0,
                                      start,target,diagnostics=diagnostics)
    assert status=='candidate'
    assert path[-1]==candidate[-1]
    assert candidate[1] in path
    assert diagnostics[0]['selected_route']=='sampled_native_verified'
    assert diagnostics[0]['sampled_route']['reason']=='accepted'


def test_sampled_route_cannot_bypass_native_ray_veto():
    class Blocked(HouseNav):
        def segment_clear(self,map_id,start,end):
            return False

    start,target=Vec3(0,-16,0),Vec3(0,0,0)
    candidate=(start,Vec3(12,-16,0),Vec3(12,0,0))
    report={}
    assert sampled_candidate_route(Blocked(),Flat(),Static(house()),0,
        start,target,candidate,report=report) is None
    assert report['reason']=='native_segment_blocked'


def test_sampled_route_accepts_bounded_detour_over_45_yards():
    start,target=Vec3(0,0,0),Vec3(40,0,0)
    candidate=(start,Vec3(0,12,0),Vec3(30,12,0),Vec3(30,0,0))

    class Clear:
        def clear(self,*args):
            return True

    path=sampled_candidate_route(HouseNav(),Flat(),Clear(),0,start,target,candidate)
    assert path and path[-1]==candidate[-1]
    assert 45.<sum(a.distance_to(b) for a,b in zip(path,path[1:]))<=55.


def test_failed_sampled_edge_rebuilds_search_instead_of_reusing_prefix():
    from wotlkbuddy.navigation.firing_access import find_firing_access, key
    from wotlkbuddy.questing.geometry_firing_route import MAX_ROUTE_YARDS

    mesh,collision=Flat(),Static(house())
    start,target=Vec3(0,-16,0),Vec3(0,0,0)
    initial=find_firing_access(mesh,collision,0,start,target,step=1.5,
                               radius=45.,max_cost=MAX_ROUTE_YARDS)
    assert initial.status=='candidate'
    assert len(initial.path)>4
    blocked=(key(initial.path[2]),key(initial.path[3]))

    class RejectedCorridor(HouseNav):
        def find_path(self,map_id,start,end):
            return ()

        def segment_clear(self,map_id,a,b):
            return (key(a),key(b))!=blocked

    diagnostics=[]
    status,path=plan_collision_route(RejectedCorridor(),mesh,collision,0,
                                      start,target,diagnostics=diagnostics)
    assert status=='candidate'
    assert path
    assert diagnostics[0]['sampled_route']['reason']=='native_segment_blocked'
    assert diagnostics[0]['replan_requested'] is True
    assert diagnostics[-1]['learned_edges_before']>=1
    assert diagnostics[-1]['selected_route']=='sampled_native_verified'
    assert all((key(a),key(b))!=blocked for a,b in zip(path,path[1:]))


def test_native_feedback_vetoes_neighboring_edges_but_not_unrelated_region():
    from wotlkbuddy.questing.geometry_firing_route import NativeEdgeFeedback
    calls=[]

    class Native:
        def segment_clear(self,map_id,a,b):
            calls.append((a,b))
            return False

    feedback=NativeEdgeFeedback(Native(),0,Vec3(0,0,0),lambda:False)
    assert feedback.remember(dict(reason='native_segment_blocked',
                                  start=(5,5,0),end=(6.5,5,0)))
    assert not feedback.allows(Vec3(5,5,0),Vec3(6.5,5,0))
    assert not calls
    assert not feedback.allows(Vec3(5,6.5,0),Vec3(6.5,6.5,0))
    assert len(calls)==1
    assert not feedback.allows(Vec3(5,6.5,0),Vec3(6.5,6.5,0))
    assert len(calls)==1
    assert feedback.allows(Vec3(20,20,0),Vec3(21.5,20,0))
    assert len(calls)==1


def test_exhausted_search_tries_different_sampling_resolution(monkeypatch):
    from wotlkbuddy.questing import geometry_firing_route as geometry
    from wotlkbuddy.navigation.firing_access import FiringAccess

    class NoGlobalPath(HouseNav):
        def find_path(self,map_id,start,end):
            return ()

    start,target=Vec3(0,-16,0),Vec3(0,0,0)
    candidate=(start,Vec3(12,-16,0),Vec3(12,0,0))
    steps=[]
    def replay(*args,step,accept_candidate,**kwargs):
        steps.append(step)
        if len(steps)==1:
            return FiringAccess('no_reachable_firing_position',(),100)
        assert accept_candidate(candidate)
        return FiringAccess('candidate',candidate,100,28.)
    monkeypatch.setattr(geometry,'find_firing_access',replay)
    searches=[]
    status,path=plan_collision_route(NoGlobalPath(),Flat(),Static(house()),0,
        start,target,search_diagnostics=searches)
    assert status=='candidate'
    assert steps==[1.5,1.]
    assert path[-1]==candidate[-1]
    assert searches[0]['status']=='no_reachable_firing_position'
    assert searches[1]['status']=='candidate'


def test_failed_short_ray_reports_actual_subsegment():
    from wotlkbuddy.questing.geometry_firing_route import inspect_failed_segment

    class DetailedNative:
        def segment_detail(self,map_id,a,b):
            return dict(clear=a.x<2.,reason='raycast_hit' if a.x>=2. else 'clear',
                        fraction=.4 if a.x>=2. else 1.)

    report=inspect_failed_segment(DetailedNative(),0,Vec3(0,0,0),Vec3(4,0,0))
    assert report['rejected_start']==(2.,0.,0.)
    assert report['rejected_end']==(4,0,0)
    assert report['native_detail']['reason']=='raycast_hit'
