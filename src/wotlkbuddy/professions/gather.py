"""Herbalism: pick herbs on the way, and one trip that brings Alchemy up to healing potions."""
import json
import os
import re
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.lookout import LOOKOUT
from wotlkbuddy.professions.catalog import (BRIARTHORN, HERB_BY_ENTRY, HERB_BY_ITEM, HERBS, LESSER,
    PEACEBLOOM, REAGENTS, SILVERLEAF, held, herb_spots, minors_to_brew, pickable, potion_herbs, potions_short,
    stack_herbs, wasted_skill)
from wotlkbuddy.live.world_position import WorldPositionError
from wotlkbuddy.professions.craft import STACK, Town, brew_at_safe_stop, lessons, room_for_both, settle_fight
from wotlkbuddy.questing.bag_pressure import MIN_PULL_FREE_SLOTS
from wotlkbuddy.questing.hunt_routes import turn_feedback_failed

# 2: live 20261225-043841 ended without Briarthorn, because potions he already had were counted.
TRIP_VERSION = 2
TRIP_LEVEL = 12            # the level that can drink a Healing Potion
SEEN_YARDS = 70.           # the client has every herb this near loaded
FOE_YARDS = 60.
SPOT_SECONDS = 20.
SPOT_FIGHTS = 3            # of the enemies round a spot, how many he meets at most
FAILED_SECONDS = 900.
ON_THE_WAY_YARDS = 60.
POTION_HERB_YARDS = 100.   # for one his potions wait for he goes as far as he sees it
ASK_AGAIN = .6
LOOK_EVERY_YARDS = 20.     # while he walks
AROUND_SECONDS = 900.      # when what he picked has grown back
AROUND_YARDS = 200.        # known spots this near where he quests, while good potions are short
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


class PotionTrip(Trip):
    """No good potion left: the herbs for the next stack of them.

    The operator 20261227: 'if he is out of good potions I would expect him to travel to
    gather herbs to make the potions he needs'.
    """

    def __init__(self, row):
        self.skill, self.briar = False, 0
        self.short = {i: n-held(row, i) for i, n in stack_herbs(row).items() if n > held(row, i)}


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
        self.refused = memory.setdefault('refused', {})     # yards to it when there was no good way
        self.memory, self.told = memory, memory.setdefault('left', set())
        self.turned = set()
        self.looked = None      # 'busy' is shared: every cycle has its own Gatherer, the driver may hold the last one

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

    def seconds(self, index, spot, crowd, level):
        """What looking at this spot costs him: the steps between two, and the fights there."""
        from wotlkbuddy.navigation.crowd_model import FIGHT_SECONDS
        from wotlkbuddy.questing.encounter import gray_level
        known, key = self.memory.setdefault('seconds', {}), (index, level)
        if key not in known:
            foes = sum(1 for spawn in crowd.near(spot.position, FOE_YARDS)
                       if (t := crowd.templates.get(spawn[0])) is not None
                       and crowd.radius(t) is not None and t.maxlevel > gray_level(level))
            known[key] = SPOT_SECONDS+FIGHT_SECONDS*min(foes, SPOT_FIGHTS)
        return known[key]

    def next_spot(self, state, world, items):
        """(index, spot): the nearest unchecked one of the area that gives the most for the time.

        Many spots close together, few enemies that can hurt him, not far off. Live
        20261225: 5 Briarthorn in 42 minutes among Hillsbrad's level 20-26 bears and cats,
        then 15 in 12 minutes in Silverpine, where everything is far below him.
        """
        from wotlkbuddy.questing.hearth_travel import RUN_YARDS_PER_SECOND
        crowd, level = self.crowd(state, world), state.player.level
        spots = [(i, s, self.seconds(i, s, crowd, level), s.position.distance_to(world.position))
                 for i, s in enumerate(herb_spots())
                 if s.map_id == world.map_id and HERB_BY_ENTRY[s.entry].item in items
                 and self.now()-self.empty.get(i, -1e9) >= s.respawn and not self.fresh_failure(('spot', i))
                 and self.safe(s.position, crowd)]
        best, area = 0., ()
        for _, middle, _, away in spots:
            around = [x for x in spots if x[1].position.distance_to(middle.position) <= CLUSTER_YARDS]
            rate = len(around)/(away/RUN_YARDS_PER_SECOND+sum(x[2] for x in around))
            if rate > best:
                best, area = rate, around
        found = min(area, key=lambda x: x[3], default=None)
        return found and found[:2]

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
            if turn_feedback_failed(exc) and key not in self.turned:
                self.turned.add(key)        # one key press the game did not take; the way is still open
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
        if self.memory.get('busy'):
            return state   # the loot of a fight on the way to a herb
        self.memory['busy'] = True
        try:
            return self.pick_beside(state, reach, limit)
        finally:
            self.memory['busy'] = False

    def pick_beside(self, state, reach, limit):
        for _ in range(limit):
            if not self.can_pick(state):
                return state
            _, world = self.location()
            waited_for = potion_herbs(state.professions)
            for yards, node in self.in_sight(state, world, REAGENTS, reach):
                herb = HERB_BY_ENTRY[node.entry]
                within = max(reach, POTION_HERB_YARDS) if herb.item in waited_for else reach
                if yards > within or held(state.professions, herb.item) >= STACK:
                    continue        # a stack of them brews a stack of potions; more only fills the bags
                # Asked again only from much nearer. Live 20261228-025304: a Bruiseweed no path
                # reaches was asked about every 20 yards, 48 seconds each time.
                if yards > ASK_AGAIN*self.refused.get(node.guid, 1e9):
                    continue
                why = self.why_not(state, world, node, within)
                if LOOKOUT.attacked:
                    return self.cap()
                if why is None:
                    self.pick(state, yards, node)
                    break
                if node.guid not in self.told:
                    self.told.add(node.guid)
                    self.log(f'Herbs: leaving a {herb.name} {yards:.0f}y away: {why}')
            else:
                return state
            state = self.cap()
        return state

    def can_pick(self, state):
        row = state.professions
        return (row is not None and row.herbalism > 0 and not state.player.in_combat and not state.player.dead
                and state.resources.free_bag_slots >= MIN_PULL_FREE_SLOTS)

    def while_walking(self, state):
        """Look round every few steps of any walk. True when he stepped aside for a herb."""
        if self.memory.get('busy') or not self.can_pick(state):
            return False
        try:
            place = self.location()[1].position
            if self.looked is not None and self.looked.distance_to(place) < LOOK_EVERY_YARDS:
                return False
            self.looked = place
            self.on_the_way(state)
            self.looked = self.location()[1].position
        except WorldPositionError:
            return False        # nothing read this time; the walk goes on
        return self.looked.distance_to(place) > 2

    def around_here(self, state, rest):
        """Visit the known spots round the place he quests at for the herbs his potions wait for.

        The operator 20261227: 46 Minor Healing Potions in the bags, each a Lesser one
        with a Briarthorn, and 'lots of capability to harvest herbs while he quests'.
        """
        middle, last = self.location()[1].position, self.memory.get('around')
        if last is not None and self.now()-last[1] < AROUND_SECONDS and last[0].distance_to(middle) <= AROUND_YARDS:
            return state        # been round here just now: quest on, instead of drifting from herb to herb
        self.memory['around'] = middle, self.now()
        while self.can_pick(state) and potions_short(state.professions):
            state = rest(state)
            spot = self.spot_near(state, middle)
            if spot is None or not self.can_pick(state):
                return state
            index, place, yards = spot
            name = HERB_BY_ENTRY[place.entry].name
            if yards > SEEN_YARDS/2:
                self.log(f'Herbs: looking for {name} {yards:.0f}y away, for better potions')
                if not self.attempt(('spot', index), f'the {name} spot {yards:.0f}y away',
                                    lambda: self.go(place.position)):
                    state = self.cap()
                    continue
            state = self.on_the_way(self.cap())
            self.empty[index] = self.now()      # picked or bare: it needs its time either way
        return state

    def spot_near(self, state, middle):
        """(index, spot, yards) of the nearest one round `middle` not seen lately, or None."""
        _, world = self.location()
        crowd, row = self.crowd(state, world), state.professions
        items = {i for i in potion_herbs(row) if pickable(HERB_BY_ITEM[i], row) and held(row, i) < STACK}
        near = sorted((s.position.distance_to(world.position), i, s) for i, s in enumerate(herb_spots())
                      if s.map_id == world.map_id and HERB_BY_ENTRY[s.entry].item in items
                      and s.position.distance_to(middle) <= AROUND_YARDS
                      and self.now()-self.empty.get(i, -1e9) >= s.respawn and not self.fresh_failure(('spot', i)))
        return next(((i, s, yards) for yards, i, s in near if self.safe(s.position, crowd)
                     and self.short_walk(state, world, s.position, AROUND_YARDS)), None)

    def why_not(self, state, world, node, reach):
        """None when he goes for this herb, else the reason in words."""
        if not self.short_walk(state, world, node.position, reach):
            self.refused[node.guid] = node.position.distance_to(world.position)
            return 'no short way there, or more than one fight on it'
        return self.company(state, node)

    def short_walk(self, state, world, point, reach):
        """A short way there with at most one ordinary fight on it."""
        from wotlkbuddy.navigation.crowd_model import FIGHT_SECONDS
        from wotlkbuddy.questing.hearth_travel import RUN_YARDS_PER_SECOND, route_danger, walking_cost
        ways = getattr(self.nav, 'plain_path', None)
        cost = walking_cost(self.nav if ways is None else SimpleNamespace(find_path=ways), world.map_id, world.position, point, route_danger(state, world.map_id))
        return cost is not None and cost <= 1.5*reach+RUN_YARDS_PER_SECOND*FIGHT_SECONDS

    def company(self, state, node):
        """Who stands at the herb and makes it a bad place, in words; one enemy he beats does not."""
        from wotlkbuddy.live.world_position import observed_race_token, passive_creature
        from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
        from wotlkbuddy.questing.encounter import gray_to
        look = getattr(self.driver, 'creatures_near', None)
        if not callable(look):
            return None
        race = observed_race_token(state)
        foes = [m for m in look(state, node.position, 20.) if not passive_creature(m, race_token=race)
                and not gray_to(state.player, m) and getattr(m, 'health', None) != 0]
        if any(unwinnable_enemy(state.player, m) for m in foes):
            return 'an enemy too strong for him stands there'
        return f'{len(foes)} enemies stand there' if len(foes) > 1 else None


def run_trip(gatherer, town, *, state, rest, done=note_trip_done, now=monotonic, trip=Trip):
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
        need = trip(row)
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
                log(f'Herb trip: going to {spot.zone}, {far:.0f}y away: many herbs close together, few enemies that can hurt him')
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
    if running_escort(args, state) is not None:
        return False
    where = dict(cap=cap, driver=driver, location=location, pid=pid, nav=nav, db=db, log=log, memory=memory)
    gatherer, town = Gatherer(profile=profile, **where), Town(**where)
    if state.player.level < TRIP_LEVEL or trip_done(state):
        town.errands(reach=200.)
        state = gatherer.on_the_way(brew_at_safe_stop(cap(), capture=cap, driver=driver, log=log))
        driver.pick_herbs = gatherer.on_the_way   # and after each fight (session_inventory.drain_and_equip)
        driver.look_for_herbs = gatherer.while_walking      # and on every walk (patrol_hold.before_advance)
        if trip_done(state) and potions_short(state.professions):
            if out_of_potions(state, memory):
                return potion_trip(gatherer, town, args, profile, state=state, memory=memory)
            before = state.professions
            state = gatherer.around_here(state, lambda s: rested(s, cap=cap, driver=driver, log=log))
            if state.professions != before:
                brew_at_safe_stop(state, capture=cap, driver=driver, log=log)
        return False
    if hand_in_first(args, profile, state, location, log):
        return False
    if row.herbalism <= 0 or row.alchemy <= 0:
        town.errands()
        state = cap()
    from wotlkbuddy.questing.activity_priority_hud import activity_priority
    with activity_priority(driver, 'herbs'):
        return run_trip(gatherer, town, state=state, rest=lambda s: rested(s, cap=cap, driver=driver, log=log))


def hand_in_first(args, profile, state, location, log):
    from wotlkbuddy.questing.quest_batching import NEXT_DOOR_YARDS, ready_receivers
    _, world = location()
    ready = next((title for title, place in ready_receivers(args, profile, state).values()
                  if place.distance_to(world.position) <= NEXT_DOOR_YARDS), None)
    if ready is not None:
        log(f'Herb trip: handing in {ready!r} first, it is next door')
    return ready is not None


def out_of_potions(state, memory):
    """None left that heals enough; or the trip for them has begun and is not over."""
    from wotlkbuddy.questing.fight_verdict import healing_potions
    return monotonic() >= memory.get('potion_trip_after', 0.) and (
        memory.get('potion_trip') is True or healing_potions(state) == 0)


def potion_trip(gatherer, town, args, profile, *, state, memory):
    """True while he is gathering for the next stack of good potions."""
    from wotlkbuddy.questing.activity_priority_hud import activity_priority
    log, cap, driver = gatherer.log, gatherer.cap, gatherer.driver
    herbs = PotionTrip(state.professions).short
    if any(not pickable(HERB_BY_ITEM[i], state.professions) for i in herbs):
        return False
    if hand_in_first(args, profile, state, gatherer.location, log):
        return False
    if memory.get('potion_trip') is not True:
        memory['potion_trip'] = True
        log('Potions: none left that heals enough; '
            + ('gathering herbs for new ones first' if herbs else 'he has the herbs, now vials and brewing'))
    with activity_priority(driver, 'herbs'):
        if not herbs:
            town.errands()      # everything but the vials, or a recipe
            state = cap()
        if run_trip(gatherer, town, state=state, trip=PotionTrip, done=lambda s: None,
                    rest=lambda s: rested(s, cap=cap, driver=driver, log=log)):
            return True
    memory['potion_trip'] = False
    if out_of_potions(cap(), memory):
        memory['potion_trip_after'] = monotonic()+AROUND_SECONDS
    return False


def rested(state, *, cap, driver, log):
    from wotlkbuddy.combat.mage_startup import needs_resource_recovery, prepare_travel_resources
    return prepare_travel_resources(cap=cap, driver=driver, log=log) if needs_resource_recovery(state) else state
