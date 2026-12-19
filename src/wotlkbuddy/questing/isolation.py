"""Isolate every fight: never more than two enemies engaged at once.

Live 20261218-175956: between Arlan and Captain Melrache stood two static
guards and two patrols. The pull checks looked only at what stood next to
the chosen enemy at that moment, so a guard pull was approved while a patrol
was a few seconds away; the patrol walked in, brought the second patrol and
the other guard, and he died to three Scarlets.

Every approved pull now passes one more check. An inventory of the live
hostiles around him is taken (each classed as standing guard or patrol, from
movement he has seen and the realm's waypoint data), and the enemies that
would end up in the fight are forecast:

* the chosen enemy;
* anything standing close enough to answer its call for help;
* anything within aggro reach of where he stands to fight;
* any patrol now within PATROL_REACH of him or the target, or whose realm
  route passes within ROUTE_REACH of either: it walks in mid-fight.

Gray enemies (no proximity aggro) do not count. If more than MAX_ENGAGED
would fight, the pull is refused and the enemy that can be fought alone (or
with one partner) is named as the next pull; targeting takes it first.
Patrols come first among equals: a standing guard waits, a patrol does not.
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
    wandered. Sean: 'we are higher level than the monsters'. Against such a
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

    Up to MAX_ENGAGED ordinary melee not above his level (the pair any pull
    allows), or up to WEAK_ENGAGED that are all a fair fight.
    """
    from wotlkbuddy.combat.mob_roles import role_of
    if not mobs:
        return True
    if len(mobs) <= WEAK_ENGAGED and fair_fight(player, mobs):
        return True
    level = getattr(player, 'level', None)
    return (isinstance(level, int) and len(mobs) <= MAX_ENGAGED and all(
        getattr(m, 'classification', 'normal') in ('normal', 'unknown')
        and isinstance(getattr(m, 'level', None), int) and m.level <= level
        and role_of(getattr(m, 'entry', 0)) not in ('healer', 'caster') for m in mobs))


def engage_limit(player, mobs):
    return WEAK_ENGAGED if outclassed(player, mobs) else MAX_ENGAGED
AGGRO_YARDS = 15.
PATROL_REACH = 30.
ROUTE_REACH = 20.
SCAN_YARDS = 48.
CHOICE_SECONDS = 60.
MOVED_YARDS = 1.5
WANDER_YARDS = 12.    # random movement around a spawn stays inside this...
WANDER_SECONDS = 8.   # ...and a patrol walks farther than that in this long
FLOOR_GAP = 8.        # a crypt or tower floor: this much higher or lower...
FLOOR_SLOPE = .5      # ...and steeper than a walkable hillside between them
CONTROL_PLANS = ('crowd-controlled', 'reactive control')
WEAK_PLANS = ('gray enemies only', 'trivial full-census', 'clearly weaker enemies',
              'bounded direct weak corridor', 'bounded weaker ordinary', 'three weaker normal')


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
    memory = _sightings(driver)
    stamp = now()
    for key in [k for k, v in memory.items() if stamp - v[0] > 180]:
        memory.pop(key, None)
    for m in enemies:
        first = memory.get(m.guid)
        if first is None:
            memory[m.guid] = (stamp, m.position, False, 0.)
            continue
        gap = first[1].distance_to(m.position)
        farthest = max(first[3] if len(first) > 3 else float('inf'), gap)
        memory[m.guid] = (first[0], first[1], first[2] or gap > MOVED_YARDS, farthest)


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


def route_legs(driver, map_id, entry):
    routes = getattr(driver, 'guard_routes', None)
    return routes.get((map_id, entry), ()) if isinstance(routes, dict) else ()


def is_patrol(driver, map_id, mob):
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
    dx, dy = b.x - a.x, b.y - a.y
    length = dx * dx + dy * dy
    t = 0. if length == 0 else max(0., min(1., ((p.x - a.x) * dx + (p.y - a.y) * dy) / length))
    from wotlkbuddy.game.types import Vec3
    q = Vec3(a.x + t * dx, a.y + t * dy, a.z + t * (b.z - a.z))
    return float('inf') if apart(p, q) else hypot(p.x - q.x, p.y - q.y)


def _segment_gap(p, a, b):
    dx, dy = b.x - a.x, b.y - a.y
    length = dx * dx + dy * dy
    t = 0. if length == 0 else max(0., min(1., ((p.x - a.x) * dx + (p.y - a.y) * dy) / length))
    return hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy))


def route_passes(legs, points, reach):
    return any(floor_segment_gap(p, a, b) <= reach for a, b in legs for p in points)


def forecast(chosen, enemies, spot, *, player, driver, map_id):
    """Who fights if he pulls `chosen` while standing at `spot`."""
    from wotlkbuddy.questing.encounter import ASSIST_YARDS, gray_to
    # Social aggro at the pull, not the flee-for-help radius: that call goes
    # out at low health, and Fire Blast finishes him before he runs.
    reach = ASSIST_YARDS
    joiners, reasons = [], []
    for m in enemies:
        if m.guid == chosen.guid or gray_to(player, m):
            continue
        same_floor = abs(m.position.z - chosen.position.z) <= 4
        flat = hypot(m.position.x - chosen.position.x, m.position.y - chosen.position.y)
        # It strays about half its observed spread either side of its spawn.
        stray = (wanderer(driver, m) or 0.) / 2
        why = None
        if same_floor and flat <= reach:
            why = f'{flat:.0f}y from it'
        elif floor_distance(m.position, spot) <= AGGRO_YARDS + stray:
            why = f'{m.position.distance_to(spot):.0f}y from where he fights'
        elif is_patrol(driver, map_id, m):
            near = min(floor_distance(m.position, spot), floor_distance(m.position, chosen.position))
            if near <= PATROL_REACH:
                why = f'patrol {near:.0f}y away'
            elif route_passes(route_legs(driver, map_id, m.entry), (spot, chosen.position), ROUTE_REACH):
                why = 'patrol route passes the fight'
        if why:
            joiners.append(m)
            reasons.append(f'{getattr(m, "name", None) or m.entry} ({why})')
    return Forecast(chosen, tuple(joiners), tuple(reasons))


def describe(m, driver, map_id, origin):
    stray = wanderer(driver, m)
    kind = ('patrol' if is_patrol(driver, map_id, m)
            else f'guard (wanders {stray:.0f}y)' if stray else 'guard')
    return (f'{getattr(m, "name", None) or m.entry} L{m.level if m.level is not None else "?"} '
            f'{kind} {m.position.distance_to(origin):.0f}y')


def isolated_choice(enemies, spot, *, player, driver, map_id, exclude=(), fair=False):
    """The enemy he can fight alone (or with one partner) from here, or None.

    fair: instead the smallest pull of up to WEAK_ENGAGED that is a fair fight.
    """
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    options = []
    for m in enemies:
        if (m.guid in exclude or gray_to(player, m) or unwinnable_enemy(player, m)
                or apart(m.position, spot)):
            continue
        f = forecast(m, enemies, spot, player=player, driver=driver, map_id=map_id)
        group = (m, *f.joiners)
        if (f.count <= WEAK_ENGAGED and fair_fight(player, group) if fair
                else f.count <= engage_limit(player, group)):
            options.append((f.count, not is_patrol(driver, map_id, m),
                            m.position.distance_to(spot), m.guid, f))
    return min(options)[-1] if options else None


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


def gate_pull(state, plan, *, driver, awareness, player_position, log):
    """Refuse an approved pull that would put more than two enemies on him."""
    from wotlkbuddy.questing.encounter import PullPlan
    if plan is not None and not plan.allowed and awareness is not None and not state.player.in_combat:
        state, plan = honour_choice(state, plan, driver=driver, awareness=awareness,
                                    player_position=player_position, log=log)
    if plan is None or not plan.allowed or awareness is None or state.player.in_combat:
        return state, plan
    chosen = next((m for m in plan.enemies if m.guid == state.player.target_guid), None)
    if chosen is None:
        return state, plan
    try:
        where = player_position(state)
        state, enemies, _ = awareness.survey(state, where, probe=False)
    except Exception as exc:  # the gate must never invent a refusal from a failed read
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return state, plan
    if state.player.in_combat:
        return state, None
    enemies = tuple(e for e in enemies if e.position.distance_to(where.position) <= SCAN_YARDS)
    if not any(e.guid == chosen.guid for e in enemies):
        enemies = (*enemies, chosen)
    note_positions(driver, enemies)
    player, map_id, spot = state.player, where.map_id, where.position
    f = forecast(chosen, enemies, spot, player=player, driver=driver, map_id=map_id)
    # A polymorphed enemy is out of the fight until the others are dead.
    limit = (engage_limit(player, (chosen, *f.joiners))
             + (1 if any(k in plan.reason for k in CONTROL_PLANS) else 0))
    if f.count <= limit:
        if current_choice(driver) == chosen.guid:
            driver.isolation_choice = None
        return state, plan
    log('Camp inventory: ' + '; '.join(describe(m, driver, map_id, spot) for m in
                                     sorted(enemies, key=lambda m: m.position.distance_to(spot))))
    alternative = isolated_choice(enemies, spot, player=player, driver=driver, map_id=map_id)
    if alternative is not None:
        remember_choice(driver, alternative.chosen)
        nxt = (f'next pull {getattr(alternative.chosen, "name", None) or alternative.chosen.entry}'
               f' ({alternative.count} in that fight)')
    else:
        driver.isolation_choice = None
        if any(k in plan.reason for k in WEAK_PLANS):
            log(f'Isolation: {f.count} would fight ({", ".join(f.reasons)}), but no smaller '
                f'pull exists here and the group is weak ({plan.reason}); taking it')
            return state, plan
        nxt = 'nothing can be fought alone from here yet; waiting for patrols to move'
    log(f'Isolation: pulling {getattr(chosen, "name", None) or chosen.entry} would put '
        f'{f.count} on him (max {limit}): {", ".join(f.reasons)}; {nxt}')
    return state, PullPlan(False, (chosen, *f.joiners),
                           f'isolation: {f.count} would fight, max {limit}')


def gated_assess(survey_pull, *, driver, capture, log, player_position, target_position):
    """driver.assess_pull: the ordinary pull survey, then the isolation gate."""
    def assess(snapshot, entries=()):
        state, plan = survey_pull(initial=snapshot, capture=capture, driver=driver,
                                  player_position=player_position, target_position=target_position,
                                  quest_entries=entries, log=log)
        return gate_pull(state, plan, driver=driver, awareness=getattr(driver, 'awareness', None),
                         player_position=player_position, log=log)
    return assess


def honour_choice(state, plan, *, driver, awareness, player_position, log):
    """The pull the inventory picked is taken even if an older rule refused it.

    The older survey counts every Scarlet within 30 yards (they run for help
    at low health), so in a camp it refuses every pull and he walks on into
    the camp instead. The inventory forecast already counted who really joins.
    """
    from wotlkbuddy.questing.encounter import PullPlan
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    guid = state.player.target_guid
    if guid is None or guid != current_choice(driver):
        return state, plan
    player, res = state.player, state.resources
    if (res is None or player.health < .80 * player.max_health
            or res.mana < .60 * max(1, res.max_mana)):
        return state, plan
    try:
        where = player_position(state)
        state, enemies, _ = awareness.survey(state, where, probe=False)
    except Exception as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return state, plan
    chosen = next((e for e in enemies if e.guid == guid), None)
    if chosen is None or unwinnable_enemy(player, chosen) or state.player.in_combat:
        return state, plan
    f = forecast(chosen, enemies, where.position, player=player, driver=driver, map_id=where.map_id)
    if (f.count > engage_limit(player, (chosen, *f.joiners))
            or any(m.level is None for m in (chosen, *f.joiners))):
        return state, plan
    log(f'Isolation: taking the inventory pick {getattr(chosen, "name", None) or chosen.entry} '
        f'({f.count} in that fight) although the older check said: {plan.reason}')
    return state, PullPlan(True, (chosen, *f.joiners), f'isolated by camp inventory: {f.count}')
