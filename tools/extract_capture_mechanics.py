"""Extract 'subdue and capture' quest mechanics from the realm's own data.

Usage: python tools/extract_capture_mechanics.py acore_world.sql.gz dbc.tar.gz out.tsv

Some quest items are not dropped or picked up: the server makes them when a
creature is worn down and then captured. Investigate the Alchemist Shop
(1960) is one:

  1. read the Cantation of Manifestation near the invisible Rift Spawns
     (item spell 9095; the Rift Spawn's SmartAI, on that spell hitting it,
     removes its invisibility and attacks),
  2. fight a Rift Spawn: it cannot drop below 1 HP (SmartAI 'set
     invincibility HP') and stuns itself there,
  3. use the Chest of Containment Coffers beside it (item spell 9082 summons
     the Containment Coffer object),
  4. click the Containment Coffer: its SmartAI sets data on the Rift Spawn
     within 5 yards, which then casts 9010 and summons the Filled
     Containment Coffer object,
  5. loot the Filled Containment Coffer (its loot is the quest item).

None of this is written per quest. The chain is followed backwards from any
quest item that is the loot of an object a creature summons when data is set
on it, through the object that sets the data, the item that summons that
object, the creature's lowest HP and the item that makes it visible. Other
quests built from the same pieces get the same rows.

Row (tab separated):
  item target target_name weaken_hp reveal_item reveal_radius capture_item
  capture_object capture_object_name capture_reach result_object result_object_name
(reveal_item 0 when the creature is always visible.)
"""
import struct
import sys
import tarfile

import extract_elite_patrols as dump

SMART_CREATURE, SMART_GAMEOBJECT = '0', '1'
EVENT_SPELLHIT, EVENT_LINK, EVENT_DATA_SET, EVENT_GOSSIP_HELLO = '8', '61', '38', '64'
ACTION_CAST, ACTION_REMOVE_AURA, ACTION_INVINCIBLE_HP, ACTION_SET_DATA = '11', '28', '42', '45'
TARGET_CLOSEST_CREATURE = '19'
SUMMON_OBJECT_EFFECTS = (50, 76)     # trans door, summon object wild
CHEST = '3'


def spells(dbc_tar):
    """Spell id -> (effects, misc values, radius yards of effect 0) from Spell.dbc."""
    with tarfile.open(dbc_tar) as archive:
        data = archive.extractfile('dbc/Spell.dbc').read()
        radius_data = archive.extractfile('dbc/SpellRadius.dbc').read()
    _, count, _, size, _ = struct.unpack('<4s4I', data[:20])
    _, rcount, _, rsize, _ = struct.unpack('<4s4I', radius_data[:20])
    radii = {}
    for i in range(rcount):
        rid, yards = struct.unpack_from('<If', radius_data, 20 + i * rsize)
        radii[rid] = yards
    out = {}
    for i in range(count):
        row = struct.unpack_from('<234I', data, 20 + i * size)
        out[row[0]] = (row[71:74], row[110:113], radii.get(row[92], 0.0))
    return out


def chains(scripts):
    """(source_type, entry, event row) -> every action row linked to it."""
    by_id = {(r['source_type'], r['entryorguid'], r['id']): r for r in scripts}
    for r in scripts:
        if r['event_type'] == EVENT_LINK:
            continue
        actions, row, seen = [r], r, set()
        while row['link'] not in ('0', '') and row['link'] not in seen:
            seen.add(row['link'])
            row = by_id.get((r['source_type'], r['entryorguid'], row['link']))
            if row is None:
                break
            actions.append(row)
        yield r, actions


def main(source, dbc_tar, target):
    dump.TABLES = {'smart_scripts', 'gameobject_template', 'gameobject_loot_template',
                   'item_template', 'creature_template'}
    tables = dump.tables(source)
    spell = spells(dbc_tar)
    chest_loot = {r['data1']: r['entry'] for r in tables['gameobject_template'] if r['type'] == CHEST}
    loot_items = {}
    for r in tables['gameobject_loot_template']:
        loot_items.setdefault(r['entry'], set()).add(r['item'])
    item_spells = {}
    for r in tables['item_template']:
        for n in range(1, 6):
            if r.get(f'spellid_{n}', '0') not in ('0', '', '-1'):
                item_spells.setdefault(int(r[f'spellid_{n}']), []).append(r['entry'])
    names = {r['entry']: r['name'] for r in tables['creature_template']}
    object_names = {r['entry']: r['name'] for r in tables['gameobject_template']}

    def summoned_objects(spell_id):
        effects, misc, _ = spell.get(int(spell_id), ((), (), 0))
        return {str(m) for e, m in zip(effects, misc) if e in SUMMON_OBJECT_EFFECTS and m}

    def summoning_items(go):
        return sorted(i for s, items in item_spells.items() if go in summoned_objects(s) for i in items)

    creature_chains = {}
    clicks = {}           # creature -> (button object, reach)
    for event, actions in chains(tables['smart_scripts']):
        if event['source_type'] == SMART_CREATURE:
            creature_chains.setdefault(event['entryorguid'], []).append((event, actions))
        elif event['source_type'] == SMART_GAMEOBJECT and event['event_type'] == EVENT_GOSSIP_HELLO:
            for a in actions:
                if a['action_type'] == ACTION_SET_DATA and a['target_type'] == TARGET_CLOSEST_CREATURE:
                    clicks[a['target_param1']] = (event['entryorguid'], a['target_param2'] or '5')
    rows = set()
    for creature, found in creature_chains.items():
        if creature not in clicks:
            continue
        button, reach = clicks[creature]
        capture_items = summoning_items(button)
        weaken = next((a['action_param1'] for _, acts in found for a in acts
                       if a['action_type'] == ACTION_INVINCIBLE_HP), '0')
        reveal_item, reveal_radius = '0', '0'
        for event, acts in found:
            if event['event_type'] == EVENT_SPELLHIT and any(
                    a['action_type'] == ACTION_REMOVE_AURA for a in acts):
                items = item_spells.get(int(event['event_param1']), [])
                if items:
                    reveal_item = items[0]
                    reveal_radius = '%.0f' % spell[int(event['event_param1'])][2]
        for event, acts in found:
            if event['event_type'] != EVENT_DATA_SET:
                continue
            for a in acts:
                if a['action_type'] != ACTION_CAST:
                    continue
                for result in summoned_objects(a['action_param1']):
                    loot = next((loot for loot, go in chest_loot.items() if go == result), None)
                    for item in sorted(loot_items.get(loot, ())):
                        for capture in capture_items:
                            rows.add((item, creature, names.get(creature, ''), weaken, reveal_item,
                                      reveal_radius, capture, button, object_names.get(button, ''),
                                      reach, result, object_names.get(result, '')))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# Subdue-and-capture quest items (tools/extract_capture_mechanics.py)\n')
        out.write('# item\ttarget\ttarget_name\tweaken_hp\treveal_item\treveal_radius\t'
                  'capture_item\tcapture_object\tcapture_object_name\tcapture_reach\t'
                  'result_object\tresult_object_name\n')
        for row in sorted(rows, key=lambda r: (int(r[0]), int(r[1]))):
            out.write('\t'.join(row) + '\n')
    print(f'{len(rows)} capture rows')


if __name__ == '__main__':
    main(*sys.argv[1:4])
