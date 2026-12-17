from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_height_staging import (
    alternate_floor_points, lower_floor_approach_prefix, recover_height_staging)
from wotlkbuddy.questing.hunt_retry import HuntRouteState,select_spawn_goal
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.live.control import LiveControlError


def test_height_recovery_preserves_only_required_spawn():
    origin=Vec3(2846.58,1022.25,117.52)
    center=Vec3(2824,1045,111.32)
    where=NS(position=origin,map_id=0)
    goal=NS(x=center.x,y=center.y,z=center.z,position=center,entry=1656)
    state=NS(player=NS(in_combat=False))
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,b])
    routes=HuntRouteState(staging_visited=[Vec3(origin.x,origin.y,111.32)])
    navigate=Mock(side_effect=[LiveControlError('height/floor'),state])
    assert recover_height_staging(goal,routes=routes,driver=NS(),nav=nav,
        capture=lambda:state,guard=lambda _:None,world_position=lambda _:(42,where),
        pid=42,map_id=0,navigate=navigate,now=lambda:0,
        clear_remaining_aggro=Mock(),log=Mock())
    assert navigate.call_count==2
    first,second=[call.args[1] for call in navigate.call_args_list]
    assert first.distance_to(second)>=7
    assert not routes.failed_navigation
    assert routes.recently_visited[(2824,1045,111)]==0


def test_height_search_rejects_partial_routes():
    where=NS(position=Vec3(0,0,6),map_id=0)
    nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,Vec3(1,0,6)])
    assert not alternate_floor_points(nav,where,Vec3(30,0,0),[],[],lambda:None)


def test_exhausted_height_search_is_retryable_not_fatal():
    routes=HuntRouteState(refresh_rounds=2,failed_navigation={
        (2824,1045,111):LiveControlError('height/floor')})
    with pytest.raises(EncounterRouteUnavailable,match='refresh live terrain'):
        select_spawn_goal(object(),routes=routes,nearby=[],spec=NS(entry=1656),
            allowed_sources=(1656,),expected=1656,collect_items=True,
            rest=Mock(),sleep=Mock(),unhittable_guids=set(),unhittable_positions=[],log=Mock())


@pytest.mark.parametrize('height_delta',[24.,7.7])
def test_connected_floor_approach_precedes_encounter_assessment(height_delta):
    from wotlkbuddy.questing.hunt_engagement import prepare_engagement
    origin=Vec3(0,0,84)
    target=Vec3(36,0,84-height_delta)
    path=[origin,Vec3(8,0,84-height_delta/6),Vec3(16,0,84-height_delta/2),target]
    where=NS(position=origin,z=84,map_id=0)
    state=NS(player=NS(in_combat=False,target_guid='boss'),
        combat_target=NS(entry_id=1658,attackable=True,dead=False,fireball_in_range=True))
    moved=NS(player=NS(in_combat=False,target_guid='boss'))
    driver=NS(awareness=NS(),assess_pull=Mock(),chat=Mock())
    nav=NS(find_path=lambda *_:path)
    navigate=Mock(return_value=moved)
    out,entry,point,action=prepare_engagement(state,1658,
        routes=NS(force_spawn_search=False),allowed_sources=(1658,),
        unhittable_guids=set(),unhittable_positions=[],target_xyz=lambda _:target,
        world_position=lambda s:(42,where if s is state else NS(position=Vec3(12,0,75))),
        driver=driver,navigate=navigate,capture=lambda:state,guard=lambda _:None,
        clear_remaining_aggro=Mock(),fresh=lambda s:s,now=lambda:0,log=Mock(),nav=nav)
    assert out is moved and entry==1658 and point==target and action=='retry'
    driver.assess_pull.assert_not_called()
    prefix=navigate.call_args.kwargs['approach_path']
    assert prefix[0]==origin and prefix[-1]!=target
    assert navigate.call_args.args[1]==prefix[-1]


def test_floor_prefix_rejects_incomplete_or_disconnected_routes():
    from wotlkbuddy.questing.hunt_height_staging import lower_floor_approach_prefix
    origin=Vec3(0,0,84)
    target=Vec3(24,0,60)
    where=NS(position=origin,map_id=0)
    for path in ([origin,Vec3(8,0,80)],[origin,Vec3(0,0,60),target]):
        assert lower_floor_approach_prefix(NS(find_path=lambda *_:path),where,target) is None


def test_same_floor_wall_detour_clears_guards_before_boss_assessment():
    from wotlkbuddy.questing.hunt_engagement import prepare_engagement
    origin=Vec3(0,0,67)
    target=Vec3(18,0,63)
    # A chamber wall separates nearby XY coordinates; the real path turns
    # around the corner before descending to the required enemy.
    path=[origin,Vec3(0,12,67),Vec3(18,12,65),target]
    where=NS(position=origin,z=67,map_id=0)
    state=NS(player=NS(in_combat=False,target_guid='boss'),
        combat_target=NS(entry_id=1658,attackable=True,dead=False,fireball_in_range=True))
    moved=NS(player=NS(in_combat=False,target_guid=''))
    driver=NS(awareness=NS(),assess_pull=Mock(),chat=Mock(),entrance_approach_guid=None)
    nav=NS(find_path=lambda *_:path)
    def navigate(s,point,*,approach_path):
        assert driver.entrance_approach_guid=='boss'
        assert approach_path[0]==origin and point!=target and point.y>0
        return moved
    out,entry,point,action=prepare_engagement(state,1658,
        routes=NS(force_spawn_search=False),allowed_sources=(1658,),
        unhittable_guids=set(),unhittable_positions=[],target_xyz=lambda _:target,
        world_position=lambda s:(42,where if s is state else NS(position=Vec3(0,10,67))),
        driver=driver,navigate=navigate,capture=lambda:state,guard=lambda _:None,
        clear_remaining_aggro=Mock(),fresh=lambda s:s,now=lambda:0,log=Mock(),nav=nav)
    assert out is moved and action=='retry'
    driver.assess_pull.assert_not_called()
    assert driver.entrance_approach_guid is None


def test_open_near_floor_approach_does_not_force_navigation():
    from wotlkbuddy.questing.hunt_height_staging import lower_floor_approach_prefix
    origin=Vec3(0,0,67)
    target=Vec3(18,0,63)
    where=NS(position=origin,map_id=0)
    nav=NS(find_path=lambda *_:[origin,target])
    assert lower_floor_approach_prefix(nav,where,target,include_indirect=True) is None


def test_stalled_entrance_offer_reaches_normal_encounter_assessment(monkeypatch):
    from wotlkbuddy.questing import hunt_engagement
    origin=Vec3(0,0,64.24)
    target=Vec3(30.66,0,59.04)
    where=NS(position=origin,z=origin.z,map_id=0)
    state=NS(player=NS(in_combat=False,target_guid='boss'),
        combat_target=NS(entry_id=42,attackable=True,dead=False,reaction=2,fireball_in_range=True))
    driver=NS(awareness=NS(),entrance_firing_offer=(0,'boss',origin,target),
        assess_pull=Mock(return_value=(state,NS(allowed=True))),chat=Mock())
    monkeypatch.setattr(hunt_engagement,'controlled_quest_escort',lambda *a:None)
    navigate=Mock()
    out,entry,point,action=hunt_engagement.prepare_engagement(state,42,
        routes=NS(force_spawn_search=False),allowed_sources=(42,),
        unhittable_guids=set(),unhittable_positions=[],target_xyz=lambda _:target,
        world_position=lambda s:(42,where),driver=driver,navigate=navigate,
        capture=lambda:state,guard=lambda _:None,clear_remaining_aggro=Mock(),
        fresh=lambda s:s,now=lambda:0,log=Mock(),nav=NS(find_path=lambda *_:()))
    assert (out,entry,point,action)==(state,42,target,'attack')
    driver.assess_pull.assert_called_once_with(state,(42,))
    navigate.assert_not_called()
    assert driver.entrance_firing_offer is None


def test_the_prefix_walks_to_the_foot_of_the_climb():
    """Live Arlan 20261217-032714 outside Captain Vachon's tower: the route rose
    to him, but a fixed ten yard stub kept stopping on the flat run along the
    back wall, where the linked guards stood -- nineteen identical steps, with
    the reported height delta stuck at +3.2y."""
    origin=Vec3(0.,0.,100.)
    target=Vec3(30.,0.,108.)
    where=NS(position=origin,map_id=0)
    nav=NS(find_path=lambda m,a,b:[a,Vec3(12.,0.,100.),Vec3(24.,0.,100.),
                                   Vec3(27.,0.,105.),target])
    prefix=lower_floor_approach_prefix(nav,where,target)
    assert prefix is not None
    assert prefix[-1].z==100. and prefix[-1].x==24.
    # Past the old ten yard stub, and no height wasted: this is the ramp foot.
    assert origin.distance_to(prefix[-1])>10.


def test_a_ramp_that_starts_at_his_feet_is_walked_up():
    origin=Vec3(0.,0.,100.)
    target=Vec3(10.,0.,108.)
    where=NS(position=origin,map_id=0)
    nav=NS(find_path=lambda m,a,b:[a,Vec3(3.,0.,104.),Vec3(6.,0.,107.),target])
    prefix=lower_floor_approach_prefix(nav,where,target)
    assert prefix is not None and prefix[-1].z==108.
