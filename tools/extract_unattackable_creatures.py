"""List creatures a player can never attack, so they never read as enemies.

Usage: python tools/extract_unattackable_creatures.py acore_world.sql.gz out.txt

A template flagged NON_ATTACKABLE, IMMUNE_TO_PC or NOT_SELECTABLE cannot be
fought whatever its faction says. Live 20261220-212121: the caged Captive
Abomination (5687, faction 233, IMMUNE_TO_PC) in Undercity read as a hostile
'camp' and stopped both the walk to an armor vendor and the walk to the
flight master; he walked 2,490 yards instead of flying. All templates are
listed, spawned in the world table or not: that one is placed by a script.

Quest kill targets are left out: many start immune and are made attackable
by their quest's script, and he must still go after them.
"""
import sys

import extract_elite_patrols
from extract_elite_patrols import tables

extract_elite_patrols.TABLES = extract_elite_patrols.TABLES | {'quest_template'}

UNATTACKABLE = 0x2 | 0x100 | 0x2000000     # NON_ATTACKABLE, IMMUNE_TO_PC, NOT_SELECTABLE


def main(source, target):
    rows = tables(source)
    quest_targets = {int(q[f'requirednpcorgo{i}'] or 0) for q in rows['quest_template'] for i in range(1, 5)}
    entries = sorted((int(t['entry']), t['name']) for t in rows['creature_template']
                     if int(t['unit_flags'] or 0) & UNATTACKABLE and int(t['entry']) not in quest_targets)
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# Creatures a player cannot attack (tools/extract_unattackable_creatures.py)\n')
        for entry, name in entries:
            out.write(f'{entry}\t{name}\n')
    print(f'{len(entries)} unattackable templates')


if __name__ == '__main__':
    main(*sys.argv[1:3])
