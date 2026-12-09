from types import SimpleNamespace as NS
from wotlkbuddy.live.transport_descent import Descent,FORWARD
from wotlkbuddy.questing.transport_visit import staging_pulse


def test_lower_boarding_uses_centerline_not_loose_offset():
    actual=NS(map_id=0,x=1595.0567626953125,y=310.4230651855469,
              z=-41.424312591552734,facing_rad=4.906938076019287)
    assert staging_pulse(actual,'lower') is not None


def test_observed_rotated_attachment_centers_in_actual_frame():
    pos=NS(map_id=0,x=1.6951793432235718,y=-.38197556138038635,
           z=-.7477607727050781,facing_rad=3.3448681831359863)
    state=Descent(source_floor='lower')
    assert state.classify(pos,'lower')=='deck'
    assert state.deck_sign==-1
    assert state.deck_key(pos,1.,FORWARD)==(FORWARD,None)
    pos.x=.1
    pos.y=0
    assert state.deck_key(pos,2.,FORWARD)==(None,'ride_phase_unavailable')
    assert not state.exiting
    pos.z=-1.68345
    assert state.classify(pos,'deck')=='unknown'
