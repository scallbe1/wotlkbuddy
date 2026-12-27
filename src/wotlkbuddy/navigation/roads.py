"""Known safe roads between distant towns, used instead of the shortest line.

The navmesh answers with the shortest walkable line. From the Sepulcher or the
Undercity to Tarren Mill that line swims Lordamere Lake past the Vile Fin camp
and climbs through the Crushridge ogres (level 34): about a dozen runs of 'Journey
to Hillsbrad Foothills' ended there, the last one (20261223-172959) treading
water beside the island. Searching for a way round takes minutes and gives up.

roads/<map>-<name>.tsv holds x, y, z points of a road checked against the
realm's spawns, wander distances and patrol paths. A trip that starts and ends
near any part of it follows that part, over several roads where they meet.
"""
from functools import lru_cache
from heapq import heappop, heappush
from importlib import resources
from math import hypot

from wotlkbuddy.game.types import Vec3

JOIN_YARDS = 300.       # he, or the destination, may be this far off the road
WORTH_YARDS = 800.      # shorter stretches are not worth walking over to
ON_ROAD = 100.          # but this near a road he uses it for any stretch
MEET = 3.               # two roads whose points lie this close are one crossing
BESIDE = 20.            # yards from the nearest road point that still count as on it
SHORT_TRIP = 100.       # steps this short are left to the navmesh
DETOUR = 2.             # and a road this many times the straight distance is no help...
LONG_DETOUR = 3.5       # ...on a long trip, where the straight way may be the deadly one


@lru_cache(maxsize=8)
def roads(map_id):
    out = []
    folder = resources.files('wotlkbuddy.navigation').joinpath('roads')
    for source in sorted(folder.iterdir(), key=lambda p: p.name):
        if source.name.startswith(f'{map_id}-') and source.name.endswith('.tsv'):
            out.append(tuple(Vec3(*map(float, line.split('\t')))
                             for line in source.read_text('utf-8').splitlines()
                             if line and line[0] != '#'))
    return tuple(out)


@lru_cache(maxsize=8)
def _road_cells(map_id):
    cells = {}
    for road in roads(map_id):
        for p in road:
            cells.setdefault((int(p.x//BESIDE), int(p.y//BESIDE)), []).append(p)
    return cells


def by_road(map_id, p, within=BESIDE):
    """True when a known road runs this near the point."""
    cells, cx, cy = _road_cells(map_id), int(p.x//BESIDE), int(p.y//BESIDE)
    span = range(-int(within//BESIDE)-1, int(within//BESIDE)+2)
    return any(hypot(p.x-q.x, p.y-q.y) <= within for i in span for j in span
               for q in cells.get((cx+i, cy+j), ()))


def mostly_road(map_id, path):
    """True when most of the way is along a known road."""
    legs = [(a.distance_to(b), by_road(map_id, a) and by_road(map_id, b)) for a, b in zip(path, path[1:])]
    return sum(d for d, on in legs if on) > .7*sum(d for d, _ in legs)


def yards(path):
    return sum(a.distance_to(b) for a, b in zip(path, path[1:]))


@lru_cache(maxsize=8)
def _network(map_id):
    """{(road, point): [(yards, (road, point))]}: every road, joined where two of them meet."""
    links, places = {}, []
    for i, road in enumerate(roads(map_id)):
        for k, p in enumerate(road):
            node = links.setdefault((i, k), [])
            if k:
                d = p.distance_to(road[k-1])
                node.append((d, (i, k-1)))
                links[i, k-1].append((d, (i, k)))
            places.append(((i, k), p))
    for a, p in places:
        for b, q in places:
            if a[0] != b[0] and abs(p.x-q.x) <= MEET and p.distance_to(q) <= MEET:
                links[a].append((p.distance_to(q), b))
    return links


@lru_cache(maxsize=32)
def _spread(map_id, on):
    """The shortest way by road from one road point to every other: {point: the one before it}."""
    links, best, before, queue = _network(map_id), {on: 0.}, {}, [(0., on)]
    while queue:
        so_far, here = heappop(queue)
        if so_far > best[here]:
            continue
        for d, there in links[here]:
            if so_far+d < best.get(there, float('inf')):
                best[there], before[there] = so_far+d, here
                heappush(queue, (so_far+d, there))
    return before


def stretch(map_id, on, off):
    """The road points from one to the other, over as many roads as it takes; None when they do not meet."""
    before, way = _spread(map_id, on), [off]
    while way[-1] != on:
        if way[-1] not in before:
            return None
        way.append(before[way[-1]])
    all_roads, points = roads(map_id), []
    for i, k in reversed(way):
        if not points or points[-1].distance_to(all_roads[i][k]) > .1:
            points.append(all_roads[i][k])
    return points


def joined(find, a, b):
    """The navmesh way between two nearby points, or None."""
    path = list(find(a, b) or ())
    if (not path or hypot(path[-1].x-b.x, path[-1].y-b.y) > 3 or abs(path[-1].z-b.z) > 8
            or yards(path) > 2.5*a.distance_to(b)+20):
        return None
    return path


def along_road(map_id, start, end, find):
    """start -> road -> end when a road serves this trip, else None.

    The operator: roads are quick and safe, always use one when there is one.
    He gets on at the point nearest him and off at the point nearest where he
    is going, either way along it. Live 20261223-182326: with 800 yards of road
    left he was sent off it, straight through the Hillsbrad lions, and died.
    """
    far = start.distance_to(end)
    if far <= SHORT_TRIP:
        return None
    best, all_roads = None, roads(map_id)
    ways_on, ways_off = ([(i, k) for i, road in enumerate(all_roads)
                          if road[k := min(range(len(road)), key=lambda j: road[j].distance_to(p))].distance_to(p)
                          <= JOIN_YARDS] for p in (start, end))
    for on in ways_on:
        for off in ways_off:
            part = stretch(map_id, on, off)
            if part is None or len(part) < 3:
                continue
            away, along = part[0].distance_to(start), yards(part)
            if (along > (DETOUR if far < WORTH_YARDS else LONG_DETOUR)*far
                    or (away > ON_ROAD and along < WORTH_YARDS)):
                continue
            join, leave = joined(find, start, part[1]), joined(find, part[-1], end)
            if join and leave:
                way = [*join, *part[2:], *leave[1:]]
                if best is None or yards(way) < yards(best):
                    best = way
    return best
