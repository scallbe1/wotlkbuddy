"""Proactive exclusion geometry from the active realm, not inferred patrol timing."""
from functools import lru_cache
from math import ceil, hypot, isfinite
import csv
import gzip
from pathlib import Path
import re

from wotlkbuddy.game.types import Vec3


def _always_avoid():
    """Operator policy: creature entries never acceptable to pull (always_avoid.tsv)."""
    path = Path(__file__).with_name('always_avoid.tsv')
    entries = set()
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            field = line.split('\t', 1)[0].strip()
            if field and not field.startswith('#'):
                if not field.isdecimal() or not 0 < int(field) < 2**24:
                    raise ValueError(f'always_avoid.tsv: invalid creature entry {field!r}')
                entries.add(int(field))
    return frozenset(entries)


ALWAYS_AVOID = _always_avoid()
STEP = 12.


def samples(points):
    if not points:
        return ()
    result = [points[0]]
    for a, b in zip(points, points[1:] + points[:1]):
        n = max(1, ceil(a.distance_to(b)/STEP))
        result.extend(Vec3(a.x+(b.x-a.x)*i/n, a.y+(b.y-a.y)*i/n,
                           a.z+(b.z-a.z)*i/n) for i in range(1, n+1))
    return tuple(result)


def tsv_routes(path, entries):
    routes = {}
    if path.is_file():
        with path.open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.reader(stream, delimiter='\t'):
                entry, mid, guid, route, point = map(int, row[:5])
                if entry in entries:
                    p = Vec3(*map(float, row[5:]))
                    if not all(isfinite(v) for v in (p.x,p.y,p.z)):
                        raise ValueError('Invalid patrol coordinate')
                    routes.setdefault((mid,guid,route), {})[point] = p
    return routes


# Standard mysqldump CREATE TABLE and extended INSERT statements. Read only
# the four waypoint/spawn tables; no character or account data is involved.
ROW = re.compile(r"\(((?:[^()'\\]|\\.|'(?:[^'\\]|\\.|'')*')*)\)")
TABLES = {'creature','creature_addon','creature_template_addon','waypoint_data'}


def archive_rows(path):
    columns = {}
    table = None
    with gzip.open(path, 'rt', encoding='utf-8', errors='replace') as stream:
        for line in stream:
            match = re.match(r'CREATE TABLE `([^`]+)`', line)
            if match:
                table = match[1] if match[1] in TABLES else None
                if table:
                    columns[table] = []
                continue
            if table:
                match = re.match(r'\s+`([^`]+)`', line)
                if match:
                    columns[table].append(match[1].lower())
                elif line.startswith(')'):
                    table = None
            match = re.match(r'INSERT INTO `([^`]+)` VALUES ', line)
            if not match or match[1] not in TABLES:
                continue
            name = match[1]
            for row in ROW.finditer(line, match.end()):
                values = next(csv.reader([row[1]], quotechar="'", escapechar='\\'))
                if len(values) == len(columns.get(name, ())):
                    yield name, dict(zip(columns[name], values))


def archive_routes(path, entries):
    spawns, addons, templates, waypoints = {}, {}, {}, {}
    for name, row in archive_rows(path):
        if name == 'creature':
            entry = next((int(row.get(k,0)) for k in ('id','id1','id2','id3')
                          if int(row.get(k,0)) in entries), 0)
            if entry:
                spawns[int(row['guid'])] = (entry, int(row['map']),
                    Vec3(*(float(row['position_'+axis]) for axis in 'xyz')),
                    float(row.get('wander_distance',row.get('spawndist',0))))
        elif name == 'creature_addon' and int(row['guid']) in spawns:
            addons[int(row['guid'])] = int(row.get('path_id',0))
        elif name == 'creature_template_addon' and int(row['entry']) in entries:
            templates[int(row['entry'])] = int(row.get('path_id',0))
        elif name == 'waypoint_data':
            route = int(row['id'])
            if route in addons.values() or route in templates.values():
                waypoints.setdefault(route,{})[int(row['point'])] = Vec3(
                    *(float(row['position_'+axis]) for axis in 'xyz'))
    routes = {}
    for guid,(entry,mid,position,wander) in spawns.items():
        route = addons.get(guid) or templates.get(entry)
        if route in waypoints:
            routes[(mid,guid,route)] = waypoints[route]
        else:
            # Random movement has no waypoint path: cover its entire declared
            # wander disk with a grid, in addition to the exact spawn location.
            n = ceil(max(0,wander)/STEP)
            points = [position]
            points.extend(Vec3(position.x+i*STEP,position.y+j*STEP,position.z)
                          for i in range(-n,n+1) for j in range(-n,n+1)
                          if hypot(i*STEP,j*STEP)<=wander+STEP)
            routes[(mid,guid,0)] = dict(enumerate(points))
    return routes


@lru_cache(maxsize=4)
def read_geometry(directory, entries):
    local = directory/'CreaturePatrols.local.tsv'
    source = local if local.is_file() else directory/'CreaturePatrols.tsv'
    routes = tsv_routes(source, entries)
    archive = directory/'realm-source'/'acore_world.sql.gz'
    if archive.is_file():
        # The bundled TSV is only a friendly NPC example. Read the actual
        # realm snapshot when an explicit avoid-entry has no exported route.
        if not routes:
            routes = archive_routes(archive, entries)
            source = archive
    result = {}
    for (mid, _guid, route), points in routes.items():
        ordered = tuple(points[k] for k in sorted(points))
        result.setdefault(mid, []).extend(samples(ordered) if route else ordered)
    return {mid:tuple(dict.fromkeys(points)) for mid,points in result.items()}, source


def bind_realm_patrols(driver, spawn_path, log):
    from pathlib import Path
    from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase, repository_spawn_path
    path = Path(spawn_path) if spawn_path else repository_spawn_path()
    try:
        geometry, source = read_geometry(path.parent, ALWAYS_AVOID)
        if not geometry:
            # Static spawn rows are weaker evidence than a patrol path, but
            # still provide a conservative exclusion zone before live contact.
            with CreatureSpawnDatabase(path) as db:
                geometry = {0:tuple(s.position for entry in ALWAYS_AVOID
                                    for s in db.find(entry,0,limit=100))}
            source = path
        driver.realm_patrol_geometry = geometry
        log(f'Proactive elite avoidance: {sum(map(len,geometry.values()))} realm '
            f'patrol/spawn samples from {source.name}; live exclusions also active')
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
        log(f'WARNING: realm elite patrol geometry unavailable ({exc}); live exclusion only')
