from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import merchant, vendor_egress
from wotlkbuddy.questing.bag_pressure import BagSpaceBlocked
from wotlkbuddy.questing.hearth import HearthRideUnavailable


def test_vendor_trip_cannot_reenter(monkeypatch):
    driver=NS()
    def nested(**kwargs):
        assert driver.vendor_trip_active
        with pytest.raises(BagSpaceBlocked,match='already active'):
            merchant.free_bag_space(driver=driver)
        return 'sold'
    monkeypatch.setattr(merchant,'_free_bag_space',nested)
    assert merchant.free_bag_space(driver=driver)=='sold'
    assert not driver.vendor_trip_active


def test_long_vendor_trip_prefers_bound_inn_and_only_attempts_once(monkeypatch):
    origin=Vec3(1000,0,30)
    home=Vec3(0,0,30)
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    state=NS(player=NS(in_combat=False,dead=False),resources=NS(free_bag_slots=2))
    monkeypatch.setattr(vendor_egress,'home_inn',lambda *a:(5688,home))
    ride=Mock()
    monkeypatch.setattr(vendor_egress,'ride_hearthstone',ride)
    args=dict(state=state,where=NS(position=origin,map_id=0),
        options=[NS(distance=537)],catalog=lambda *a:[NS(distance=40)],
        spawns=Mock(),driver=driver,capture=Mock(),world_position=Mock(),log=Mock())
    assert vendor_egress.vendor_hearth(**args)
    assert ride.call_args.kwargs['dest']==home
    assert not vendor_egress.vendor_hearth(**args,blocked=True)
    ride.assert_called_once()


def test_short_blocked_vendor_route_still_considers_home(monkeypatch):
    monkeypatch.setattr(vendor_egress,'home_inn',lambda *a:(5688,Vec3(0,0,30)))
    ride=Mock(side_effect=HearthRideUnavailable('cooldown'))
    monkeypatch.setattr(vendor_egress,'ride_hearthstone',ride)
    args=dict(state=NS(player=NS(in_combat=False,dead=False),resources=NS(free_bag_slots=2)),
        where=NS(position=Vec3(200,0,30),map_id=0),
        options=[NS(distance=100)],catalog=lambda *a:[NS(distance=40)],
        spawns=Mock(),driver=NS(emergency_stop_requested=lambda:False,
        wow_is_foreground=lambda:True),capture=Mock(),world_position=Mock(),log=Mock())
    assert not vendor_egress.vendor_hearth(**args)
    ride.assert_not_called()
    assert not vendor_egress.vendor_hearth(**args,blocked=True)
    ride.assert_called_once()


def test_verified_reverse_approach_can_leave_field_around_pack():
    origin=Vec3(0,0,0)
    prior=Vec3(0,35,0)
    dest=Vec3(60,35,0)
    nav=NS(find_path=lambda m,a,b:[a,b])
    path=vendor_egress.reverse_ingress_path(nav,NS(position=origin,map_id=0),
        dest,[(0,prior)],[Vec3(30,0,0)],lambda:None)
    assert path and prior in path
    assert path[0]==origin and path[-1]==dest


def test_short_local_exit_prefers_right_after_backing_up():
    origin=Vec3(0,0,30)
    where=NS(map_id=0,position=origin,facing_rad=0.)
    nav=NS(nearest_point=lambda m,p:p,segment_clear=lambda m,a,b:True)
    path=vendor_egress.local_escape_path(nav,where,[Vec3(25,0,30)],lambda:None)
    assert path is not None
    assert path[1].x==pytest.approx(-3)
    assert path[2].y==pytest.approx(-6)


def test_short_local_exit_checks_other_side_when_right_blocked():
    where=NS(map_id=0,position=Vec3(0,0,30),facing_rad=0.)
    nav=NS(nearest_point=lambda m,p:p,segment_clear=lambda m,a,b:b.y>=-0.01)
    path=vendor_egress.local_escape_path(nav,where,[Vec3(25,0,30)],lambda:None)
    assert path is not None and path[2].y==pytest.approx(6)


def test_local_exit_moves_before_replanning_long_route():
    where=NS(map_id=0,position=Vec3(0,0,30),facing_rad=0.)
    dest=Vec3(70,0,30)
    driver=NS(vendor_escape_origins=[])
    arrived=NS(map_id=0,position=Vec3(-3,-6,30))
    nav=NS(nearest_point=lambda m,p:p,segment_clear=lambda m,a,b:True,
           find_path=Mock(return_value=[arrived.position,dest]))
    walk=Mock(return_value=NS(stopped_reason='complete'))
    path=vendor_egress.walk_local_escape(driver,nav,where,dest,[Vec3(25,0,30)],
        lambda:None,walk,lambda:(None,arrived),Mock())
    assert path[0]==arrived.position and path[-1]==dest
    assert len(walk.call_args.args[0])==3
    nav.find_path.assert_called_once_with(0,arrived.position,dest)


def test_a_merchant_nearer_than_half_the_way_back_from_home_beats_the_hearthstone(monkeypatch):
    """Live 20261228-074748: home to sell five times, 5200 yards from the camp; a merchant stood 1300 away."""
    monkeypatch.setattr(vendor_egress,'home_inn',lambda *a:(7731,Vec3(5200,0,30)))
    ride=Mock()
    monkeypatch.setattr(vendor_egress,'ride_hearthstone',ride)
    args=dict(state=NS(player=NS(in_combat=False,dead=False),resources=NS(free_bag_slots=2)),where=NS(position=Vec3(0,0,30),map_id=1),
        catalog=lambda *a:[NS(distance=2)],spawns=Mock(),
        driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True),
        capture=Mock(),world_position=Mock(),log=Mock())
    assert not vendor_egress.vendor_hearth(options=[NS(distance=1300)],**args)
    ride.assert_not_called()
    assert vendor_egress.vendor_hearth(options=[NS(distance=2900)],**args)
    ride.assert_called_once()
