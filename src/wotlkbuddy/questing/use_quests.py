"""Quests done with an item of their own, or by talking to someone.

Fill the phial at the moonwell, light the torch on the dock, use the vessel on a
dead sprite, put twenty skulls on a pike, hear what a beaten corpse can tell:
no profile lists these. Where, on whom and what it calls up comes from the
realm's spells, conditions and scripts (quest_uses.tsv, tools/extract_quest_uses.py).
The journal alone decides whether it worked. What appears is fought and looted.
"""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import monotonic, sleep as real_sleep
from typing import NamedTuple

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.standstill import Standstill

TRIES = 3                   # failed goes at one quest per run
PLACES = 4                  # places tried in one go
SETTLE_SECONDS = 8.         # for the journal, or for what the item calls up, to show
CALLED_SECONDS = 30.        # ...when the realm says something comes
SIGHT = 45.
USE_YARDS = 15.             # from a living creature; a dead one, and a place, from beside it
BESIDE = 4.
TALK_STEPS = 12


class Use(NamedTuple):
    how: str
    item: int
    places: tuple           # (map, Vec3, yards) of 'at'
    who: tuple              # creature entries of 'on', 'corpse' and 'talk'
    parts: tuple            # (item, count) it uses up
    calls: frozenset        # creatures it brings


class UseFailed(LiveControlError):
    pass


@lru_cache(maxsize=1)
def quest_uses():
    uses = {}
    for line in Path(__file__).with_name('quest_uses.tsv').read_text('utf-8').splitlines():
        if not line or line[0] == '#':
            continue
        quest, how, item, what, calls, parts = line.split('\t')
        places = who = ()
        if how == 'at':
            rows = (w.split(':') for w in what.split('|'))
            places = tuple((int(r[0]), Vec3(*map(float, r[1:4])), float(r[4])) for r in rows)
        elif what:
            who = tuple(map(int, what.split('|')))
        uses.setdefault(int(quest), []).append(Use(how, int(item), places, who,
            tuple(tuple(map(int, p.split(':'))) for p in parts.split(',') if p),
            frozenset(int(c) for c in calls.split(',') if c)))
    return uses


@dataclass(frozen=True)
class Errand:
    quest: object
    use: Use
    spots: tuple            # (Vec3, yards) here on this map, nearest first; empty: right here
    yards: float


def errand_for(quest, use, current, db):
    here = current.position
    if use.how == 'mix':
        return Errand(quest, use, (), 0.)
    if use.how == 'at':
        spots = [(p, reach) for m, p, reach in use.places if m == current.map_id]
    else:
        spots = [(s.position, SIGHT) for e in use.who for s in db.find(e, current.map_id, 100)]
    spots = tuple(sorted(spots, key=lambda s: s[0].distance_to(here))[:20])
    return Errand(quest, use, spots, spots[0][0].distance_to(here)) if spots else None


def pending_errands(state, current, db, *, skip=(), busy=lambda quest: False):
    """What the journal's open quests want used or said on this map, nearest first."""
    from wotlkbuddy.questing.group_quests import not_for_him
    found = []
    for quest in state.quests:
        if (quest.complete or quest.quest_id in skip or quest.quest_id not in quest_uses()
                or all(r.done for r in quest.objectives) and quest.objectives
                or not_for_him(quest.quest_id, state.player.level) or busy(quest)):
            continue
        found += [e for use in quest_uses()[quest.quest_id] if (e := errand_for(quest, use, current, db))]
    return sorted(found, key=lambda e: (e.quest.quest_id, e.yards))


def journal_of(state, quest_id):
    return next((q for q in state.quests if q.quest_id == quest_id), None)


def marks(state, quest_id):
    quest = journal_of(state, quest_id)
    return None if quest is None else (quest.complete, tuple((r.description, r.done) for r in quest.objectives))


def finished(state, quest_id):
    quest = journal_of(state, quest_id)
    return quest is None or quest.complete


def after_use(errand, before, *, cap, position, census, defend, strike, collect, log,
              sleep=real_sleep, now=monotonic):
    """Fight and loot what came, and wait for the journal. True when it moved on.

    Only what is new or gets hurt is worth more patience. Live 20261229-053000: the robot of
    A Dip in the Moonwell also stands there for show; he tried to select it for two hours.
    """
    quest, calls = errand.quest.quest_id, errand.use.calls
    patience = CALLED_SECONDS if calls else SETTLE_SECONDS
    until, fought, seen = now()+patience, False, set()
    while True:
        state = cap()
        if state.player.dead:
            raise UseFailed('died to what it called up')
        if state.player.in_combat:
            defend(state)
            until, fought = now()+patience, True
            sleep(.2)
            continue
        if fought:
            collect(state)
            fought = False
            continue
        if marks(state, quest) != before:
            return True
        where = position(state)
        come = [m for m in census(state, where) if m.entry in calls and m.health
                and m.position.distance_to(where.position) <= SIGHT]
        if come:
            target = min(come, key=lambda m: m.position.distance_to(where.position))
            strike(state, target)
            if (target.guid, target.health) not in seen:
                seen.add((target.guid, target.health))
                until = max(until, now()+patience)
        if now() >= until:
            return False
        sleep(.4)


def use_there(errand, *, cap, walk_to, rest, use_item, select=None, **fight):
    """At each place in turn: rest, use the item, see what comes of it."""
    log = fight['log']
    for point, _ in errand.spots[:PLACES]:
        walk_to(point)
        state = rest(cap()) or cap()
        before = marks(state, errand.quest.quest_id)
        log(f'{errand.quest.title!r}: using item {errand.use.item} here')
        use_item(errand.use.item)
        if after_use(errand, before, cap=cap, **fight):
            return True
    return False


def use_on(errand, *, cap, walk_to, rest, use_item, select, position, census, strike, **fight):
    """On a creature of the right kind, living or freshly dead, one after the other."""
    log, dead, used, moved = fight['log'], errand.use.how == 'corpse', set(), False
    spots = list(errand.spots)
    while len(used) < 40:
        state = cap()
        if state.player.dead:
            raise UseFailed('died on the way')
        if finished(state, errand.quest.quest_id):
            return True
        if state.player.in_combat:
            fight['defend'](state)
            continue
        where = position(state)
        seen = sorted((m for m in census(state, where) if m.entry in errand.use.who and m.guid not in used),
                      key=lambda m: m.position.distance_to(where.position))
        bodies = [m for m in seen if m.health == 0]
        living = [m for m in seen if m.health]
        if dead and not bodies and living:
            if living[0].position.distance_to(where.position) > 30:
                walk_to(living[0].position)
            strike(cap(), living[0])
            fight['sleep'](.3)
            continue
        ready = bodies if dead else living
        if not ready:
            if not spots:
                return moved
            walk_to(spots.pop(0)[0])
            continue
        target = ready[0]
        if target.position.distance_to(where.position) > (BESIDE if dead else USE_YARDS):
            walk_to(target.position)
        used.add(target.guid)
        state = rest(cap()) or cap()
        if state.player.in_combat or not select(state, target):
            continue
        before = marks(state, errand.quest.quest_id)
        log(f'{errand.quest.title!r}: using item {errand.use.item} on {target.name or target.entry}')
        use_item(errand.use.item)
        if after_use(errand, before, cap=cap, position=position, census=census, strike=strike, **fight):
            moved = True
    return moved


def talk(errand, state, *, cap, driver, log, sleep=real_sleep):
    """Choose what the creature offers, line after line, until the journal moves on."""
    before, chosen = marks(state, errand.quest.quest_id), set()
    driver.interact()
    quiet = 0
    for _ in range(TALK_STEPS*4):
        sleep(.4)
        state = cap()
        if marks(state, errand.quest.quest_id) != before:
            return True
        if state.player.in_combat or state.player.dead:
            return False
        if not (state.dialog and state.dialog.kind == 'gossip' and state.gossip_services_complete):
            quiet += 1
            if quiet == 6:
                driver.interact()
            if quiet >= 14:
                return False
            continue
        lines = [o for o in state.gossip_services if o.kind.lower() == 'gossip' and o.text not in chosen]
        if not lines:
            break
        quiet = 0
        chosen.add(lines[0].text)
        log(f'{errand.quest.title!r}: saying "{lines[0].text}"')
        driver.chat(f'/run SelectGossipOption({lines[0].index})')
    for _ in range(int(SETTLE_SECONDS/.4)):
        sleep(.4)
        if marks(cap(), errand.quest.quest_id) != before:
            return True
    return False


def needed(errand):
    """(item, count needed to use it at all, count worth collecting) of what must be in the bags."""
    from wotlkbuddy.questing.combat import objective_progress
    use, uses = errand.use, 0
    for row in errand.quest.objectives:
        if not row.done:
            done, count = objective_progress(row.description) or (0, 1)
            uses += count-done
    wanted = {i: (n, n) for i, n in use.parts}
    wanted.setdefault(use.item, (1, 1 if use.how == 'mix' else max(1, uses)))
    return [(i, *n) for i, n in wanted.items()]


def run_errand(errand, *, have, use_item, visit, fetch, **live):
    use, log = errand.use, live['log']
    if use.how == 'talk':
        return visit(errand)
    for item, least, enough in needed(errand):
        if have(item) < least and not (fetch(errand, item, enough) and have(item) >= least):
            log(f'{errand.quest.title!r}: item {item} is not in his bags')
            return False
    if use.how == 'mix':
        before = marks(live['cap'](), errand.quest.quest_id)
        use_item(use.item)
        return after_use(errand, before, **{k: live[k] for k in (
            'cap', 'position', 'census', 'defend', 'strike', 'collect', 'log')})
    return (use_there if use.how == 'at' else use_on)(errand, use_item=use_item, **live)


def live_errand(errand, *, profile, cap, driver, nav, db, pid, log):
    """run_errand with the bot's own walking, fighting, looting and visiting."""
    from wotlkbuddy.combat.mob_roles import realm_names
    from wotlkbuddy.professions.reach import walk_to
    from wotlkbuddy.questing.capture_session import live_primitives
    from wotlkbuddy.questing.fetch_items import fetch_item
    from wotlkbuddy.questing.npc_visit import visit_npc
    from wotlkbuddy.questing.service_travel import visit_service_npc
    can = live_primitives(cap=cap, driver=driver, nav=nav, pid=pid, log=log)

    def select(state, target):
        state = driver.awareness.acquire(state, target.guid, target.entry)
        if state.player.target_guid != target.guid:
            driver.chat('/targetlasttarget')
            real_sleep(.3)
            state = cap()
        return state.player.target_guid == target.guid

    def collect(state):
        drain = getattr(driver, 'drain_encounter_loot', None)
        if callable(drain):
            drain(state)

    def visit(errand):
        entry = min(errand.use.who, key=lambda e: min((s.position.distance_to(errand.spots[0][0])
                    for s in db.find(e, can['position'](cap()).map_id, 100)), default=float('inf')))
        said = []

        def converse(state):
            said.append(talk(errand, state, cap=cap, driver=driver, log=log))
            dialog = cap().dialog
            if dialog is not None and dialog.kind == 'gossip':
                driver.chat('/run CloseGossip()')
            return state
        visit_service_npc(npc_name=realm_names().get(entry, ''), npc_id=entry, pid=pid, capture=cap, driver=driver,
                          nav=nav, spawns=db, visit=visit_npc, destination_hint=errand.spots[0][0], log=log,
                          service=converse)
        return bool(said and said[0])

    def fetch(errand, item, enough):
        return fetch_item(errand.quest, item, enough, profile=profile, current=can['position'](cap()), cap=cap,
                          driver=driver, nav=nav, db=db, pid=pid, log=log)
    try:
        return run_errand(errand, fetch=fetch, have=can['have'], use_item=can['use_item'], visit=visit, cap=cap,
                          position=can['position'], census=can['census'], defend=can['defend'], strike=can['strike'],
                          rest=can['rest'], select=select, collect=collect, log=log, sleep=real_sleep,
                          walk_to=lambda point: walk_to(point, cap=cap, driver=driver, nav=nav, pid=pid, log=log))
    finally:
        driver.chat('/stopspelltarget')     # an item that wanted a target must not keep the cursor


def maybe_run_errand(args, *, profile, state, current, cap, driver, nav, db, pid, report, log, run=live_errand):
    """Use an item or talk for a quest that has nothing else left. True when this cycle went to it."""
    from wotlkbuddy.questing.goal_commitment import remember_goal
    from wotlkbuddy.questing.quest_ways import works
    from wotlkbuddy.questing.scout_quests import comes_first
    tried = args.__dict__.setdefault('_errand_tries', {})
    skip = {q for (owner, q), n in tried.items() if owner == state.player.guid and n >= TRIES}
    found = pending_errands(state, current, db, skip=skip,
                            busy=lambda q: works(profile, state, q, current.map_id))
    found = comes_first(args, profile, state, current, [(e.yards, e.quest, e) for e in found])
    if found is None:
        return False
    errand = found
    quest_id, key = errand.quest.quest_id, (state.player.guid, errand.quest.quest_id)
    remember_goal(args, state, quest_id, 'objective', log)
    log(f'{errand.quest.title!r}: ' + {'talk': 'someone has to be talked to', 'mix': 'its parts go together now',
        'at': f'its item {errand.use.item} is used at a place', 'on': f'its item {errand.use.item} is used on a creature',
        'corpse': f'its item {errand.use.item} is used on a dead creature'}[errand.use.how]
        + f', {errand.yards:.0f} yards away')
    before = marks(state, quest_id)
    try:
        run(errand, profile=profile, cap=cap, driver=driver, nav=nav, db=db, pid=pid, log=log)
    except LiveControlError as exc:
        latest = cap()
        tried[key] = tried.get(key, 0)+(1 if isinstance(exc, (UseFailed, Standstill)) or latest.player.dead else .5)
        log(f'{errand.quest.title!r}: {exc}')
        raise
    moved = marks(cap(), quest_id) != before
    tried[key] = 0 if moved else tried.get(key, 0)+1
    log(f'{errand.quest.title!r}: ' + ('the journal moved on' if moved else
        f'the journal has not changed (try {tried[key]:.0f} of {TRIES})'))
    report['active_objective'] = {'status': 'quest_item_used' if moved else 'no_credit', 'quest_id': quest_id}
    return True
