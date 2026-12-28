"""Extract who has to be escorted or protected, and where, from an AzerothCore world dump.

Usage: python tools/extract_escort_routes.py acore_world.sql.gz out.tsv ambushes.tsv
Output columns: entry, point, x, y, z, wait_ms.
ambushes.tsv: for those who stand still, where their script lets creatures appear (entry, creature, x, y, z).

C++ escorts have their route in script_waypoint. SmartAI ones answer the quest
being accepted by starting a path of `waypoints`, or stand where they are and
give the credit once they were kept alive: those have one point, where they stand.
"""
from collections import defaultdict
import sys

import extract_elite_patrols as sql

ACCEPTED, WAYPOINTS, CREDIT, LISTS = 19, 53, (15, 26), (80, 87, 88)
SERVER_EVENT = 2


def num(value):
    return int(float(value or 0))


def own_script(entry, scripts):
    """The creature's script lines with those of the timed lists it calls."""
    todo, seen = list(scripts[0, entry]), {}
    while todo:
        r = todo.pop()
        key = num(r['source_type']), num(r['entryorguid']), num(r['id'])
        if key in seen:
            continue
        seen[key] = r
        if num(r['action_type']) in LISTS:
            called = [num(r[f'action_param{i}']) for i in range(1, 7)]
            called = {80: called[:1], 87: called, 88: range(called[0], called[1]+1)}[num(r['action_type'])]
            todo += [line for one in called for line in scripts[9, one]]
    return list(seen.values())


def smart_route(entry, quests, scripts, paths, spawns):
    """The points for a giver all of whose event quests are escorts; empty otherwise."""
    lines, route = own_script(entry, scripts), []
    for quest in quests:
        if not any(num(r['event_type']) == ACCEPTED and num(r['event_param1']) == quest for r in lines):
            return []
        path = next((paths[num(r['action_param2'])] for r in sorted(lines, key=lambda r: num(r['id']))
                     if num(r['action_type']) == WAYPOINTS and paths[num(r['action_param2'])]), None)
        credit = any(num(r['action_type']) in CREDIT and num(r['action_param1']) == quest for r in lines)
        route = path or (spawns[entry][:1] if credit else [])
        if not route:
            return []
    return route


SUMMON, AT_A_PLACE = 12, 8


def ambushes(entry, scripts):
    """(creature, x, y, z) of all its script lets appear at a fixed place."""
    return sorted({(num(r['action_param1']), *(r[f'target_{a}'] for a in 'xyz')) for r in own_script(entry, scripts)
                   if num(r['action_type']) == SUMMON and num(r['target_type']) == AT_A_PLACE})


def main(source, target, places):
    sql.TABLES = {'script_waypoint', 'waypoints', 'smart_scripts', 'quest_template', 'quest_template_addon',
                  'creature_queststarter', 'creature'}
    rows = sql.tables(source)
    routes, paths, scripts, spawns = (defaultdict(list) for _ in range(4))
    for r in rows['script_waypoint']:
        routes[num(r['entry'])].append((num(r['pointid']), r['location_x'], r['location_y'], r['location_z'],
                                        num(r['waittime'])))
    for r in rows['waypoints']:
        paths[num(r['entry'])].append((num(r['pointid']), *(r[f'position_{a}'] for a in 'xyz'), num(r['delay'])))
    for r in rows['smart_scripts']:
        scripts[num(r['source_type']), num(r['entryorguid'])].append(r)
    for r in rows['creature']:
        spawns[num(r.get('id1') or r['id'])].append((1, *(r[f'position_{a}'] for a in 'xyz'), 0))
    flags = {num(a['id']): num(a['specialflags']) for a in rows['quest_template_addon']}
    events = {num(q['id']) for q in rows['quest_template'] if flags.get(num(q['id']), 0) & SERVER_EVENT
              and (q['areadescription'] or '').strip() not in ('', 'NULL')}
    given = defaultdict(list)
    for r in rows['creature_queststarter']:
        if num(r['quest']) in events:
            given[num(r['id'])].append(num(r['quest']))
    for entry, quests in given.items():
        if entry not in routes:
            routes[entry] = smart_route(entry, quests, scripts, paths, spawns)
    lines = [(entry, *point) for entry in sorted(routes) for point in sorted(routes[entry], key=lambda p: p[0])]
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# entry\tpoint\tx\ty\tz\twait_ms  (AzerothCore script_waypoint, waypoints, creature)\n')
        out.writelines('\t'.join(map(str, line))+'\n' for line in lines)
    with open(places, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# entry\tcreature\tx\ty\tz  (AzerothCore smart_scripts: they appear here while he stands still)\n')
        for entry in sorted(e for e, points in routes.items() if len(points) == 1):
            out.writelines('\t'.join(map(str, (entry, *place)))+'\n' for place in ambushes(entry, scripts))
    print(f'{len(lines)} waypoints for {len({r[0] for r in lines})} escorts')


if __name__ == '__main__':
    main(*sys.argv[1:4])
