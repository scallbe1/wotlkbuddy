"""Extract creatures that only appear when another creature dies (AzerothCore SmartAI).

Usage: python tools/extract_death_summons.py acore_world.sql.gz out.tsv

The Dead Fields (437): Nightlash has no spawn of her own. A Rot Hide Mystic
summons her at the Dead Fields when it dies (SMART_EVENT_DEATH ->
SMART_ACTION_SUMMON_CREATURE, 20% chance). To get her Essence, kill Mystics
until she comes.

Rows: summoned  summoner  chance_pct  x  y  z  name   (x y z empty: at the summoner)
Only creatures with no static spawn are listed.
"""
import sys

import extract_elite_patrols as dump

DEATH_EVENT, LINKED_EVENT, SUMMON_CREATURE = 6, 61, 12
POSITION_TARGET = 8


def summons(first, scripts, spawned):
    """What one 'on death' row summons, itself or through the rows linked to it (a Kolkar cries 'Summon Verog!' first)."""
    summoner, seen, r = int(first['entryorguid']), set(), first
    while r is not None and int(r['id']) not in seen:
        seen.add(int(r['id']))
        summoned = int(r['action_param1'])
        if int(r['action_type']) == SUMMON_CREATURE and 0 < summoned != summoner > 0 and summoned not in spawned:
            where = (('%.2f' % float(r['target_x']), '%.2f' % float(r['target_y']), '%.2f' % float(r['target_z']))
                     if int(r['target_type']) == POSITION_TARGET else ('', '', ''))
            yield (summoned, summoner, int(first['event_chance'] or 100), *where)
        following = scripts.get((summoner, int(r['link'])))
        r = following if following is not None and int(following['event_type']) == LINKED_EVENT else None


def main(source, target):
    dump.TABLES = {'smart_scripts', 'creature', 'creature_template'}
    tables = dump.tables(source)
    spawned = {int(r['id']) for r in tables['creature']}
    names = {int(r['entry']): r['name'].replace("\\'", "'").strip() for r in tables['creature_template']}
    scripts = {(int(r['entryorguid']), int(r['id'])): r for r in tables['smart_scripts'] if str(r['source_type']) == '0'}
    rows = set()
    for first in scripts.values():
        if int(first['event_type']) == DEATH_EVENT:
            rows |= set(summons(first, scripts, spawned))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# Creatures summoned only by another creature dying (tools/extract_death_summons.py)\n')
        out.write('# summoned\tsummoner\tchance_pct\tx\ty\tz\tname\n')
        for row in sorted(rows):
            out.write('\t'.join(map(str, (*row, names.get(row[0], ''))))+'\n')
    print(f'{len(rows)} death summons')


if __name__ == '__main__':
    main(*sys.argv[1:3])
