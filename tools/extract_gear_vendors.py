"""List cloth armor a Mage can buy from spawned vendors, with its Mage score.

Usage: python tools/extract_gear_vendors.py acore_world.sql.gz out.tsv

Score uses the same weights as the addon's armorInfo (bag and worn items):
1 per armor, 20 spell power, 10 intellect, 5 spirit, 3 stamina, 6 spell haste,
6 spell crit.
Only direct copper offers (no extended cost), one per purchase.
"""
import csv
import gzip
import io
import re
import sys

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
        if (int(it['class']) == 4 and int(it['subclass']) == 1 and inv in SLOTS
                and (allowed == -1 or allowed & MAGE) and int(it['BuyCount']) == 1
                and int(it['BuyPrice']) > 0):
            stats = {}
            for k in range(1, 11):
                kind, value = int(it[f'stat_type{k}']), int(it[f'stat_value{k}'])
                if value and kind in WEIGHTS:
                    stats[kind] = stats.get(kind, 0) + value
            score = int(it['armor']) + sum(WEIGHTS[k] * v for k, v in stats.items())
            items[int(it['entry'])] = (it['name'], SLOTS[inv], int(it['RequiredLevel']),
                                       int(it['ItemLevel']), int(it['BuyPrice']), int(it['armor']), score)
    spawned = {int(c['id']) for c in data['creature']}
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
    print(f'{len(rows)} cloth offers from {len({r[0] for r in rows})} vendors')


if __name__ == '__main__':
    main(*sys.argv[1:3])
