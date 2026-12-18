"""Live 20261218-173651: the quest walk refused the Undercity lift."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import capture_session
from wotlkbuddy.questing.elevator_exit import ride_out_transport, transport_destination

REFUSAL = ('Route requires unverified vertical transport at leg 64: '
           '(1532.10,240.73,-41.24) -> (1555.60,240.71,55.36); '
           'elevator boarding and landing not verified')


def test_landing_is_read_from_the_refusal():
    assert transport_destination(LiveControlError(REFUSAL)) == Vec3(1555.60, 240.71, 55.36)
    assert transport_destination(LiveControlError('something else')) is None


def scene():
    state = NS(player=NS(in_combat=False, dead=False))
    where = NS(map_id=0, position=Vec3(1768., 67., -46.))
    return state, where


def test_refused_lift_is_ridden_and_reported(monkeypatch):
    rides, logs, report = [], [], {}
    monkeypatch.setattr(capture_session, 'ride_on_the_way',
                        lambda raw, where, point, **kw: rides.append(point) or True)
    nav = NS(find_path=lambda m, a, b: [a, b])
    with ride_out_transport(location=scene, cap=None, driver=None, nav=nav, pid=1,
                            report=report, log=logs.append):
        raise LiveControlError(REFUSAL)
    assert rides == [Vec3(1555.60, 240.71, 55.36)]
    assert report['elevator_ride']['landing'] == [1555.6, 240.7, 55.4]


def test_unknown_lift_still_refuses(monkeypatch):
    monkeypatch.setattr(capture_session, 'ride_on_the_way', lambda *a, **kw: False)
    nav = NS(find_path=lambda m, a, b: [a, b])
    with pytest.raises(LiveControlError):
        with ride_out_transport(location=scene, cap=None, driver=None, nav=nav, pid=1,
                                report={}, log=lambda _: None):
            raise LiveControlError(REFUSAL)


def test_other_failures_pass_through():
    with pytest.raises(LiveControlError, match='no forward progress'):
        with ride_out_transport(location=scene, cap=None, driver=None, nav=None, pid=1,
                                report={}, log=lambda _: None):
            raise LiveControlError('no forward progress')
