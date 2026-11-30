from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde import merchant, vendor_egress
from wotlkbuddy.horde.bag_pressure import BagSpaceBlocked
from wotlkbuddy.horde.hearth import HearthRideUnavailable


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
    state=NS(player=NS(in_combat=False,dead=False))
    monkeypatch.setattr(vendor_egress,'home_inn',lambda *a:(5688,home))
    ride=Mock()
    monkeypatch.setattr(vendor_egress,'ride_hearthstone',ride)
    args=dict(state=state,where=NS(position=origin,map_id=0),
        options=[NS(distance=437)],catalog=lambda *a:[NS(distance=40)],
        spawns=Mock(),driver=driver,capture=Mock(),world_position=Mock(),log=Mock())
    assert vendor_egress.vendor_hearth(**args)
    assert ride.call_args.kwargs['dest']==home
    assert not vendor_egress.vendor_hearth(**args,blocked=True)
    ride.assert_called_once()


def test_short_blocked_vendor_route_still_considers_home(monkeypatch):
    monkeypatch.setattr(vendor_egress,'home_inn',lambda *a:(5688,Vec3(0,0,30)))
    ride=Mock(side_effect=HearthRideUnavailable('cooldown'))
    monkeypatch.setattr(vendor_egress,'ride_hearthstone',ride)
    args=dict(state=NS(player=NS(in_combat=False,dead=False)),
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
