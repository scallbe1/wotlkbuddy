from types import SimpleNamespace as NS
import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.interaction import KeyboardQuestInput
from wotlkbuddy.horde.hunt_retry import retreat_improves_clearance
from wotlkbuddy.live.world_position import PositionDiscontinuity
from test_hearthstone_service_rides import state, location, FakeDriver, FakeClock, scripted, Ride
from wotlkbuddy.horde.hearth import ride_hearthstone


def test_potion_purchase_passes_actual_keyboard_whitelist():
    driver=KeyboardQuestInput.__new__(KeyboardQuestInput)
    taps=[]
    driver._tap=lambda *a,**k:taps.append(a)
    driver.chat('/wbtbuypotion 1 858 40 0xF130000001000001 1000')
    assert taps
    for cmd in ('/wbtbuypotion 121 858 40 0xF130000001000001 1000',
                '/wbtbuypotion 1 6948 40 0xF130000001000001 1000',
                '/wbtbuypotion 1 858 40 bad 1000',
                '/wbtbuypotion 1 858 40 0xF130000001000001 1000; /run BuyMerchantItem(2,1)'):
        taps.clear()
        with pytest.raises(ValueError):
            driver.chat(cmd)
        assert not taps


def test_hearthstone_position_sample_spanning_teleport_reobserves():
    positions=iter([location(-5.,-942.), PositionDiscontinuity('World coordinates changed implausibly between samples'),location(2270.,290.)])
    def observe(_):
        result=next(positions)
        if isinstance(result,Exception):
            raise result
        return 1,result
    driver=FakeDriver()
    result=ride_hearthstone(dest=Ride.dest,memory={'bind_entry':5688,'bind_map':0},
        capture=scripted([state(1),state(2),state(3)]),driver=driver,
        world_position=observe,log=lambda _:None,sleep=lambda _:None,now=FakeClock())
    assert result.sequence==3
    assert driver.sent==['/use 0 5']


def test_retreat_requires_more_clearance_not_just_another_breadcrumb():
    h=[Vec3(15,0,0)]
    assert retreat_improves_clearance(Vec3(0,0,0),Vec3(-15,0,0),h)
    assert not retreat_improves_clearance(Vec3(-15,0,0),Vec3(0,0,0),h)
