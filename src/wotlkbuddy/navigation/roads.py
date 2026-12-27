"""Known safe roads between distant towns, used instead of the shortest line.

The navmesh answers with the shortest walkable line. From the Sepulcher or the
Undercity to Tarren Mill that line swims Lordamere Lake past the Vile Fin camp
and climbs through the Crushridge ogres (level 34): about a dozen runs of 'Journey
to Hillsbrad Foothills' ended there, the last one (20261223-172959) treading
water beside the island. Searching for a way round takes minutes and gives up.

roads/<map>-<name>.tsv holds x, y, z points of a road checked against the
realm's spawns, wander distances and patrol paths. A trip that starts and ends
near any part of it follows that part.
"""
from functools import lru_cache
from importlib import resources
from math import hypot

from wotlkbuddy.game.types import Vec3

JOIN_YARDS = 300.       # he, or the destination, may be this far off the road
WORTH_YARDS = 800.      # shorter stretches are not worth walking over to
ON_ROAD = 100.          # but this near a road he uses it for any stretch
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
    best = None
    for road in roads(map_id):
        on, off = (min(range(len(road)), key=lambda i: road[i].distance_to(p)) for p in (start, end))
        part = road[on:off+1] if on <= off else road[off:on+1][::-1]
        away, along = part[0].distance_to(start), yards(part)
        if (len(part) < 3 or away > JOIN_YARDS or part[-1].distance_to(end) > JOIN_YARDS
                or along > (DETOUR if far < WORTH_YARDS else LONG_DETOUR)*far or (away > ON_ROAD and along < WORTH_YARDS)):
            continue
        join, leave = joined(find, start, part[1]), joined(find, part[-1], end)
        if join and leave:
            way = [*join, *part[2:], *leave[1:]]
            if best is None or yards(way) < yards(best):
                best = way
    return best
