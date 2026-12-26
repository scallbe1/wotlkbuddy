"""Extract gold-elite patrol routes with their timing from the AzerothCore dump.

Usage: python tools/extract_elite_patrols.py acore_world.sql.gz out.tsv

For every spawned creature of rank elite (1) or boss (3) that walks a waypoint
path (creature_addon.path_id, or creature_template_addon.path_id for its
entry), write its walk/run speed, level range, detection range and every
waypoint with its pause. This lets the route planner know where the patrol
will be, not just where it ever goes.

Rows:
  P guid entry map name minlevel maxlevel detection walk_yps run_yps faction
  W guid point x y z delay_ms move_type        (move_type 0 walk, 1 run)
  S guid entry map name minlevel maxlevel detection x y z wander_yards faction
Gold elites that stand or wander (no path) on the open-world maps are S rows.
"""
import gzip
import re
import sys

TABLES = {'creature', 'creature_template', 'creature_addon', 'creature_template_addon', 'waypoint_data',
          'game_event_creature'}
ROW = re.compile(r"\(((?:[^()'\\]|\\.|'(?:[^'\\]|\\.|'')*')*)\)")
FIELD = re.compile(r"'((?:[^'\\]|\\.|'')*)'|([^,]+)")
WALK, RUN = 2.5, 7.0      # yards per second at speed multiplier 1 (client base speeds)
GOLD = {1, 3}
OPEN_WORLD = {0, 1, 530, 571}


def fields(body):
    out = []
    for quoted, bare in FIELD.findall(body):
        out.append(quoted if bare == '' else bare.strip())
    return out


def tables(path):
    columns, table, rows = {}, None, {t: [] for t in TABLES}
    with gzip.open(path, 'rt', encoding='utf-8', errors='replace') as dump:
        for line in dump:
            m = re.match(r'CREATE TABLE `([^`]+)`', line)
            if m:
                table = m[1] if m[1] in TABLES else None
                if table:
                    columns[table] = []
                continue
            if table:
                c = re.match(r'\s+`([^`]+)`', line)
                if c:
                    columns[table].append(c[1].lower())
                elif line.startswith(')'):
                    table = None
            m = re.match(r'INSERT INTO `([^`]+)` VALUES ', line)
            if m and m[1] in TABLES:
                names = columns[m[1]]
                for body in ROW.findall(line[m.end():]):
                    rows[m[1]].append(dict(zip(names, fields(body))))
    return rows


def main(source, target):
    rows = tables(source)
    templates = {int(t['entry']): t for t in rows['creature_template'] if int(t['rank']) in GOLD}
    template_paths = {int(a['entry']): int(a['path_id']) for a in rows['creature_template_addon']
                      if int(a['path_id'] or 0)}
    spawn_paths = {int(a['guid']): int(a['path_id']) for a in rows['creature_addon']
                   if int(a['path_id'] or 0)}
    points = {}
    for w in rows['waypoint_data']:
        points.setdefault(int(w['id']), []).append(
            (int(w['point']), float(w['position_x']), float(w['position_y']),
             float(w['position_z']), int(w['delay'] or 0), int(w['move_type'] or 0)))
    out = []
    for c in rows['creature']:
        entry = int(c.get('id1') or c['id'])
        if entry not in templates:
            continue
        if not int(c.get('phasemask') or 1) & 1:
            continue   # phased spawns (e.g. the Battle for the Undercity) are not in the normal world
        guid = int(c['guid'])
        path = spawn_paths.get(guid) or template_paths.get(entry)
        t = templates[entry]
        name = t['name'].replace('\t', ' ').replace("\\'", "'")
        if not path or len(points.get(path, ())) < 2:
            if int(c['map']) in OPEN_WORLD:
                out.append(f"S\t{guid}\t{entry}\t{c['map']}\t{name}\t{t['minlevel']}\t{t['maxlevel']}\t"
                           f"{float(t['detection_range']):.1f}\t{float(c['position_x']):.2f}\t"
                           f"{float(c['position_y']):.2f}\t{float(c['position_z']):.2f}\t"
                           f"{float(c.get('wander_distance') or 0):.1f}\t{t['faction']}\n")
            continue
        out.append(f"P\t{guid}\t{entry}\t{c['map']}\t{name}\t{t['minlevel']}\t{t['maxlevel']}\t"
                   f"{float(t['detection_range']):.1f}\t{WALK*float(t['speed_walk']):.2f}\t"
                   f"{RUN*float(t['speed_run']):.2f}\t{t['faction']}\n")
        for point, x, y, z, delay, move in sorted(points[path]):
            out.append(f'W\t{guid}\t{point}\t{x:.2f}\t{y:.2f}\t{z:.2f}\t{delay}\t{move}\n')
    with open(target, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('# Gold-elite patrols with timing (tools/extract_elite_patrols.py)\n')
        handle.writelines(out)
    print(f"{sum(1 for line in out if line[0] == 'P')} elite patrols, "
          f"{sum(1 for line in out if line[0] == 'S')} standing elites")


if __name__ == '__main__':
    main(*sys.argv[1:3])
