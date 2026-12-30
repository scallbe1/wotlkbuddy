"""List cloth armor and wands a Mage can buy from spawned vendors, with its Mage score.

Usage: python tools/extract_gear_vendors.py acore_world.sql.gz out.tsv

Score uses the same weights as the addon's armorInfo (bag and worn items):
1 per armor, 20 spell power, 10 intellect, 5 spirit, 3 stamina, 6 spell haste,
6 spell crit,
10 per point of damage per second on a wand.
Only direct copper offers (no extended cost), one per purchase. Nothing that wants a PvP
rank or a standing with a faction: the vendor shows the price and refuses the sale (live
20261230-035911: Sergeant Ba'sha's Sergeant's Cloak, twice). Vendors whom the realm hides
from a leveling character are left out as in remove_absent_npcs.py.
"""
import csv
import gzip
import io
import re
import sys

from remove_absent_npcs import absent

EARNED = ('requiredhonorrank', 'RequiredCityRank', 'RequiredReputationFaction', 'requiredspell')
TABLES = ('item_template', 'npc_vendor', 'creature_template', 'creature')
# InventoryType -> equipment slot (the addon's armorSlots); robes are chests.
SLOTS = {1: 1, 3: 3, 5: 5, 20: 5, 6: 6, 7: 7, 8: 8, 9: 9, 10: 10, 16: 15}
WEIGHTS = {45: 20, 5: 10, 6: 5, 7: 3, 30: 6, 21: 6}
MAGE = 128


def columns(dump):
    found, table, cols = {}, None, []
    for line in dump:
        m = re.match(r'CREATE TABLE `([a-z_]+)` \(', line)
        if m:
            table, cols = m.group(1), []
            continue
        if table:
            c = re.match(r'  `([^`]+)`', line)
            if c:
                cols.append(c.group(1))
            elif line.startswith(')'):
                if table in TABLES:
                    found[table] = cols
                table = None
    return found


def tuples(values):
    """Split 'INSERT ... VALUES (..),(..);' into rows of strings (None for NULL)."""
    rows, row, field, quoted, i, n = [], [], [], False, 0, len(values)
    while i < n:
        ch = values[i]
        if quoted:
            if ch == '\\':
                field.append(values[i + 1]); i += 2; continue
            if ch == "'":
                quoted = False
            else:
                field.append(ch)
        elif ch == "'":
            quoted = True
        elif ch == '(':
            row, field = [], []
        elif ch in ',)':
            if row is not None:
                text = ''.join(field)
                row.append(None if text == 'NULL' else text)
                field = []
                if ch == ')':
                    rows.append(row); row = None
        elif row is not None:
            field.append(ch)
        i += 1
    return rows


def main(source, target):
    with gzip.open(source, 'rt', encoding='utf-8', errors='replace') as dump:
        cols = columns(dump)
    data = {t: [] for t in TABLES}
    with gzip.open(source, 'rt', encoding='utf-8', errors='replace') as dump:
        for line in dump:
            m = re.match(r'INSERT INTO `([a-z_]+)` VALUES ', line)
            if m and m.group(1) in TABLES:
                names = cols[m.group(1)]
                for row in tuples(line[m.end():]):
                    data[m.group(1)].append(dict(zip(names, row)))
    items = {}
    for it in data['item_template']:
        inv = int(it['InventoryType'])
        allowed = int(it['AllowableClass'])
        kind = (int(it['class']), int(it['subclass']))
        wand = kind == (2, 19)
        if ((wand or kind == (4, 1) and inv in SLOTS)
                and (allowed == -1 or allowed & MAGE) and int(it['BuyCount']) == 1
                and int(it['BuyPrice']) > 0 and not any(int(it[k]) for k in EARNED)):
            stats = {}
            for k in range(1, 11):
                stat, value = int(it[f'stat_type{k}']), int(it[f'stat_value{k}'])
                if value and stat in WEIGHTS:
                    stats[stat] = stats.get(stat, 0) + value
            score = int(it['armor']) + sum(WEIGHTS[k] * v for k, v in stats.items())
            if wand:
                score += int(10 * (float(it['dmg_min1']) + float(it['dmg_max1'])) / 2 / (int(it['delay']) / 1000) + .5)
            items[int(it['entry'])] = (it['name'], 18 if wand else SLOTS[inv], int(it['RequiredLevel']),
                                       int(it['ItemLevel']), int(it['BuyPrice']), int(it['armor']), score)
    spawned = {int(c['id']) for c in data['creature']} - {a[0] for a in absent(source)}
    names = {int(c['entry']): (c['name'], int(c['faction'])) for c in data['creature_template']}
    rows = set()
    for v in data['npc_vendor']:
        entry, item = int(v['entry']), int(v['item'])
        if int(v['ExtendedCost']) == 0 and item in items and entry in spawned and entry in names:
            name, slot, req, ilvl, price, armor, score = items[item]
            rows.add((entry, names[entry][0], names[entry][1], item, name, slot, req, ilvl, price, armor, score))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        w = csv.writer(out, delimiter='\t', lineterminator='\n')
        w.writerow(('entry', 'name', 'faction', 'item', 'item_name', 'slot', 'required_level',
                    'item_level', 'price', 'armor', 'score'))
        w.writerows(sorted(rows))
    print(f'{len(rows)} offers from {len({r[0] for r in rows})} vendors')


if __name__ == '__main__':
    main(*sys.argv[1:3])
