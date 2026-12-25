"""Herbalism: pick herbs on the way, and one trip that brings Alchemy up to healing potions."""
import json
import os
import re
from pathlib import Path
from time import monotonic

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.professions.catalog import (BRIARTHORN, HERB_BY_ENTRY, HERB_BY_ITEM, HERBS, LESSER,
    PEACEBLOOM, REAGENTS, SILVERLEAF, held, herb_spots, minors_to_brew, pickable, wasted_skill)
from wotlkbuddy.live.world_position import WorldPositionError
from wotlkbuddy.professions.craft import STACK, Town, brew_at_safe_stop, lessons, room_for_both, settle_fight
from wotlkbuddy.questing.bag_pressure import MIN_PULL_FREE_SLOTS

# 2: live 20261225-043841 ended without Briarthorn, because potions he already had were counted.
TRIP_VERSION = 2
TRIP_LEVEL = 12            # the level that can drink a Healing Potion
SEEN_YARDS = 70.           # the client has every herb this near loaded
FOE_YARDS = 60.
QUIET_FOES = .5            # enemies worth the name per spot that make no difference
FAILED_SECONDS = 900.
ON_THE_WAY_YARDS = 60.
TRIP_SIDE_YARDS = 60.      # herbs that only raise the skill, during the trip
SLICE_SECONDS = 600.       # then a cycle boundary: bags, repairs, the run's time limit
CLUSTER_YARDS = 400.
WORTH_BREWING = 20
BRIAR_ALCHEMY = 90         # brewing the first stack of Lesser Healing Potions lifts him past it
STUCK_MISSES = 5


class Trip:
    """What the trip still needs, from the row alone."""

    def __init__(self, row):
        minors = minors_to_brew(row)
        self.short = {i: n for i in (SILVERLEAF, PEACEBLOOM) if (n := minors-held(row, i)) > 0}
        if row.alchemy >= LESSER.skill and max(self.short.values(), default=0) < STACK:
            self.short = {}   # a few short after brewing is not worth another trip to Tirisfal
        self.skill = row.herbalism < HERB_BY_ITEM[BRIARTHORN].skill
        self.briar = max(0, STACK-held(row, BRIARTHORN)) if row.alchemy < BRIAR_ALCHEMY else 0

    def items(self, row):
        """Herbs worth walking to now: the brewing herbs, then skill, then Briarthorn."""
        if self.short:
            return frozenset(self.short)
        if self.skill:
            return frozenset(h.item for h in HERBS if pickable(h, row) and not wasted_skill(h, row))
        return frozenset((BRIARTHORN,)) if self.briar else frozenset()

    def text(self):
        parts = [f'{n} more {HERB_BY_ITEM[i].name}' for i, n in self.short.items()]
        if self.skill:
            parts.append(f'Herbalism {HERB_BY_ITEM[BRIARTHORN].skill} for Briarthorn')
        if self.briar:
            parts.append(f'{self.briar} more Briarthorn')
        return ', '.join(parts)


def trip_file(state, root=None):
    token = re.sub(r'[^A-Za-z0-9_-]', '_', f'{state.player.guid}_{state.player.name}')[:120]
    return (Path(root) if root is not None else Path.home()/'.wotlkbuddy'/'herbs')/(token+'.json')


def trip_done(state, root=None):
    try:
        return json.loads(trip_file(state, root).read_text(encoding='utf-8')).get('trip_done') == TRIP_VERSION
    except (OSError, ValueError, AttributeError):
        return False


def note_trip_done(state, root=None):
    path = trip_file(state, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'trip_done': TRIP_VERSION}), encoding='utf-8')
    os.replace(temporary, path)


class Gatherer:
    """Finds, reaches and picks herbs with the ordinary object travel."""

    def __init__(self, *, profile, cap, driver, location, pid, nav, db, log, now=monotonic,
                 memory=None, observe=None, deliver=None, go=None):
        self.profile, self.cap, self.driver, self.location = profile, cap, driver, location
        self.pid, self.nav, self.db, self.log, self.now = pid, nav, db, log, now
        self.observe, self.deliver, self.go = observe or self._observe, deliver or self._deliver, go or self._go
        memory = {} if memory is None else memory   # lasts for the run
        self.empty, self.failed, self.tries = (memory.setdefault(k, {}) for k in ('empty', 'failed', 'tries'))
        self.busy = False

    def _observe(self, state):
        from wotlkbuddy.live.gameobjects import verified_visible_gameobjects
        return verified_visible_gameobjects(state, pid=self.pid, entry=frozenset(HERB_BY_ENTRY))

    def crowd(self, state, world):
        from wotlkbuddy.navigation.crowd_model import Crowd
        return Crowd(world.map_id, state.player.level, getattr(state.resources, 'race_token', ''))

    def safe(self, point, crowd):
        """No camp he could not beat notices him at the herb."""
        return not crowd.blocked([point])

    def fresh_failure(self, key):
        return self.now()-self.failed.get(key, -1e9) < FAILED_SECONDS

    def in_sight(self, state, world, items, side_yards):
        """Loaded herbs he can pick: wanted ones, and any nearby that still raises the skill."""
        row, crowd = state.professions, self.crowd(state, world)
        out = []
        for node in self.observe(state):
            herb = HERB_BY_ENTRY[node.entry]
            yards = node.position.distance_to(world.position)
            if (not pickable(herb, row) or self.fresh_failure(node.guid)
                    or not (herb.item in items or (yards <= side_yards and not wasted_skill(herb, row)))
                    or not self.safe(node.position, crowd)):
                continue
            out.append((yards, node))
        return sorted(out, key=lambda pair: pair[0])

    def note_empty(self, world, nodes):
        """Spots he can see with no herb on them have none for now."""
        for index, spot in enumerate(herb_spots()):
            if (spot.map_id == world.map_id and spot.position.distance_to(world.position) <= SEEN_YARDS
                    and all(n.position.distance_to(spot.position) > 5 for n in nodes)):
                self.empty[index] = self.now()

    def quietest(self, spots, crowd, level):
        """The spots of the zone where fewest enemies that can hurt him stand around them.

        Live 20261225: 5 Briarthorn in 42 minutes and 8 potions among level
        20-26 bears and cats in Hillsbrad. Silverpine has more of it, closer
        together, and everything there is far below him.
        """
        from wotlkbuddy.questing.encounter import gray_level
        zones = {}
        for _, spot in spots:
            foes = sum(1 for spawn in crowd.near(spot.position, FOE_YARDS)
                       if (t := crowd.templates.get(spawn[0])) is not None
                       and crowd.radius(t) is not None and t.maxlevel > gray_level(level))
            zones.setdefault(spot.zone, []).append(foes)
        mean = {zone: sum(n)/len(n) for zone, n in zones.items()}
        least = min(mean.values(), default=0)
        return [(i, s) for i, s in spots if mean[s.zone] <= least+QUIET_FOES]

    def next_spot(self, state, world, items):
        """(index, spot): the nearest unchecked one; from far away, one in the richest area."""
        crowd = self.crowd(state, world)
        open_spots = [(i, s) for i, s in enumerate(herb_spots())
                      if s.map_id == world.map_id and HERB_BY_ENTRY[s.entry].item in items
                      and self.now()-self.empty.get(i, -1e9) >= s.respawn and not self.fresh_failure(('spot', i))]
        open_spots = self.quietest(open_spots, crowd, state.player.level)
        near = sorted((s.position.distance_to(world.position), i, s) for i, s in open_spots)
        for yards, i, spot in near:
            if yards > 2*CLUSTER_YARDS:
                break
            if self.safe(spot.position, crowd):
                return i, spot
        best = None
        for i, spot in open_spots:
            around = sum(1 for _, s in open_spots if s.position.distance_to(spot.position) <= CLUSTER_YARDS)
            key = around, -spot.position.distance_to(world.position)
            if (best is None or key > best[0]) and self.safe(spot.position, crowd):
                best = key, i, spot
        return best and best[1:]

    def _go(self, point):
        from wotlkbuddy.professions.reach import walk_to
        return walk_to(point, cap=self.cap, driver=self.driver, nav=self.nav, pid=self.pid, log=self.log)

    def _deliver(self, node, herb):
        from wotlkbuddy.professions.reach import pick_object
        return pick_object(node, herb, profile=self.profile, cap=self.cap, driver=self.driver, nav=self.nav,
                           db=self.db, pid=self.pid, log=self.log, observe=self.observe)

    def attempt(self, key, what, act):
        """Run one step. A fight on the way is fought; anything else gives up on this one herb."""
        try:
            act()
            return True
        except (LiveControlError, WorldPositionError) as exc:
            if settle_fight(exc, capture=self.cap, driver=self.driver):
                self.log(f'Herbs: that was a fight on the way to {what}; the herb is still there')
                return True
            self.failed[key] = self.now()
            self.log(f'Herbs: {what} given up for now: {exc}')
            return False

    def pick(self, state, yards, node):
        herb = HERB_BY_ENTRY[node.entry]
        row = state.professions
        self.log(f'Herbs: {herb.name} {yards:.0f}y away (Herbalism {row.herbalism}/{row.herbalism_cap}, '
                 f'{held(row, herb.item)} in the bags)')
        self.tries[node.guid] = self.tries.get(node.guid, 0)+1
        if self.tries[node.guid] % 4 == 0:
            self.failed[node.guid] = self.now()
            self.log(f'Herbs: three tries at this {herb.name} came to nothing; leaving it')
            return False
        return self.attempt(node.guid, herb.name, lambda: self.deliver(node, herb))

    def on_the_way(self, state, reach=ON_THE_WAY_YARDS, limit=3):
        """Pick what stands beside him; anything a potion needs, or that raises the skill."""
        if self.busy:
            return state   # the loot of a fight on the way to a herb
        self.busy = True
        try:
            return self.pick_beside(state, reach, limit)
        finally:
            self.busy = False

    def pick_beside(self, state, reach, limit):
        for _ in range(limit):
            row = state.professions
            if row is None or row.herbalism <= 0 or state.player.in_combat \
                    or state.resources.free_bag_slots < MIN_PULL_FREE_SLOTS:
                return state
            _, world = self.location()
            nodes = [(y, n) for y, n in self.in_sight(state, world, REAGENTS, reach)
                     if y <= reach and self.short_walk(state, world, n.position, reach) and self.nobody_there(state, n)]
            if not nodes:
                return state
            self.pick(state, *nodes[0])
            state = self.cap()
        return state

    def short_walk(self, state, world, point, reach):
        """A short way there that starts no fight."""
        from wotlkbuddy.questing.hearth_travel import route_danger, walking_cost
        cost = walking_cost(self.nav, world.map_id, world.position, point, route_danger(state, world.map_id))
        return cost is not None and cost <= 1.5*reach

    def nobody_there(self, state, node):
        look = getattr(self.driver, 'loot_threats', None)
        return not callable(look) or not look(state, node.position, 20.)


def run_trip(gatherer, town, *, state, rest, done=note_trip_done, now=monotonic):
    """Pick until the trip has what it needs. True while it has more to do."""
    log, started, last, misses = gatherer.log, now(), None, 0
    while now()-started < SLICE_SECONDS:
        row = state.professions
        if row is None or row.herbalism <= 0:
            log('Herb trip: put off, he could not learn Herbalism yet; questing meanwhile')
            return False
        if state.resources.free_bag_slots < MIN_PULL_FREE_SLOTS:
            log('Herbs: the bags are nearly full; selling before picking more')
            state = gatherer.driver.service_bag_pressure(state)
            if state.resources.free_bag_slots < MIN_PULL_FREE_SLOTS:
                return False
            continue
        need = Trip(row)
        if town_first(row, need, state) and town.errands():
            state = gatherer.cap()
            continue
        items = need.items(state.professions)
        if not items:
            done(state)
            brew_at_safe_stop(state, capture=gatherer.cap, driver=gatherer.driver, log=log)
            log(f'Herbs: the trip is done (Herbalism {row.herbalism}, Alchemy {row.alchemy}). '
                'From now on he picks herbs he passes')
            return False
        stage = tuple(need.short), need.skill, need.briar > 0
        if stage != last:
            last = stage
            log(f'Herb trip: still needs {need.text()}')
        state = rest(state)
        _, world = gatherer.location()
        nodes = gatherer.in_sight(state, world, items, TRIP_SIDE_YARDS)
        gatherer.note_empty(world, [n for _, n in nodes])
        reached = True
        if nodes:
            reached = gatherer.pick(state, *nodes[0])
        elif (found := gatherer.next_spot(state, world, items)) is not None:
            index, spot = found
            if (far := spot.position.distance_to(world.position)) > 2*CLUSTER_YARDS:
                log(f'Herb trip: going to {spot.zone}, {far:.0f}y away: fewest enemies that can hurt him there')
            reached = gatherer.attempt(('spot', index), f'the {HERB_BY_ENTRY[spot.entry].name} spot '
                                       f'{spot.position.distance_to(world.position):.0f}y away',
                                       lambda: gatherer.go(spot.position))
        else:
            log('Herb trip: every herb spot in reach was empty or blocked; questing meanwhile')
            return False
        misses = 0 if reached else misses+1
        if misses >= STUCK_MISSES:
            log(f'Herb trip: {misses} herbs in a row could not be reached; doing something else first')
            return False
        state = gatherer.cap()
    return True


def town_first(row, need, state):
    """Worth going to town in mid-trip: a skill at its cap, or herbs to brew or a recipe to learn."""
    return not need.short and (
        row.herbalism >= row.herbalism_cap or row.alchemy >= row.alchemy_cap
        or min(held(row, SILVERLEAF), held(row, PEACEBLOOM)) >= WORTH_BREWING
        or any(what.endswith('Potion') for _, what, _ in lessons(row, state.player.level,
                                                                 state.resources.money_copper)))


def profession_memory(args, state):
    """What he learned about spots and visits, kept for the whole run."""
    shared = getattr(args, '_hunt_memory', None)
    if not isinstance(shared, dict):
        return {}
    return shared.setdefault(state.player.guid, {}).setdefault('professions', {})


def profession_phase(args, *, profile, cap, driver, location, pid, nav, db, log):
    """Once a cycle. True when the time went to the herb trip instead of a quest."""
    state = cap()
    row = getattr(state, 'professions', None)
    memory = profession_memory(args, state)
    if row is None and not state.player.in_combat and memory.get('told') is not True:
        memory['told'] = True
        log('Professions: the addon does not report them; run install-addon and /reload')
    if (row is None or state.truncated or state.player.dead or state.player.in_combat
            or getattr(args, 'only', '') not in ('objectives', 'all')
            or getattr(args, '_town_start', False) is True):
        return False
    if (row.herbalism <= 0 or row.alchemy <= 0) and not room_for_both(row):
        if memory.get('told') is not True:
            memory['told'] = True
            log('Professions: he has no room for Herbalism and Alchemy (two main professions at most); '
                'not learning them')
        return False
    from wotlkbuddy.questing.escort import running_escort
    from wotlkbuddy.questing.quest_batching import NEXT_DOOR_YARDS, ready_receivers
    if running_escort(args, state) is not None:
        return False
    where = dict(cap=cap, driver=driver, location=location, pid=pid, nav=nav, db=db, log=log, memory=memory)
    gatherer, town = Gatherer(profile=profile, **where), Town(**where)
    if state.player.level < TRIP_LEVEL or trip_done(state):
        town.errands(reach=200.)
        gatherer.on_the_way(brew_at_safe_stop(cap(), capture=cap, driver=driver, log=log))
        driver.pick_herbs = gatherer.on_the_way   # and after each fight (session_inventory.drain_and_equip)
        return False
    _, world = location()
    ready = next((title for title, place in ready_receivers(args, profile, state).values()
                  if place.distance_to(world.position) <= NEXT_DOOR_YARDS), None)
    if ready is not None:
        log(f'Herb trip: handing in {ready!r} first, it is next door')
        return False
    if row.herbalism <= 0 or row.alchemy <= 0:
        town.errands()
        state = cap()
    from wotlkbuddy.combat.mage_startup import needs_resource_recovery, prepare_travel_resources

    def rest(s):
        return prepare_travel_resources(cap=cap, driver=driver, log=log) if needs_resource_recovery(s) else s
    from wotlkbuddy.questing.activity_priority_hud import activity_priority
    with activity_priority(driver, 'herbs'):
        return run_trip(gatherer, town, state=state, rest=rest)
