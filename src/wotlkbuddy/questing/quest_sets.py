"""Quest items he makes himself: with every piece in the bags, using one of them makes the whole.

The operator 20261227, on the Shredder Operating Manual pages: 'Are these shredder pages
going to be useful? We haven't sold any and I manually collapsed pages into a group'.
Four pages make a chapter, three chapters are The Lost Pages at Splintertree Post. Pages
drop all over Ashenvale, one to a bag slot, and the same ones again and again.
Data: quest_sets.tsv (tools/extract_quest_sets.py).
"""
from collections import Counter
from functools import lru_cache
from importlib import resources
from time import sleep as real_sleep
from typing import NamedTuple

from wotlkbuddy.live.control import LiveControlError

_told = {}      # (character, item): pieces in the bags when he last said so


class Whole(NamedTuple):
    quest: int
    item: int
    name: str
    pieces: dict        # piece -> how many


@lru_cache(maxsize=1)
def quest_sets():
    text = resources.files('wotlkbuddy.questing').joinpath('quest_sets.tsv').read_text('utf-8')
    rows = [line.split('\t') for line in text.splitlines() if line and not line.startswith('#')]
    return tuple(Whole(int(quest), int(item), name, {int(i): int(n) for i, n in (p.split(':') for p in pieces.split(','))})
                 for quest, item, name, pieces in rows)


def in_bags(state):
    """item -> how many, of the loose quest items; None when the addon sent no list."""
    items = getattr(state, 'quest_items', None)
    if items is None:
        return None
    held = Counter()
    for i in items:
        held[i.item] += i.quantity
    return held


def finished(quest, state):
    """Done, or one he does not do (the operator 20261229: 'sell all shredder pages and dont pursue the quest')."""
    from wotlkbuddy.questing.group_quests import is_group_quest
    return is_group_quest(quest) or any(done and qid == quest for qid, done in getattr(state, 'quest_completions', ()))


def all_made(quest, state):
    """Every part of what this quest wants is made and in the bags: only the hand-in is left."""
    held, wholes = in_bags(state), [w for w in quest_sets() if w.quest == quest]
    return bool(held and wholes) and all(held[w.item] for w in wholes)


def quests_using(catalog):
    """item -> the realm quests that ask for it or give it to him to use."""
    from wotlkbuddy.questing.capture_quests import objective_rows
    using = getattr(catalog, 'using_items', None)
    if using is not None:
        return using
    using = catalog.using_items = {}
    for quest_id, node in catalog.records.items():
        items = {item for item, _, _ in objective_rows(node)} | {int(node.find('Requirements').get('StartItem', 0))}
        for item in items-{0}:
            using.setdefault(item, []).append(quest_id)
    return using


def still_to_come(quest_id, node, state):
    """He has this quest, or may yet do it. Trades that can be made over and over are not quests to come."""
    from wotlkbuddy.questing.group_quests import is_group_quest
    from wotlkbuddy.questing.quest_metadata import CLASSES, RACES, character_tokens
    from wotlkbuddy.questing.realm_quest_catalog import WORTHLESS_BELOW
    if any(q.quest_id == quest_id for q in getattr(state, 'quests', ())):
        return True
    if finished(quest_id, state) or int(node.find('Requirements').get('SpecialFlags', 0)) & 1 or is_group_quest(quest_id):
        return False
    race, cls = character_tokens(state)
    for mask, number in ((int(node.get('raceMask', 0)), RACES.get(race)), (int(node.get('classMask', 0)), CLASSES.get(cls))):
        if mask and number and not mask & 1 << number-1:
            return False
    return not 0 < int(node.get('level', 0)) <= state.player.level-WORTHLESS_BELOW


def left_over(state):
    """Quest items every quest that asks for them is done with.

    The operator 20261228, on Blood Shards: 'we should sell them if we dont need them'. One was
    for a quest, handed in; the rest only buy half an hour of 10 Intellect in Camp Taurajo.
    One no quest names stays: nobody knows what it is for.
    """
    from wotlkbuddy.questing.quest_items import known_catalog
    catalog = known_catalog()
    if not getattr(catalog, 'records', None) or not getattr(state, 'quest_completions', ()):
        return ()
    starts = {row[2] for row in getattr(state, 'item_quest_starters', ())}
    pieces = {i for w in quest_sets() for i in (w.item, *w.pieces)}
    using = quests_using(catalog)
    return tuple(i for i in getattr(state, 'quest_items', None) or ()
                 if i.price > 0 and i.item not in starts | pieces and using.get(i.item)
                 and not any(still_to_come(q, catalog.records[q], state) for q in using[i.item]))


def spare_pieces(state):
    """Loose pieces no quest needs any more: its item is made, the quest is done, or he has the same one already."""
    held = in_bags(state)
    if not held:
        return ()
    need = Counter()
    known = set()
    for w in quest_sets():
        known.update(w.pieces)
        if not held[w.item] and not finished(w.quest, state):
            for piece, n in w.pieces.items():
                need[piece] = max(need[piece], n)
    out = []
    for i in state.quest_items:
        if i.item in known and i.price > 0:
            if need[i.item] > 0:
                need[i.item] -= i.quantity
            else:
                out.append(i)
    return tuple(out)


def make_quest_items(*, cap, driver, log, sleep=real_sleep):
    state = cap()
    held = in_bags(state)
    if (not held or state.player.in_combat or state.player.dead or state.merchant_open
            or state.dialog is not None and state.dialog.kind != 'none'):
        return
    made = set()
    for w in quest_sets():
        have = sum(min(held[i], n) for i, n in w.pieces.items())
        if not have or held[w.item] or w.item in made or finished(w.quest, state):
            continue
        made.add(w.item)
        if have == sum(w.pieces.values()):
            make(w, cap=cap, driver=driver, log=log, sleep=sleep)
        elif _told.get((state.player.guid, w.item)) != have:
            _told[state.player.guid, w.item] = have
            log(f'{w.name}: {have} of {sum(w.pieces.values())} pieces in the bags')


def make(whole, *, cap, driver, log, sleep):
    piece = next((i for i in cap().quest_items or () if i.item in whole.pieces), None)
    if piece is None:
        return
    driver.chat(f'/use {piece.bag} {piece.slot}')
    for _ in range(20):
        sleep(.5)
        state = cap()
        if state.player.in_combat:
            raise LiveControlError(f'Attacked while making {whole.name}')
        if (in_bags(state) or {}).get(whole.item):
            log(f'{whole.name}: made from its pieces')
            return
    log(f'{whole.name}: using a piece with all of them in the bags made nothing')
