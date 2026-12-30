"""Step off a scrap of navmesh that leads nowhere.

The map files hold small pieces of ground, a bank or the foot of a tree, with
no link to the ground around them. Once he slides onto one, every search
starts on it and ends on it: 'does not reach the destination'. Live
20261227-061327 he stood ten minutes on one near the Outrunners and half an hour
on another beside the road west, each time three yards from good ground. The
real ground heights say where he can simply walk across.
"""
from math import cos, hypot, pi, sin
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.seams import arrives

SCRAP = 40.             # a piece of mesh this small all round him leads nowhere
FAR_GOAL = 60.          # cut off from a goal further than this he leaves a larger piece too
CUT_OFF = 80.           # ...where the way there ends this near him
AWAY = 100.             # where to look whether it leads anywhere
RINGS = (3, 5, 8, 11, 14, 18, 22, 27, 33, 40)
INDOORS = 8             # with no ground heights to go by, only this near
CLIMB = 1.              # the game stops him at 50 degrees; this is 45
DROP = 10.              # a fall this deep does not hurt
SAME_SPOT = 2.
LOOK_AGAIN = 60.         # after finding no way off here, or none needed
ANOTHER_AFTER = 20.     # still here so long after being shown a way off: that way is blocked


def beside(a, b):
    return hypot(a.x-b.x, a.y-b.y)


def walkable(height, a, b):
    """True when the ground from a to b is nowhere too steep to climb, nor a harmful fall."""
    n = max(1, int(beside(a, b)+.5))
    heights = [height(a.x+(b.x-a.x)*i/n, a.y+(b.y-a.y)*i/n) for i in range(n+1)]
    step = beside(a, b)/n
    if None in heights:
        return False
    fall = 0.
    for p, q in zip(heights, heights[1:]):
        fall = fall+p-q if p-q > CLIMB*step else 0.
        if q-p > CLIMB*step or fall > DROP:
            return False
    return True


_standing = None        # (map, place) of the last verified reading of where he is


def stands_at(map_id, place):
    global _standing
    _standing = (map_id, place)


def stands(map_id, place):
    """True when this is where he himself is: only he needs a way off, not a planner's trial point."""
    return _standing is not None and _standing[0] == map_id and _standing[1].distance_to(place) <= SAME_SPOT


class Ledges:
    def __init__(self, now=monotonic):
        self.now, self.scraps, self.shown, self.settled = now, [], [], []

    def settle(self, place):
        """No search from here for a while: a long way starts here, or none was found off it.

        Live 20261227-172153: the direct way was there, and nine trial points of
        the route planner that no path reaches each cost six seconds of this.
        """
        self.settled = [*self.settled[-30:], (place, self.now())]

    def off(self, find, nearest, height, start, goal, path):
        """`path`, or when he stands on a scrap: over good ground to the mesh beside it, and on from there."""
        if beside(start, goal) <= 5 or any(beside(p, start) > CUT_OFF for p in path or ()):
            return path
        if any(at.distance_to(start) <= SAME_SPOT and self.now()-when < LOOK_AGAIN for at, when in self.settled):
            return path
        ground = height(start.x, start.y)
        if ground is None or abs(ground-start.z) > 2.5:
            ground = None       # a building, a cave or a bridge: the heights are of something else
        far = [Vec3(x, y, start.z if ground is None or (h := height(x, y)) is None else h)
               for x, y in ((start.x+AWAY*cos(k*pi/4), start.y+AWAY*sin(k*pi/4)) for k in range(8))]

        def leads_away(point, targets, reach=SCRAP):
            return any(beside(p, start) > reach for t in targets for p in find(point, t) or ())
        known = next((s for s in self.scraps if s[0].distance_to(start) <= SAME_SPOT), None)
        if known is None:
            known = (start, not leads_away(start, far))
            self.scraps = [*self.scraps[-30:], known]
        if not known[1] and beside(start, goal) <= FAR_GOAL:
            return path         # good ground; no jumping off it for something close by
        blocked = [q for at, q, when in self.shown
                   if at.distance_to(start) <= SAME_SPOT and self.now()-when > ANOTHER_AFTER]
        shown = [q for at, q, _ in self.shown if at.distance_to(start) <= SAME_SPOT and q not in blocked]
        for q in [*shown, *self.beside_him(nearest, height, start, ground)]:
            if any(beside(q, b) <= SAME_SPOT for b in blocked):
                continue
            onward = find(q, goal)
            if arrives(onward, goal) or (leads_away(q, far) if known[1] else leads_away(q, (goal,), CUT_OFF)):
                if q not in shown:
                    self.shown = [*self.shown[-30:], (start, q, self.now())]
                return [start, q, *(onward or ())]
        self.settle(start)
        return path

    @staticmethod
    def beside_him(nearest, height, start, ground):
        ask = getattr(nearest, 'ahead', None)
        for r in RINGS if ground is not None else [r for r in RINGS if r <= INDOORS]:
            if callable(ask):
                ring = [(start.x+r*cos(k*pi/8), start.y+r*sin(k*pi/8)) for k in range(16)]
                ask([Vec3(x, y, z) for x, y in ring if (z := start.z if ground is None else height(x, y)) is not None])
            for k in range(16):
                x, y = start.x+r*cos(k*pi/8), start.y+r*sin(k*pi/8)
                z = start.z if ground is None else height(x, y)
                q = None if z is None else nearest(Vec3(x, y, z))
                if (q is None or hypot(q.x-x, q.y-y) > 1.5 or abs(q.z-z) > (2.5 if ground is not None else .8*r)
                        or ground is not None and not walkable(height, start, q)):
                    continue
                yield q
