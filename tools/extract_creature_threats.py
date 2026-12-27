"""Extract open-world creatures that could fight a player, for route crowd costs.

Usage: python tools/extract_creature_threats.py acore_world.sql.gz out.tsv

Rows:
  T entry minlevel maxlevel faction_template rank detection
  S entry map x y z roam   (yards it wanders from there, 0 stands still, w walks a waypoint route)
Only the open-world maps (0, 1, 530, 571), and only creatures that can be
attacked, those with something to say or sell included (an Alliance town's guards
and vendors fight the Horde: live 20261227-212924, Ashenvale Sentinels): no
critters (type 8), nothing flagged non-attackable or unselectable. Whether a
creature is hostile to this character is decided at run time from the realm
faction catalog, so the file serves either faction. Creatures that appear only
during a world event (the Scourge Invasion's Herald in Orgrimmar's gate) are left out.
"""
import sys

from extract_elite_patrols import tables

OPEN_WORLD = {0, 1, 530, 571}
NON_ATTACKABLE = 0x2 | 0x100 | 0x200 | 0x2000000     # NON_ATTACKABLE, IMMUNE_TO_PC, IMMUNE_TO_NPC, NOT_SELECTABLE


def roam(c):
    kind = int(c.get('movementtype') or 0)
    return 'w' if kind == 2 else f"{float(c.get('wander_distance') or 0):.0f}" if kind == 1 else '0'


def main(source, target):
    rows = tables(source)
    keep = {}
    for t in rows['creature_template']:
        if (int(t['type'] or 0) == 8
                or int(t['unit_flags'] or 0) & NON_ATTACKABLE):
            continue
        keep[int(t['entry'])] = t
    visiting = {int(e['guid']) for e in rows['game_event_creature'] if int(e['evententry']) > 0}
    used, spawns = set(), []
    for c in rows['creature']:
        entry = int(c.get('id1') or c['id'])
        if not int(c.get('phasemask') or 1) & 1:
            continue   # phased spawns are not in the normal world
        if int(c['guid']) in visiting:
            continue
        if entry in keep and int(c['map']) in OPEN_WORLD:
            used.add(entry)
            spawns.append(f"S\t{entry}\t{c['map']}\t{float(c['position_x']):.1f}\t"
                          f"{float(c['position_y']):.1f}\t{float(c['position_z']):.1f}\t{roam(c)}\n")
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# Attackable open-world creatures (tools/extract_creature_threats.py)\n')
        for entry in sorted(used):
            t = keep[entry]
            out.write(f"T\t{entry}\t{t['minlevel']}\t{t['maxlevel']}\t{t['faction']}\t{t['rank']}\t"
                      f"{float(t['detection_range']):.0f}\n")
        out.writelines(sorted(spawns))
    print(f'{len(used)} templates, {len(spawns)} spawns')


if __name__ == '__main__':
    main(*sys.argv[1:3])
