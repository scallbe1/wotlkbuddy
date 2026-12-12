"""Extract quest mechanics the realm catalog does not carry.

Usage: python tools/extract_quest_mechanics.py acore_world.sql.gz out.tsv

Rows (tab separated):
  O  go_entry map x y z           spawn of a quest-giver/receiver gameobject
  R  quest item count             reward item of a quest given by a gameobject
  S  quest creature x y z src_type src_entry
                                  a creature the server summons when that quest is
                                  rewarded (SmartAI event 20, actions 12 and 107)
"""
import csv
import gzip
import io
import re
import sys

INSERT = re.compile(r'^INSERT INTO `(\w+)` VALUES ')


def tuples(line):
    """Values of one extended INSERT, SQL strings unescaped."""
    body = line[line.index('VALUES ') + 7:].rstrip().rstrip(';')
    depth, start, quoted, escape = 0, None, False, False
    for i, ch in enumerate(body):
        if quoted:
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == "'":
                quoted = False
            continue
        if ch == "'":
            quoted = True
        elif ch == '(':
            if depth == 0:
                start = i + 1
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth == 0:
                yield next(csv.reader(io.StringIO(body[start:i]), quotechar="'", escapechar='\\'))


def main(source, target):
    tables = {'gameobject_queststarter', 'gameobject_questender', 'gameobject', 'quest_template',
              'smart_scripts', 'creature_summon_groups'}
    columns, rows, current = {}, {t: [] for t in tables}, None
    with gzip.open(source, 'rt', encoding='utf-8', errors='replace') as dump:
        for line in dump:
            if line.startswith('CREATE TABLE `'):
                current = line.split('`')[1]
                if current in tables:
                    columns[current] = []
                continue
            if current in columns and line.startswith('  `'):
                columns[current].append(line.split('`')[1])
                continue
            match = INSERT.match(line)
            if match and match.group(1) in tables:
                rows[match.group(1)].extend(tuples(line))

    def named(table):
        return [dict(zip(columns[table], r)) for r in rows[table]]

    object_quests = {}
    for table in ('gameobject_queststarter', 'gameobject_questender'):
        for r in named(table):
            object_quests.setdefault(int(r['id']), set()).add(int(r['quest']))
    out = []
    for r in named('gameobject'):
        if int(r['id']) in object_quests:
            out.append(('O', r['id'], r['map'], r['position_x'], r['position_y'], r['position_z']))
    given = {q for qs in object_quests.values() for q in qs}
    for r in named('quest_template'):
        if int(r['ID']) in given:
            for n in range(1, 5):
                if int(r[f'RewardItem{n}']):
                    out.append(('R', r['ID'], r[f'RewardItem{n}'], r[f'RewardAmount{n}']))
    groups = {}
    for r in named('creature_summon_groups'):
        groups.setdefault((r['summonerId'], r['summonerType'], r['groupId']), []).append(r)
    for r in named('smart_scripts'):
        if r['event_type'] != '20' or r['event_param1'] == '0':
            continue
        quest, source = r['event_param1'], (r['source_type'], r['entryorguid'])
        if r['action_type'] == '107':
            for g in groups.get((r['entryorguid'], r['source_type'], r['action_param1']), ()):
                out.append(('S', quest, g['entry'], g['position_x'], g['position_y'],
                            g['position_z'], *source))
        elif r['action_type'] == '12' and float(r['target_x'] or 0):
            out.append(('S', quest, r['action_param1'], r['target_x'], r['target_y'],
                        r['target_z'], *source))
    with open(target, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('# O go map x y z | R quest item count | S quest creature x y z src_type src_entry'
                     '  (AzerothCore world dump)\n')
        for row in sorted(set(out)):
            handle.write('\t'.join(row) + '\n')
    kinds = [r[0] for r in out]
    print({k: kinds.count(k) for k in 'ORS'})


if __name__ == '__main__':
    main(*sys.argv[1:3])
