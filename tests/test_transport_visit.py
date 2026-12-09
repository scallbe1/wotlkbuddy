from types import SimpleNamespace

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.npc_visit import verified_npc_route
from wotlkbuddy.questing.transport_visit import staging_pulse, walk_with_elevator
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.transport_plan import APPROACHES, elevator_source


UP = Vec3(1596.09, 279.55, 55.34)
MID = Vec3(1596.14, 292.63, 7.04)
DOWN = Vec3(1596.15, 304, -41.42)


@pytest.mark.parametrize('reverse', [False, True])
def test_known_shaft_requires_both_verified_landings(reverse):
    route = [UP, MID, DOWN]
    if reverse:
        route.reverse()
    floor = 'lower' if reverse else 'upper'
    assert elevator_source(route, route[0], route[-1], 0) == floor
    assert verified_npc_route(route, route[0], route[-1], map_id=0) == tuple(route)
    assert elevator_source(route, route[0], route[-1], 1) is None
    assert elevator_source(route[:2], route[0], route[1], 0) is None


def world(point, facing=0):
    return SimpleNamespace(position=point, x=point.x, y=point.y, z=point.z,
                           map_id=0, facing_rad=facing)


def test_staging_turns_even_when_facing_away():
    p, facing = APPROACHES['upper']
    assert staging_pulse(world(p, facing), 'upper') is None
    assert staging_pulse(world(p, facing+3), 'upper')[0] in (0x1E, 0x20)
    with pytest.raises(LiveControlError):
        staging_pulse(world(MID), 'upper')


@pytest.mark.parametrize('reverse', [False, True])
def test_walk_ride_verify_and_replan(reverse):
    source = 'lower' if reverse else 'upper'
    target, _ = APPROACHES[source]
    start = Vec3(target.x, target.y+(-4 if reverse else 2), target.z)
    exit_point = Vec3(1596.8, 280.5, 55.242) if reverse else Vec3(1596, 305.2, -41.42)
    dest = Vec3(1602, 272, 55.242) if reverse else Vec3(1602, 320, -41.42)
    route = [start, *( [DOWN, MID, UP] if reverse else [UP, MID, DOWN]), dest]
    snap = SimpleNamespace(truncated=False, player=SimpleNamespace(
        guid='test', dead=False, in_combat=False))
    samples = iter([(snap, world(start)), (snap, world(exit_point))])
    actions = []

    def find_path(map_id, a, b):
        actions.append(('plan', a, b))
        return [a, b]

    def walk(path, seconds):
        actions.append(('walk', path[-1]))
        return SimpleNamespace(stopped_reason='complete')

    result = walk_with_elevator(
        route, sample=lambda: next(samples), walk=walk,
        nav=SimpleNamespace(find_path=find_path), destination=dest,
        map_id=0, keyboard=None, pid=1, owner='test', remaining=450,
        log=lambda _: None, ride=lambda **kw: actions.append(('ride', kw['floor'])),
        now=lambda: 0)
    assert result.stopped_reason == 'complete'
    assert actions == [('plan', start, target), ('walk', target),
                       ('ride', source), ('plan', exit_point, dest), ('walk', dest)]


def test_failed_exit_does_not_continue_to_npc():
    snap = SimpleNamespace(truncated=False, player=SimpleNamespace(
        guid='test', dead=False, in_combat=False))
    start, _ = APPROACHES['upper']
    samples = iter([(snap, world(start)), (snap, world(start))])
    def forbidden(*args):
        raise AssertionError('No walking or replanning after failed arrival')
    with pytest.raises(LiveControlError, match='destination landing not verified'):
        walk_with_elevator(
            [start, UP, MID, DOWN], sample=lambda: next(samples), walk=forbidden,
            nav=SimpleNamespace(find_path=forbidden), destination=DOWN,
            map_id=0, keyboard=None, pid=1, owner='test', remaining=450,
            log=lambda _: None, ride=lambda **kw: None, now=lambda: 0)


def test_ordinary_route_does_not_invoke_transport_or_extra_sampling():
    route = [Vec3(100, 100, 10), Vec3(110, 110, 10)]
    def forbidden(*args, **kwargs):
        raise AssertionError('Normal walking must not invoke elevator')
    result = walk_with_elevator(
        route, sample=forbidden, walk=lambda path, seconds: path,
        nav=None, destination=route[-1], map_id=0, keyboard=None, pid=1,
        owner='test', remaining=450, log=forbidden, ride=forbidden)
    assert result == route


@pytest.mark.parametrize('reverse',[False,True])
def test_observed_alternate_shaft_redirects_to_verified_elevator(reverse):
    upper=Vec3(1555.60,240.71,55.36)
    lower=Vec3(1532.10,240.73,-41.24)
    start,end=(lower,upper) if reverse else (upper,lower)
    floor='lower' if reverse else 'upper'
    route=[start,end]
    assert elevator_source(route,start,end,0)==floor
    assert verified_npc_route(route,start,end,map_id=0)==tuple(route)
    assert elevator_source(route,start,end,1) is None
    unknown=Vec3(end.x+20,end.y,end.z)
    assert elevator_source([start,unknown],start,unknown,0) is None


def test_alternate_shaft_is_not_walked_and_quest_delivery_resumes(monkeypatch):
    from wotlkbuddy.questing import transport_visit
    from wotlkbuddy.questing.return_turnin import return_and_turnin
    from test_horde_return_turnin_v020 import profile,snapshot,FakeDriver,FakeDb

    start=Vec3(1555.60,240.71,55.36)
    lower=Vec3(1532.10,240.73,-41.24)
    destination=Vec3(1766.27,66.63,-46.24)
    target,_=APPROACHES['upper']
    landing=Vec3(1596.15,305.2,-41.424)
    current=[start]
    actions=[]

    class Nav:
        def ping(self):
            return True
        def find_path(self,map_id,a,b):
            assert map_id==0
            if a==start and b==destination:
                return [start,lower,destination]
            if a==start and b==target:
                return [a,b]
            if a==landing and b==destination:
                return [a,b]
            raise AssertionError(f'unexpected path {a} -> {b}')
        def segment_clear(self,map_id,a,b):
            return True

    def position(s):
        return 77,world(current[0])

    def travel(points,**kwargs):
        assert lower not in points
        assert points[0]==current[0]
        current[0]=points[-1]
        actions.append(('walk',points[-1]))
        return SimpleNamespace(stopped_reason='complete')

    def ride(**kwargs):
        assert current[0]==target
        assert kwargs['floor']=='upper'
        actions.append(('ride','upper'))
        current[0]=landing

    original=transport_visit.walk_with_elevator
    monkeypatch.setattr(transport_visit,'walk_with_elevator',
        lambda *args,**kwargs:original(*args,**kwargs,ride=ride))

    def handin(*args,**kwargs):
        assert current[0]==destination
        assert kwargs['quest_id']==364
        actions.append(('turnin',364))
        return SimpleNamespace(status='turned_in')

    result=return_and_turnin(profile=profile(turnin_xyz=destination),quest_id=364,pid=77,
        capture=snapshot,driver=FakeDriver(),nav=Nav(),spawns=FakeDb((destination,)),
        world_position=position,travel=travel,turnin=handin)
    assert result.status=='turned_in'
    assert actions==[('walk',target),('ride','upper'),('walk',destination),('turnin',364)]


@pytest.mark.parametrize('reverse',[False,True])
def test_long_raw_route_does_not_prevent_elevator_handoff(reverse):
    upper=Vec3(1555.60,240.71,55.36)
    lower=Vec3(1532.10,240.73,-41.24)
    origin=Vec3(upper.x+30,upper.y,upper.z)
    detour=Vec3(upper.x+450,upper.y,upper.z)
    dest=Vec3(lower.x+20,lower.y,lower.z)
    route=[origin,detour,upper,lower,dest]
    if reverse:
        route.reverse()
    assert sum(a.distance_to(b) for a,b in zip(route,route[1:]))>800
    assert elevator_source(route,route[0],route[-1],0)==('lower' if reverse else 'upper')


def test_other_vertical_edges_in_discarded_route_do_not_hide_known_shaft():
    upper=Vec3(1555.60,240.71,55.36)
    lower=Vec3(1532.10,240.73,-41.24)
    other=Vec3(upper.x,upper.y,upper.z+25)
    route=[other,upper,lower]
    assert elevator_source(route,other,lower,0)=='upper'
    assert elevator_source([other,upper],other,upper,0) is None
    assert elevator_source([upper,lower,upper],upper,upper,0) is None


@pytest.mark.parametrize('floor', ['upper', 'lower'])
def test_staged_ride_uses_same_coordinate_controller_without_camera(monkeypatch, floor):
    from wotlkbuddy.questing.transport_visit import _run_staged_ride
    from wotlkbuddy.live import transport_board, transport_descent

    def forbidden(*args, **kwargs):
        raise AssertionError('Quest travel must not depend on camera phase lock')

    calls = []
    monkeypatch.setattr(transport_board, '_descending_ride', forbidden)
    monkeypatch.setattr(transport_board, '_recovering_ride', forbidden)
    monkeypatch.setattr(transport_descent, 'traverse_descent', lambda **kw: calls.append(kw))
    point, facing = APPROACHES[floor]
    start = world(point, facing)
    args = SimpleNamespace(floor=floor, seconds=90, enable_input=True)
    _run_staged_ride(args=args, keyboard=None, pid=77, start=start, owner='test',
                     grab=forbidden, guard=forbidden, emit=forbidden,
                     read_position=lambda: start)
    assert len(calls) == 1
    assert calls[0]['seconds'] == 90
    assert calls[0]['read_position']() is start
    assert calls[0]['owner'] == 'test'
    assert calls[0]['source_floor'] == floor


def test_lower_staging_realigns_coarse_pose_before_boarding():
    from wotlkbuddy.live.transport_recovery import recoverable_lower
    from wotlkbuddy.live.transport_staging import staging_area, staged

    point, facing = APPROACHES['lower']
    pose = world(Vec3(point.x + .42, point.y + .30, point.z), facing + .08)
    assert recoverable_lower(pose)
    assert staging_area(pose)
    assert not staged(pose)
    assert staging_pulse(pose, 'lower') is not None

    # A coarse handoff does not bypass the stationary-ground or heading guards.
    assert staging_pulse(world(point, facing + .5), 'lower')[0] in (0x1E, 0x20)
    with pytest.raises(LiveControlError):
        staging_pulse(world(MID, facing), 'lower')


def test_upper_staging_keeps_existing_precision():
    point, facing = APPROACHES['upper']
    assert staging_pulse(world(Vec3(point.x + .42, point.y, point.z), facing),
                         'upper') is not None
    assert staging_pulse(world(point, facing + .08), 'upper') is not None


def test_long_delivery_continues_in_bounded_segments_after_ascent():
    from wotlkbuddy.questing.return_turnin import DELIVERY_LEG_YARDS

    start, _ = APPROACHES['lower']
    exit_point = Vec3(1596.305, 280.635, 55.242)
    destination = Vec3(2305.91, 265.16, 38.75)
    # A plausible Detour detour longer than the old 800-yard limit.
    raw = [exit_point, Vec3(1600, 80, 55.242),
           Vec3(2305, 80, 38.75), destination]
    route = [start, DOWN, MID, UP, destination]
    snap = SimpleNamespace(truncated=False, player=SimpleNamespace(
        guid='test', dead=False, in_combat=False))
    current = [start]
    walks, rides = [], []

    def ride(**kw):
        rides.append(kw['floor'])
        current[0] = exit_point

    def walk(path, budget):
        assert path[0].distance_to(current[0]) <= 3
        length = sum(a.distance_to(b) for a,b in zip(path,path[1:]))
        assert length <= DELIVERY_LEG_YARDS + .01
        assert 0 < budget <= 600
        walks.append(path[-1])
        current[0] = path[-1]
        return SimpleNamespace(stopped_reason='complete')

    def plan(map_id, a, b):
        assert (map_id, a, b) == (0, exit_point, destination)
        return raw

    result = walk_with_elevator(route, sample=lambda: (snap, world(current[0])),
        walk=walk, nav=SimpleNamespace(find_path=plan), destination=destination,
        map_id=0, keyboard=None, pid=1, owner='test', remaining=600,
        log=lambda _: None, ride=ride, now=lambda: 0, long_delivery=True)
    assert rides == ['lower']
    assert len(walks) >= 3
    assert walks[-1] == destination
    assert result.stopped_reason == 'complete'


def test_long_delivery_approach_is_segmented_before_boarding():
    from wotlkbuddy.questing.return_turnin import DELIVERY_LEG_YARDS
    target,_=APPROACHES['upper']
    start=Vec3(target.x+2000,target.y,target.z)
    landing=Vec3(1596.15,305.2,-41.424)
    destination=Vec3(1610,320,-41.424)
    current=[start]
    snap=SimpleNamespace(truncated=False,player=SimpleNamespace(
        guid='test',dead=False,in_combat=False))
    actions=[]
    def plan(map_id,a,b):
        return [a,b]
    def walk(path,budget):
        assert path[0].distance_to(current[0])<=3
        assert sum(a.distance_to(b) for a,b in zip(path,path[1:]))<=DELIVERY_LEG_YARDS+.01
        assert all(abs(a.z-b.z)<5 for a,b in zip(path,path[1:]))
        current[0]=path[-1]
        actions.append('walk')
        return SimpleNamespace(stopped_reason='complete')
    def ride(**kw):
        assert current[0]==target
        assert kw['floor']=='upper'
        actions.append('ride')
        current[0]=landing
    result=walk_with_elevator([start,UP,MID,DOWN,destination],
        sample=lambda:(snap,world(current[0])),walk=walk,
        nav=SimpleNamespace(find_path=plan),destination=destination,map_id=0,
        keyboard=None,pid=1,owner='test',remaining=600,
        log=lambda _:None,ride=ride,now=lambda:0,long_delivery=True)
    assert result.stopped_reason=='complete'
    assert actions.index('ride')>=5
    assert actions[-1]=='walk' and current[0]==destination


def test_bounded_distance_failure_is_recoverable():
    from wotlkbuddy.questing.hunt_routes import recoverable_hunt_failure
    assert recoverable_hunt_failure(LiveControlError('Navmesh path distance outside bounded travel limits'))
