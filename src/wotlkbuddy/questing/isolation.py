"""Who joins a fight: the camp inventory and forecast behind the one fight check.

Live 20261218-175956: between Arlan and Captain Melrache stood two static
guards and two patrols. The pull checks looked only at what stood next to
the chosen enemy at that moment, so a guard pull was approved while a patrol
was a few seconds away; the patrol walked in, brought the second patrol and
the other guard, and he died to three Scarlets.

This module answers who would end up in a fight; fight_verdict.py, the one
fight check every pull passes, decides what to do about it. An inventory of
the live hostiles around him is taken (each classed as standing guard or
patrol, from movement he has seen and the realm's waypoint data), and the
enemies that would join are forecast:

* the chosen enemy;
* anything standing close enough to answer its call for help;
* anything within aggro reach of where he stands to fight;
* any patrol whose realm loop brings it into sight of him before the fight is
  over, whichever floor it is on now (patrol_walk), and whoever stands where
  it sees him; one with no known loop when it is within PATROL_REACH.

Gray enemies do not notice him (the fight check adds the ones that answer a
call for help). When too many would come, the enemy that can be fought alone
(or with one partner) is named as the next pull; patrols first among equals.
"""
from dataclasses import dataclass
from math import hypot
from time import monotonic

MAX_ENGAGED = 2
WEAK_ENGAGED = 3      # three at once when every one of them is clearly weaker
WEAK_GAP = 3          # levels below him


def outclassed(player, mobs):
    """Every enemy here is ordinary melee, 3+ levels below him, on average more.

    Live 20261219-015956, the Agamand crypt: Ancestors of level 9-11 against a
    level 14 mage. He won every fight with health to spare, yet stood at the
    stairs refusing a pull of three ('no pull of two or fewer') while they
    wandered. The operator: 'we are higher level than the monsters'. Against such a
    group a third enemy is fine: openers from range, Frost Nova, Fire Blast.
    """
    if not fair_fight(player, mobs):
        return False
    # On average more than WEAK_GAP below: three level-10 Scarlets against a
    # level-13 mage (the Melrache camp) stay a pair-at-most fight.
    return sum(player.level - m.level for m in mobs) > WEAK_GAP * len(mobs)


def fair_fight(player, mobs):
    """Every enemy is ordinary melee at least WEAK_GAP levels below him.

    A group like this, three at most, is a fight he wins at full health and
    mana (live 20261219-031047: three level 11 Ancestors at level 14, won with
    a potion to spare). Taken when no smaller pull is on offer.
    """
    from wotlkbuddy.combat.mob_roles import role_of
    if not isinstance(getattr(player, 'level', None), int) or not mobs:
        return False
    return all(getattr(m, 'classification', 'normal') in ('normal', 'unknown')
               and isinstance(getattr(m, 'level', None), int)
               and m.level <= player.level - WEAK_GAP
               and role_of(getattr(m, 'entry', 0)) not in ('healer', 'caster') for m in mobs)


def step_fight_ok(player, mobs):
    """Walking within reach of these is a fight he would also take as a pull.

    The one fight check's strength and size rule (fight_verdict.fits). An
    enemy of unknown level close by makes the fight check wait, so no step
    is taken into one's reach either.
    """
    from wotlkbuddy.questing.fight_verdict import fits
    if not mobs:
        return True
    return all(isinstance(getattr(m, 'level', None), int) for m in mobs) and fits(player, mobs)


def engage_limit(player, mobs):
    """How many of these he fights at once: the one fight check's limit."""
    from wotlkbuddy.questing.fight_verdict import fight_limit
    return fight_limit(player, tuple(mobs))
AGGRO_YARDS = 15.
PATROL_REACH = 30.
SCAN_YARDS = 48.
CHOICE_SECONDS = 60.
MOVED_YARDS = 1.5
WANDER_YARDS = 12.    # random movement around a spawn stays inside this...
WANDER_SECONDS = 8.   # ...and a patrol walks farther than that in this long
FLOOR_GAP = 8.        # a crypt or tower floor: this much higher or lower...
FLOOR_SLOPE = .5      # ...and steeper than a walkable hillside between them


@dataclass(frozen=True)
class Forecast:
    chosen: object
    joiners: tuple
    reasons: tuple

    @property
    def count(self):
        return 1 + len(self.joiners)


def _sightings(driver):
    memory = getattr(driver, 'camp_sightings', None)
    if not isinstance(memory, dict):
        memory = {}
        driver.camp_sightings = memory
    return memory


def note_positions(driver, enemies, *, now=monotonic):
    """Remember where each GUID was first seen and how far it has strayed."""
    from wotlkbuddy.questing.patrol_walk import note_heading
    memory = _sightings(driver)
    stamp = now()
    for key in [k for k, v in memory.items() if stamp - v[0] > 180]:
        memory.pop(key, None)
    for m in enemies:
        note_heading(driver, m, stamp)
        first = memory.get(m.guid)
        if first is None:
            memory[m.guid] = (stamp, m.position, False, 0.)
            continue
        gap = first[1].distance_to(m.position)
        farthest = max(first[3] if len(first) > 3 else float('inf'), gap)
        memory[m.guid] = (first[0], first[1], first[2] or gap > MOVED_YARDS, farthest)


TRAIL_STEP, TRAIL_POINTS, TRAIL_GAP = 2., 40, 12.


def note_trail(driver, map_id, position):
    """The ground he has just walked, for falling back over."""
    trail = getattr(driver, 'trail', None)
    if not isinstance(trail, list):
        trail = []
        try:
            driver.trail = trail
        except AttributeError:
            return
    # Back at a place he passed before (after a rest or a fight): drop the loop.
    again = next((i for i, (m, p) in enumerate(trail[:-1]) if m == map_id and p.distance_to(position) <= 3.), None)
    if again is not None:
        del trail[again + 1:]
    if trail and (trail[-1][0] != map_id or trail[-1][1].distance_to(position) > TRAIL_GAP):
        trail.clear()        # a death, a flight or a hearthstone: not one walk
    if not trail or trail[-1][1].distance_to(position) >= TRAIL_STEP:
        trail.append((map_id, position))
        del trail[:-TRAIL_POINTS]


def quiet_trail(driver, map_id, origin, enemies, distance_wanted):
    """[origin, ... a point] back over his own steps to where nobody left alive reaches him."""
    from wotlkbuddy.questing.sight import visible_gap
    trail = [p for m, p in getattr(driver, 'trail', None) or () if m == map_id]
    if not trail or trail[-1].distance_to(origin) > TRAIL_GAP:
        return None
    path, walked = [origin], 0.
    for point in reversed(trail):
        gap = path[-1].distance_to(point)
        if gap < .5:
            continue
        walked += gap
        if gap > TRAIL_GAP or walked > 45.:
            return None
        path.append(point)
        if walked >= 5. and all(visible_gap(map_id, m.position, (point,))
                                >= distance_wanted(m) + (wanderer(driver, m) or 0.) for m in enemies):
            return path
    return None


def wanderer(driver, mob, *, now=monotonic):
    """Yards a creature strays around its spawn, when it only wanders.

    Live 20261218-205950: every Ancestor in the Agamand crypt shuffles a few
    yards around its spawn, so all twenty were called patrols and each one
    within 30 yards counted as walking into any fight. A creature watched for
    WANDER_SECONDS that has never strayed more than WANDER_YARDS from where it
    was first seen is a standing guard with a slightly longer reach. Anything
    that strays farther is a patrol for good. Until then movement still means
    patrol, so a patrol seen for the first time is treated as before.
    """
    seen = _sightings(driver).get(mob.guid)
    if seen is None or not seen[2] or len(seen) < 4:
        return None
    if seen[3] > WANDER_YARDS or now() - seen[0] < WANDER_SECONDS:
        return None
    return seen[3]


def home_of(driver, map_id, mob):
    """Its spawn and how far it strays, from the realm; None for a patrol or when the realm does not say."""
    from wotlkbuddy.navigation.haunts import haunt
    from wotlkbuddy.questing.patrol_walk import on_its_loop
    home = haunt(map_id, mob.entry, mob.position)
    return None if home is None or on_its_loop(driver, map_id, mob) else home


def closer(driver, map_id, mob, spot):
    """Yards nearer to `spot` than now this creature may come by wandering."""
    home = home_of(driver, map_id, mob)
    if home is None:
        return (wanderer(driver, mob) or 0.) / 2
    now, nearest = (hypot(p[0] - spot.x, p[1] - spot.y) for p in ((mob.position.x, mob.position.y), home))
    return max(0., now - max(0., nearest - home[3]))


def route_legs(driver, map_id, entry):
    routes = getattr(driver, 'guard_routes', None)
    return routes.get((map_id, entry), ()) if isinstance(routes, dict) else ()


STEP_SECONDS = 6.       # a step, a look round and the opening cast
CAST_SECONDS = 3.5      # until the opening bolt lands


def by_the_time_it_lands(driver, map_id, mob, *, now=monotonic):
    """Where it stands now and, when it is on its way somewhere, where that takes it during the opening cast.

    A pull is timed for the moment the neighbour stands off or walks away.
    """
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.patrol_walk import WALK_YARDS
    here = mob.position
    last = (getattr(driver, 'patrol_headings', None) or {}).get(mob.guid)
    if last is None or last[2] is None or now() - last[0] > 1.5:
        return (here,)      # not seen to move just now
    dx, dy = last[2]
    size, home = hypot(dx, dy), home_of(driver, map_id, mob)
    ahead = CAST_SECONDS * WALK_YARDS
    points = [here]
    for part in (.5, 1.):
        p = Vec3(here.x + dx / size * ahead * part, here.y + dy / size * ahead * part, here.z)
        if home is not None and hypot(p.x - home[0], p.y - home[1]) > home[3] + 1.:
            break           # it turns round before that
        points.append(p)
    return tuple(points)


def is_patrol(driver, map_id, mob):
    from wotlkbuddy.questing.patrol_walk import on_its_loop
    if home_of(driver, map_id, mob) is not None:
        return False
    if on_its_loop(driver, map_id, mob):
        return True
    seen = _sightings(driver).get(mob.guid)
    if wanderer(driver, mob) is not None:
        return False
    if seen is not None and seen[2]:
        return True
    history = getattr(driver, 'guard_motion', None)
    if isinstance(history, dict):
        record = history.get((map_id, mob.entry, mob.guid))
        if record is not None and record[2] and (seen is None or not seen[2]
                                                 or record[1].distance_to(mob.position) > WANDER_YARDS):
            return True
    stationary = getattr(driver, 'stationary_guards', None)
    if isinstance(stationary, (set, frozenset)) and mob.guid in stationary:
        return False
    from wotlkbuddy.questing.guard_watch import on_route
    return on_route(mob.position, route_legs(driver, map_id, mob.entry))


def apart(a, b):
    """Two points on different floors: a ceiling between them, not a slope.

    Live 20261218-205950: at the top of the Agamand family crypt every
    Ancestor on the three floors below (9 to 32 yards down) was counted as
    joining his fight, so no pull was ever 'two or fewer' and he stood at the
    door for twenty minutes while they came up one at a time. A creature on
    another floor has no line of sight: it neither notices him nor answers a
    call for help. Outdoors (hills, the Scarlet camps, Vachon's ridge) the
    realm spawns never meet this test; buildings, crypts and caves do.
    """
    dz = abs(a.z - b.z)
    return dz >= FLOOR_GAP and dz >= FLOOR_SLOPE * hypot(a.x - b.x, a.y - b.y)


def floor_distance(p, q):
    """Distance from p to q, or infinity when q is on another floor."""
    return float('inf') if apart(p, q) else p.distance_to(q)


def floor_segment_gap(p, a, b):
    """Flat gap from p to a route leg, ignoring the parts on another floor."""
    q = leg_point(p, a, b)
    return float('inf') if apart(p, q) else hypot(p.x - q.x, p.y - q.y)


def _segment_gap(p, a, b):
    dx, dy = b.x - a.x, b.y - a.y
    length = dx * dx + dy * dy
    t = 0. if length == 0 else max(0., min(1., ((p.x - a.x) * dx + (p.y - a.y) * dy) / length))
    return hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy))


def leg_point(p, a, b):
    """The point of leg a-b nearest to p on the map, at the leg's own height."""
    from wotlkbuddy.game.types import Vec3
    dx, dy = b.x - a.x, b.y - a.y
    length = dx * dx + dy * dy
    t = 0. if length == 0 else max(0., min(1., ((p.x - a.x) * dx + (p.y - a.y) * dy) / length))
    return Vec3(a.x + t * dx, a.y + t * dy, a.z + t * (b.z - a.z))


WEAKER_LEVELS = 2


def weaker(player, m):
    """Two levels or more below him: a fight he wins when it comes."""
    level, mine = getattr(m, 'level', None), getattr(player, 'level', None)
    return isinstance(level, int) and isinstance(mine, int) and level <= mine - WEAKER_LEVELS


def notice_yards(player, m):
    """How close this one may come before it attacks him, never less than AGGRO_YARDS."""
    from wotlkbuddy.questing.safe_rest import aggro_radius
    if not isinstance(getattr(player, 'level', None), int):
        return AGGRO_YARDS
    return max(AGGRO_YARDS, aggro_radius(player, m))


def walks_in(m, enemies, spot, *, player, driver, map_id, company):
    """Why this patrol ends up in the fight: its realm route brings it past him in time.

    Whatever its level and whichever floor it is on now. Those standing where
    it first sees him answer its call and are added to `company`.
    """
    from wotlkbuddy.navigation.assist import call_yards, helps
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.patrol_walk import RISE, coming, fight_window
    from wotlkbuddy.questing.sight import walled
    soon = coming(driver, map_id, m, spot, notice_yards(player, m) + 1., within=fight_window(driver))
    if soon is None:
        return None
    seconds, place = soon
    company.extend((o, 'stands where that patrol sees him') for o in enemies
                   if o.guid != m.guid and not gray_to(player, o) and helps(o.entry, m.entry) and abs(o.position.z - place.z) <= RISE
                   and o.position.distance_to(place) <= call_yards(o.entry, m.entry) and not walled(map_id, o.position, place))
    return f'patrol, walks past {place.distance_to(spot):.0f}y away in {seconds:.0f}s'


def forecast(chosen, enemies, spot, *, player, driver, map_id):
    """Who fights if he pulls `chosen` while standing at `spot`."""
    from wotlkbuddy.navigation.assist import call_yards, helps
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.patrol_walk import on_its_loop
    from wotlkbuddy.questing.sight import visible_gap, walled
    joiners, reasons, company = [], [], []
    target = by_the_time_it_lands(driver, map_id, chosen)
    for m in enemies:
        if m.guid == chosen.guid or gray_to(player, m):
            continue
        same_floor = abs(m.position.z - chosen.position.z) <= 4
        path = by_the_time_it_lands(driver, map_id, m)
        flat = min(hypot(a.x - b.x, a.y - b.y) for a, b in ((path[0], target[0]), (path[-1], target[-1]),
                                                            (path[len(path) // 2], target[len(target) // 2])))
        why = None
        # A wall or floor between them: it neither sees him nor hears the call
        # (the operator's Fenris Keep climb, demo 20261221-182902; see sight.py).
        # Social aggro at the pull, not the flee-for-help radius: that call goes
        # out at low health, and Fire Blast finishes him before he runs.
        if same_floor and flat <= call_yards(m.entry, chosen.entry) and helps(m.entry, chosen.entry) and not walled(map_id, m.position, chosen.position):
            why = f'{flat:.0f}y from it'
        elif (floor_distance(m.position, spot) <= notice_yards(player, m) + closer(driver, map_id, m, spot)
              and not walled(map_id, m.position, spot)):
            why = f'{m.position.distance_to(spot):.0f}y from where he fights'
        elif is_patrol(driver, map_id, m) and not on_its_loop(driver, map_id, m):
            near = visible_gap(map_id, m.position, (spot, chosen.position))
            if near <= PATROL_REACH:
                why = f'patrol {near:.0f}y away'
        if not why:
            # A patrol on its own realm loop is followed along it (patrol_walk),
            # not judged by every route that shares its name.
            why = walks_in(m, enemies, spot, player=player, driver=driver, map_id=map_id, company=company)
        if why:
            joiners.append(m)
            reasons.append(f'{getattr(m, "name", None) or m.entry} ({why})')
    for m in getattr(driver, 'distant_patrols', None) or ():
        why = None if gray_to(player, m) else walks_in(m, enemies, spot, player=player, driver=driver,
                                                       map_id=map_id, company=company)
        if why:
            joiners.append(m)
            reasons.append(f'{getattr(m, "name", None) or m.entry} ({why})')
    have = {chosen.guid, *(m.guid for m in joiners)}
    from wotlkbuddy.questing.lost_fights import came_together
    company += [(m, 'came along when he died') for m in came_together(player, chosen, enemies)]
    for m, why in company:
        if m.guid not in have:
            have.add(m.guid)
            joiners.append(m)
            reasons.append(f'{getattr(m, "name", None) or m.entry} ({why})')
    return Forecast(chosen, tuple(joiners), tuple(reasons))


STROLL_YARDS = 3.       # how much nearer a neighbour who walks about may be when the bolt lands


def may_come(fight, enemies, *, player, driver, map_id):
    """Those just out of earshot of the one he pulls, when one of the two walks about: he is ready for them as well.

    Live 20270101-194754: one Scytheclaw 'alone', two more 14 and 16 yards from it. He pulled at 76% mana, both
    came, and he died.
    """
    from wotlkbuddy.navigation.assist import call_yards, helps
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.sight import walled
    one, counted = fight.chosen, {fight.chosen.guid, *(j.guid for j in fight.joiners)}
    return tuple(m for m in enemies if m.guid not in counted and not gray_to(player, m) and helps(m.entry, one.entry)
                 and abs(m.position.z - one.position.z) <= 4
                 and hypot(m.position.x - one.position.x, m.position.y - one.position.y)
                 <= call_yards(m.entry, one.entry) + STROLL_YARDS
                 and on_the_move(driver, map_id, (one, m)) and not walled(map_id, m.position, one.position))


def arrival(enemies, spot, *, player, driver, map_id):
    """Everyone in the fight that starts when he walks to `spot`: who notices him there, and who comes with them.

    Live 20261225-183755, the prison yard at Durnholde: the plan said 'none
    from here, 10 that cannot be split', and the step out of the door was
    allowed because one Shadow Mage would see him. Her two Watchmen came too.
    """
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.patrol_walk import coming
    from wotlkbuddy.questing.sight import visible_gap
    group = {}
    for m in enemies:
        if gray_to(player, m) or m.guid in group:
            continue
        reach = notice_yards(player, m) + closer(driver, map_id, m, spot)
        if (visible_gap(map_id, m.position, (spot,), reach) > reach
                and coming(driver, map_id, m, spot, reach, within=STEP_SECONDS) is None):
            continue
        for one in (m, *forecast(m, enemies, spot, player=player, driver=driver, map_id=map_id).joiners):
            group[one.guid] = one
    return tuple(group.values())


def on_the_move(driver, map_id, mobs):
    """Some of these walk about: a moment later they may stand apart."""
    return any(is_patrol(driver, map_id, m) or (home_of(driver, map_id, m) or (0., 0., 0., wanderer(driver, m) or 0.))[3]
               for m in mobs)


def describe(m, driver, map_id, origin):
    home = home_of(driver, map_id, m)
    stray = home[3] if home else wanderer(driver, m)
    kind = ('patrol' if is_patrol(driver, map_id, m)
            else f'guard (wanders {stray:.0f}y)' if stray else 'guard')
    return (f'{getattr(m, "name", None) or m.entry} L{m.level if m.level is not None else "?"} '
            f'{kind} {m.position.distance_to(origin):.0f}y')


def isolated_choice(enemies, spot, *, player, driver, map_id, exclude=(), fair=False, limit=None):
    """The enemy he can fight alone (or with one partner) from here, or None.

    fair: instead the smallest pull of up to WEAK_ENGAGED that is a fair fight.
    limit(group): how many he takes now (fight_verdict.limit_now), if known.
    """
    from wotlkbuddy.questing.sight import no_shot
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    options = []
    for m in enemies:
        if (m.guid in exclude or set_aside(driver, m.guid) or gray_to(player, m) or unwinnable_enemy(player, m)
                or apart(m.position, spot) or no_shot(map_id, spot, m.position)):
            continue
        f = forecast(m, enemies, spot, player=player, driver=driver, map_id=map_id)
        group = (m, *f.joiners)
        if (f.count <= WEAK_ENGAGED and fair_fight(player, group) if fair
                else f.count <= (limit(group) if limit else engage_limit(player, group))):
            options.append((f.count, not is_patrol(driver, map_id, m),
                            m.position.distance_to(spot), m.guid, f))
    return min(options)[-1] if options else None


SET_ASIDE_SECONDS = 45.     # then he tries to select it again


def cannot_select(driver, guid, *, now=monotonic):
    """He turned to it and it still could not be selected from here: plan without it for now.

    Live 20261224-173116: the same Hillsbrad Farmhand was named 25 times in a
    row, and the client kept selecting another of that name beside Farmer Getz.
    """
    driver.unselectable = {**(getattr(driver, 'unselectable', None) or {}), guid: now()}


def set_aside(driver, guid, *, now=monotonic):
    memory = getattr(driver, 'unselectable', None)
    return isinstance(memory, dict) and now() - memory.get(guid, -99.) <= SET_ASIDE_SECONDS


def remember_choice(driver, mob, *, now=monotonic):
    driver.isolation_choice = (mob.guid, mob.entry, now())


def current_choice(driver, *, now=monotonic):
    choice = getattr(driver, 'isolation_choice', None)
    if isinstance(choice, tuple) and len(choice) == 3 and now() - choice[2] <= CHOICE_SECONDS:
        return choice[0]
    return None


def isolation_order(driver, candidates):
    """Corridor candidates (distance, guid, entry) with the isolated pull first."""
    guid = current_choice(driver)
    if guid is None:
        return candidates
    return sorted(candidates, key=lambda c: c[1] != guid)


def gated_assess(survey_pull, *, driver, capture, log, player_position, target_position):
    """driver.assess_pull: the pull survey, which ends in the one fight check."""
    def assess(snapshot, entries=()):
        return survey_pull(initial=snapshot, capture=capture, driver=driver,
                           player_position=player_position, target_position=target_position,
                           quest_entries=entries, log=log)
    return assess


