"""Can they see each other: the realm's own wall data, used to plan pulls.

The operator 20261222: "time attacks like I do and plan your encounters and get to
the dusty shelf on your own". In his Fenris Keep climb (demo
20261221-182902, 28 fights) 79 other enemies stood within reach of a fight
on a map. Four joined. The bot counted by distance alone, so indoors it
expected four to eight and refused ten of his last fourteen pulls. The keep's
walls and floors decide it: with them, 78 of the 79 come out right.

The data is the vmap export in datadb/geography, the same files the realm
uses for line of sight. It holds buildings and objects, not hills, so open
ground always reads as visible. Without the files, or with
WOTLKBUDDY_WALLS=0, nothing is ever called walled and the planner falls back
to distance and floor height.
"""
from functools import lru_cache
import os

from wotlkbuddy.game.types import Vec3

EYE_HEIGHTS = (2., 1., 3.)   # a crate at one height is not a wall
CAST_HEIGHT = 2.
MAX_YARDS = 80.


@lru_cache(maxsize=1)
def wall_atlas():
    from wotlkbuddy.navigation.realm_vmap import geography_atlas
    return None if os.environ.get('WOTLKBUDDY_WALLS') == '0' else geography_atlas()


_unreadable = set()


def _tiles(map_id, *points):
    from wotlkbuddy.navigation.realm_terrain import grid_coordinates
    return (map_id, *((grid_coordinates(p.x, p.y) or ())[:2] for p in points))


def _raised(p, height):
    return Vec3(p.x, p.y, p.z + height)


@lru_cache(maxsize=8192)
def _sight(map_id, ax, ay, az, bx, by, bz):
    a, b = Vec3(ax, ay, az), Vec3(bx, by, bz)
    tiles = _tiles(map_id, a, b)
    if tiles in _unreadable:
        return None
    for height in EYE_HEIGHTS:
        clear = wall_atlas().clear(map_id, _raised(a, height), _raised(b, height))
        if clear is None:
            _unreadable.add(tiles)   # do not read a bad or missing tile again
            return None
        if clear:
            return True
    return False


def sight(map_id, a, b):
    """True or False from the wall data; None when it does not say."""
    if type(map_id) is not int or wall_atlas() is None or not 0 < a.distance_to(b) <= MAX_YARDS:
        return None
    half = lambda v: round(v * 2) / 2
    return _sight(map_id, half(a.x), half(a.y), round(a.z, 1), half(b.x), half(b.y), round(b.z, 1))


@lru_cache(maxsize=8192)
def _shot(map_id, ax, ay, az, bx, by, bz):
    a, b = Vec3(ax, ay, az), Vec3(bx, by, bz)
    tiles = _tiles(map_id, a, b)
    if tiles in _unreadable:
        return None
    clear = wall_atlas().clear(map_id, _raised(a, CAST_HEIGHT), _raised(b, CAST_HEIGHT))
    if clear is None:
        _unreadable.add(tiles)
    return clear


def no_shot(map_id, a, b):
    """A spell from a at b would fail with 'Target not in line of sight'.

    Stricter than walled(), on purpose. walled() asks whether an enemy could
    possibly notice him, so one clear height out of three is enough. A cast
    needs the one line the realm checks, at about two yards. Live
    20261222-174555, the last landing before the Dusty Shelf: from the stairs
    only the line at three yards cleared the lip of the floor, so he picked
    that Raging Rot Hide again and again, four casts failed, and it came down
    on him with its neighbour. From two steps higher the shot is open.
    """
    if type(map_id) is not int or wall_atlas() is None or not 0 < a.distance_to(b) <= MAX_YARDS:
        return False
    fine = lambda v: round(v * 4) / 4
    return _shot(map_id, fine(a.x), fine(a.y), round(a.z, 1), fine(b.x), fine(b.y), round(b.z, 1)) is False


def walled(map_id, a, b):
    """A wall, floor or ceiling is known to stand between the two."""
    return sight(map_id, a, b) is False


ROOF_YARDS = 60.


@lru_cache(maxsize=8192)
def _roofed(map_id, x, y, z):
    p = Vec3(x, y, z)
    return wall_atlas().clear(map_id, _raised(p, CAST_HEIGHT), _raised(p, ROOF_YARDS)) is False


def roofed(map_id, p):
    """In a house or a mine: something is known to be overhead."""
    return type(map_id) is int and wall_atlas() is not None and _roofed(map_id, round(p.x), round(p.y), round(p.z))


def visible_gap(map_id, position, points, reach=float('inf')):
    """Distance to the nearest of `points` it could be seen from; infinity if none.

    Beyond `reach` nobody asks who sees whom: the distance alone comes back.
    """
    from wotlkbuddy.questing.isolation import floor_distance
    gaps = sorted((floor_distance(position, p), i) for i, p in enumerate(points))
    return next((gap for gap, i in gaps
                 if gap > reach or gap == float('inf') or not walled(map_id, position, points[i])), float('inf'))


def in_view(map_id, enemies, points, keep=None):
    """Enemies that could see, or be seen from, any part of this stretch."""
    near = [p for p in points if p.distance_to(points[0]) <= 40.]
    return tuple(e for e in enemies if e.guid == keep
                 or not all(walled(map_id, e.position, p) for p in near))


def shot_clear(map_id, a, b, mesh_check):
    """Line of fire: wall data on one level, the walkable-mesh ray otherwise.

    The mesh ray says whether he could walk straight there. A railing or a
    gap in the floor stops a walk but not a Fireball (demo 20261221-182902,
    174 s). Between levels a hill may be in the way, which wall data lacks.
    """
    if no_shot(map_id, a, b):
        return False
    seen = sight(map_id, a, b)
    if seen and abs(a.z - b.z) <= 6.:
        return True
    return mesh_check is None or mesh_check(a, b)
