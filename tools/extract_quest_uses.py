"""Extract how a quest's own item is used, and whom a quest wants talked to.

Usage: python tools/extract_quest_uses.py acore_world.sql.gz dbc.tar.gz out.tsv

One line per way: quest, how, item, where or whom, what it calls up, what it uses up.
  at      use the item standing there: map:x:y:z:yards, any of these places
  on      use it on one of these creatures, alive
  corpse  use it on one of these creatures, dead
  mix     use it once what it uses up (item:count) is in the bags
  talk    open one of these creatures and choose what it offers (no item)
From Spell.dbc (spell focus, target, what it makes or summons), the spell target
conditions, and the SmartAI scripts that answer the spell or the gossip.
"""
from collections import defaultdict
import struct
import sys
import tarfile

import extract_elite_patrols as sql
from extract_quest_ways import NOT_SOLO, WORLD, num

FOCUS_OBJECT = 8
UNSELECTABLE, TRIGGER = 0x2000000, 128
SELECTED = {6, 21, 25, 35, 45, 53, 57, 77}      # spell targets that take the unit he has selected
CREATE, SUMMON, SEND_EVENT, TRIGGERS = (24, 59, 157), 28, 61, (64, 142, 148, 151, 160)
CREDIT, CREDIT_GROUP = 90, 134
MOST = 24


class Spells:
    def __init__(self, path):
        with tarfile.open(path) as tar:
            member = next(n for n in tar.getnames() if n.casefold().endswith('/spell.dbc'))
            data = tar.extractfile(member).read()
        _, count, fields, size, _ = struct.unpack('<4s4I', data[:20])
        self.rows = {}
        for i in range(count):
            row = struct.unpack_from(f'<{fields}i', data, 20+i*size)
            self.rows[row[0]] = row

    def chain(self, spell, seen=()):
        """The spell and those it sets off."""
        row = self.rows.get(spell)
        if row is None or spell in seen:
            return
        yield row
        for other in row[116:119]:
            if other:
                yield from self.chain(other, (*seen, spell))


def main(source, dbc, target):
    sql.TABLES = {'creature', 'gameobject', 'creature_template', 'gameobject_template', 'item_template',
                  'quest_template', 'smart_scripts', 'conditions', 'event_scripts'}
    rows, spells = sql.tables(source), Spells(dbc)
    items = {num(t['entry']): t for t in rows['item_template']}
    creatures = {num(t['entry']): t for t in rows['creature_template']}
    spots, object_spots = defaultdict(list), defaultdict(list)
    for table, key, out in (('creature', 'id1', spots), ('gameobject', 'id', object_spots)):
        for c in rows[table]:
            if num(c['map']) in WORLD and num(c.get('phasemask') or 1) & 1:
                out[num(c.get(key) or c['id'])].append((num(c['map']), *(
                    round(float(c[f'position_{a}']), 1) for a in 'xyz')))
    focus = defaultdict(list)
    for t in rows['gameobject_template']:
        if num(t['type']) == FOCUS_OBJECT:
            focus[num(t['data0'])] += [(*s, num(t['data1']) or 5) for s in object_spots[num(t['entry'])]]
    called = defaultdict(set)
    for e in rows['event_scripts']:
        if num(e['command']) == 10:
            called[num(e['id'])].add(num(e['datalong']))
    aimed, dead = defaultdict(set), set()
    for c in rows['conditions']:
        if num(c['sourcetypeorreferenceid']) in (13, 17):
            spell, kind = num(c['sourceentry']), num(c['conditiontypeorreference'])
            if kind == 31 and num(c['conditionvalue1']) in (3, 5):
                aimed[spell].add((num(c['conditionvalue1']), num(c['conditionvalue2'])))
            elif kind == 36 and num(c['negativecondition']):
                dead.add(spell)
    scripts = defaultdict(list)
    for r in rows['smart_scripts']:
        scripts[(num(r['source_type']), num(r['entryorguid']))].append(r)

    def roots(row):
        """The events that lead to this script line, through links and timed lists."""
        found, todo, seen = [], [row], set()
        while todo:
            r = todo.pop()
            key = (num(r['source_type']), num(r['entryorguid']), num(r['id']))
            if key in seen:
                continue
            seen.add(key)
            if num(r['source_type']) == 9:
                todo += callers[num(r['entryorguid'])]
            elif num(r['event_type']) == 61:
                todo += [p for p in scripts[key[:2]] if num(p['link']) == key[2]]
            else:
                found.append(r)
        return found
    callers, gives, credits_, offers = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    makes, credit_spells = defaultdict(set), defaultdict(set)
    for row in spells.rows.values():
        for k in range(3):
            if row[71+k] in CREATE and row[107+k]:
                makes[row[107+k]].add(row[0])
            if row[71+k] in (CREDIT, CREDIT_GROUP):
                credit_spells[row[110+k]].add(row[0])
    cast_by = defaultdict(list)
    for r in rows['smart_scripts']:
        act, value = num(r['action_type']), num(r['action_param1'])
        if act == 80:
            callers[value].append(r)
        elif act in (87, 88):
            values = [num(r[f'action_param{i}']) for i in range(1, 7)]
            for one in (values if act == 87 else range(values[0], values[1]+1)):
                callers[one].append(r)
        elif act == 33:
            credits_[value].append(r)
        elif act in (15, 26):
            gives[value].append(r)
        elif act == 56:
            offers[value].append(r)
        elif act in (11, 85, 86, 134):
            cast_by[value].append(r)
    answers = defaultdict(set)          # spell -> creatures whose script answers it
    for (kind, entry), lines in scripts.items():
        if kind == 0 and entry > 0:
            for r in lines:
                if num(r['event_type']) == 8 and num(r['event_param1']):
                    answers[num(r['event_param1'])].add(entry)
    out = set()

    def hidden(entry):
        t = creatures.get(entry)
        return t is None or bool(num(t['unit_flags']) & UNSELECTABLE or num(t['flags_extra']) & TRIGGER)

    def add(quest, how, item, what, summons=(), parts=()):
        if what or parts:
            out.add((quest, how, item, '|'.join(what), ','.join(map(str, sorted(summons))),
                     ','.join(f'{i}:{n}' for i, n in parts)))

    def places(found):
        return [':'.join(map(str, p)) for p in list(dict.fromkeys(found))[:MOST]]

    def item_uses(quest, item):
        for slot in range(1, 6):
            spell = num(items[item].get(f'spellid_{slot}'))
            if spell <= 0 or num(items[item].get(f'spelltrigger_{slot}')) not in (0, 5):
                continue
            chain = list(spells.chain(spell))
            summons, here, units, corpses = set(), [], set(), False
            parts = [(chain[0][52+k], chain[0][60+k]) for k in range(8) if chain[0][52+k] > 0] if chain else []
            selected = bool(chain) and any(t in SELECTED for t in chain[0][86:92])
            for row in chain:
                for k in range(3):
                    if row[71+k] == SUMMON and row[110+k] in creatures:
                        summons.add(row[110+k])
                    if row[71+k] == SEND_EVENT:
                        summons |= called[row[110+k]]
                here += focus.get(row[18], ()) if row[18] else ()
                corpses |= row[0] in dead
                for kind, entry in aimed[row[0]]:
                    if kind == 3 and spots[entry]:
                        units.add(entry)
                    elif kind == 5:
                        here += [(*s, 5) for s in object_spots[entry]]
                units |= {e for e in answers[row[0]] if spots[e]}
            if here:
                add(quest, 'at', item, places(here), summons, parts)
                continue
            seen = {e for e in units if not hidden(e)}
            if seen and selected:
                add(quest, 'corpse' if corpses else 'on', item, [str(e) for e in sorted(seen)[:MOST]], summons, parts)
            elif units:
                add(quest, 'at', item, places([(*s, 5) for e in sorted(units) for s in spots[e]]), summons, parts)
            elif parts and any(e in CREATE for e in chain[0][71:74]):
                add(quest, 'mix', item, [], (), parts)

    def talkers(lines):
        return {num(r['entryorguid']) for line in lines for r in roots(line)
                if num(r['source_type']) == 0 and num(r['event_type']) in (62, 64)}
    for q in rows['quest_template']:
        quest = num(q['id'])
        if num(q['questinfoid']) in NOT_SOLO:
            continue
        wanted = [num(q[f'requireditemid{i}']) for i in range(1, 7)]
        own = [num(q['startitem']), *(num(q[f'itemdrop{i}']) for i in range(1, 5)), *wanted]
        for item in dict.fromkeys(i for i in own if i in items):
            item_uses(quest, item)
        people = talkers(gives[quest])
        for i in range(1, 5):
            entry = num(q[f'requirednpcorgo{i}'])
            if entry > 0:
                people |= talkers(credits_[entry])
                for spell in credit_spells[entry]:
                    people |= talkers(cast_by[spell])
        for item in filter(None, wanted):
            people |= talkers(offers[item])
            for spell in makes[item]:
                people |= talkers(cast_by[spell])
        add(quest, 'talk', 0, [str(e) for e in sorted(people) if spots[e]][:MOST])
    with open(target, 'w', encoding='utf-8', newline='\n') as stream:
        stream.write("# How a quest's own item is used, and whom to talk to (tools/extract_quest_uses.py)\n"
                     '# quest\thow\titem\twhere or whom\twhat it calls up\twhat it uses up\n')
        stream.writelines('\t'.join(map(str, row))+'\n' for row in sorted(out))
    print(f'{len(out)} ways for {len({r[0] for r in out})} quests')


if __name__ == '__main__':
    main(*sys.argv[1:4])
