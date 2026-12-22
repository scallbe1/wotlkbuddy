"""Quest items made by wearing a creature down and capturing it.

Investigate the Alchemist Shop (1960): read the Cantation of Manifestation
near the invisible Rift Spawns, fight one until it stuns itself at 1 HP, use
the Chest of Containment Coffers beside it, click the Containment Coffer that
appears, and loot the Filled Containment Coffer it leaves. Nothing here is
written for that quest: the steps come from capture_mechanics.tsv, which
tools/extract_capture_mechanics.py derives from the realm's SmartAI, spell and
loot tables, so any quest built from the same pieces is handled the same way.

The live wiring is in capture_session.py; this module plans and runs the
steps through the primitives it is given, so it can be tested offline.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from time import monotonic, sleep as real_sleep

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError

TABLE = Path(__file__).with_name('capture_mechanics.tsv')
CAPTURE_TRIES = 3          # failed capture runs per quest per session
# Spell 9095 says it reveals every Rift Spawn within 100 yards, but live
# reads 15+ yards from a spot brought none (see edge_read_points); a second
# read at the same spot reveals nothing new; the next spot might.
REVEAL_TRIES = 1           # reveals with nothing appearing before trying another spot
# How long after a read nothing must have come before the spot counts as
# empty. Live 20261221-003158: every read was called empty 2.7-3.3 s after
# it and he walked on, while the one revealed in 20261220-223658 was only
# seen 3.3 s after the read (it attacked him then). 7 s leaves room for it.
REVEAL_WAIT_SECONDS = 7.
STUN_SECONDS = 30.         # a worn-down creature stays capturable this long
BESIDE = 2.0               # how close he stands to the creature before using the item
FIND_YARDS = 45.           # how far around the spawn spot he looks for the creature


class CaptureFailed(LiveControlError):
    pass


class ObjectMissing(CaptureFailed):
    """The object to click is not (or no longer) there."""


@dataclass(frozen=True)
class CaptureRule:
    item: int
    target: int
    target_name: str
    weaken_hp: int
    reveal_item: int
    reveal_radius: float
    capture_item: int
    capture_object: int
    capture_object_name: str
    capture_reach: float
    result_object: int
    result_object_name: str


@dataclass(frozen=True)
class CapturePlan:
    quest_id: int
    title: str
    level: int
    rule: CaptureRule
    item_name: str
    required: int
    spawns: tuple[Vec3, ...]


@lru_cache(maxsize=4)
def capture_rules(path=TABLE):
    """Result item -> how to capture it."""
    rules = {}
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return rules
    for line in lines:
        if not line or line.startswith('#'):
            continue
        r = line.split('\t')
        rule = CaptureRule(int(r[0]), int(r[1]), r[2], int(r[3]), int(r[4]), float(r[5]),
                           int(r[6]), int(r[7]), r[8], float(r[9]), int(r[10]), r[11])
        rules.setdefault(rule.item, rule)
    return rules


def objective_rows(node):
    """(item entry, count, name) of a catalog quest's collect objectives, in journal order."""
    out = []
    for o in node.findall('Objectives/Objective'):
        if o.get('type') == 'collect_item':
            out.append((int(o.get('entry', 0)), int(o.get('count', 1)), o.get('name', '')))
    return out


def journal_row(quest, name):
    return next((o for o in quest.objectives
                 if name and o.description.rpartition(':')[0].strip().casefold() == name.casefold()), None)


def capture_plan_for(quest, node, rules, spawn_points):
    """The capture to do for this journal quest now, or None.

    An item the capture needs that is itself one of the quest's objectives
    (the Cantation and the Chest) must be in hand first; the normal object
    collection gets it.
    """
    rows = objective_rows(node)
    needed = {entry: name for entry, _, name in rows}
    for entry, count, name in rows:
        rule = rules.get(entry)
        row = journal_row(quest, name)
        if rule is None or row is None or row.done:
            continue
        tools = [i for i in (rule.capture_item, rule.reveal_item) if i]
        if any(i in needed and not getattr(journal_row(quest, needed[i]), 'done', False) for i in tools):
            continue
        spawns = tuple(spawn_points(rule.target))
        if spawns:
            return CapturePlan(quest.quest_id, quest.title, quest.level or 0, rule, name, count, spawns)
    return None


def pending_capture(state, current, catalog, spawn_points, memory, *, deferred=(), rules=None):
    """The lowest-level capture quest to do now."""
    records = getattr(catalog, 'records', None)
    if not records:
        return None
    rules = capture_rules() if rules is None else rules
    plans = []
    for quest in state.quests:
        if quest.complete or quest.quest_id not in records or quest.quest_id in deferred:
            continue
        if memory.get((state.player.guid, quest.quest_id), 0) >= CAPTURE_TRIES:
            continue
        plan = capture_plan_for(quest, records[quest.quest_id], rules,
                                lambda entry: spawn_points(entry, current.map_id))
        if plan is not None:
            plans.append(plan)
    return min(plans, key=lambda p: (p.level, p.quest_id), default=None)


def with_capture_objectives(profile, state, catalog, rules=None):
    """Give the profile the objectives it lacks for capture items, in journal order.

    The Mage class profile lists the Cantation and the Chest for
    Investigate the Alchemist Shop but not the Filled Containment Coffers;
    with two objectives against three journal rows, nothing for the quest
    could be matched (live 20261213-212047).
    """
    from wotlkbuddy.questing.profile import ObjectiveSpec, Source
    records = getattr(catalog, 'records', None)
    if not records:
        return profile
    rules = capture_rules() if rules is None else rules
    quests = list(profile.quests)
    changed = False
    for i, spec in enumerate(quests):
        journal = next((q for q in state.quests if q.quest_id == spec.quest_id), None)
        node = records.get(spec.quest_id)
        if journal is None or node is None:
            continue
        rows = objective_rows(node)
        if not any(entry in rules for entry, _, _ in rows):
            continue
        if any(o.kind == 'CaptureItem' for o in spec.objectives):
            continue
        ordered = []
        for entry, count, name in rows:
            have = next((o for o in spec.objectives if o.kind == 'CollectItem' and o.entry == entry), None)
            if have is None and entry in rules:
                rule = rules[entry]
                have = ObjectiveSpec('CaptureItem', entry, count,
                                     (Source('mob', rule.target, rule.target_name),), (),
                                     realm_journal_name=name)
            if have is None:
                break
            ordered.append(have)
        else:
            if len(ordered) == len(rows) and len(ordered) != len(spec.objectives):
                quests[i] = replace(spec, objectives=tuple(ordered))
                changed = True
    return replace(profile, quests=tuple(quests)) if changed else profile


def nearby_spawns(plan, where):
    """The spawn spots one reveal covers around the nearest one.

    The realm also has Rift Spawns in Stormwind; once the Undercity spots
    are tried he must not set off for the other city.
    """
    nearest = min(plan.spawns, key=lambda p: p.distance_to(where))
    reach = plan.rule.reveal_radius or FIND_YARDS
    return [p for p in plan.spawns if p.distance_to(nearest) <= reach]


RESPAWN_WAIT = 20.          # seconds between rounds of reads once every spot came up empty
EDGE_YARDS = 3.             # he reads this far outside a spot, on the side away from the others
CROWD_YARDS = 15.           # other spots this close to where he reads may come with it

MAX_REVEALED = 2   # The operator: two Rift Spawns are a fight he wins; more and he likely dies


def edge_read_points(nav, map_id, spawns, step=EDGE_YARDS):
    """For each spawn spot, where to read: just outside it, away from the others.

    Reading from afar does not work: live 20261221-003158 and -004336, twelve
    reads 15 to 50 yards off the spots (in sight of them by the realm's
    collision data) brought nothing, while every read that brought Rift
    Spawns was made on a spot (20261214-033152, -045115, -045401,
    20261220-223658). So he reads beside one, on its outer side, starting
    with the spot that has the fewest others near it, and still runs when
    more than two come.
    """
    from math import hypot
    if not spawns:
        return {}
    cx = sum(p.x for p in spawns) / len(spawns)
    cy = sum(p.y for p in spawns) / len(spawns)
    found = {}
    for spot in spawns:
        point, d = spot, hypot(spot.x - cx, spot.y - cy)
        if d >= 1:
            try:
                edge = nav.nearest_point(map_id, Vec3(spot.x + step * (spot.x - cx) / d,
                                                      spot.y + step * (spot.y - cy) / d, spot.z + 2))
            except (OSError, RuntimeError, ValueError, TimeoutError, LiveControlError, AttributeError):
                edge = None
            if (edge is not None and abs(edge.z - spot.z) <= 3
                    and edge.distance_to(spot) <= step + 2):
                point = edge
        found[spot] = point
    return found


def crowding(plan, spot, point):
    """How many other spawn spots are close enough to where he reads to come with it."""
    return sum(1 for other in plan.spawns if other != spot and point.distance_to(other) <= CROWD_YARDS)


READ_SPOTS = Path(__file__).with_name('capture_read_spots.tsv')
RECORD_YARDS = 6.           # a recorded read point belongs to the spawn spot this close to it
# (target, spawn spot) read beside this session that brought attackers he
# could not see or target: never read there again until the bot restarts.
SHUNNED = set()


@lru_cache(maxsize=2)
def recorded_read_spots(path=READ_SPOTS):
    """(target, map, point, verdict) rows of capture_read_spots.tsv."""
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return ()
    rows = []
    for line in lines:
        if line and not line.startswith('#'):
            r = line.split('\t')
            rows.append((int(r[0]), int(r[1]), Vec3(float(r[2]), float(r[3]), float(r[4])), r[5]))
    return tuple(rows)


def recorded_reading(rule, reading, records=None):
    """The planned read points with the recorded ones applied: a good point
    replaces the spot's planned one, a bad spot is dropped."""
    from math import hypot
    reading = dict(reading)
    for target, _map, point, verdict in (recorded_read_spots() if records is None else records):
        if target != rule.target or not reading:
            continue
        spot = min(reading, key=lambda s: hypot(s.x - point.x, s.y - point.y))
        if hypot(spot.x - point.x, spot.y - point.y) > RECORD_YARDS:
            continue
        if verdict == 'good':
            reading[spot] = point
        elif verdict == 'bad':
            del reading[spot]
    return reading


def recorded_good(rule, point, records=None):
    return any(t == rule.target and v == 'good' and p.distance_to(point) < .01
               for t, _m, p, v in (recorded_read_spots() if records is None else records))


def shun(rule, spot, tried_spots, log):
    """Live 20261221-010933: the spots beside (1420, 355) and (1402, 366)
    brought only attackers he could not see, each time; the third time he
    died. A spot that does that once is not read beside again this session."""
    tried_spots.add(spot)
    if spot is not None and (rule.target, spot) not in SHUNNED:
        SHUNNED.add((rule.target, spot))
        log(f'Capture quest: reading beside the spawn spot at ({spot.x:.0f}, {spot.y:.0f}) brought '
            'an attacker he could not see; not reading there again this session')


def choose_spot(plan, where, reading, tried_spots, *, log, sleep):
    """The next spawn spot: recorded good ones first, then the least crowded, then the nearest."""
    rule = plan.rule
    local = nearby_spawns(plan, where.position)
    if rule.reveal_item:
        local = [p for p in local if p in reading and (rule.target, p) not in SHUNNED]
    if not local:
        raise CaptureFailed(f'No {rule.target_name} spot here is left to read the reveal item beside '
                            '(recorded or seen this session to bring attackers he cannot see)')
    choices = [p for p in local if p not in tried_spots]
    if not choices:
        log(f'Capture quest: no {rule.target_name} at the spots that work yet; waiting for them to '
            f'come back (about 5 minutes after a capture)')
        tried_spots.clear()
        choices = list(local)
        sleep(RESPAWN_WAIT)
    spot = min(choices, key=lambda p: (not recorded_good(rule, reading.get(p, p)), p not in reading,
                                       crowding(plan, p, reading.get(p, p)),
                                       p.distance_to(where.position)))
    if spot in reading:
        good = ' (a recorded spot that works)' if recorded_good(rule, reading[spot]) else ''
        log(f'Capture quest: reading beside the spawn spot at ({spot.x:.0f}, {spot.y:.0f}){good}; '
            f'{crowding(plan, spot, reading[spot])} other spots within {CROWD_YARDS:.0f} yards')
    return spot


def run_capture(plan, *, cap, log, position, census, walk, strike, defend, have, use_item,
                click_object, look=None, flee=None, rest=None, aoe=None, read_points=None,
                sleep=real_sleep, now=monotonic):
    """Capture creatures until the quest has enough of the item."""
    rule = plan.rule
    log(f'Capture quest {plan.title!r}: {plan.item_name} x{plan.required} — '
        + (f'reveal the {rule.target_name} with item {rule.reveal_item}, ' if rule.reveal_item else '')
        + f'wear one down to {rule.weaken_hp} HP, use item {rule.capture_item} beside it, '
          f'click the {rule.capture_object_name}, loot the {rule.result_object_name}')
    reveals, last_reveal, spot, unseen, dragging = 0, -1e9, None, 0, False
    tried_spots = set()
    # Where to read the reveal item so it reaches one spawn spot only (see
    # edge_read_points); a spot without one is read on, as before.
    reading = recorded_reading(rule, read_points(plan.spawns)) if (read_points and rule.reveal_item) else {}
    while True:
        count = have(rule.item)
        if count >= plan.required:
            log(f'Capture quest {plan.title!r}: {plan.item_name} {count}/{plan.required}')
            return count
        state = cap()
        if state.player.dead:
            raise CaptureFailed(f'Died capturing a {rule.target_name}')
        where = position(state)
        if spot is None:
            spot = choose_spot(plan, where, reading, tried_spots, log=log, sleep=sleep)
        found = [m for m in census(state, where) if m.entry == rule.target
                 and m.health is not None and m.health > 0
                 and (m.position.distance_to(spot) <= FIND_YARDS
                      or m.position.distance_to(where.position) <= FIND_YARDS)]
        weak = [m for m in found if m.health <= rule.weaken_hp]
        strong = [m for m in found if m.health > rule.weaken_hp]
        if found:
            unseen = 0
        if weak:
            target = min(weak, key=lambda m: m.position.distance_to(where.position))
            capture_one(plan, target, cap=cap, log=log, position=position, walk=walk,
                        have=have, use_item=use_item, click_object=click_object, sleep=sleep, now=now)
            reveals = 0
            continue
        if (dragging and state.player.in_combat and flee is not None and not strong
                and now() - last_reveal < DRAG_WAIT_SECONDS):
            # Live 20261214-034754 and -040718: combat begins with the
            # Cantation's 2-second cast, but the revealed creature reached
            # the client 3.3 to 5.5 seconds after the read in the fights
            # where it showed at all; running at 3 seconds hit nothing.
            sleep(.4)
            continue
        if dragging and state.player.in_combat and flee is not None:
            # Live 20261214-033152: one Rift Spawn showed, and others its
            # call for help brought stayed invisible; he lost half his health
            # in six seconds. One instant hit keeps the visible one chasing
            # (a creature hurt in the last ten seconds ignores its leash);
            # the unhurt, invisible ones give up past the leash ring and
            # vanish. He fights the one that followed out there.
            dragging = False
            if not strong:
                log_census(census, state, where, log)
            target = min(strong, key=lambda m: m.position.distance_to(where.position), default=None)
            log(f'Capture quest: drawing the {rule.target_name} out, away from the others, before fighting')
            flee(state, plan.spawns, nova=False, opener=target, draw_entry=rule.target)
            continue
        if len(strong) > MAX_REVEALED and state.player.in_combat and flee is not None:
            log(f'Capture quest: {len(strong)} {rule.target_name}s revealed at once, more than '
                f'{MAX_REVEALED}; rooting them and getting away so they give up')
            flee(state, plan.spawns)
            tried_spots.add(spot)
            spot = None
            continue
        if strong and state.player.in_combat:
            # They attack once revealed: the normal defensive fight (Frost
            # Nova, retreat, healing) wears them down; at their lowest HP
            # they stun themselves and stop fighting. When the defence cannot
            # take the fight (it lost its target to the stunned one) he
            # strikes the creature he can see himself.
            target = min(strong, key=lambda m: (m.health, m.position.distance_to(where.position)))
            if defend(state) is False:
                strike(state, target)
            continue
        if strong:
            target = min(strong, key=lambda m: (m.health, m.position.distance_to(where.position)))
            strike(state, target)
            continue
        if state.player.in_combat:
            if defend(state) is False:
                unseen += 1
                if unseen_attacker(state, tick=unseen, rule=rule, log=log, look=look,
                                   use_item=use_item, flee=flee, sleep=sleep, spawns=plan.spawns,
                                   census=lambda: log_census(census, state, where, log), aoe=aoe):
                    # Not straight back into the same invisible one.
                    shun(rule, spot, tried_spots, log)
                    spot, unseen = None, 0
            continue
        unseen = 0
        goal, near = (reading[spot], 3.) if spot in reading else (spot, 8.)
        if where.position.distance_to(goal) > near:
            walk(state, where, goal)
            continue
        if not rule.reveal_item:
            sleep(1.)
            continue
        if reveals >= REVEAL_TRIES and now() - last_reveal < REVEAL_WAIT_SECONDS:
            sleep(.3)   # a revealed one can take over 3 s to show up
            continue
        if reveals >= REVEAL_TRIES:
            tried_spots.add(spot)
            spot, reveals = None, 0
            log(f'Capture quest: no {rule.target_name} appeared here; trying another spawn spot')
            continue
        if now() - last_reveal < 11:
            sleep(.5)
            continue
        if rest is not None and needs_rest(state):
            log(f'Capture quest: resting before the next reveal (HP {state.player.health}/'
                f'{state.player.max_health})')
            rest(state)
            continue
        log(f'Capture quest: using item {rule.reveal_item} to reveal the {rule.target_name}')
        use_item(rule.reveal_item)
        last_reveal, reveals = now(), reveals + 1
        sleep(2.)


DRAG_WAIT_SECONDS = 7.      # after a read, how long he looks for the revealed creature before running
REST_HEALTH, REST_MANA = .9, .8   # he reveals only at or above these


def needs_rest(state):
    resources = getattr(state, 'resources', None)
    low_mana = resources is not None and resources.mana < REST_MANA * max(1, resources.max_mana)
    return state.player.health < REST_HEALTH * max(1, state.player.max_health) or low_mana


# Below this share of health an unseen attacker is escaped, not searched for.
# Live 20261221-005353: from 264 to 79 of 292 HP in ten seconds of looking
# for one he could not see; it checked at 35% and he died on the way out.
FLEE_HEALTH = .5
UNSEEN_TICKS = 2            # checks with nothing to hit it with before he leaves


def log_census(census, state, where, log):
    """What the client's object list holds near him: tells invisible from off screen."""
    try:
        near = [m for m in census(state, where) if m.position.distance_to(where.position) <= 20]
    except (LiveControlError, OSError, ValueError, RuntimeError) as exc:
        log(f'Capture quest: could not read nearby creatures ({exc})')
        return
    log('Capture quest: creatures within 20 yards in client memory: '
        + (', '.join(f'{m.entry} HP {m.health} at {m.position.distance_to(where.position):.0f}y'
                     for m in near) or 'none'))


def unseen_attacker(state, *, tick, rule, log, look, use_item, flee, sleep, spawns=(), census=None,
                    aoe=None):
    """Find, reveal or escape what is hitting him when nothing can be targeted.

    Live 20261214-023035 and 20261214-024823: a Rift Spawn bit him while
    still invisible; turning around found nothing (the client is never sent
    an invisible creature) and he died at full mana both times. First he
    looks once, then reads the reveal item again (it reveals everything near
    him), and below half health he roots what is around him and leaves: a
    creature that gives up the chase evades, and the Rift Spawn's script
    despawns it then.
    """
    hp = state.player.health / max(1, state.player.max_health)
    if census is not None:
        census()
    if flee is not None and hp < FLEE_HEALTH:
        log(f'Capture quest: an attacker he cannot see or target (HP {state.player.health}/'
            f'{state.player.max_health}); rooting it and getting away so it gives up')
        flee(state, spawns)
        return True
    if tick == 1 and look is not None:
        log(f'Capture quest: in combat with nothing he can target (HP {state.player.health}/'
            f'{state.player.max_health}); turning to find the attacker')
        try:
            look(state)
            return
        except LiveControlError as exc:
            log(f'Capture quest: could not turn to look ({exc})')
    if aoe is not None and aoe(state):
        # Live 20261214-042432: a second read only brought more of them, and
        # drawing one out made even the one he hit give up. An area spell
        # needs no target: it hurts what he cannot see (Rift Spawns resist
        # no arcane), and none of them can die below 1 HP, so it only ever
        # wears them down for capture.
        sleep(.3)
        return
    if flee is not None and tick > UNSEEN_TICKS:
        # No area spell on the bar (Arcane Explosion comes at 14 but may not
        # be placed): nothing hurts it, so waiting only loses health.
        log(f'Capture quest: nothing he can hit it with (HP {state.player.health}/'
            f'{state.player.max_health}); rooting it and getting away so it gives up')
        flee(state, spawns)
        return True
    sleep(.5)


CAPTURE_CLICKS = 3          # rounds of clicking the coffer, then the filled coffer
FILLED_APPEAR_SECONDS = 6.  # the creature's 2 s 'Create Filled Containment Coffer' cast, and margin


def capture_one(plan, target, *, cap, log, position, walk, have, use_item, click_object, sleep, now):
    """Stand beside a worn-down creature and capture it.

    The item puts a Containment Coffer down (0.5 s cast); clicking it pulls
    the creature in, which casts the 2-second 'Create Filled Containment
    Coffer'; the Filled Containment Coffer then has to be opened (a 1 s
    Opening cast) and looted. Live 20261221-005353 clicked each once, did not
    wait for the loot window and gave up. Now each step waits for the next
    object and a step that did not take is clicked again.
    """
    rule = plan.rule
    before = have(rule.item)
    deadline = now() + STUN_SECONDS
    log(f'Capture quest: {rule.target_name} is worn down; capturing it')
    while now() < deadline:
        state = cap()
        where = position(state)
        if where.position.distance_to(target.position) <= BESIDE + 1:
            break
        walk(state, where, target.position)
    else:
        raise CaptureFailed(f'Could not reach the worn-down {rule.target_name} in time')
    use_item(rule.capture_item)
    sleep(1.)
    filled = False
    for attempt in range(CAPTURE_CLICKS):
        if not filled:
            try:
                click_object(rule.capture_object, rule.capture_object_name, target.position)
            except ObjectMissing:
                if attempt == 0:
                    raise
        try:
            click_object(rule.result_object, rule.result_object_name, target.position,
                         appear_seconds=FILLED_APPEAR_SECONDS, loot=True)
        except ObjectMissing:
            log(f'Capture quest: no {rule.result_object_name} after {FILLED_APPEAR_SECONDS:.0f} s; '
                f'clicking the {rule.capture_object_name} again')
            continue
        filled = True
        for _ in range(6):
            if have(rule.item) > before:
                log(f'Capture quest: captured; {plan.item_name} {have(rule.item)}/{plan.required}')
                return
            sleep(.5)
        log(f'Capture quest: no {plan.item_name} in the bags yet; opening the '
            f'{rule.result_object_name} again')
    raise CaptureFailed(f'The capture gave no {plan.item_name}')
