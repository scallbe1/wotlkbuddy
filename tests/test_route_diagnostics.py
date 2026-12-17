from types import SimpleNamespace as NS
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_routes import detour_around_encounters
from wotlkbuddy.questing.route_diagnostics import planning_status


def test_direct_route_logs_planning_without_changing_route():
    start,end=Vec3(0,0,0),Vec3(12,0,0)
    messages=[]
    nav=NS(find_path=lambda _,a,b:[a,b])
    route=detour_around_encounters(nav,0,start,end,[],log=messages.append)
    assert route[0]==start and route[-1]==end
    # A query that answers at once is not news: the console used to print two
    # white coordinate lines for every one of them, ~29 per run.
    assert not any('movement paused' in m or 'Mesh query took' in m for m in messages)
    planning=[m for m in messages if m.startswith('Navigation planning:')]
    assert sum('usable' in m for m in planning)==1, planning
    assert any('1 usable' in m for m in planning), planning


def test_blocked_route_reports_candidate_rejections_and_exhaustion():
    start,end=Vec3(0,0,0),Vec3(60,0,0)
    messages=[]
    nav=NS(find_path=lambda _,a,b:[a,b],nearest_point=lambda *_:None)
    assert detour_around_encounters(nav,0,start,end,[Vec3(30,0,0)],log=messages.append) is None
    planning=[m for m in messages if m.startswith('Navigation planning:')]
    assert sum('usable' in m for m in planning)==1, planning
    assert any('0 usable (hostile clearance 1, staging point not reachable or too close 21)' in m
               for m in planning), planning


def test_slow_query_heartbeat_stops_when_query_returns():
    from threading import Event
    seen=Event()
    messages=[]
    def log(message):
        messages.append(message)
        if 'Waiting on the mesh' in message:
            seen.set()
    with planning_status('test query',log,interval=.01,quiet_below=0.0):
        assert seen.wait(2)
    assert 'Mesh query took' in messages[-1]


def test_a_slow_query_speaks_and_a_fast_one_does_not():
    from time import sleep
    for wait, expected in ((0.0, False), (0.05, True)):
        messages = []
        with planning_status('test query', messages.append, interval=9., quiet_below=.02):
            sleep(wait)
        assert any('Mesh query took' in m for m in messages) is expected


def test_the_operator_is_asked_for_a_route_once_the_bot_is_stuck():
    """His words: 'a console message that says need user to record a route'."""
    from wotlkbuddy.questing.hunt_retry import recorded_route_request
    assert recorded_route_request('spawn 1664', 1) is None
    assert recorded_route_request('spawn 1664', 2) is None
    ask = recorded_route_request('spawn 1664', 3)
    assert 'No safe walk to spawn 1664 after 3 encounter refusals' in ask
    assert 'record-demo' in ask and 'demo_to_corridor.py' in ask
    # Printed once at the threshold, so it cannot become the new noise.
    assert recorded_route_request('spawn 1664', 4) is None
