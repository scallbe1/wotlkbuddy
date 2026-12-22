"""Build src/wotlkbuddy/combat/school_wards.tsv: creatures that ward fire or frost.

A creature whose realm abilities (combat/mob_roles.tsv) include a spell it puts
on itself or a friend that makes it immune to, or absorbs, fire or frost but
not both. Spell.dbc 3.3.5a: Effect 71-73, EffectImplicitTargetA 86-88,
EffectApplyAuraName 95-97, EffectMiscValue 110-112. Aura 39 is school
immunity, 69 school absorb; school mask 4 is fire, 16 frost.

  python3 tools/extract_school_wards.py
"""
from __future__ import annotations

from extract_bolt_ranks import ROOT, dbc

FIRE, FROST = 4, 16
OWN_SIDE = {1, 21}      # caster, one friend


def warded(row):
    for k in range(3):
        school = row[110 + k] & (FIRE | FROST)
        if (row[71 + k] == 6 and row[95 + k] in (39, 69) and row[86 + k] in OWN_SIDE
                and school in (FIRE, FROST)):
            return 'fire' if school == FIRE else 'frost'
    return None


def main():
    spells = dbc(ROOT / 'datadb' / 'realm-source' / 'dbc.tar.gz', 'Spell.dbc')
    combat = ROOT / 'src' / 'wotlkbuddy' / 'combat'
    lines = ['# Creatures that ward one school (realm SmartAI spells, Spell.dbc), built by '
             'tools/extract_school_wards.py. Columns: entry, name, school, spell.']
    for line in (combat / 'mob_roles.tsv').read_text(encoding='utf-8').splitlines():
        cells = line.split('\t')
        if line.startswith('#') or len(cells) < 5 or not cells[0].isdigit():
            continue
        found = {}
        for ability in cells[4].split(';'):
            number = ability.strip().split(':')[0]
            school = warded(spells[int(number)]) if number.isdigit() and int(number) in spells else None
            if school:
                found[school] = ability.strip()
        if len(found) == 1:     # both schools warded: no better bolt to pick
            (school, spell), = found.items()
            lines.append(f'{cells[0]}\t{cells[1]}\t{school}\t{spell}')
    (combat / 'school_wards.tsv').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'{len(lines) - 1} creatures')


if __name__ == '__main__':
    main()
