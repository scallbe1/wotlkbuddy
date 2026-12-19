"""Live 20261219-004041: the walk from Brill to the Agamand crypt stopped at the foot of the hill."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import camp_access
from wotlkbuddy.questing.camp_access import MAX_STAGES, access_stage, plan_camp_access, recover_camp_access
from wotlkbuddy.questing.hunt_retry import HuntRouteState
from wotlkbuddy.questing.worlddata import Spawn

CRYPT = Vec3(3043.6, 646.9, 59.1)
ROAD = Vec3(2933.3, 450.3, 43.9)        # where the last run stood
FOOT = Vec3(2878.0, 490.6, 50.4)        # 60 yards back west: the start of the climb
MILLS = Vec3(2857.7, 574.1, 89.0)       # top of the climb Tras walked


def line(a, b, step=4.):
    n = max(1, int(a.distance_to(b) // step))
    return [Vec3(a.x + (b.x - a.x) * i / n, a.y + (b.y - a.y) * i / n, a.z + (b.z - a.z) * i / n)
            for i in range(n + 1)]


# The climb winds: 60 yards west, then switchbacks that stay no closer to the
# crypt until the top, 236 yards of walking in all.
SWITCHBACK = [FOOT, Vec3(2830., 505., 58.), Vec3(2845., 540., 70.), Vec3(2815., 560., 80.), MILLS]
CLIMB = line(ROAD, FOOT) + [p for a, b in zip(SWITCHBACK, SWITCHBACK[1:]) for p in line(a, b)[1:]]


def test_a_climb_that_first_leads_away_is_found_with_the_longer_walk():
    assert access_stage(CLIMB, CRYPT, ROAD, [], []) is None          # 160 yards: nothing closer
    stage = access_stage(CLIMB, CRYPT, ROAD, [], [], walk=camp_access.DETOUR_WALK)
    assert stage is not None and stage[1][-1].distance_to(MILLS) < 5


class Nav:
    def find_path(self, map_id, start, end, *, smooth=True):
        return CLIMB if start == ROAD else [start, Vec3(start.x + 3, start.y, start.z)]


def test_plan_falls_back_to_the_longer_walk_only_when_the_short_one_finds_nothing(monkeypatch):
    monkeypatch.setattr(camp_access, 'projected_relays', lambda *a, **k: iter(()))
    path = plan_camp_access(Nav(), NS(map_id=0, position=ROAD), CRYPT, visited=[], hazards=[],
                            guard=lambda: None)
    assert path and path[-1].distance_to(MILLS) < 5


def test_progress_does_not_use_up_retries_but_the_total_is_capped(monkeypatch):
    stops = [Vec3(2268. + 150 * i, 243. + 50 * i, 34.) for i in range(30)]
    position = [stops[0]]
    planned = iter(stops[1:])
    monkeypatch.setattr(camp_access, 'plan_camp_access',
                        lambda *a, **k: (position[0], next(planned)))
    state = NS(player=NS(in_combat=False))

    def navigate(current, point, **kw):
        position[0] = point
        return state
    routes = HuntRouteState()
    logs = []
    far = Spawn(1658, 0, 99999., 99999., 59.)        # never reached: every stage is progress
    recover_camp_access(far, routes=routes, driver=NS(), nav=None, capture=lambda: state,
                        guard=lambda s: None, pid=1, map_id=0, navigate=navigate, now=lambda: 0,
                        world_position=lambda s: (1, NS(map_id=0, position=position[0])),
                        clear_remaining_aggro=lambda s: s, log=logs.append)
    assert sum('Camp access recovery' in line for line in logs) == 1   # returns after each move
    for _ in range(40):
        recover_camp_access(far, routes=routes, driver=NS(), nav=None, capture=lambda: state,
                            guard=lambda s: None, pid=1, map_id=0, navigate=navigate, now=lambda: 0,
                            world_position=lambda s: (1, NS(map_id=0, position=position[0])),
                            clear_remaining_aggro=lambda s: s, log=logs.append)
    key = (round(far.x), round(far.y), round(far.z))
    assert routes.access_attempts[key] == 0                          # progress refunded every retry
    assert sum('Camp access recovery' in line for line in logs) == MAX_STAGES
