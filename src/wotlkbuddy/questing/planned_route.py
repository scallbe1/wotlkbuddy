"""Use the elite-aware route planner on live travel, and let its plan stand.

When a route is refused for a gold-elite patrol, patrol_aware_bypass asks
navigation/route_planner.py for the quickest route that keeps outside each
elite's real aggro range at the moment he passes. If it finds one, it waits
the planned seconds (watching for combat) and returns the route.

While that plan is being walked, the patrol checks that used fixed 50- and
90-yard buffers around every place the elite ever walks check instead where
the elite actually is now, against its aggro range for his level plus a
margin. A live elite that does come that close still stops him.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import hypot
from time import monotonic, sleep

from wotlkbuddy.navigation.patrol_model import aggro_radius, entry_from_guid, load_threats, MARGIN

FOLLOW_YARDS = 25.0     # the plan applies while he is this close to its path
FRESH_SECONDS = 20.0    # live sightings this recent are checked against the plan
EXTRA_SECONDS = 90.0    # a plan expires this long after its planned duration


@dataclass
class ActivePlan:
    path: tuple
    map_id: int
    player_level: int
    expires: float
    explanation: str


def sightings(driver, map_id):
    """(entry, position, seen) for each remembered gold-elite sighting on this map."""
    memory = getattr(driver, 'elite_patrol_memory', None)
    out = []
    if isinstance(memory, dict):
        for (seen_map, key), (position, stamp) in memory.items():
            guid = key[0] if isinstance(key, tuple) else key
            entry = entry_from_guid(guid)
            if entry is not None and (seen_map is None or seen_map == map_id):
                out.append((entry, position, stamp))
    return out


def active_plan(driver, map_id, position, *, now=monotonic):
    plan = getattr(driver, 'route_plan', None)
    if not isinstance(plan, ActivePlan):
        return None
    if plan.map_id != map_id or now() > plan.expires:
        driver.route_plan = None
        return None
    if min(hypot(p.x-position.x, p.y-position.y) for p in plan.path) > FOLLOW_YARDS:
        return None
    return plan


def elite_radius(entry, map_id, player_level):
    """Aggro range plus margin for this elite entry, from realm data (20 yards if unknown)."""
    for threat in load_threats().get(map_id, ()):
        if threat.entry == entry:
            return aggro_radius(threat.detection, threat.level, player_level)+MARGIN
    from wotlkbuddy.navigation.crowd_model import load_crowd
    template = load_crowd()[0].get(entry)
    if template is not None:
        return aggro_radius(template.detection, template.maxlevel, player_level)+MARGIN
    return aggro_radius(20.0, player_level+2, player_level)+MARGIN


def in_the_open(driver, map_id, *, now=monotonic):
    """Creatures far above him, no elites, where he sees them now: for the planner to go round."""
    from wotlkbuddy.navigation.crowd_model import load_crowd
    from wotlkbuddy.navigation.patrol_model import Standing
    from wotlkbuddy.questing.elite_threats import ordinary
    newest = {}
    for entry, place, seen in sightings(driver, map_id):
        if ordinary(entry) and now()-seen <= FRESH_SECONDS and seen > newest.get(entry, (None, -1e9))[1]:
            newest[entry] = place, seen
    kinds = load_crowd()[0]
    return [Standing(0, e, map_id, f'creature {e}', kinds[e].maxlevel, kinds[e].detection, place, 0.)
            for e, (place, _) in newest.items()]


def plan_clear(driver, map_id, points, player_level, *, now=monotonic):
    """True when no fresh live elite is inside its range of any of the points."""
    from wotlkbuddy.questing.elite_threats import fixed_spawns
    from wotlkbuddy.questing.sight import walled
    stamp = now()
    for entry, q, seen in sightings(driver, map_id):
        if stamp-seen > FRESH_SECONDS:
            continue
        radius = elite_radius(entry, map_id, player_level)
        stands = any(spawn.distance_to(q) <= .4 for spawn in fixed_spawns(map_id, entry))
        if any(hypot(p.x-q.x, p.y-q.y) < radius and not (stands and walled(map_id, q, p)) for p in points):
            return False
    return True


def supervised_search_log(capture, guard, log):
    """Use long-search progress points to service Escape, focus and combat."""
    def report(message):
        log(message)
        if message.startswith('Long route:'):
            state = capture()
            guard(state)
            if getattr(state.player, 'in_combat', False):
                from wotlkbuddy.questing.hunt_routes import RouteCombatInterrupted
                raise RouteCombatInterrupted('Combat began while searching for a safe route')
    return report


def plan_patrol_route(nav, world, dest, driver, capture, guard, log, *, now=monotonic, wait=sleep):
    """A planned route around gold elites, after any planned wait; or None."""
    from wotlkbuddy.navigation.route_planner import plan_route
    from wotlkbuddy.questing.recorded_corridors import recorded_corridors
    if not callable(getattr(nav, 'find_path', None)):
        return None
    state = capture()
    guard(state)
    level = getattr(getattr(state, 'player', None), 'level', None)
    if not isinstance(level, int):
        return None
    race = getattr(getattr(state, 'resources', None), 'race_token', '') or ''
    plan = plan_route(nav, world.map_id, world.position, dest, player_level=level,
                      sightings=sightings(driver, world.map_id), now=now(),
                      corridors=recorded_corridors(world.map_id), race=race,
                      passing=in_the_open(driver, world.map_id),
                      log=supervised_search_log(capture, guard, log))
    if plan is None:
        return None
    waited = 0.0
    while waited < plan.wait:
        step = min(1.0, plan.wait-waited)
        wait(step)
        waited += step
        state = capture()
        guard(state)
        if state.player.in_combat:
            from wotlkbuddy.questing.hunt_routes import RouteCombatInterrupted
            raise RouteCombatInterrupted('Combat began while waiting for the patrol to move on')
    driver.route_plan = ActivePlan(tuple(plan.path), world.map_id, level,
                                   now()+plan.seconds+EXTRA_SECONDS, plan.explain())
    return tuple(plan.path)


AT_THE_GOAL = 30.            # a camp this near the goal is there whichever way he comes
WAY_ROUND_SECONDS = 15.      # standing still to find a way round what he cannot fight


def rest_of_plan(nav, world, dest, driver, stamp):
    """The remainder of the way round he is already on, after a fight or a segment."""
    plan = getattr(driver, 'route_plan', None)
    if (not isinstance(plan, ActivePlan) or plan.map_id != world.map_id or stamp >= plan.expires
            or plan.path[-1].distance_to(dest) > 3):
        return None
    i = min(range(len(plan.path)), key=lambda k: plan.path[k].distance_to(world.position))
    if i+1 >= len(plan.path) or plan.path[i].distance_to(world.position) > 25:
        return None
    join = nav.find_path(world.map_id, world.position, plan.path[i+1])
    if not join or join[-1].distance_to(plan.path[i+1]) > 3:
        return None
    return (*join, *plan.path[i+2:])


def crowd_route(nav, world, dest, legs, driver, capture, guard, log, *, now=monotonic, segment_only=False):
    """A route that skirts crowds when that beats fighting through them; or None.

    The operator: run along the edges of the terrain when it makes sense.
    Each normal hostile creature the direct route walks into costs about a
    fight (crowd_model.FIGHT_SECONDS); a route bent to one side wins whenever
    it is quicker overall. Gold elites are still avoided.
    """
    from wotlkbuddy.navigation.crowd_model import Crowd
    from wotlkbuddy.navigation.route_planner import RUN_YARDS, length, plan_route, samples
    if not legs or len(legs) < 2 or not callable(getattr(nav, 'find_path', None)):
        return None
    state = capture()
    guard(state)
    level = getattr(getattr(state, 'player', None), 'level', None)
    race = getattr(getattr(state, 'resources', None), 'race_token', '') or ''
    if not isinstance(level, int) or not race:
        return None
    crowd = Crowd(world.map_id, level, race)
    crowd.closed = tuple(p for stamp, m, p in getattr(driver, 'closed_camps', None) or ()
                         if m == world.map_id and now()-stamp < 600.)
    fights = crowd.cost([p for p, _ in samples(legs)])
    if fights <= 0:
        return None   # nothing to fight on the direct route: nothing to save
    direct = length(legs)/RUN_YARDS+fights
    ahead = [s for s in crowd.blocked([p for p, _ in samples(legs)])
             if hypot(s[1]-dest.x, s[2]-dest.y) > AT_THE_GOAL]
    if ahead:
        onward = rest_of_plan(nav, world, dest, driver, now())
        if onward:
            log('Route planner: carrying on along the way round')
            return onward
    # This is an optional cost comparison over an already connected route.
    # A nearby quest camp can itself be the static crowd. Searching the
    # entire zone cannot remove the last encounter. Mandatory elite bypass
    # planning remains separate in plan_hunt_legs.
    # A camp that refused him on the way there, not at the goal, is worth a
    # real search however short the trip. Live 20261222-174555: 96 yards from the
    # keep gate with a level 22 Bruiser and two casters between, 'no clear
    # local shortcut' about 70 times in 65 minutes; the way round is 600 yards.
    refused = [s for s in ahead if crowd.refused(s)]
    local = segment_only or (not refused and hypot(world.position.x-dest.x, world.position.y-dest.y) <= 160.)
    plan = plan_route(nav, world.map_id, world.position, dest, player_level=level,
                      sightings=sightings(driver, world.map_id), now=now(), crowd=crowd, race=race, local_only=local,
                      search_seconds=WAY_ROUND_SECONDS if refused else None,
                      log=supervised_search_log(capture, guard, log))
    if plan is None or plan.lookout or plan.via == 'direct' or plan.wait > 0 or plan.seconds >= direct:
        return None
    if segment_only and plan.path[-1].distance_to(dest)>3:
        log('Keeping the validated camp segment: alternate endpoint misses its landing')
        return None
    log(f'Route planner: {plan.explain()} instead of the direct route '
        f'({direct-plan.seconds:.0f} seconds quicker counting fights)')
    driver.route_plan = ActivePlan(tuple(plan.path), world.map_id, level,
                                   now()+plan.seconds+EXTRA_SECONDS, plan.explain())
    return tuple(plan.path)
