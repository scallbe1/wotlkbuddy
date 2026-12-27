"""List quests that need a group or other players: Group, Dungeon, Raid, Heroic, PvP and battlegrounds.

Usage: python tools/extract_group_quests.py acore_world.sql.gz out.tsv
QuestInfo.dbc: 1 Group, 41 PvP, 62 Raid, 81 Dungeon, 85 Heroic, 88 Raid (10), 89 Raid (25).
"""
import gzip
import re
import sys

GROUP_INFO = {1, 41, 62, 81, 85, 88, 89}
# Zones and sorts of the battlegrounds: Alterac Valley, Warsong Gulch, Arathi Basin, Eye of the Storm,
# Strand of the Ancients, Isle of Conquest, and the 'Battlegrounds' heading of the quest log.
BATTLEGROUNDS = {2597, 3277, 3358, 3820, 4384, 4710, -25}
ROW = re.compile(r"\((\d+),\d+,-?\d+,\d+,(-?\d+),(\d+),")
TITLED = re.compile(r"\((\d+),[^']*'(?:Fight for|Past Victories in|Past Efforts in) Warsong Gulch'")


def main(source, target):
    rows = []
    with gzip.open(source, 'rt', encoding='utf-8', errors='replace') as dump:
        for line in dump:
            if line.startswith('INSERT INTO `quest_template` VALUES'):
                rows += [(int(a), int(b) if int(b) in GROUP_INFO else 41) for a, sort, b in ROW.findall(line)
                         if int(b) in GROUP_INFO or int(sort) in BATTLEGROUNDS]
                rows += [(int(a), 41) for a in TITLED.findall(line)]
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# quest_id\tQuestInfoID  (1 Group, 41 PvP or battleground, 62 Raid, 81 Dungeon, 85 Heroic, 88/89 Raid)\n')
        out.writelines(f'{q}\t{i}\n' for q, i in sorted(rows))
    print(f'{len(rows)} group and PvP quests')


if __name__ == '__main__':
    main(*sys.argv[1:3])
