"""Known safe roads between distant towns, used instead of the shortest line.

The navmesh answers with the shortest walkable line. From the Sepulcher or the
Undercity to Tarren Mill that line swims Lordamere Lake past the Vile Fin camp
and climbs through the Crushridge ogres (level 34): about a dozen runs of 'Journey
to Hillsbrad Foothills' ended there, the last one (20261223-172959) treading
water beside the island. Searching for a way round takes minutes and gives up.

roads/<map>-<name>.tsv holds x, y, z points of a road checked against the
realm's spawns, wander distances and patrol paths. Any long trip between places
near its two ends, or from somewhere along it, follows it.
"""
from functools import lru_cache
from importlib import resources
from math import hypot

from wotlkbuddy.game.types import Vec3

JOIN_YARDS = 150.       # he, or the destination, may be this far off the road
WORTH_YARDS = 800.      # shorter trips take the ordinary way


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
    """start -> road -> end when a road serves this trip, else None."""
    for road in roads(map_id):
        for points in (road, tuple(reversed(road))):
            if points[-1].distance_to(end) > JOIN_YARDS:
                continue
            at = min(range(len(points)), key=lambda i: points[i].distance_to(start))
            if points[at].distance_to(start) > JOIN_YARDS or yards(points[at:]) < WORTH_YARDS:
                continue
            on = joined(find, start, points[at+1])
            off = joined(find, points[-1], end)
            if on and off:
                return [*on, *points[at+2:], *off[1:]]
    return None
