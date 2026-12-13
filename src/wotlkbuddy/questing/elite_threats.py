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
UNKNOWN_LEVEL_GAP = 2       # an unnamed live sighting: assume an elite 2 levels up


@dataclass(frozen=True, slots=True)
class Zone(Vec3):
    """A point an elite can stand on, and how close is too close to it."""
    radius: float = 0.0
    name: str = ''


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
    from wotlkbuddy.navigation.crowd_model import hostile_template
    if not threat.faction:
        return True
    if race:
        return hostile_template(threat.faction, race)
    # Race not seen yet: only elites hostile to both factions (monsters).
    return hostile_template(threat.faction, 'Scourge') and hostile_template(threat.faction, 'Human')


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
                    zones.append(Zone(a.x+(b.x-a.x)*f, a.y+(b.y-a.y)*f, a.z+(b.z-a.z)*f,
                                      radius, threat.name))
        else:
            p = threat.position
            zones.append(Zone(p.x, p.y, p.z, radius, threat.name))
    return tuple(zones)


def live_zones(driver, map_id, level, positions):
    """Zones for remembered live sightings (positions from remembered_patrols)."""
    from wotlkbuddy.navigation.patrol_model import entry_from_guid
    from wotlkbuddy.questing.planned_route import elite_radius
    out = []
    memory = getattr(driver, 'elite_patrol_memory', None)
    entries = getattr(driver, 'elite_entries', None)
    entries = entries if isinstance(entries, dict) else {}
    named = {}
    if isinstance(memory, dict):
        for (seen_map, key), (position, _) in memory.items():
            if seen_map is None or map_id is None or seen_map == map_id:
                guid = key[0] if isinstance(key, tuple) else key
                named[position] = entries.get(guid) or entry_from_guid(guid)
    for p in positions:
        entry = named.get(p)
        radius = (elite_radius(entry, map_id, level) if entry is not None
                  else radius_of(p, level))
        out.append(Zone(p.x, p.y, p.z, radius, 'elite seen here'))
    return tuple(out)


def gap(point, zones, level=20):
    """How far outside the nearest zone a point is (negative inside)."""
    return min((hypot(point.x-z.x, point.y-z.y)-radius_of(z, level) for z in zones),
               default=float('inf'))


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
