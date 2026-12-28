"""Build realm_vendors.tsv: every creature the realm lets sell (and so buy) something."""
from extract_quest_sets import ROOT, tables

OUT = ROOT/'src'/'wotlkbuddy'/'questing'/'realm_vendors.tsv'
VENDOR = 0x80


def main():
    rows = tables({'creature_template', 'creature', 'npc_vendor'})
    placed = {r['id'] for r in rows['creature']}
    selling = {r['entry'] for r in rows['npc_vendor']}
    lines = ['# Whoever has a shop, and buys what he sells (tools/extract_vendors.py).', '# entry\tname\tfaction']
    lines += [f"{t['entry']}\t{t['name'].strip(chr(39)).replace(chr(39)*2, chr(39)).replace(chr(92)+chr(39), chr(39))}\t{t['faction']}"
              for t in sorted(rows['creature_template'], key=lambda t: int(t['entry']))
              if int(t['npcflag']) & VENDOR and t['entry'] in placed and t['entry'] in selling]
    OUT.write_text('\n'.join(lines)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
