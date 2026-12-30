"""Ways that go by a lift the navmesh does not know about.

In Thunder Bluff and the Undercity the mesh itself joins the two ends of a lift. In
Thousand Needles it does not: neither at the Great Lift down from the Barrens nor at the two
up to Freewind Post, so from below there was 'no complete way there'. Live 20261229-001606:
the letter for Freewind Post failed nine times; he spent the Hearthstone and a teleport on it.

Every lift and its stops are in elevators.tsv. When the mesh ends short of a goal near one,
the way to its lower stop and the way on from its upper stop are joined here, or the other
way round. The long step between them is what elevator_ride looks for.
"""
from functools import lru_cache
from importlib import resources
from math import cos, hypot, pi, sin
from time import monotonic

from wotlkbuddy.game.types import Vec3

NEAR = 1500.            # yards from the goal to a lift that may lead to it
RIDES = 2               # in one search; after a ride the way is looked for anew
BESIDE = (9., 10.5)     # yards from its middle: off the platform
LEVEL = 2.              # of the ground there and the stop
SAME_PLACE = 60.        # two lifts this close go to the same two places
WORTH_A_RIDE = 400.     # yards of walking saved: the wait for a lift costs about half a minute
FORGET = 600.



def _known_landings():
    """lift_landings.tsv. Live 20261230-162956: found anew after every start, with 3,800 questions."""
    known = {}
    for line in resources.files('wotlkbuddy.navigation').joinpath('lift_landings.tsv').read_text('utf-8').splitlines():
        if line and not line.startswith('#'):
            map_id, x, y, z, points = line.split('\t')
            known[int(map_id), float(x), float(y), float(z)] = tuple(
                Vec3(*map(float, p.split(','))) for p in points.split())
    return known


_landings, _nowhere, _middles = _known_landings(), {}, {}


def arrives(path, goal):
    return bool(path) and hypot(path[-1].x-goal.x, path[-1].y-goal.y) <= 3. and abs(path[-1].z-goal.z) <= 4.


def length(path):
    return sum(a.distance_to(b) for a, b in zip(path, path[1:]))


def landings(nearest, lift, z):
    """Ground beside the lift at this stop, the one with the most ground round it first.

    Live 20261229-013356, Freewind Post: a gangway eleven yards wide, 130 yards up, and he was
    sent to its very edge. He stepped over it three times on his way down.
    """
    key = lift.map_id, lift.x, lift.y, z
    if key not in _landings:
        goals = [Vec3(lift.x+reach*cos(k*pi/12), lift.y+reach*sin(k*pi/12), z) for reach in BESIDE for k in range(24)]
        all_at_once(nearest, goals)
        points = [p for goal in goals if (p := ground(nearest, goal, LEVEL)) is not None]
        around = {p: [Vec3(p.x+d*cos(b*pi/6), p.y+d*sin(b*pi/6), p.z) for d in (2., 4., 6.) for b in range(12)]
                  for p in points}
        all_at_once(nearest, [q for ring in around.values() for q in ring])
        found = [(sum(ground(nearest, q) is not None for q in around[p]), p) for p in points]
        found.sort(key=lambda f: -f[0])
        apart = []                  # a few of them, not all beside the best
        for _, point in found:
            if all(point.distance_to(p) > 5. for p in apart):
                apart.append(point)
        _landings[key] = tuple(apart)
    return _landings[key]


def all_at_once(nearest, points):
    ask = getattr(nearest, 'ahead', None)
    if callable(ask):
        ask(points)


def ground(nearest, goal, level=1.5):
    """The walkable point just there, or None over a drop."""
    point = nearest(goal)
    return point if (point is not None and hypot(point.x-goal.x, point.y-goal.y) <= .5
                     and abs(point.z-goal.z) <= level) else None


GANGWAY = 50.           # yards round a lift's upper stop
WIDE = 9                # yards of ground to a side: no edge to mind
KEEP = 4.               # from an edge, where there is room for it


def off_the_edge(nearest, path, lifts):
    """The same way, down the middle of the gangway at a lift's upper stop.

    The mesh's way goes from corner to corner, and those lie on the edge. Live
    20261229-013356: up at Freewind Post and three steps later over the side, three times.
    """
    tops = [(e.x, e.y, e.high) for e in lifts if e.high-e.low >= 20]

    def near(p):
        return any(hypot(p.x-x, p.y-y) <= GANGWAY and abs(p.z-z) <= 4. for x, y, z in tops)
    if len(path) < 2 or not any(map(near, path)):
        return path
    out = [path[0]]
    for a, b in zip(path, path[1:]):
        run = hypot(b.x-a.x, b.y-a.y)
        if run < .5 or abs(b.z-a.z) > .5*run or not (near(a) or near(b)):
            out.append(b)
            continue
        parts = max(1, round(run/5.))
        side = -(b.y-a.y)/run, (b.x-a.x)/run
        for i in range(1, parts+1):
            p = Vec3(*(u+(v-u)*i/parts for u, v in zip((a.x, a.y, a.z), (b.x, b.y, b.z))))
            out.append(p if b is path[-1] and i == parts or not near(p) else _middle(nearest, p, side))
    return out


def _middle(nearest, p, side):
    """Where to walk instead of p: midway between the edges, and off a corner of them."""
    key = round(p.x*2), round(p.y*2), round(p.z), round(side[0]*8), round(side[1]*8)
    if key not in _middles:
        q = _across(nearest, p, side)
        if _round(nearest, q) < 3:
            q = max([q]+[r for d in (2., 4.) for k in range(8) if (r := ground(
                nearest, Vec3(q.x+d*cos(k*pi/4), q.y+d*sin(k*pi/4), q.z), 2.)) is not None],
                    key=lambda r: _round(nearest, r))
        _middles[key] = q
    return _middles[key]


def _round(nearest, p):
    """Yards of ground on every side of it, 4 at most."""
    all_at_once(nearest, [Vec3(p.x+d*cos(k*pi/4), p.y+d*sin(k*pi/4), p.z) for d in range(1, 5) for k in range(8)])
    return next((d-1 for d in range(1, 5) for k in range(8) if ground(
        nearest, Vec3(p.x+d*cos(k*pi/4), p.y+d*sin(k*pi/4), p.z)) is None), 4)


def _across(nearest, p, side):
    all_at_once(nearest, [Vec3(p.x+d*side[0], p.y+d*side[1], p.z) for d in range(-WIDE, WIDE+1) if d])

    def room(sign):
        for d in range(1, WIDE+1):
            if ground(nearest, Vec3(p.x+sign*d*side[0], p.y+sign*d*side[1], p.z)) is None:
                return d-1
        return WIDE
    left, right = room(1), room(-1)
    if min(left, right) >= KEEP:
        return p
    move = (left-right)/2 if left+right < 2*KEEP else (KEEP-right if right < left else left-KEEP)
    return ground(nearest, Vec3(p.x+move*side[0], p.y+move*side[1], p.z), 3.) or p


def on_this_level(a, b):
    """Not up or down a lift from each other: near on the map is no way to it."""
    return abs(a.z-b.z) <= 40. or hypot(a.x-b.x, a.y-b.y) >= 2*abs(a.z-b.z)


@lru_cache(maxsize=8)
def lifts_on(map_id):
    from wotlkbuddy.live.elevator import load_elevators
    return tuple(e for e in load_elevators() if e.map_id == map_id and e.high-e.low >= 20)


def by_lift(find, nearest, map_id, start, goal, *, now=monotonic, lifts=None):
    """The whole way with its lifts, or None. `find(a, b)` is the mesh's way, `nearest(p)` its ground."""
    lifts = lifts_on(map_id) if lifts is None else lifts
    if not any(hypot(e.x-goal.x, e.y-goal.y) <= NEAR for e in lifts):
        return None
    key = map_id, round(start.x/50), round(start.y/50), round(goal.x/5), round(goal.y/5), round(goal.z/5)
    if now()-_nowhere.get(key, -FORGET) < FORGET:
        return None
    way = _search(find, nearest, lifts, start, goal, RIDES)
    if way is None:
        _nowhere[key] = now()
    return way


def shorter_by_lift(find, nearest, map_id, start, goal, path, *, lifts=None, now=monotonic):
    """The way by lift when the mesh does get there but far round, else `path`.

    From the top of the Great Lift to the foot of it the mesh walks 2300 yards, through the elites of
    Razorfen. A ride is looked for only where the straight lines to and from a lift could save enough.
    """
    lifts, walked = lifts_on(map_id) if lifts is None else lifts, length(path)

    def least(e):
        return min(start.distance_to(Vec3(e.x, e.y, a.z))+goal.distance_to(Vec3(e.x, e.y, b.z))
                   for a in e.stops for b in e.stops if abs(a.z-b.z) >= 20)
    if not any(least(e)+WORTH_A_RIDE < walked for e in lifts):
        return path
    way = by_lift(find, nearest, map_id, start, goal, now=now, lifts=lifts)
    if way is not None and length(way)+WORTH_A_RIDE < walked:
        return way
    key = map_id, round(start.x/50), round(start.y/50), round(goal.x/5), round(goal.y/5), round(goal.z/5)
    _nowhere[key] = now()           # no ride saves anything here: not looked for again for a while
    return path


def leads(find, a, b):
    """The way from a to b. Is b up on something, the way down is asked for first: a pillar's top is soon
    searched, all the land round its foot is not (live 20261230-170903: 15 seconds, nearly all for ways up
    that do not exist)."""
    return find(a, b) if b.z-a.z < 20. or arrives(find(b, a), a) else ()


def _search(find, nearest, lifts, start, goal, rides):
    """The shortest of them: live 20261229-221338 the first one found from Freewind Post to a camp on the
    pillars went 4200 yards by way of the Great Lift, and he flew to the Barrens instead of walking 2000."""
    best = None
    close = sorted((e for e in lifts if hypot(e.x-goal.x, e.y-goal.y) <= NEAR),
                   key=lambda e: hypot(e.x-goal.x, e.y-goal.y))
    for lift in close:
        elsewhere = [e for e in lifts if hypot(e.x-lift.x, e.y-lift.y) > SAME_PLACE]
        for end in {s.z for s in lift.stops}:
            after = next((way for p in landings(nearest, lift, end) if arrives(way := leads(find, p, goal), goal)), None)
            if after is None:
                continue
            for z in {s.z for s in lift.stops if abs(s.z-end) >= 20}:
                feet = landings(nearest, lift, z)
                before = next((way for p in feet if arrives(way := leads(find, start, p), p)), None)
                if feet and rides > 1 and (before is None or length(before) > WORTH_A_RIDE):
                    ridden = _search(find, nearest, elsewhere, start, feet[0], rides-1)
                    if ridden is not None and (before is None or length(ridden)+WORTH_A_RIDE < length(before)):
                        before = ridden         # down the Great Lift, not 2000 yards round it
                if before is not None and (best is None or length(before)+length(after) < length(best)):
                    best = [*before, *after]
    return best
