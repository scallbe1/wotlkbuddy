"""Ways that go by a lift the navmesh does not know about.

In Thunder Bluff and the Undercity the mesh itself joins the two ends of a lift. In
Thousand Needles it does not: neither at the Great Lift down from the Barrens nor at the two
up to Freewind Post, so from below there was 'no complete way there'. Live 20261229-001606:
the letter for Freewind Post failed nine times; he spent the Hearthstone and a teleport on it.

Every lift and its stops are in elevators.tsv. When the mesh ends short of a goal near one,
the way to its lower stop and the way on from its upper stop are joined here, or the other
way round. The long step between them is what elevator_ride looks for.
"""
from math import cos, hypot, pi, sin
from time import monotonic

from wotlkbuddy.game.types import Vec3

NEAR = 1500.            # yards from the goal to a lift that may lead to it
RIDES = 2               # in one search; after a ride the way is looked for anew
BESIDE = 9.             # yards from its middle: off the platform
LEVEL = 3.              # of the ground there and the stop
SAME_PLACE = 60.        # two lifts this close go to the same two places
WORTH_A_RIDE = 400.     # yards of walking saved: the wait for a lift costs about half a minute
FORGET = 600.

_landings, _nowhere = {}, {}


def arrives(path, goal):
    return bool(path) and hypot(path[-1].x-goal.x, path[-1].y-goal.y) <= 3. and abs(path[-1].z-goal.z) <= 4.


def length(path):
    return sum(a.distance_to(b) for a, b in zip(path, path[1:]))


def landings(nearest, lift, z):
    """Ground beside the lift at this stop, the most level first."""
    key = lift.map_id, lift.x, lift.y, z
    if key not in _landings:
        found = []
        for k in range(8):
            goal = Vec3(lift.x+BESIDE*cos(k*pi/4), lift.y+BESIDE*sin(k*pi/4), z)
            point = nearest(goal)
            if (point is not None and abs(point.z-z) <= LEVEL and hypot(point.x-goal.x, point.y-goal.y) <= 2.5):
                found.append(point)
        _landings[key] = tuple(sorted(found, key=lambda p: abs(p.z-z)))
    return _landings[key]


def by_lift(find, nearest, map_id, start, goal, *, now=monotonic, lifts=None):
    """The whole way with its lifts, or None. `find(a, b)` is the mesh's way, `nearest(p)` its ground."""
    from wotlkbuddy.live.elevator import load_elevators
    lifts = [e for e in (load_elevators() if lifts is None else lifts) if e.map_id == map_id and e.high-e.low >= 20]
    if not any(hypot(e.x-goal.x, e.y-goal.y) <= NEAR for e in lifts):
        return None
    key = map_id, round(start.x/50), round(start.y/50), round(goal.x/5), round(goal.y/5), round(goal.z/5)
    if now()-_nowhere.get(key, -FORGET) < FORGET:
        return None
    way = _search(find, nearest, lifts, start, goal, RIDES)
    if way is None:
        _nowhere[key] = now()
    return way


def _search(find, nearest, lifts, start, goal, rides):
    close = sorted((e for e in lifts if hypot(e.x-goal.x, e.y-goal.y) <= NEAR),
                   key=lambda e: hypot(e.x-goal.x, e.y-goal.y))
    for lift in close:
        elsewhere = [e for e in lifts if hypot(e.x-lift.x, e.y-lift.y) > SAME_PLACE]
        for end in {s.z for s in lift.stops}:
            after = next((way for p in landings(nearest, lift, end) if arrives(way := find(p, goal), goal)), None)
            if after is None:
                continue
            for z in {s.z for s in lift.stops if abs(s.z-end) >= 20}:
                feet = landings(nearest, lift, z)
                before = next((way for p in feet if arrives(way := find(start, p), p)), None)
                if feet and rides > 1 and (before is None or length(before) > WORTH_A_RIDE):
                    ridden = _search(find, nearest, elsewhere, start, feet[0], rides-1)
                    if ridden is not None and (before is None or length(ridden)+WORTH_A_RIDE < length(before)):
                        before = ridden         # down the Great Lift, not 2000 yards round it
                if before is not None:
                    return [*before, *after]
    return None
