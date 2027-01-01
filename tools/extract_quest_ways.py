"""Extract how each open quest row can be done: which creatures, which objects, which merchants.

Usage: python tools/extract_quest_ways.py acore_world.sql.gz dbc.tar.gz out.tsv [QuestObjectSpawns.realm.tsv]

With the last one, the places of every object named here are added to that table.

One line per numeric row of every quest that is not a dungeon, raid or group
quest: quest, way, id, count, sources, name. The id is what the quest counts
(a creature, an item or an object); the sources are what he goes to for it:
  kill   creatures whose death counts
  loot   creatures that drop the item, the likely ones
  pick   objects that hold the item
  click  objects to use
  buy    merchants that sell the item
  fetch  creatures that drop an item he needs first and the journal does not list
  find   objects that hold such an item
Objects carry the name his cursor shows ("19541=Deepmoss Eggs"). The name in the
last column is the journal's own text for the row, without its count. Rows no such
source serves (use an item, talk, escort) are left out: they need more than this.

Of the creatures that would do, only those of the quest's own zone are listed, and
of these the lowest levels that together stand there often enough for the count
(the operator: 'only kill them in the same zone and the lowest level ones').
"""
from collections import defaultdict
from pathlib import Path
import struct
import sys
import tarfile

import extract_elite_patrols as sql

WORLD = {0, 1, 530, 571}
NOT_SOLO = {1, 62, 81, 85, 88, 89}
NON_ATTACKABLE = 0x2 | 0x100 | 0x2000000
CHEST, GOOBER, QUESTGIVER, BUTTON = 3, 10, 2, 1
LIKELY = .1         # a source this much worse than the best one is not worth a trip
MOST = 30


def num(value):
    return int(float(value or 0))


def chances(rows, references, depth=0):
    """(item, chance) of a loot table, through its reference tables."""
    for r in rows:
        chance = abs(float(r['chance'] or 0)) or 100./max(1, len(rows))
        reference = num(r['reference'])
        if reference:
            if depth < 5:
                for item, inner in chances(references[reference], references, depth+1):
                    yield item, chance*inner/100
        else:
            yield num(r['item']), chance


def dropped(templates, loot_key, tables, references, wanted, here):
    owners, out = defaultdict(list), defaultdict(dict)
    for t in templates:
        if num(t['entry']) in here and num(t[loot_key]):
            owners[num(t[loot_key])].append(num(t['entry']))
    by_table = defaultdict(list)
    for r in tables:
        by_table[num(r['entry'])].append(r)
    for table, entries in owners.items():
        for item, chance in chances(by_table.get(table, ()), references):
            if item in wanted:
                for entry in entries:
                    out[item][entry] = max(chance, out[item].get(entry, 0))
    return out


def likely(found):
    best = max(found.values())
    return [e for e, c in sorted(found.items(), key=lambda p: (-p[1], p[0])) if c >= best*LIKELY][:MOST]


def zones(path):
    """Area id -> (map, west, east, north, south) of its world map (WorldMapArea.dbc)."""
    with tarfile.open(path) as tar:
        member = next(n for n in tar.getnames() if n.casefold().endswith('worldmaparea.dbc'))
        data = tar.extractfile(member).read()
    _, count, _, size, _ = struct.unpack('<4s4I', data[:20])
    rows = (struct.unpack_from('<4i4f', data, 20+i*size) for i in range(count))
    return {r[2]: (r[1], *r[4:8]) for r in rows if r[2]}


def in_zone(spawns, zone):
    kind, west, east, north, south = zone
    return [s for s in spawns if s[0] == kind and south <= s[1] <= north and east <= s[2] <= west]


def best_creatures(entries, count, zone, spawns, creatures):
    if zone is None:
        return entries
    here = {e: len(in_zone(spawns[e], zone)) for e in entries}
    kinds = sorted((num(creatures[e]['minlevel']), e) for e in entries if here[e])
    chosen, standing = [], 0
    for level, entry in kinds:
        if standing >= count and level > chosen[-1][0]:
            break
        chosen.append((level, entry))
        standing += here[entry]
    return [e for _, e in chosen] or entries


def add_places(path, entries, gameobjects):
    """The places of these objects, for those the table does not have yet."""
    with open(path, encoding='utf-8-sig', newline='') as stream:
        lines = stream.read().splitlines()
    known = {num(line.split('\t')[0]) for line in lines}
    new = {(num(g['id']), num(g['map']), *(float(f"{float(g[f'position_{a}']):.6g}") for a in 'xyz'))
           for g in gameobjects if num(g['id']) in entries-known and num(g['map']) in WORLD
           and num(g.get('phasemask') or 1) & 1}
    with open(path, 'w', encoding='utf-8', newline='\n') as stream:
        stream.writelines(line+'\n' for line in sorted(
            lines+['\t'.join(map(str, row)) for row in new], key=lambda s: [float(v) for v in s.split('\t')]))
    print(f'{len(new)} places added')


def main(source, dbc, target, places=None):
    sql.TABLES = {'creature', 'gameobject', 'creature_template', 'gameobject_template', 'item_template',
                  'quest_template', 'creature_loot_template', 'gameobject_loot_template',
                  'reference_loot_template', 'npc_vendor', 'game_event_creature'}
    rows = sql.tables(source)
    visiting = {num(e['guid']) for e in rows['game_event_creature'] if num(e['evententry']) > 0}
    spawns, spans = defaultdict(list), zones(dbc)
    for c in rows['creature']:
        if num(c['guid']) not in visiting:
            spawns[num(c.get('id1') or c['id'])].append(
                (num(c['map']), float(c['position_x']), float(c['position_y'])))
    mobs_here = {num(c.get('id1') or c['id']) for c in rows['creature'] if num(c['map']) in WORLD
                 and num(c['guid']) not in visiting and num(c.get('phasemask') or 1) & 1}
    # Those who come when another dies (extract_death_summons.py): Verog the Dervish.
    table = Path(__file__).resolve().parent.parent/'src/wotlkbuddy/questing/death_summons.tsv'
    mobs_here |= {int(row.split('\t')[0]) for row in table.read_text('utf-8').splitlines() if row[:1].isdigit()}
    objects_here = {num(g['id']) for g in rows['gameobject'] if num(g['map']) in WORLD}
    creatures = {num(t['entry']): t for t in rows['creature_template']}
    objects = {num(t['entry']): t for t in rows['gameobject_template']}
    items = {num(t['entry']): t for t in rows['item_template']}
    # Some named targets also sell or talk to the other side (Prospector Khazgorm).
    fair = {e for e in mobs_here if e in creatures and not num(creatures[e]['unit_flags']) & NON_ATTACKABLE}
    credit = defaultdict(list)
    for entry in sorted(fair):
        for key in ('killcredit1', 'killcredit2'):
            if num(creatures[entry][key]):
                credit[num(creatures[entry][key])].append(entry)
    quests = [q for q in rows['quest_template'] if num(q['questinfoid']) not in NOT_SOLO]
    wanted = {num(q[f'requireditemid{i}']) for q in quests for i in range(1, 7)}-{0}
    wanted |= {num(q[f'itemdrop{i}']) for q in quests for i in range(1, 5)}-{0}
    references = defaultdict(list)
    for r in rows['reference_loot_template']:
        references[num(r['entry'])].append(r)
    loot = dropped([creatures[e] for e in fair], 'lootid', rows['creature_loot_template'], references, wanted, fair)
    held = dropped([o for o in objects.values() if num(o['type']) == CHEST], 'data1',
                   rows['gameobject_loot_template'], references, wanted, objects_here)
    sold = defaultdict(list)
    for r in rows['npc_vendor']:
        if num(r['item']) in wanted and num(r['entry']) in mobs_here and not num(r.get('extendedcost')):
            sold[num(r['item'])].append(num(r['entry']))
    out, clean = [], lambda s: s.replace("\\'", "'").replace("''", "'").replace('\t', ' ').strip()

    def add(quest, way, entry, count, sources, name):
        if way in ('kill', 'loot', 'fetch'):
            sources = best_creatures(sources, count, spans.get(num(quest['questsortid'])), spawns, creatures)
        out.append((num(quest['id']), way, entry, count, '|'.join(
            f"{s}={clean(objects[s]['name'])}" if way in ('pick', 'click', 'find') else str(s) for s in sources), clean(name)))
    for q in quests:
        given = num(q['startitem'])
        for i in range(1, 5):
            entry, count = num(q[f'requirednpcorgo{i}']), num(q[f'requirednpcorgocount{i}'])
            text = clean(q[f'objectivetext{i}'])
            if entry > 0 and count and entry in creatures:
                # His own item gives the credit when the text says something else than a kill.
                others = credit.get(entry, [])
                name = text or clean(creatures[entry]['name'])+' slain'
                killed = not text or any(w in text.casefold() for w in ('slain', 'killed', 'defeat', 'destroyed'))
                sources = ([entry] if entry in fair else [])+others
                if sources and killed and not (given and text):
                    add(q, 'kill', entry, count, sources[:MOST], name)
            elif entry < 0 and count and -entry in objects_here and num(
                    objects[-entry]['type']) in (GOOBER, CHEST, BUTTON, QUESTGIVER):
                add(q, 'click', -entry, count, [-entry], text or objects[-entry]['name'])
        for i in range(1, 7):
            item, count = num(q[f'requireditemid{i}']), num(q[f'requireditemcount{i}'])
            if not item or not count or item == given or item not in items:
                continue
            name = items[item]['name']
            if loot.get(item):
                add(q, 'loot', item, count, likely(loot[item]), name)
            if held.get(item):
                add(q, 'pick', item, count, likely(held[item]), name)
            if sold.get(item):
                add(q, 'buy', item, count, sorted(set(sold[item]))[:MOST], name)
        listed = {given, *(num(q[f'requireditemid{i}']) for i in range(1, 7))}
        for i in range(1, 5):
            item, count = num(q[f'itemdrop{i}']), num(q[f'itemdropquantity{i}']) or 1
            if not item or item in listed or item not in items:
                continue
            if loot.get(item):
                add(q, 'fetch', item, count, likely(loot[item]), items[item]['name'])
            if held.get(item):
                add(q, 'find', item, count, likely(held[item]), items[item]['name'])
    with open(target, 'w', encoding='utf-8', newline='\n') as stream:
        stream.write('# How the rows of a quest can be done (tools/extract_quest_ways.py)\n'
                     '# quest\tway\tid\tcount\tsources\tname in the journal\n')
        stream.writelines('\t'.join(map(str, row))+'\n' for row in sorted(set(out)))
    if places:
        add_places(places, {num(s.partition('=')[0]) for r in out if r[1] in ('pick', 'click', 'find')
                            for s in r[4].split('|')}, rows['gameobject'])
    print(f'{len(out)} rows for {len({r[0] for r in out})} quests')


if __name__ == '__main__':
    main(*sys.argv[1:5])
