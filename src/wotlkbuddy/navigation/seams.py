"""Join two parts of the navmesh that touch but are not linked.

The map files the bot walks by are cut into small tiles, and here and there a
ramp or a doorway is left without a link: in Orgrimmar everything in the mage
tower above the ground floor; in Thousand Needles a whole rope bridge. A search from below then ends under the platform,
and the portal trainer upstairs 'cannot be reached' (live 20261227-050609). The
breaks are data (seams.tsv), used only when the mesh alone does not get there.
"""
from functools import lru_cache
from importlib import resources
from math import hypot
from typing import NamedTuple

from wotlkbuddy.game.types import Vec3

SHORT = 1.5         # a way ending this far beside its goal, or...
OTHER_FLOOR = 2.5   # ...this far above or below it, did not get there


class Seam(NamedTuple):
    map_id: int
    reach: float
    points: tuple


@lru_cache(maxsize=1)
def seams():
    text = resources.files('wotlkbuddy.navigation').joinpath('seams.tsv').read_text('utf-8')
    rows = [line.split('\t') for line in text.splitlines() if line and not line.startswith('#')]
    return tuple(Seam(int(r[0]), float(r[1]), tuple(Vec3(*map(float, p.split())) for p in r[2:-1])) for r in rows)


def arrives(path, goal):
    return bool(path) and (hypot(path[-1].x-goal.x, path[-1].y-goal.y) <= SHORT
                           and abs(path[-1].z-goal.z) <= OTHER_FLOOR)


def mended(find, map_id, start, goal, over=()):
    """The mesh's way from start to goal; over known breaks when it does not get there without. over: crossed already."""
    path = find(start, goal)
    if arrives(path, goal):
        return path
    for seam in seams():
        if seam in over:
            continue
        inner = seam.points[-1]
        if seam.map_id != map_id or min(inner.distance_to(start), inner.distance_to(goal)) > seam.reach:
            continue
        for link in (seam.points, seam.points[::-1]):
            before = find(start, link[0])
            if not arrives(before, link[0]):
                continue
            after = mended(find, map_id, link[-1], goal, (*over, seam))
            if arrives(after, goal):
                return [*before, *link[1:-1], *after]
    return path
