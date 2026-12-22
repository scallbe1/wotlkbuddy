"""Build src/wotlkbuddy/combat/creature_types.tsv: creature types from the realm.

The client reports a creature's type only once it is targeted. Knowing it
beforehand keeps him from selecting an undead Rot Hide to Polymorph it (live
20261222-200459, a pull lost that way in Fenris Keep). Only the creatures of
combat/mob_roles.tsv are listed; creature_template.type, realm dump.

  python3 tools/extract_creature_types.py
"""
from __future__ import annotations

import gzip
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TYPES = {1: 'Beast', 2: 'Dragonkin', 3: 'Demon', 4: 'Elemental', 5: 'Giant', 6: 'Undead',
         7: 'Humanoid', 8: 'Critter', 9: 'Mechanical', 11: 'Totem'}
ROW = re.compile(r"\(((?:'(?:[^'\\]|\\.|'')*'|[^'()])*)\)(?=[,;])")
CELL = re.compile(r"'(?:[^'\\]|\\.|'')*'|[^,]+")


def main():
    combat = ROOT / 'src' / 'wotlkbuddy' / 'combat'
    wanted = {line.split('\t')[0] for line in (combat / 'mob_roles.tsv').read_text(encoding='utf-8').splitlines()
              if line[:1].isdigit()}
    columns, found, inside = [], {}, False
    with gzip.open(ROOT / 'datadb' / 'realm-source' / 'acore_world.sql.gz', 'rt', errors='replace') as dump:
        for line in dump:
            if line.startswith('CREATE TABLE `creature_template` '):
                inside = True
            elif inside and line.startswith(')'):
                inside = False
            elif inside and line.startswith('  `'):
                columns.append(line.split('`')[1])
            elif line.startswith('INSERT INTO `creature_template` '):
                at = columns.index('type')
                for row in ROW.finditer(line):
                    cells = CELL.findall(row[1])
                    if cells[0] in wanted and len(cells) == len(columns) and int(cells[at].strip("'")) in TYPES:
                        found[int(cells[0])] = TYPES[int(cells[at].strip("'"))]
    lines = ['# creature_template.type, built by tools/extract_creature_types.py. Columns: entry, type.']
    lines += [f'{entry}\t{kind}' for entry, kind in sorted(found.items())]
    (combat / 'creature_types.tsv').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'{len(found)} of {len(wanted)} creatures')


if __name__ == '__main__':
    main()
