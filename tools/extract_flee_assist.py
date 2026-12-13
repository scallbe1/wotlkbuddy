"""Extract creatures that run to their friends for help (AzerothCore SmartAI).

Usage: python tools/extract_flee_assist.py acore_world.sql.gz out.tsv

A creature with SMART_ACTION_FLEE_FOR_ASSIST (25) or SMART_ACTION_CALL_FOR_HELP
(39) brings every friend within the server's assistance radius into the fight
(worldserver.conf CreatureFamilyFleeAssistanceRadius, default 30 yards; call
for help uses the radius in action_param1). Pulling one Vile Fin beside four
others is a fight with five.

Rows: entry  radius  hp_pct (health at which it flees; 0 when not health based)
"""
import sys

import extract_elite_patrols as dump

FLEE_FOR_ASSIST, CALL_FOR_HELP = 25, 39
FLEE_ASSIST_RADIUS = 30      # AzerothCore default CreatureFamilyFleeAssistanceRadius
HEALTH_PCT_EVENT = 2


def main(source, target):
    dump.TABLES = {'smart_scripts'}
    rows = dump.tables(source)['smart_scripts']
    found = {}
    for r in rows:
        entry = int(r['entryorguid'])
        if str(r['source_type']) != '0' or entry <= 0:
            continue
        action = int(r['action_type'])
        if action not in (FLEE_FOR_ASSIST, CALL_FOR_HELP):
            continue
        radius = FLEE_ASSIST_RADIUS if action == FLEE_FOR_ASSIST else int(float(r['action_param1'] or 0))
        hp = int(r['event_param2']) if int(r['event_type']) == HEALTH_PCT_EVENT else 0
        old = found.get(entry, (0, 0))
        found[entry] = (max(old[0], radius), max(old[1], hp))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# Creatures that bring friends into a fight (tools/extract_flee_assist.py)\n')
        out.write('# entry\tradius\thp_pct\n')
        for entry in sorted(found):
            radius, hp = found[entry]
            if radius > 0:
                out.write(f'{entry}\t{radius}\t{hp}\n')
    print(f'{len(found)} creatures')


if __name__ == '__main__':
    main(*sys.argv[1:3])
