"""Firing recovery must preserve exact target and safe movement boundaries."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_firing import recover_firing_position, plan_firing_route
from wotlkbuddy.live.control import LiveControlError


def context(*, in_combat=False, target_guid='mob', dead=False, actual_pid=42):
    state = NS(player=NS(in_combat=in_combat, target_guid=target_guid),
               combat_target=NS(entry_id=123, dead=dead))
    origin = Vec3(0, 0, 0)
    world = NS(x=0, y=0, z=0, position=origin, map_id=0)
    args = dict(nav=Mock(), driver=Mock(), capture=Mock(),
                world_position=lambda _: (actual_pid, world),
                target_xyz=Mock(return_value=Vec3(20, 0, 0)), pid=42,
                quest_id=364, travel=Mock(), guard=Mock(), fresh=Mock(),
                max_seconds=900, started=0, now=lambda: 0, sleep=Mock(), log=Mock())
    return state, args


def test_active_combat_prevents_firing_reposition():
    state, args = context(in_combat=True)
    assert recover_firing_position(state, 'mob', 123, 0, **args) == (state, False)
    args['target_xyz'].assert_not_called()
    args['travel'].assert_not_called()


@pytest.mark.parametrize('changes', [{'target_guid': 'other'}, {'dead': True}])
def test_changed_or_dead_target_prevents_reposition(changes):
    state, args = context(**changes)
    with pytest.raises(LiveControlError, match='Target changed'):
        recover_firing_position(state, 'mob', 123, 0, **args)
    args['travel'].assert_not_called()


def test_changed_pid_prevents_reposition():
    state, args = context(actual_pid=43)
    with pytest.raises(LiveControlError, match='PID changed'):
        recover_firing_position(state, 'mob', 123, 0, **args)
    args['nav'].find_path.assert_not_called()
    args['travel'].assert_not_called()


@pytest.mark.parametrize('target', [Vec3(3, 0, 0), Vec3(50, 0, 0)])
def test_out_of_bounds_target_prevents_reposition(target):
    state, args = context()
    args['target_xyz'].return_value = target
    assert recover_firing_position(state, 'mob', 123, 0, **args) == (state, False)
    args['nav'].find_path.assert_not_called()
    args['travel'].assert_not_called()


def test_short_firing_route_uses_validated_detour_segment():
    start = Vec3(0, 0, 0)
    player = NS(x=0, y=0, z=0, position=start, map_id=0)
    nav = Mock()
    nav.segment_clear.return_value = True
    nav.find_path.side_effect = lambda _, a, b: (a, b)
    legs, short, distance = plan_firing_route(
        nav=nav, player_pos=player, mob_pos=Vec3(20, 0, 0), dx=20, dy=0,
        old_distance=20, attempt=0, log=Mock())
    assert short is True
    assert distance == pytest.approx(2.8)
    assert legs[-1].distance_to(Vec3(2.8, 0, 0)) < 1e-9


def test_short_firing_position_rejects_known_mesh_edge(monkeypatch):
    from wotlkbuddy.questing import hunt_firing,los_recovery
    start=Vec3(0,0,0)
    player=NS(x=0,y=0,z=0,position=start,map_id=7)
    nav=Mock()
    nav.segment_clear.return_value=True
    nav.find_path.side_effect=lambda _,a,b:(a,b)
    monkeypatch.setattr(hunt_firing,'firing_perch_risky',lambda mid,p:True)
    alternative=(start,Vec3(0,8,0))
    monkeypatch.setattr(los_recovery,'detour_firing_approach',lambda *a,**k:alternative)
    legs,short,_=plan_firing_route(nav=nav,player_pos=player,mob_pos=Vec3(20,0,0),
        dx=20,dy=0,old_distance=20,attempt=0,log=Mock())
    assert legs==alternative and not short


def test_elevated_target_requires_connected_mesh_before_repositioning():
    s,args=context()
    args['target_xyz'].return_value=Vec3(20,0,7)
    args['nav'].find_path.return_value=(Vec3(0,0,0),Vec3(8,0,0))
    assert recover_firing_position(s,'mob',123,0,**args)==(s,False)
    args['travel'].assert_not_called()


def test_second_firing_attempt_uses_diagonal_step():
    start=Vec3(0,0,0)
    player=NS(x=0,y=0,z=0,position=start,map_id=7)
    nav=Mock()
    nav.nearest_point.side_effect=lambda _,point:point
    nav.segment_clear.return_value=True
    nav.find_path.side_effect=lambda _,a,b:(a,b)
    path,short,_=plan_firing_route(nav=nav,player_pos=player,mob_pos=Vec3(20,0,0),
        dx=20,dy=0,old_distance=20,attempt=1,log=Mock(),prefer_close=True)
    assert short and path[-1].x>0 and abs(path[-1].y)>2
    assert path[-1].distance_to(Vec3(20,0,0))<19


def test_required_pair_first_approach_closes_more_than_tiny_step():
    start=Vec3(0,0,0)
    player=NS(x=0,y=0,z=0,position=start,map_id=7)
    nav=Mock()
    nav.segment_clear.return_value=True
    nav.find_path.side_effect=lambda _,a,b:(a,b)
    path,short,_=plan_firing_route(nav=nav,player_pos=player,mob_pos=Vec3(27.5,0,0),
        dx=27.5,dy=0,old_distance=27.5,attempt=0,log=Mock(),prefer_close=True)
    assert not short and 6<=path[-1].distance_to(Vec3(27.5,0,0))<=18
    assert path[-1].distance_to(start)<=20


def test_native_short_raycast_contract_applies_to_ramp_and_close_building():
    from math import hypot
    from wotlkbuddy.questing.ranged_pull import short_path_clear
    nav=Mock()
    nav.segment_clear.side_effect=lambda _,a,b: hypot(a.x-b.x,a.y-b.y)<=2.6 and abs(a.z-b.z)<=2.
    nav.nearest_point.side_effect=lambda _,point:point
    nav.find_path.side_effect=lambda _,a,b:(a,b)
    start=Vec3(0,0,0)
    assert short_path_clear(nav,0,(start,Vec3(9,0,4)))
    where=NS(x=0,y=0,z=0,position=start,map_id=0)
    for attempt,side in ((0,1),(1,-1)):
        path,short,_=plan_firing_route(nav=nav,player_pos=where,mob_pos=Vec3(5.8,0,0),
            dx=5.8,dy=0,old_distance=5.8,attempt=attempt,log=Mock())
        assert short and path[-1].y*side>1.
        assert 3.5<=path[-1].distance_to(Vec3(5.8,0,0))<=8.5
    nav.segment_clear.side_effect=lambda *_:False
    assert not short_path_clear(nav,0,(start,Vec3(9,0,4)))


def test_close_target_accepts_verified_lateral_change_without_one_yard_closure():
    s,args=context()
    target=Vec3(5.8,0,0)
    args['target_xyz'].return_value=target
    args['nav'].nearest_point.side_effect=lambda _,point:point
    args['nav'].find_path.side_effect=lambda _,a,b:(a,b)
    args['nav'].segment_clear.return_value=True
    origin=Vec3(0,0,0)
    current=[origin]
    def position(_):
        p=current[0]
        return 42,NS(x=p.x,y=p.y,z=p.z,position=p,map_id=0)
    def travel(path,**kwargs):
        current[0]=path[-1]
        return NS(stopped_reason='complete')
    args.update(world_position=position,travel=travel,fresh=lambda *_:s)
    assert recover_firing_position(s,'mob',123,0,**args)==(s,True)
    assert abs(current[0].y)>1
