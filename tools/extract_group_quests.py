"""List quests that need a group: QuestInfoID Group, Dungeon, Raid or Heroic.

Usage: python tools/extract_group_quests.py acore_world.sql.gz out.tsv
QuestInfo.dbc: 1 Group, 62 Raid, 81 Dungeon, 85 Heroic, 88 Raid (10), 89 Raid (25).
"""
import gzip
import re
import sys

GROUP_INFO = {1, 62, 81, 85, 88, 89}
ROW = re.compile(r"\((\d+),\d+,-?\d+,\d+,-?\d+,(\d+),")


def main(source, target):
    rows = []
    with gzip.open(source, 'rt', encoding='utf-8', errors='replace') as dump:
        for line in dump:
            if line.startswith('INSERT INTO `quest_template` VALUES'):
                rows += [(int(a), int(b)) for a, b in ROW.findall(line) if int(b) in GROUP_INFO]
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# quest_id\tQuestInfoID  (1 Group, 62 Raid, 81 Dungeon, 85 Heroic, 88/89 Raid)\n')
        out.writelines(f'{q}\t{i}\n' for q, i in sorted(rows))
    print(f'{len(rows)} group quests')


if __name__ == '__main__':
    main(*sys.argv[1:3])
