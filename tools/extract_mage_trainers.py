"""Name, faction and spawn of every creature that teaches Mage spells.

Usage: python tools/extract_mage_trainers.py acore_world.sql.gz MageTrainerSpells.local.tsv CreatureSpawns.db out.tsv

The quest profiles list only some trainers as vendors (the Undercity's Magic
Quarter trainers appear in none), so the realm's own trainer list fills in.
"""
import csv
import gzip
import re
import sqlite3
import sys

sys.path.insert(0, __file__.rsplit('/', 1)[0] if '/' in __file__ else '.')
from extract_gear_vendors import columns, tuples  # noqa: E402


def main(source, spells, spawns, target):
    entries = {int(r['entry']) for r in csv.DictReader(open(spells, encoding='utf-8-sig'), delimiter='\t')}
    with gzip.open(source, 'rt', encoding='utf-8', errors='replace') as dump:
        cols = columns(dump)['creature_template']
    names = {}
    with gzip.open(source, 'rt', encoding='utf-8', errors='replace') as dump:
        for line in dump:
            if line.startswith('INSERT INTO `creature_template` VALUES '):
                for row in tuples(line[len('INSERT INTO `creature_template` VALUES '):]):
                    r = dict(zip(cols, row))
                    if int(r['entry']) in entries:
                        names[int(r['entry'])] = (r['name'], int(r['faction']))
    db = sqlite3.connect(spawns)
    rows = []
    for entry in sorted(entries):
        if entry not in names:
            continue
        for map_id, x, y, z in db.execute('select map_id,x,y,z from spawns where entry=?', (entry,)):
            rows.append((entry, names[entry][0], names[entry][1], map_id, round(x, 2), round(y, 2), round(z, 2)))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        w = csv.writer(out, delimiter='\t', lineterminator='\n')
        w.writerow(('entry', 'name', 'faction', 'map', 'x', 'y', 'z'))
        w.writerows(rows)
    print(f'{len(rows)} trainer spawns')


if __name__ == '__main__':
    main(*sys.argv[1:5])
