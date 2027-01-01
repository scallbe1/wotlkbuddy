"""The deep ocean: a swimmer tires there, and after a minute he is dead within seconds.

Live 20270101-220130: from Ratchet to the mage trainer of Sen'jin the mesh goes straight across it. He drowned
of fatigue 270 yards out, got up beside his body and died there again, and again. The realm's terrain files mark
this water, 33 yards at a time (AzerothCore MAP_LIQUID_TYPE_DARK_WATER); a ghost is sent back to the graveyard.
"""
from contextlib import contextmanager
from heapq import heappop, heappush
from math import ceil, cos, hypot, pi, sin

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.realm_terrain import GRID, default_atlas
from wotlkbuddy.navigation.seams import arrives

SWIM_YARDS = 4.7        # a second
MOST_YARDS = 140.       # of it at a stretch: half the minute, and ten times as fast rested outside
CELL = GRID/16
STEP = 8.
MARGIN = 30             # cells round the two ends that are looked at for a way round
WORSE = 20.             # times as long as any other cell: only to get out of it
HOPS = (1000., 200., 70.)     # yards between two places to go by: the mesh may stray in between
_ghost = [False]


@contextmanager
def as_ghost(now=True):
    """A ghost runs over the water, twice as fast, and goes to his body wherever it is."""
    before, _ghost[0] = _ghost[0], now
    try:
        yield
    finally:
        _ghost[0] = before


def deep(map_id, p):
    atlas = default_atlas()
    return atlas is not None and type(map_id) is int and p.z <= 5. and atlas.deep_ocean(map_id, p.x, p.y)


def parts(path):
    """(yards, point) along the path, a few yards at a time."""
    for a, b in zip(path, path[1:]):
        yards = a.distance_to(b)
        n = max(1, ceil(yards/STEP))
        for i in range(n):
            t = (i+.5)/n
            yield yards/n, Vec3(a.x+(b.x-a.x)*t, a.y+(b.y-a.y)*t, a.z+(b.z-a.z)*t)


def longest(map_id, path):
    """Yards of deep ocean at a stretch."""
    most = now = 0.
    for yards, p in parts(path):
        now = now+yards if deep(map_id, p) else 0.
        most = max(most, now)
    return most


def swum(map_id, path):
    """Yards of the way he swims."""
    atlas = default_atlas()
    return 0. if atlas is None or type(map_id) is not int else sum(
        yards for yards, p in parts(path) if atlas.swims(map_id, p.x, p.y, p.z))


def cells_round(map_id, start, goal):
    """33 yards at a time the shortest way from start to goal that keeps out of the deep ocean."""
    atlas = default_atlas()
    cell = lambda p: (round(p.x/CELL), round(p.y/CELL))
    place = lambda c: (c[0]*CELL, c[1]*CELL)
    a, b = cell(start), cell(goal)
    low, high = [min(x)-MARGIN for x in zip(a, b)], [max(x)+MARGIN for x in zip(a, b)]
    bad = {}

    def cost(c):
        if c not in bad:
            bad[c] = WORSE if atlas.deep_ocean(map_id, *place(c)) else 1.
        return bad[c]
    best, came, queue = {a: 0.}, {}, [(0., a)]
    while queue:
        _, c = heappop(queue)
        if c == b:
            break
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            n = c[0]+dx, c[1]+dy
            if not (low[0] <= n[0] <= high[0] and low[1] <= n[1] <= high[1]):
                continue
            so_far = best[c]+hypot(dx, dy)*cost(n)
            if so_far < best.get(n, float('inf')):
                best[n], came[n] = so_far, c
                heappush(queue, (so_far+hypot(n[0]-b[0], n[1]-b[1]), n))
    chain = [b]
    while chain[-1] in came:
        chain.append(came[chain[-1]])
    chain.reverse()
    return [Vec3(*place(c), min(start.z, goal.z, 0.)) for c in chain]


def places_round(map_id, start, chain, hop):
    """As far along the chain as a straight line stays out of it, and no farther than `hop` yards at once."""
    flat = lambda p: Vec3(p.x, p.y, 0.)
    here, out, i = start, [], 0
    while i < len(chain)-1:
        i = next((j for j in range(len(chain)-1, i+1, -1) if flat(here).distance_to(flat(chain[j])) <= hop
                  and not any(deep(map_id, x) for _, x in parts((flat(here), flat(chain[j]))))), i+1)
        here = chain[i]
        out.append(here)
    return out[:-1]


def by_places(find, start, stops):
    here, way = start, []
    for stop in stops:
        leg = find(here, stop)
        if not arrives(leg, stop):
            if stop is stops[-1]:
                return []
            continue            # that place is on no ground he can get to; the next one
        way.extend(leg if not way else leg[1:])
        here = leg[-1]
    return way


def kept_out(find, near, map_id, start, goal, path):
    """The path, or one round the deep ocean when it would kill him; none when there is no other.

    None that ends out there either: the next stretch of a trip in stages would begin with no minute left.
    """
    if _ghost[0] or not path:
        return path
    if deep(map_id, goal):
        return []
    if longest(map_id, path) <= MOST_YARDS:
        return path
    chain = cells_round(map_id, start, goal)
    for hop in HOPS:
        stops = [q for p in places_round(map_id, start, chain, hop) if (q := near(p)) is not None]
        way = by_places(find, start, [*stops, goal])
        if way and longest(map_id, way) <= MOST_YARDS:
            return way
    return []


def way_out(map_id, here):
    """The nearest water or shore beyond the deep ocean, or None when he is not in it."""
    if not deep(map_id, here):
        return None
    for yards in range(10, 400, 10):
        for i in range(24):
            at = lambda r: Vec3(here.x+r*cos(pi*i/12), here.y+r*sin(pi*i/12), here.z)
            if not deep(map_id, at(yards)) and not deep(map_id, at(yards+10)):
                return at(yards+5)
    return None
