"""Build event_creatures.tsv: creatures the realm spawns only while a world event runs."""
from collections import defaultdict

from extract_quest_sets import ROOT, tables

OUT = ROOT/'src'/'wotlkbuddy'/'questing'/'event_creatures.tsv'


def main():
    rows = tables({'game_event', 'game_event_creature', 'creature'})
    names = {int(e['eventEntry']): e['description'].strip("'").replace("''", "'").replace("\\'", "'")
             for e in rows['game_event']}
    event = {int(r['guid']): int(r['eventEntry']) for r in rows['game_event_creature']}
    spawns = defaultdict(set)
    for spawn in rows['creature']:
        spawns[int(spawn['id'])].add(max(0, event.get(int(spawn['guid']), 0)))
    lines = ['# Creatures that are there only during a world event (tools/extract_event_creatures.py).',
             '# entry\tevent']
    lines += [f'{entry}\t{names.get(min(events), min(events))}' for entry, events in sorted(spawns.items())
              if 0 not in events]
    OUT.write_text('\n'.join(lines)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
