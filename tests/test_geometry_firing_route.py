"""Static geometry is advisory until a complete native route is verified."""
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.geometry_firing_route import (
    native_candidate_route, plan_collision_route)
from wotlkbuddy.horde import hunt_firing, ranged_pull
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
    from wotlkbuddy.horde import geometry_firing_route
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
