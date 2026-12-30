"""Long trips over safe ground: a search over short navmesh steps.

A single navmesh query takes the shortest walkable line, whatever stands on
it. Live 20261213-051047: from the Undercity to Tarren Mill that line crossed
Lordamere Lake past a five-strong Vile Fin camp and then the Crushridge ogres
of Alterac (gold elites); he died at the lake.

This search walks a grid of points snapped to the navmesh (STEP yards apart)
and joins neighbours with short navmesh paths. A step is refused when it
passes inside a hostile gold elite's aggro range (plus his wander and the
path-following drift) or into a camp he could not survive (crowd_model);
other fights cost their time. The cheapest chain of steps wins (A* on time).
"""
from __future__ import annotations

from heapq import heappop, heappush
from math import hypot
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.proxy import ahead, near_way

STEP = 40.0                 # yards between grid points: short, cheap navmesh queries
RUN_YARDS = 7.0
NEIGHBOURS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
PLAN_SHARE = 0.2            # planning should cost a small part of just walking the trip
MIN_PLAN_SECONDS = 10.
MAX_PLAN_SECONDS = 15.       # 153 runs: the 11 searches that found a way took under 14; 171 ran out, 66 minutes standing
INCOMPLETE = 'plan budget ended before the search covered the ground'


def plan_budget(yards):
    """Seconds worth standing still to plan a chain of safe steps this long.

    Every grid edge costs a navmesh call, so an unbounded search is time that
    was never walked. Live 20261214-221757 spent 300 seconds and 56,277 navmesh
    replies looking for a safe chain toward a camp 302 yards away -- about five
    times the cost of simply walking there -- and found nothing. Live
    20261213-165915 ran the same search for ten minutes on end.
    """
    return min(MAX_PLAN_SECONDS, max(MIN_PLAN_SECONDS, PLAN_SHARE * yards / RUN_YARDS))


# The grid is laid out from where he stands, so a gap between two camps can fall
# between its points. Beside Fenris Keep (live 20261222-174555) a 600-yard way
# round was found from four of six spots and 'no safe chain' from the other two,
# ten yards away. These are tried in turn before the ground is called closed.
SHIFTS = ((0., 0.), (STEP/2, STEP/2), (STEP/2, 0.), (0., STEP/2))
QUICK_LOOK = 1000           # grid points for each when a short trip needs a way round


def refused_tally(refused):
    """The blockers, most frequent first: what actually stopped the search.

    The old line said only how many points were searched, which left the two
    opposite causes -- a camp too big for him, or mesh that will not join near
    the destination -- indistinguishable in the log.
    """
    return '; '.join(f'{name} {count}' for name, count in
                     sorted(refused.items(), key=lambda item: -item[1])[:4]) or 'nothing'


def flat(a, b):
    return hypot(a.x-b.x, a.y-b.y)


class Grid:
    def __init__(self, nav, map_id, origin, destination, shift=(0., 0.)):
        self.shift = shift
        self.nav, self.map_id, self.origin, self.destination = nav, map_id, origin, destination
        self.points, self.edges = {}, {}

    def point(self, cell, near_z):
        """The navmesh point for a grid cell, snapped near the height he came from."""
        if cell in self.points:
            return self.points[cell]
        want_x = self.origin.x+self.shift[0]+cell[0]*STEP
        want_y = self.origin.y+self.shift[1]+cell[1]*STEP
        found = None
        snap = getattr(self.nav, 'nearest_point', None)
        if callable(snap):
            for dz in (0.0, 8.0, -8.0, 16.0, -16.0):
                try:
                    p = snap(self.map_id, Vec3(want_x, want_y, near_z+dz))
                except (OSError, RuntimeError, ValueError, TimeoutError):
                    p = None
                if p is not None and hypot(p.x-want_x, p.y-want_y) <= STEP/2:
                    found = p
                    break
        self.points[cell] = found
        return found

    def look_round(self, cell, here):
        """The ground of all eight neighbours in one question to the mesh, and the steps there in another."""
        around = [(cell[0]+dx, cell[1]+dy) for dx, dy in NEIGHBOURS]
        ahead(self.nav, self.map_id, [Vec3(self.origin.x+self.shift[0]+x*STEP, self.origin.y+self.shift[1]+y*STEP, here.z)
                                      for x, y in around if (x, y) not in self.points])
        ahead(self.nav, self.map_id, ways=[(here, p) for c in around if (p := self.point(c, here.z)) is not None
                                           and (here, p) not in self.edges])

    def step(self, a, b):
        """A short navmesh path a -> b, or None when the mesh does not join them nearby."""
        key = (a, b)
        if key not in self.edges:
            try:
                path = list(near_way(self.nav)(self.map_id, a, b) or ())
            except (OSError, RuntimeError, ValueError, TimeoutError):
                path = []
            walked = sum(p.distance_to(q) for p, q in zip(path, path[1:]))
            ok = (len(path) >= 2 and flat(path[0], a) <= 6 and flat(path[-1], b) <= 6
                  and walked <= 2.5*max(flat(a, b), 1.0))
            self.edges[key] = (tuple(path), walked) if ok else None
        return self.edges[key]


def long_route(nav, map_id, origin, destination, *, refuse, cost, max_expansions=6000,
               budget=None, now=None, log=lambda _: None, shift=(0., 0.)):
    """The quickest chain of safe navmesh steps, None, or INCOMPLETE.

    refuse(path) -> reason string when a step may not be walked; cost(path) ->
    extra seconds (fights) for walking it. INCOMPLETE means the plan budget ran
    out before the ground was covered: that is not evidence the destination is
    unsafe, and a caller must not remember it as though it were.
    """
    span = flat(origin, destination)
    limit = plan_budget(span) if budget is None else budget
    clock = now or monotonic        # read late, so a caller can steer the clock
    started = last_report = clock()
    log(f'Long route: searching safe ground toward ({destination.x:.0f}, '
        f'{destination.y:.0f}, {destination.z:.0f}), {span:.0f} yards away')
    grid = Grid(nav, map_id, origin, destination, shift)
    start = (0, 0)
    grid.points[start] = origin
    queue = [(span/RUN_YARDS, 0.0, start)]
    best, came = {start: 0.0}, {}
    refused, expansions = {}, 0

    def blocked(reason):
        refused[reason] = refused.get(reason, 0) + 1

    while queue and expansions < max_expansions:
        elapsed = clock() - started
        if elapsed >= limit:
            log(f'Long route: stopped after {elapsed:.0f}s, the plan budget for a '
                f'{span:.0f} yard trip; {expansions} grid points searched, steps refused: '
                f'{refused_tally(refused)}')
            return INCOMPLETE
        _, seconds, cell = heappop(queue)
        if seconds > best.get(cell, float('inf')):
            continue
        expansions += 1
        here = grid.points[cell]
        stamp = clock()
        if stamp - last_report >= 5:
            log(f'Long route: {stamp-started:.0f}s elapsed, {expansions}/{max_expansions} '
                f'grid points checked, {len(queue)} queued, current candidate '
                f'{flat(here, destination):.0f} yards from goal')
            last_report = stamp
        if flat(here, destination) <= STEP*1.5:
            last = grid.step(here, destination)
            reason = None if last is None else refuse(last[0])
            if last and not reason:
                total = seconds+last[1]/RUN_YARDS+cost(last[0])
                legs = [last[0]]
                while cell in came:
                    cell, leg = came[cell]
                    legs.append(leg)
                out = []
                for leg in reversed(legs):
                    out.extend(leg if not out else leg[1:])
                log(f'Long route: {len(out)} waypoints, about {total:.0f} seconds, '
                    f'{expansions} grid points searched')
                return tuple(out), total
            blocked(reason or 'no navmesh join')
        grid.look_round(cell, here)
        for dx, dy in NEIGHBOURS:
            nxt = (cell[0]+dx, cell[1]+dy)
            there = grid.point(nxt, here.z)
            if there is None:
                blocked('no navmesh ground here')
                continue
            edge = grid.step(here, there)
            if edge is None:
                blocked('no navmesh join')
                continue
            reason = refuse(edge[0])
            if reason:
                blocked(reason)
                continue
            extra = cost(edge[0])
            if extra == float('inf'):
                blocked('crowd cost')
                continue
            total = seconds+edge[1]/RUN_YARDS+extra
            if total < best.get(nxt, float('inf')):
                best[nxt] = total
                came[nxt] = (cell, edge[0])
                heappush(queue, (total+flat(there, destination)/RUN_YARDS, total, nxt))
    log(f'Long route: no safe chain of steps found ({expansions} grid points searched in '
        f'{clock()-started:.0f}s, steps refused: {refused_tally(refused)})')
    return None
