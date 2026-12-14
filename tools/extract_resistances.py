"""Build src/wotlkbuddy/combat/resistances.tsv from the realm's world database.

Reads creature_template_resistance from acore_world.sql.gz (the realm dump
the other realm tools use) and keeps, for every creature with a fire, frost or
arcane resistance, those three values. Combat prefers the school a creature
resists least, so a Mage does not keep casting into a resistance the realm
gave it.

Usage: python tools/extract_resistances.py datadb/realm-source/acore_world.sql.gz \
           src/wotlkbuddy/combat/resistances.tsv
"""
import gzip
import re
import sys

SCHOOLS = {2: 'fire', 4: 'frost', 6: 'arcane'}


def resistances(source):
    found = {}
    for line in gzip.open(source, 'rt', errors='replace'):
        m = re.match(r"INSERT INTO `creature_template_resistance` VALUES ", line)
        if not m:
            continue
        for row in re.findall(r"\((\d+),(\d+),(-?\d+),", line[m.end():]):
            entry, school, value = map(int, row)
            if school in SCHOOLS and value:
                found.setdefault(entry, {})[SCHOOLS[school]] = value
    return found


def main(source, target):
    rows = resistances(source)
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# Creature resistances from the realm (creature_template_resistance), built by '
                  'tools/extract_resistances.py. Columns: entry, fire, frost, arcane.\n')
        for entry in sorted(rows):
            r = rows[entry]
            out.write(f"{entry}\t{r.get('fire', 0)}\t{r.get('frost', 0)}\t{r.get('arcane', 0)}\n")
    print(f'{len(rows)} creatures with fire, frost or arcane resistance')


if __name__ == '__main__':
    main(*sys.argv[1:3])
