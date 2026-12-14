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

STEP = 40.0                 # yards between grid points: short, cheap navmesh queries
RUN_YARDS = 7.0
NEIGHBOURS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))


def flat(a, b):
    return hypot(a.x-b.x, a.y-b.y)


class Grid:
    def __init__(self, nav, map_id, origin, destination):
        self.nav, self.map_id, self.origin, self.destination = nav, map_id, origin, destination
        self.points, self.edges = {}, {}

    def point(self, cell, near_z):
        """The navmesh point for a grid cell, snapped near the height he came from."""
        if cell in self.points:
            return self.points[cell]
        want_x, want_y = self.origin.x+cell[0]*STEP, self.origin.y+cell[1]*STEP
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

    def step(self, a, b):
        """A short navmesh path a -> b, or None when the mesh does not join them nearby."""
        key = (a, b)
        if key not in self.edges:
            try:
                path = list(self.nav.find_path(self.map_id, a, b) or ())
            except (OSError, RuntimeError, ValueError, TimeoutError):
                path = []
            walked = sum(p.distance_to(q) for p, q in zip(path, path[1:]))
            ok = (len(path) >= 2 and flat(path[0], a) <= 6 and flat(path[-1], b) <= 6
                  and walked <= 2.5*max(flat(a, b), 1.0))
            self.edges[key] = (tuple(path), walked) if ok else None
        return self.edges[key]


def long_route(nav, map_id, origin, destination, *, refuse, cost, max_expansions=6000, log=lambda _: None):
    """The quickest chain of safe navmesh steps, or None.

    refuse(path) -> reason string when a step may not be walked; cost(path) ->
    extra seconds (fights) for walking it.
    """
    started = last_report = monotonic()
    log(f'Long route: searching for a safe approach to ({destination.x:.0f}, '
        f'{destination.y:.0f}, {destination.z:.0f}), {flat(origin, destination):.0f} yards away')
    grid = Grid(nav, map_id, origin, destination)
    start = (0, 0)
    grid.points[start] = origin
    queue = [(flat(origin, destination)/RUN_YARDS, 0.0, start)]
    best, came = {start: 0.0}, {}
    expansions = 0
    while queue and expansions < max_expansions:
        _, seconds, cell = heappop(queue)
        if seconds > best.get(cell, float('inf')):
            continue
        expansions += 1
        here = grid.points[cell]
        stamp = monotonic()
        if stamp - last_report >= 5:
            log(f'Long route: {stamp-started:.0f}s elapsed, {expansions}/{max_expansions} '
                f'grid points checked, {len(queue)} queued, current candidate '
                f'{flat(here, destination):.0f} yards from goal')
            last_report = stamp
        if flat(here, destination) <= STEP*1.5:
            last = grid.step(here, destination)
            if last and not refuse(last[0]):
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
        for dx, dy in NEIGHBOURS:
            nxt = (cell[0]+dx, cell[1]+dy)
            there = grid.point(nxt, here.z)
            if there is None:
                continue
            edge = grid.step(here, there)
            if edge is None or refuse(edge[0]):
                continue
            extra = cost(edge[0])
            if extra == float('inf'):
                continue
            total = seconds+edge[1]/RUN_YARDS+extra
            if total < best.get(nxt, float('inf')):
                best[nxt] = total
                came[nxt] = (cell, edge[0])
                heappush(queue, (total+flat(there, destination)/RUN_YARDS, total, nxt))
    log(f'Long route: no safe chain of steps found ({expansions} grid points searched)')
    return None
