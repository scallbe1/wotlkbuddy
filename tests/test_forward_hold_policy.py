from wotlkbuddy.live.travel_waypoint import forward_hold_duration

def hold(distance,arrival=1.8,**kwargs):
    options=dict(cautious=False,ghost_only=False,continuous_forward=True,has_threat_scan=True)
    options.update(kwargs)
    return forward_hold_duration(distance,arrival,**options)

def test_clear_legs_use_longer_bounded_holds():
    assert hold(15)==.85
    assert hold(30,has_threat_scan=False)==1.2
    assert hold(15,continuous_forward=False)==.45

def test_precise_and_exposed_legs_remain_short():
    assert hold(15,cautious=True)==.25
    assert hold(15,arrival=.8)==.25
    assert hold(1.9)<hold(10)
