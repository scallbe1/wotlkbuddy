"""Quest givers a character of one side cannot visit: the other side's, and neutral ones in its towns.

Usage: python tools/extract_enemy_givers.py acore_world.sql.gz out.tsv

Rows: team entry. The realm lets a quest's race mask stay open when only its
giver's side keeps the other out (Sida in Menethil Harbor, quest 470).
"""
from math import hypot
import sys

import extract_elite_patrols as dump

NEAR, TOWNSFOLK = 60., 3    # this many of the other side's service NPCs so close: its town
TEAMS = {'horde': 'Orc', 'alliance': 'Human'}


def main(source, target):
    from wotlkbuddy.live.faction_catalog import realm_factions
    dump.TABLES = ('creature_template', 'creature', 'creature_queststarter')
    rows, factions = dump.tables(source), realm_factions()
    kinds = {int(t['entry']): t for t in rows['creature_template']}
    givers = {int(r['id']) for r in rows['creature_queststarter']}
    places = {}
    for c in rows['creature']:
        entry = int(c.get('id1') or c['id'])
        if entry in kinds and int(kinds[entry]['npcflag'] or 0):
            places.setdefault(int(c['map']), []).append((entry, float(c['position_x']), float(c['position_y'])))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# Quest givers of the other side or in its towns (tools/extract_enemy_givers.py). Columns: team, entry.\n')
        for team, race in TEAMS.items():
            enemy = {e for e, t in kinds.items() if factions.route_relation(int(t['faction']), None, race) == 'hostile'}
            found = givers & enemy
            for spots in places.values():
                hostile = [s for s in spots if s[0] in enemy]
                for entry, x, y in spots:
                    if entry in givers and entry not in found and sum(
                            hypot(x-a, y-b) <= NEAR for _, a, b in hostile) >= TOWNSFOLK:
                        found.add(entry)
            out.writelines(f'{team}\t{entry}\n' for entry in sorted(found))
            print(team, len(found))


if __name__ == '__main__':
    main(*sys.argv[1:3])
