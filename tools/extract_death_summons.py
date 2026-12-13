"""Extract creatures that only appear when another creature dies (AzerothCore SmartAI).

Usage: python tools/extract_death_summons.py acore_world.sql.gz out.tsv

The Dead Fields (437): Nightlash has no spawn of her own. A Rot Hide Mystic
summons her at the Dead Fields when it dies (SMART_EVENT_DEATH ->
SMART_ACTION_SUMMON_CREATURE, 20% chance). To get her Essence, kill Mystics
until she comes.

Rows: summoned  summoner  chance_pct  x  y  z   (x y z empty: at the summoner)
Only creatures with no static spawn are listed.
"""
import sys

import extract_elite_patrols as dump

DEATH_EVENT, SUMMON_CREATURE = 6, 12
POSITION_TARGET = 8


def main(source, target):
    dump.TABLES = {'smart_scripts', 'creature'}
    tables = dump.tables(source)
    spawned = {int(r['id']) for r in tables['creature']}
    rows = set()
    for r in tables['smart_scripts']:
        summoner = int(r['entryorguid'])
        if (str(r['source_type']) != '0' or summoner <= 0 or int(r['event_type']) != DEATH_EVENT
                or int(r['action_type']) != SUMMON_CREATURE):
            continue
        summoned = int(r['action_param1'])
        if summoned <= 0 or summoned == summoner or summoned in spawned:
            continue
        where = (('%.2f' % float(r['target_x']), '%.2f' % float(r['target_y']), '%.2f' % float(r['target_z']))
                 if int(r['target_type']) == POSITION_TARGET else ('', '', ''))
        rows.add((summoned, summoner, int(r['event_chance'] or 100), *where))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# Creatures summoned only by another creature dying (tools/extract_death_summons.py)\n')
        out.write('# summoned\tsummoner\tchance_pct\tx\ty\tz\n')
        for row in sorted(rows):
            out.write('\t'.join(map(str, row))+'\n')
    print(f'{len(rows)} death summons')


if __name__ == '__main__':
    main(*sys.argv[1:3])
