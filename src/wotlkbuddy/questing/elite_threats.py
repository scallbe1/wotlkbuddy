"""One answer to "is this place or path safe from gold elites?" for every check.

Every patrol check, detour search, evacuation and camp filter asks here; no
check keeps its own fixed buffer. A zone is a point with the radius at which
that elite notices this character (AzerothCore aggro range for his level,
plus the planner's margin):

* every hostile gold elite in the realm data (navigation/elite_patrols.tsv):
  a patrol as points along its whole loop, a standing or wandering elite at
  its spawn with its wander distance added;
* every elite seen live in the last few minutes (driver.elite_patrol_memory),
  at the place it was seen.

Timing (where a seen patrol will be when he passes) is the route planner's
job; while a planned route is walked, the gates check the live elite only.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import hypot

from wotlkbuddy.game.types import Vec3

LOOP_STEP = 8.0             # yards between zone points along a patrol loop
PASSING_SECONDS = 20.       # as planned_route.FRESH_SECONDS: an ordinary creature is where he saw it
UNKNOWN_LEVEL_GAP = 2       # an unnamed live sighting: assume an elite 2 levels up


@dataclass(frozen=True, slots=True)
class Zone(Vec3):
    """A point an elite can stand on, and how close is too close to it."""
    radius: float = 0.0
    name: str = ''
    stationary_map: int | None = None


def radius_of(point, fallback_level):
    """A zone's radius; a bare point (old memory, tests) gets an unknown elite's."""
    radius = getattr(point, 'radius', 0.0)
    if radius:
        return radius
    from wotlkbuddy.navigation.patrol_model import MARGIN, aggro_radius
    return aggro_radius(20.0, fallback_level+UNKNOWN_LEVEL_GAP, fallback_level)+MARGIN


def player_level(driver, default=20):
    level = getattr(driver, 'player_level', None)
    return level if isinstance(level, int) and level > 0 else default


def remember_character(driver, state):
    """Keep the character's level and race where the zone builders can see them."""
    player = getattr(state, 'player', None)
    resources = getattr(state, 'resources', None)
    for attribute, value in (('player_level', getattr(player, 'level', None)),
                             ('player_race', getattr(resources, 'race_token', None))):
        if value:
            try:
                setattr(driver, attribute, value)
            except AttributeError:
                pass


def hostile(threat, race):
    from wotlkbuddy.navigation.route_planner import hostile_threat
    return hostile_threat(threat, race)


@lru_cache(maxsize=16)
def static_zones(map_id, level, race):
    """Zones for every hostile gold elite in the realm data on this map."""
    from wotlkbuddy.navigation.patrol_model import Patrol, load_threats
    zones = []
    for threat in load_threats().get(map_id, ()):
        if not hostile(threat, race):
            continue
        radius = threat.radius(level)
        if isinstance(threat, Patrol):
            points = [p for p, _, _ in threat.points]
            for a, b in zip(points, points[1:]+points[:1]):
                steps = max(1, int(a.distance_to(b)//LOOP_STEP))
                for k in range(steps):
                    f = k/steps
                    zone = Zone(a.x+(b.x-a.x)*f, a.y+(b.y-a.y)*f, a.z+(b.z-a.z)*f, radius, threat.name)
                    if not threat.seldom_at([zone]):    # then he counts when he is seen
                        zones.append(zone)
        else:
            p = threat.position
            zones.append(Zone(p.x, p.y, p.z, radius, threat.name,
                              map_id if getattr(threat,'wander',None)==0 else None))
    return tuple(zones)


@lru_cache(maxsize=1)
def _long_rounds():
    from wotlkbuddy.navigation.patrol_model import Patrol, load_threats
    return frozenset(t.entry for threats in load_threats().values() for t in threats
                     if isinstance(t, Patrol) and t.seldom_at([p for p, _, _ in t.points]))


def on_long_round(entry):
    return entry in _long_rounds()


def ordinary(entry):
    """True for a creature the realm knows and that is no gold elite."""
    from wotlkbuddy.navigation.crowd_model import GOLD_RANKS, load_crowd
    from wotlkbuddy.questing.realm_patrols import ALWAYS_AVOID
    template = load_crowd()[0].get(entry)
    return template is not None and template.rank not in GOLD_RANKS and entry not in ALWAYS_AVOID


def predicted_positions(driver, map_id, memory, now):
    """Where each remembered elite is now.

    A patrol whose loop is in the realm data is placed where its loop has
    taken it since it was last seen (the sighting fixes its timing; it does
    not go stale). An elite the data does not know stays at the last place
    it was seen until it is seen somewhere else.
    """
    from wotlkbuddy.navigation.patrol_model import Patrol, entry_from_guid, load_threats
    from wotlkbuddy.navigation.route_planner import phases
    entries = getattr(driver, 'elite_entries', None)
    entries = entries if isinstance(entries, dict) else {}
    newest, sightings, trail = {}, [], {}
    for (seen_map, key), (position, stamp) in memory.items():
        if not (seen_map is None or map_id is None or seen_map == map_id):
            continue
        guid = key[0] if isinstance(key, tuple) else key
        entry = entries.get(guid) or entry_from_guid(guid)
        if ordinary(entry) and now-stamp > PASSING_SECONDS:
            continue        # no elite, only far above him: it has walked on, and he sees it if it is back
        sightings.append((entry, position, stamp))
        trail.setdefault(guid, []).append(position)
        if guid not in newest or stamp > newest[guid][2]:
            newest[guid] = (entry, position, stamp)
    loops = [t for t in load_threats().get(map_id, ()) if isinstance(t, Patrol)]
    out = {}
    for guid, (entry, position, stamp) in newest.items():
        loop = next((t for t in loops if t.entry == entry and t.clearance(position) <= 8), None)
        if loop is None:
            for seen in trail[guid]:   # unknown path: every place it was seen
                out.setdefault(seen, entry)
            continue
        for phase in phases(loop, sightings, now) or ():
            here = loop.position_at(phase)
            out.setdefault(Vec3(round(here.x/5)*5, round(here.y/5)*5, here.z), entry)
    return tuple(out.items())


@lru_cache(maxsize=256)
def fixed_spawns(map_id, entry):
    from wotlkbuddy.navigation.patrol_model import load_threats
    matches=[t for t in load_threats().get(map_id, ()) if t.entry==entry]
    if any(getattr(t,'wander',None)!=0 for t in matches):
        return ()
    return tuple(t.position for t in matches)


def live_zones(map_id, level, sightings):
    """Zones round (position, entry) pairs from predicted_positions."""
    from wotlkbuddy.questing.planned_route import elite_radius
    return tuple(Zone(p.x, p.y, p.z, elite_radius(entry, map_id, level) if entry is not None
                      else radius_of(p, level), 'elite seen here',
                      map_id if entry and any(q.distance_to(p)<=.4 for q in fixed_spawns(map_id,entry))
                      else None) for p, entry in sightings)


def gap(point, zones, level=20):
    """How far outside the nearest zone a point is (negative inside)."""
    gaps = ((hypot(point.x-z.x, point.y-z.y)-radius_of(z, level), z) for z in zones)
    return min((d for d, z in gaps if d >= 0 or not behind_wall(z, point)), default=float('inf'))


def behind_wall(zone, point):
    """A standing elite with a wall or floor between it and this point.

    The operator, twice: Thule Ravenclaw 'is not a problem unless you enter his
    throne room and he gets line of sight on you'. Live 20261222-135258: 14
    minutes standing in the keep, refused 66 times for Thule 27 yards off
    through the walls. Only an elite that stands still qualifies; a patrol
    may come round the corner.
    """
    from wotlkbuddy.questing.sight import walled
    map_id = getattr(zone, 'stationary_map', None)
    return map_id is not None and walled(map_id, zone, point)


def nearest(point, zones, level=20):
    return min(zones, key=lambda z: hypot(point.x-z.x, point.y-z.y)-radius_of(z, level),
               default=None)


def near_path(zones, path, reach=None):
    """Only zones whose own range (or `reach`) can touch this path's bounding box."""
    if not path or not zones:
        return ()
    xs, ys = [p.x for p in path], [p.y for p in path]
    lo_x, hi_x, lo_y, hi_y = min(xs), max(xs), min(ys), max(ys)
    out = []
    for z in zones:
        r = reach if reach is not None else (getattr(z, 'radius', 0.0) or radius_of(z, 20))+1
        if lo_x-r <= z.x <= hi_x+r and lo_y-r <= z.y <= hi_y+r:
            out.append(z)
    return tuple(out)


def separated_floor(zone, path, level):
    """A standing elite that sees no part of this path from inside its range.

    The realm's wall data answers, at the height he walks and a step to each
    side of it. Without the data (another PC, a missing tile) the answer is no.
    """
    from math import ceil
    from wotlkbuddy.questing.relay_routes import distance_xy
    from wotlkbuddy.questing.sight import sight, wall_atlas
    map_id = getattr(zone, 'stationary_map', None)
    if map_id is None or not path:
        return False
    if wall_atlas() is None:
        return False
    radius = radius_of(zone, level)
    for a, b in list(zip(path, path[1:])) or [(path[0], path[0])]:
        if distance_xy(zone, a, b) > radius:
            continue
        steps = max(1, ceil(a.distance_to(b)))
        for i in range(steps+1):
            f = i/steps
            p = Vec3(a.x+(b.x-a.x)*f, a.y+(b.y-a.y)*f, a.z+(b.z-a.z)*f)
            if hypot(zone.x-p.x, zone.y-p.y) > radius:
                continue
            if any(sight(map_id, zone, Vec3(p.x+dx, p.y+dy, p.z)) is not False
                   for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))):
                return False
    return True
