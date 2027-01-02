"""Build src/wotlkbuddy/combat/brawlers.tsv: 'casters' that can only hurt him in melee.

mob_roles.tsv goes by spell names, so a Rot Hide (Curse of Thule: -3 Stamina)
is a caster there. A creature is a brawler when every realm ability it has
(combat/mob_roles.tsv) either only shifts stats, armor or speed, or reaches no
farther than melee, or is an Earth Shock: cast in an instant by one that walks up
and hits, so Frost Nova and a few steps back stop most of it. Spell.dbc 3.3.5a: RangeIndex 46, Effect 71-73,
EffectApplyAuraName 95-97; SpellRange.dbc: hostile maximum range, field 3.

  python3 tools/extract_brawlers.py
"""
from __future__ import annotations

import struct

from extract_bolt_ranks import ROOT, dbc

AURA_EFFECTS = {6, 27, 35, 119, 128, 129}
STAT_AURAS = {13, 14, 22, 29, 33, 34, 65, 79, 80, 87, 99, 101, 137, 138, 142, 216}
MELEE_YARDS = 5.


EARTH_SHOCK = {8046, 13281, 13728, 15501, 22885, 23114, 25025}     # those the realm's creatures cast


def harmless(row, ranges):
    if 0 < ranges.get(row[46], 0.) <= MELEE_YARDS:
        return True
    return all(effect == 0 or (effect in AURA_EFFECTS and aura in STAT_AURAS)
               for effect, aura in zip(row[71:74], row[95:98]))


def main():
    source = ROOT / 'datadb' / 'realm-source' / 'dbc.tar.gz'
    spells = dbc(source, 'Spell.dbc')
    ranges = {key: struct.unpack('<f', struct.pack('<i', row[3]))[0]
              for key, row in dbc(source, 'SpellRange.dbc').items()}
    combat = ROOT / 'src' / 'wotlkbuddy' / 'combat'
    lines = ['# Creatures listed as casters that only hurt in melee (Spell.dbc), built by '
             'tools/extract_brawlers.py. Columns: entry, name, abilities.']
    for line in (combat / 'mob_roles.tsv').read_text(encoding='utf-8').splitlines():
        cells = line.split('\t')
        if line.startswith('#') or len(cells) < 5 or cells[2] != 'caster' or not cells[4]:
            continue
        numbers = [part.strip().split(':')[0] for part in cells[4].split('; ')]
        if all(n.isdigit() and int(n) in spells and (int(n) in EARTH_SHOCK or harmless(spells[int(n)], ranges)) for n in numbers):
            lines.append('\t'.join((cells[0], cells[1], cells[4])))
    (combat / 'brawlers.tsv').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'{len(lines) - 1} creatures')


if __name__ == '__main__':
    main()
