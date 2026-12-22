"""Where a gold elite is, and how far away it notices a player, from realm data.

elite_patrols.tsv (tools/extract_elite_patrols.py) holds every gold-elite
patrol with its waypoints, pauses and speeds, and every gold elite that stands
or wanders. AzerothCore walks a waypoint path point to point at the creature's
walk speed (run speed for move_type 1), waits each point's delay, and loops
from the last point back to the first; position_at follows the same rules.

Aggro range follows AzerothCore's Creature::GetAggroRange: the template's
detection range (20 yards by default) shrinks by one yard for each level the
player is above the creature and grows by one for each level below, never
under 5 or over 45 yards.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from functools import cached_property, lru_cache
from importlib import resources
from math import hypot

from wotlkbuddy.game.types import Vec3

MIN_AGGRO, MAX_AGGRO = 5.0, 45.0
MARGIN = 6.0                # yards kept beyond the aggro range
MATCH_YARDS = 6.0           # a sighting this close to the path fixes its phase
SIGHT_YARDS = 51.0          # the largest aggro range plus margin
PHASE_STEP = 0.5            # seconds
MAX_WANDER = 60.0           # yards; the largest real wander distance in the data


def aggro_radius(detection, mob_level, player_level):
    return max(MIN_AGGRO, min(MAX_AGGRO, (detection or 20.0)-(player_level-mob_level)))


@dataclass(frozen=True)
class Patrol:
    guid: int
    entry: int
    map_id: int
    name: str
    level: int
    detection: float
    points: tuple            # (Vec3, delay seconds, speed yards/second to the next point)
    times: tuple             # arrival time at each point within the loop
    period: float
    faction: int = 0

    def radius(self, player_level):
        return aggro_radius(self.detection, self.level, player_level)+MARGIN

    @cached_property
    def centre(self):
        xs = [p.x for p, _, _ in self.points]
        ys = [p.y for p, _, _ in self.points]
        return Vec3(sum(xs)/len(xs), sum(ys)/len(ys), self.points[0][0].z)

    @cached_property
    def extent(self):
        c = self.centre
        return max(hypot(p.x-c.x, p.y-c.y) for p, _, _ in self.points)

    def position_at(self, seconds):
        t = seconds % self.period
        i = bisect_right(self.times, t)-1
        here, delay, speed = self.points[i]
        waited = t-self.times[i]
        if waited <= delay:
            return here
        there = self.points[(i+1) % len(self.points)][0]
        length = here.distance_to(there)
        f = min(1.0, (waited-delay)*speed/length) if length > 0 else 1.0
        return Vec3(here.x+(there.x-here.x)*f, here.y+(there.y-here.y)*f, here.z+(there.z-here.z)*f)

    def phases_near(self, point):
        """Loop times at which the patrol stands within MATCH_YARDS of a point."""
        steps = int(self.period/PHASE_STEP)+1
        return tuple(k*PHASE_STEP for k in range(steps)
                     if hypot(*_xy(self.position_at(k*PHASE_STEP), point)) <= MATCH_YARDS)

    def clearance(self, point):
        """Closest the loop ever comes to a point (any time)."""
        pts = [p for p, _, _ in self.points]
        return min(_segment_gap(point, a, b) for a, b in zip(pts, pts[1:]+pts[:1]))


@dataclass(frozen=True)
class Standing:
    guid: int
    entry: int
    map_id: int
    name: str
    level: int
    detection: float
    position: Vec3
    wander: float
    faction: int = 0

    def radius(self, player_level):
        # One realm row wanders 259,200 yards; anything past MAX_WANDER roams the zone.
        return aggro_radius(self.detection, self.level, player_level)+min(self.wander, MAX_WANDER)+MARGIN

    def clearance(self, point):
        gap = hypot(*_xy(self.position, point))
        if self.wander == 0 and gap <= SIGHT_YARDS:
            # One that stands still behind a wall does not notice him at all.
            from wotlkbuddy.questing.sight import walled
            if walled(self.map_id, self.position, point):
                return float('inf')
        return gap


def _xy(a, b):
    return a.x-b.x, a.y-b.y


def _segment_gap(p, a, b):
    dx, dy = b.x-a.x, b.y-a.y
    length = dx*dx+dy*dy
    f = 0.0 if length == 0 else max(0.0, min(1.0, ((p.x-a.x)*dx+(p.y-a.y)*dy)/length))
    return hypot(p.x-(a.x+dx*f), p.y-(a.y+dy*f))


def build_patrol(header, waypoints):
    guid, entry, map_id, name, _, level, detection, walk, run, faction = header
    points, times, t = [], [], 0.0
    rows = sorted(waypoints)
    for index, (_, x, y, z, delay, move) in enumerate(rows):
        here = Vec3(x, y, z)
        nxt = rows[(index+1) % len(rows)]
        speed = run if move == 1 else walk
        points.append((here, delay/1000.0, speed))
        times.append(t)
        t += delay/1000.0+here.distance_to(Vec3(*nxt[1:4]))/max(speed, .1)
    return Patrol(guid, entry, map_id, name, level, detection, tuple(points), tuple(times),
                  max(t, 1.0), faction)


@lru_cache(maxsize=1)
def load_threats():
    """{map_id: (Patrol | Standing, ...)} for every gold elite in the data."""
    text = resources.files('wotlkbuddy.navigation').joinpath('elite_patrols.tsv').read_text('utf-8')
    headers, points, found = {}, {}, {}
    for line in text.splitlines():
        if not line or line[0] == '#':
            continue
        c = line.split('\t')
        if c[0] == 'P':
            headers[int(c[1])] = (int(c[1]), int(c[2]), int(c[3]), c[4], int(c[5]), int(c[6]),
                                  float(c[7]), float(c[8]), float(c[9]),
                                  int(c[10]) if len(c) > 10 else 0)
        elif c[0] == 'W':
            points.setdefault(int(c[1]), []).append(
                (int(c[2]), float(c[3]), float(c[4]), float(c[5]), int(c[6]), int(c[7])))
        elif c[0] == 'S':
            threat = Standing(int(c[1]), int(c[2]), int(c[3]), c[4], int(c[6]), float(c[7]),
                              Vec3(float(c[8]), float(c[9]), float(c[10])), float(c[11]),
                              int(c[12]) if len(c) > 12 else 0)
            found.setdefault(threat.map_id, []).append(threat)
    for guid, header in headers.items():
        if len(points.get(guid, ())) >= 2:
            patrol = build_patrol(header, points[guid])
            found.setdefault(patrol.map_id, []).append(patrol)
    return {m: tuple(v) for m, v in found.items()}


THREAT_CELL = 128.0


@lru_cache(maxsize=8)
def threat_index(map_id):
    """{(cx, cy): [threat, ...]} covering each threat's anchor and spread."""
    from math import floor
    grid = {}
    for threat in load_threats().get(map_id, ()):
        anchor, spread = ((threat.centre, threat.extent) if isinstance(threat, Patrol)
                          else (threat.position, 0.0))
        for cx in range(floor((anchor.x-spread)/THREAT_CELL), floor((anchor.x+spread)/THREAT_CELL)+1):
            for cy in range(floor((anchor.y-spread)/THREAT_CELL), floor((anchor.y+spread)/THREAT_CELL)+1):
                grid.setdefault((cx, cy), []).append(threat)
    return grid


def threats_near(map_id, points, reach):
    """Gold elites that come within `reach` yards of any of the points."""
    return [t for t, gap in closest_threats(map_id, points, reach) if gap <= reach]


def closest_threats(map_id, points, reach):
    """[(threat, closest the points come to it)] for elites whose cells lie within reach."""
    from math import floor
    grid = threat_index(map_id)
    closest, order = {}, []
    span = int(reach//THREAT_CELL)+1
    for p in points:
        cx, cy = floor(p.x/THREAT_CELL), floor(p.y/THREAT_CELL)
        for gx in range(cx-span, cx+span+1):
            for gy in range(cy-span, cy+span+1):
                for threat in grid.get((gx, gy), ()):
                    key = id(threat)
                    if key not in closest:
                        order.append(threat)
                        closest[key] = float('inf')
                    if isinstance(threat, Patrol):
                        c = threat.centre
                        bound = hypot(p.x-c.x, p.y-c.y)-threat.extent   # nearer than this is impossible
                        if bound > reach or bound >= closest[key]:
                            continue
                    gap = threat.clearance(p)
                    if gap < closest[key]:
                        closest[key] = gap
    return [(t, closest[id(t)]) for t in order]


def entry_from_guid(guid):
    """Creature entry from a 3.3.5 unit GUID string (0xF130 EEEEEE LLLLLL)."""
    try:
        value = int(str(guid), 16)
    except (TypeError, ValueError):
        return None
    return (value >> 24) & 0xFFFFFF if value >> 52 == 0xF13 else None
