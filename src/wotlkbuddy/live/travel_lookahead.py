"""Small lookahead offsets within a verified waypoint's arrival envelope."""
from math import atan2, hypot, pi

from wotlkbuddy.game.types import Vec3


def corner_aim(path, index, position, tolerance):
    """Preview only gentle, near-level bends; never skip waypoint verification."""
    target = path[index]
    if not 0 < index < len(path)-1 or tolerance < 1.5:
        return target
    a, b, c = path[index-1:index+2]
    incoming = hypot(b.x-a.x, b.y-a.y)
    outgoing = hypot(c.x-b.x, c.y-b.y)
    remaining = hypot(b.x-position.x, b.y-position.y)
    if min(incoming, outgoing) < 3 or not tolerance < remaining < 6:
        return target
    if abs(b.z-a.z) > 2 or abs(c.z-b.z) > 2:
        return target
    bend = (atan2(c.y-b.y,c.x-b.x)-atan2(b.y-a.y,b.x-a.x)+pi)%(2*pi)-pi
    if abs(bend) > pi/7:
        return target
    # Aim a fraction of a yard down the outgoing leg. It stays inside
    # the original waypoint tolerance, so arrival and floor checks are
    # unchanged. No independent chord across an unverified sharp corner.
    # Leave a tiny margin for world-coordinate floating-point rounding.
    advance = min(.499, tolerance/3, outgoing/4, (6-remaining)*.25)
    return Vec3(b.x+(c.x-b.x)*advance/outgoing,
                b.y+(c.y-b.y)*advance/outgoing,
                b.z+(c.z-b.z)*advance/outgoing)
