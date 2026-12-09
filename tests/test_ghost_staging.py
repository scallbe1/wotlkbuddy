from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from test_lua_corpse_position import setup_marker
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.lua_corpse_position import CorpseSurfaceUnavailable
from wotlkbuddy.questing import ghost_staging


def test_distant_corpse_can_be_resolved_after_local_ghost_transit(monkeypatch):
    state,pos,_=setup_marker()
    origin=replace(pos,x=2348.67,y=492.03,z=33.37)
    marker=CorpseSurfaceUnavailable(0,2822.81,1039.50)
    current=[origin]
    def resolve(s,p,**kwargs):
        if ghost_staging.remaining(p.position,marker)>600:
            raise marker
        return (0,marker.x,marker.y,111.63)
    monkeypatch.setattr(ghost_staging,'resolve_lua_corpse',resolve)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,b])
    driver=Mock()
    def walk(path,**kwargs):
        assert kwargs['ghost_only'] and kwargs['expected_map_id']==0
        end=path[-1]
        current[0]=replace(origin,x=end.x,y=end.y,z=end.z)
        return NS(stopped_reason='complete')
    assert ghost_staging.resolve_with_ghost_staging(state,origin,nav=nav,
        sample=lambda:(state,current[0]),driver=driver,log=lambda _:None,
        supervise=lambda:None,travel=walk)==(0,marker.x,marker.y,111.63)
    assert current[0]!=origin


def test_incomplete_local_paths_never_authorize_movement():
    marker=CorpseSurfaceUnavailable(0,700,0)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,Vec3(a.x+1,a.y,a.z)])
    assert ghost_staging.staged_ghost_path(nav,Vec3(0,0,0),marker,supervise=lambda:None) is None


def test_ambiguous_corpse_floor_does_not_trigger_staged_movement(monkeypatch):
    from wotlkbuddy.live.control import LiveControlError
    state,pos,_=setup_marker()
    def resolve(*a,**k):
        raise LiveControlError('corpse floor is ambiguous')
    monkeypatch.setattr(ghost_staging,'resolve_lua_corpse',resolve)
    travel=Mock()
    with pytest.raises(LiveControlError,match='ambiguous'):
        ghost_staging.resolve_with_ghost_staging(state,pos,nav=Mock(),sample=lambda:(state,pos),
            driver=Mock(),log=lambda _:None,supervise=lambda:None,travel=travel)
    travel.assert_not_called()


def test_distant_marker_walks_the_ghost_closer_instead_of_aborting(monkeypatch):
    from wotlkbuddy.live.lua_corpse_position import CorpseMarkerDistant
    state,pos,_=setup_marker()
    origin=replace(pos,x=2000.0,y=0.0,z=30.0)
    marker=NS(map_id=0,x=3000.0,y=0.0)
    current=[origin]
    def resolve(s,p,**kwargs):
        distance=ghost_staging.remaining(p.position,marker)
        if distance>800:
            raise CorpseMarkerDistant(0,marker.x,marker.y,distance)
        return (0,marker.x,marker.y,30.0)
    monkeypatch.setattr(ghost_staging,'resolve_lua_corpse',resolve)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,b])
    walks=[]
    def walk(path,**kwargs):
        assert kwargs['ghost_only']
        end=path[-1]
        walks.append(end)
        current[0]=replace(origin,x=end.x,y=end.y,z=end.z)
        return NS(stopped_reason='complete')
    result=ghost_staging.resolve_with_ghost_staging(state,origin,nav=nav,
        sample=lambda:(state,current[0]),driver=Mock(),log=lambda _:None,
        supervise=lambda:None,travel=walk)
    assert result==(0,marker.x,marker.y,30.0)
    assert walks and walks[0].x>origin.x


def test_switchback_can_go_sideways_before_approaching_corpse():
    origin=Vec3(0,0,100)
    marker=CorpseSurfaceUnavailable(0,700,0)
    side=Vec3(0,25,100)
    end=Vec3(140,20,85)
    def nearest(m,p):
        if p.distance_to(side)<3:
            return side
        if p.distance_to(end)<10:
            return end
        return None
    def route(m,a,b):
        if a.distance_to(origin)<1 and b==side:
            return [a,b]
        if a==side and b==end:
            return [a,b]
        return []
    nav=NS(nearest_point=nearest,find_path=route)
    assert ghost_staging.staged_ghost_path(nav,origin,marker,supervise=lambda:None) is None
    path=ghost_staging.switchback_ghost_path(nav,origin,marker,supervise=lambda:None)
    assert path is not None and side in path and path[-1]==end


def test_exhausted_ghost_search_is_not_replayed_by_supervisor():
    from wotlkbuddy.questing.session_supervisor import explicit_stop
    assert explicit_stop(ghost_staging.GhostRouteExhausted('No verified ghost route'))


def test_switchback_does_not_walk_to_another_dead_end():
    origin=Vec3(0,0,100)
    marker=CorpseSurfaceUnavailable(0,700,0)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,b] if a==origin and abs(b.x)<2 else [])
    assert ghost_staging.switchback_ghost_path(nav,origin,marker,supervise=lambda:None) is None


def test_exploration_accepts_local_ground_without_an_onward_path():
    from wotlkbuddy.questing.ghost_exploration import GhostExplorer
    origin=Vec3(0,0,100)
    side=Vec3(0,18,100)
    marker=CorpseSurfaceUnavailable(0,700,0)
    nav=NS(nearest_point=lambda m,p:side if p.distance_to(side)<2 else None,
           find_path=lambda m,a,b:[a,b] if a==origin and b==side else [])
    explorer=GhostExplorer()
    assert explorer.local_route(nav,NS(position=origin,map_id=0),marker,
        supervise=lambda:None,visited=())[-1]==side
    assert explorer.local_route(nav,NS(position=origin,map_id=0),marker,
        supervise=lambda:None,visited=(side,)) is None


def test_ghost_probe_releases_key_and_returns_measured_motion():
    from wotlkbuddy.questing.ghost_exploration import GhostExplorer
    state=NS(player=NS(dead=True),death_state=NS(ghost=True))
    origin=NS(position=Vec3(0,0,100))
    after=NS(position=Vec3(-2,0,100))
    frames=iter([(state,origin),(state,origin),(state,after)])
    driver=Mock()
    assert GhostExplorer().probe(lambda:next(frames),driver,lambda _:None,sleep=lambda _:None)
    driver.keyboard.key_down.assert_called_once_with(0x1f)
    driver.keyboard.key_up.assert_called_once_with(0x1f)


def test_ghost_probe_never_moves_a_living_character():
    from wotlkbuddy.questing.ghost_exploration import GhostExplorer
    from wotlkbuddy.live.control import LiveControlError
    state=NS(player=NS(dead=False),death_state=NS(ghost=False))
    driver=Mock()
    with pytest.raises(LiveControlError,match='verified ghost'):
        GhostExplorer().probe(lambda:(state,NS(position=Vec3(0,0,0))),driver,lambda _:None)
    driver.keyboard.key_down.assert_not_called()


def test_captured_death_uses_existing_staging_when_initial_route_unavailable(monkeypatch):
    state,pos,_=setup_marker()
    origin=replace(pos,x=0.,y=0.,z=30.)
    current=[origin]
    body=Vec3(200,0,30)
    midway=Vec3(100,0,30)
    def find_path(map_id,a,b):
        if a==origin.position:
            return [a,b] if b==midway else []
        return [a,b]
    nav=NS(nearest_point=lambda m,p:p,find_path=find_path)
    monkeypatch.setattr(ghost_staging,'staged_ghost_path',lambda *a,**kw:[origin.position,midway])
    def walk(path,**kwargs):
        assert kwargs['ghost_only']
        end=path[-1]
        current[0]=replace(origin,x=end.x,y=end.y,z=end.z)
        return NS(stopped_reason='complete')
    result=ghost_staging.resolve_with_ghost_staging(state,origin,nav=nav,
        sample=lambda:(state,current[0]),driver=Mock(),log=lambda _:None,
        supervise=lambda:None,travel=walk,known_corpse=(0,body.x,body.y,body.z))
    assert tuple(result)==(0,200.,0.,30.)
    assert current[0].position==midway
    assert result.approaches and result.approaches[0][0]==midway


def test_distant_corpse_prefix_wins_over_unrelated_npc(monkeypatch):
    from wotlkbuddy.live.lua_corpse_position import CorpseMarkerDistant
    state,pos,_=setup_marker()
    origin=replace(pos,x=0.,y=0.,z=30.)
    current=[origin]
    marker=CorpseMarkerDistant(0,1259,0,1259)
    def resolve(s,p,**kwargs):
        if p.position==origin.position:
            raise marker
        return (0,1259.,0.,30.)
    monkeypatch.setattr(ghost_staging,'resolve_lua_corpse',resolve)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,b])
    anchors=Mock(side_effect=AssertionError('direct path must precede NPC fallback'))
    def walk(path,**kwargs):
        assert 190<=path[-1].x<=210 and path[-1].y==0
        current[0]=replace(origin,x=path[-1].x)
        return NS(stopped_reason='complete')
    assert ghost_staging.resolve_with_ghost_staging(state,origin,nav=nav,
        sample=lambda:(state,current[0]),driver=Mock(),log=lambda _:None,
        supervise=lambda:None,travel=walk,anchors=anchors)==(0,1259.,0.,30.)
    anchors.assert_not_called()


def test_distant_ambiguous_floor_approaches_marker_instead_of_restarting(monkeypatch):
    from wotlkbuddy.live.lua_corpse_position import CorpseFloorAmbiguous
    state,pos,_=setup_marker()
    origin=replace(pos,x=0.,y=0.,z=30.)
    current=[origin]
    marker=CorpseFloorAmbiguous(0,700.,0.)
    def resolve(s,p,**kwargs):
        if p.position==origin.position:
            raise marker
        return (0,700.,0.,79.535)
    monkeypatch.setattr(ghost_staging,'resolve_lua_corpse',resolve)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,b])
    def walk(path,**kwargs):
        assert kwargs['ghost_only']
        current[0]=replace(origin,x=path[-1].x,y=path[-1].y,z=path[-1].z)
        return NS(stopped_reason='complete')
    assert ghost_staging.resolve_with_ghost_staging(state,origin,nav=nav,
        sample=lambda:(state,current[0]),driver=Mock(),log=lambda _:None,
        supervise=lambda:None,travel=walk)==(0,700.,0.,79.535)
    assert current[0].x>origin.x


def test_near_ambiguous_floor_reports_checkpoint_override_without_loop(monkeypatch):
    from wotlkbuddy.live.lua_corpse_position import CorpseFloorAmbiguous
    state,pos,_=setup_marker()
    marker=CorpseFloorAmbiguous(0,pos.x+20,pos.y)
    monkeypatch.setattr(ghost_staging,'resolve_lua_corpse',Mock(side_effect=marker))
    travel=Mock()
    with pytest.raises(ghost_staging.GhostRouteExhausted,match='--corpse-world'):
        ghost_staging.resolve_with_ghost_staging(state,pos,nav=Mock(),sample=lambda:(state,pos),
            driver=Mock(),log=lambda _:None,supervise=lambda:None,travel=travel)
    travel.assert_not_called()
