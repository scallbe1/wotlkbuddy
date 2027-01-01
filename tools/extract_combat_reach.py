"""Extract how far each creature's body reaches: the realm counts a call for help from edge to edge.

Usage: python tools/extract_combat_reach.py acore_world.sql.gz src/wotlkbuddy/combat/combat_reach.tsv

creature_template_model.DisplayScale * creature_model_info.CombatReach, the largest of its models. An ordinary
1.5 (give or take .15) is left out; whoever reads the table takes 1.5 for what it does not list.
"""
import sys

import extract_elite_patrols as dump

ORDINARY = 1.5


def main(source, target):
    dump.TABLES = {'creature_template_model', 'creature_model_info'}
    tables = dump.tables(source)
    reach = {r['displayid']: float(r['combatreach']) for r in tables['creature_model_info']}
    largest = {}
    for r in tables['creature_template_model']:
        entry = int(r['creatureid'])
        largest[entry] = max(largest.get(entry, 0.), reach.get(r['creaturedisplayid'], ORDINARY)*float(r['displayscale']))
    rows = [(entry, yards) for entry, yards in sorted(largest.items()) if yards and abs(yards-ORDINARY) > .15]
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# combat reach in yards (tools/extract_combat_reach.py); 1.5 when not listed. Columns: entry, yards\n')
        out.writelines(f'{entry}\t{yards:.1f}\n' for entry, yards in rows)
    print(f'{len(rows)} creatures')


if __name__ == '__main__':
    main(*sys.argv[1:3])
