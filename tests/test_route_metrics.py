from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES
from wotlkbuddy.live.route_metrics import RouteMetrics
from wotlkbuddy.live.travel_activity import TravelInput

def pos(x, map_id=0):
    return NS(map_id=map_id,player_guid='mage',position=Vec3(x,0,0))

def test_measured_forward_hold_and_sampled_distance():
    clock=[0.]
    m=RouteMetrics(pos(0),now=lambda:clock[0])
    driver=TravelInput(Mock(),metrics=m)
    w=_MOVEMENT_SCANCODES['forward']
    driver.key_down(w)
    driver.key_down(w)  # repeat does not create another start
    clock[0]=2.
    m.observe(pos(14))
    driver.key_up(w)
    clock[0]=4.
    m.observe(pos(14))
    result=m.summary()
    assert result['forward_held_seconds']==2
    assert result['non_forward_seconds']==2
    assert result['observed_xy_yards']==14
    assert result['effective_yards_per_second']==3.5
    assert result['forward_starts']==result['forward_releases']==1
    assert result['forward_releases_per_100_yards']==pytest.approx(7.14)

def test_invalid_map_and_teleport_not_counted():
    clock=[0.]
    m=RouteMetrics(pos(0),now=lambda:clock[0])
    m.observe(pos(100,1))
    clock[0]=1.
    m.observe(pos(500))
    assert m.summary()['observed_xy_yards']==0
    assert m.summary()['excluded_discontinuities']==1

def test_observer_wrappers_preserve_return_values():
    clock=[0.]
    m=RouteMetrics(pos(0),now=lambda:clock[0])
    snap=object()
    sample,fast=m.wrap(lambda:(snap,pos(2)),lambda *a:(pos(4),False))
    clock[0]=1.
    assert sample()[0] is snap
    clock[0]=2.
    assert fast(snap,35)[1] is False
    assert m.summary()['observed_xy_yards']==4
