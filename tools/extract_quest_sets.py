"""Build quest_sets.tsv: quest items made by using one of several pieces with all of them in the bags.

Reads datadb/realm-source: item_template (what using a piece casts), quest_template (what the
quest wants) and Spell.dbc (the pieces a spell takes and what it makes).
"""
import gzip
import re
import struct
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT/'datadb'/'realm-source'
OUT = ROOT/'src'/'wotlkbuddy'/'questing'/'quest_sets.tsv'
REAGENT, EFFECT, MADE, CREATE_ITEM = 52, 71, 107, 24
FIELD = re.compile(r"'(?:[^'\\]|\\.|'')*'|[^,()]+")
ROW = re.compile(r"\((?:[^()']|'(?:[^'\\]|\\.|'')*')*\)")


def tables(wanted):
    columns, rows, table = {}, {t: [] for t in wanted}, None
    with gzip.open(SOURCE/'acore_world.sql.gz', 'rt', encoding='utf-8', errors='replace') as lines:
        for line in lines:
            if made := re.match(r'CREATE TABLE `(\w+)`', line):
                table = made[1]
                columns[table] = []
            elif line.startswith('  `') and table in wanted:
                columns[table].append(line.split('`')[1])
            elif table in wanted and (line.startswith('(') or line.startswith('INSERT')):
                body = line[line.index('VALUES')+6:] if 'VALUES' in line else line
                rows[table] += [dict(zip(columns[table], FIELD.findall(m.group(0)[1:-1]))) for m in ROW.finditer(body)]
    return rows


def recipes():
    """spell -> (what it makes, the pieces it takes)."""
    data = tarfile.open(SOURCE/'dbc.tar.gz').extractfile('dbc/Spell.dbc').read()
    _, count, _, size, _ = struct.unpack_from('<4sIIII', data)
    out = {}
    for n in range(count):
        row = struct.unpack_from(f'<{size//4}i', data, 20+n*size)
        pieces = {i: n for i, n in zip(row[REAGENT:REAGENT+8], row[REAGENT+8:REAGENT+16]) if i > 0}
        if len(pieces) > 1 and row[EFFECT] == CREATE_ITEM:
            out[row[0]] = row[MADE], pieces
    return out


def main():
    rows, made = tables({'item_template', 'quest_template'}), recipes()
    names = {int(i['entry']): i['name'].strip("'").replace("''", "'").replace("\\'", "'") for i in rows['item_template']}
    sets = {}
    for item in rows['item_template']:
        if item['class'] == '12' and (recipe := made.get(int(item['spellid_1']))) and int(item['entry']) in recipe[1]:
            sets[recipe[0]] = recipe[1]
    lines = ['# Quest items made by using one of their pieces with all pieces in the bags (tools/extract_quest_sets.py).',
             '# quest_id\titem\tname\tpiece:how many,...']
    for quest in sorted(rows['quest_template'], key=lambda q: int(q['ID'])):
        for n in range(1, 7):
            item = int(quest[f'RequiredItemId{n}'])
            if item in sets:
                lines.append(f"{quest['ID']}\t{item}\t{names[item]}\t{','.join(f'{i}:{n}' for i, n in sets[item].items())}")
    OUT.write_text('\n'.join(lines)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
