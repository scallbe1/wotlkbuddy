"""Continuous movement preserves input release and passive observation bounds."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError, _MOVEMENT_SCANCODES
from wotlkbuddy.live.travel_forward import smooth_forward


def position(x=0., y=0., z=0., facing=0., map_id=0, guid='player'):
    return NS(x=x, y=y, z=z, position=Vec3(x, y, z),
              facing_rad=facing, map_id=map_id, player_guid=guid)


def context(**overrides):
    clock = [0.]
    args = dict(guard=Mock(), fast_observe=Mock(return_value=(position(), False)),
                expected_map_id=0, guid='player', now=lambda: clock[0],
                travel_input=Mock(), arrival_yards=1.8, right_sign=1,
                turn_rate=2, sleep=lambda duration: clock.__setitem__(0, clock[0]+duration))
    args.update(overrides)
    return args


@pytest.mark.parametrize('observation', [(position(), True), (position(x=2), False)])
def test_preflight_hazard_or_displacement_does_not_press_forward(observation):
    args = context(fast_observe=Mock(return_value=observation))
    assert smooth_forward(position(), Vec3(10, 0, 0), object(), **args) is None
    args['travel_input'].key_down.assert_not_called()


def test_hazard_during_burst_releases_forward():
    args = context(fast_observe=Mock(side_effect=[(position(), False), (position(), True)]))
    _, interrupted, steering = smooth_forward(position(), Vec3(10, 0, 0), object(), **args)
    assert interrupted and steering == 0
    args['travel_input'].key_up.assert_called_once_with(_MOVEMENT_SCANCODES['forward'])


def test_changed_identity_during_burst_releases_forward():
    args = context(fast_observe=Mock(side_effect=[
        (position(), False), (position(guid='other'), False)]))
    with pytest.raises(LiveControlError, match='changed map or identity'):
        smooth_forward(position(), Vec3(10, 0, 0), object(), **args)
    args['travel_input'].key_up.assert_called_once_with(_MOVEMENT_SCANCODES['forward'])


def test_observation_failure_releases_steering_and_forward():
    args = context(fast_observe=Mock(side_effect=[
        (position(), False), (position(facing=-.2), False), OSError('read failed')]))
    with pytest.raises(LiveControlError, match='Fast movement observation failed'):
        smooth_forward(position(), Vec3(10, 0, 0), object(), **args)
    assert [c.args[0] for c in args['travel_input'].key_down.call_args_list] == [
        _MOVEMENT_SCANCODES['forward'], _MOVEMENT_SCANCODES['turn-right']]
    assert [c.args[0] for c in args['travel_input'].key_up.call_args_list] == [
        _MOVEMENT_SCANCODES['turn-right'], _MOVEMENT_SCANCODES['forward']]


def test_forward_burst_is_bounded_even_when_position_does_not_change():
    args = context()
    elapsed, interrupted, steering = smooth_forward(position(), Vec3(10, 0, 0), object(), **args)
    # The in-burst stall watchdog releases W within 0.6 s of no ground
    # covered, well before the time bound; the caller then recovers.
    assert 0.6 <= elapsed <= 0.8
    assert interrupted and steering == 0
    args['travel_input'].key_up.assert_called_once_with(_MOVEMENT_SCANCODES['forward'])


def test_forward_burst_releases_when_drifting_from_waypoint():
    # Slideways wall-slide: ground is covered, but distance to the
    # waypoint grows; the burst must not blind-hold through it.
    seen = [(position(x=-0.3, y=0.0), False), (position(x=-2.0, y=0.0), False)]
    args = context(fast_observe=Mock(side_effect=[(position(), False)] + seen))
    _, interrupted, _ = smooth_forward(position(), Vec3(10, 0, 0), object(), **args)
    assert interrupted
    args['travel_input'].key_up.assert_called_once_with(_MOVEMENT_SCANCODES['forward'])


def test_living_route_burst_crosses_waypoints_without_releasing_forward():
    from wotlkbuddy.live.travel_forward import ghost_route_burst
    clock=[0.]
    args=context(now=lambda:clock[0],sleep=lambda dt:clock.__setitem__(0,clock[0]+dt))
    args['fast_observe']=lambda *a:(position(x=min(30,clock[0]*7)),False)
    result=ghost_route_burst(position(),(Vec3(0,0,0),Vec3(8,0,0),Vec3(16,0,0),Vec3(24,0,0)),
        1,object(),**args,living=True)
    assert result[0]>=3
    assert not result[2]
    args['travel_input'].key_down.assert_called_once_with(_MOVEMENT_SCANCODES['forward'])
    args['travel_input'].key_up.assert_called_once_with(_MOVEMENT_SCANCODES['forward'])


def test_living_route_burst_releases_for_new_hazard():
    from wotlkbuddy.live.travel_forward import ghost_route_burst
    args=context(fast_observe=Mock(side_effect=[(position(),False),(position(),True)]))
    result=ghost_route_burst(position(),(Vec3(0,0,0),Vec3(10,0,0)),1,object(),**args,living=True)
    assert result==(1,0,'passive hazard')
    args['travel_input'].key_up.assert_called_once_with(_MOVEMENT_SCANCODES['forward'])


def test_lookahead_previews_only_gentle_corner_within_arrival_envelope():
    from wotlkbuddy.live.travel_lookahead import corner_aim
    path=(Vec3(0,0,0),Vec3(10,0,0),Vec3(20,3,0))
    aim=corner_aim(path,1,Vec3(7,0,0),1.8)
    assert aim.x>10 and aim.y>0
    assert aim.distance_to(path[1])<=.5
    assert corner_aim(path,1,Vec3(2,0,0),1.8)==path[1]
    assert corner_aim(path,1,Vec3(7,0,0),.8)==path[1]
    assert corner_aim(path,2,Vec3(18,2,0),1.8)==path[2]
    sharp=(path[0],path[1],Vec3(10,10,0))
    assert corner_aim(sharp,1,Vec3(7,0,0),1.8)==path[1]
    slope=(path[0],path[1],Vec3(20,3,4))
    assert corner_aim(slope,1,Vec3(7,0,0),1.8)==path[1]
