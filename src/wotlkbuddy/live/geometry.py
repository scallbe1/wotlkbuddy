"""Small planar helpers shared by the travel modules."""
from __future__ import annotations

from math import hypot, pi


def distance_xy(a, b) -> float:
    """Horizontal distance between two points with ``x`` and ``y``; height is ignored."""
    return hypot(a.x - b.x, a.y - b.y)


def wrap_angle(value: float) -> float:
    """Normalise an angle in radians to the range [-pi, pi)."""
    return (value + pi) % (2 * pi) - pi
