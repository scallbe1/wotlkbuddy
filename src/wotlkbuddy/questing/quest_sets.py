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
    return any(done and qid == quest for qid, done in getattr(state, 'quest_completions', ()))


def all_made(quest, state):
    """Every part of what this quest wants is made and in the bags: only the hand-in is left."""
    held, wholes = in_bags(state), [w for w in quest_sets() if w.quest == quest]
    return bool(held and wholes) and all(held[w.item] for w in wholes)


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
