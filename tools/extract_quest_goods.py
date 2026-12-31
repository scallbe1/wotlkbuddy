"""Build quest_goods.tsv (what a quest asks for and somebody sells) and recipes.tsv (what teaches Alchemy)."""
from collections import defaultdict

from extract_quest_sets import ROOT, tables

SRC = ROOT/'src'/'wotlkbuddy'
DEAREST = 10000           # copper apiece
ALCHEMY, RECIPE = '171', '9'


def plain(name):
    return name.strip("'").replace("''", "'").replace("\\'", "'")


def main():
    rows = tables({'quest_template', 'item_template', 'npc_vendor', 'creature'})
    items = {i['entry']: i for i in rows['item_template']}
    placed = {r['id'] for r in rows['creature']}
    wanted = {q[f'RequiredItemId{n}'] for q in rows['quest_template'] for n in range(1, 7)}-{'0'}
    sellers = defaultdict(set)
    for r in rows['npc_vendor']:            # never sold out, and for money alone
        if r['item'] in wanted and r['maxcount'] == r['ExtendedCost'] == '0' and r['entry'] in placed:
            sellers[r['item']].add(int(r['entry']))
    lines = ['# Quest items that somebody sells (tools/extract_quest_goods.py).', '# item\tname\tcopper\tsellers']
    for item in sorted(sellers, key=int):
        price = int(items[item]['BuyPrice'])//max(1, int(items[item]['BuyCount']))
        if 0 < price <= DEAREST and items[item]['BuyCount'] == '1':
            lines.append(f"{item}\t{plain(items[item]['name'])}\t{price}\t{','.join(map(str, sorted(sellers[item])))}")
    (SRC/'questing'/'quest_goods.tsv').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    lines = ['# Items that teach Alchemy (tools/extract_quest_goods.py).', '# item\tname\tskill']
    lines += [f"{i['entry']}\t{plain(i['name'])}\t{i['RequiredSkillRank']}"
              for i in sorted(rows['item_template'], key=lambda i: int(i['entry']))
              if i['class'] == RECIPE and i['RequiredSkill'] == ALCHEMY]
    (SRC/'professions'/'recipes.tsv').write_text('\n'.join(lines)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
