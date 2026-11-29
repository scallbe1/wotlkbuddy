"""Build src/wotlkbuddy/combat/mob_roles.tsv from the live realm.

Data sources, all realm-owned (never third-party wikis):
  1. creature spawn positions + creature_template.name/detection_range
  2. smart_scripts casts (source_type=0, action_type=11) -- what the mob casts
  3. the deployed client's Spell.dbc (field 136 = spell name in this HD build)

Role rule: a mob that casts a listed heal is a healer; otherwise a mob that
casts a listed hostile spell (damage nuke, bolt, spit, DoT) is a ranged
caster; everything else is melee.  Unmatched entries default to melee with a
20-yard detection estimate at runtime.

Run from a machine with realm DB + client-data access, then commit the TSV:

  printf "SELECT DISTINCT c.id, ct.name, ct.detection_range, ss.action_param1 \\
    FROM creature c \\
    JOIN creature_template ct ON ct.entry=c.id \\
    JOIN smart_scripts ss ON ss.source_type=0 AND ss.entryorguid=c.id \\
         AND ss.action_type=11 \\
    WHERE c.map=0 AND c.position_x BETWEEN 2000 AND 4200 \\
      AND c.position_y BETWEEN -1700 AND 600 ORDER BY c.id;" \\
  | ssh seanflix 'sudo docker exec -i ac-database sh -c \
      "mysql -Nuroot -p\\"$MYSQL_ROOT_PASSWORD\\" acore_world"' > casts.tsv

  python3 tools/build_mob_roles.py casts.tsv /path/to/Spell.dbc \\
      src/wotlkbuddy/combat/mob_roles.tsv
"""
from __future__ import annotations

import struct
import sys

HEAL_NAMES = {
    'Minor Heal', 'Lesser Heal', 'Heal', 'Greater Heal', 'Flash Heal',
    'Holy Light', 'Renew', 'Healing Light', 'Heal Self', 'Self Cast Heal',
    'Lay on Hands',
}
CAST_NAMES = {
    'Frostbolt', 'Fireball', 'Fire Nova', 'Frost Nova', 'Shadow Bolt',
    'Arcane Bolt', 'Arcane Explosion', 'Lightning Bolt', 'Scorch',
    'Acid Spit', 'Poison Bolt', 'Spore Cloud', 'Thunderbolt',
    'Chains of Ice', 'Mind Blast', 'Shadow Word: Pain', 'Curse of Pain',
    'Magic Missile', 'Immolate', 'Holy Smite',
}
RANGED_NAMES = {'Shoot', 'Fire Shot', 'Net'}


def spell_names(path: str) -> dict[int, str]:
    data = open(path, 'rb').read()
    magic, rows, fields, recsize, strsize = struct.unpack_from('<5I', data, 0)
    base = 20
    strtab = base + rows * recsize
    out: dict[int, str] = {}
    for r in range(rows):
        row = base + r * recsize
        sid = struct.unpack_from('<i', data, row)[0]
        name_off = struct.unpack_from('<i', data, row + 4 * 136)[0]
        end = data.index(b'\x00', strtab + name_off)
        out[sid] = data[strtab + name_off:end].decode('utf-8', 'replace')
    return out


def main(casts_tsv: str, spell_dbc: str, out_tsv: str) -> int:
    names = spell_names(spell_dbc)
    by_entry: dict[int, dict] = {}
    for line in open(casts_tsv, encoding='utf-8'):
        parts = line.rstrip('\n').split('\t')
        if len(parts) < 4:
            continue
        entry, cname, detection, spell_id = (
            int(parts[0]), parts[1], float(parts[2]), int(parts[3]))
        record = by_entry.setdefault(
            entry, {'name': cname, 'detection': detection, 'spells': []})
        record['spells'].append((spell_id, names.get(spell_id, f'spell {spell_id}')))
    rows = []
    for entry in sorted(by_entry):
        record = by_entry[entry]
        resolved = [name for _, name in record['spells']]
        if any(name in HEAL_NAMES for name in resolved):
            role = 'healer'
        elif any(name in CAST_NAMES for name in resolved):
            role = 'caster'
        elif any(name in RANGED_NAMES for name in resolved):
            role = 'ranged'
        else:
            role = 'melee'
        rows.append('\t'.join((
            str(entry), record['name'], role, f'{record["detection"]:g}',
            '; '.join(f'{sid}:{name}' for sid, name in record['spells']),
        )))
    header = (
        '# Mob roles compiled from the live realm (see tools/build_mob_roles.py).'
        ' Columns: entry, name, role, detection_range, casts.'
        ' Role "healer" casts a listed heal; "caster" casts a listed hostile'
        ' spell; "melee" casts only stances/auras/melee procs.'
        ' Entries absent here are treated as melee at runtime.')
    with open(out_tsv, 'w', encoding='utf-8') as handle:
        handle.write(header + '\n')
        handle.write('\n'.join(rows) + '\n')
    counts = {'healer': 0, 'caster': 0, 'ranged': 0, 'melee': 0}
    for line in rows:
        counts[line.split('\t')[2]] += 1
    print(f'wrote {len(rows)} entries ({counts}) to {out_tsv}')
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:4]))
