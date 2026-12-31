"""Plan the quickest route that no gold elite will notice.

This replaces "refuse any route within 50 (or 90) yards of a patrol" with a
plan built from realm data, the way a player would do it:

* every gold elite near the trip comes from elite_patrols.tsv, with its loop,
  pauses, speed and level (navigation/patrol_model.py);
* each one is avoided by its real aggro range for this player's level plus a
  margin, not a fixed buffer; anything else on the way is fought as usual;
* a patrol seen in the last few minutes fixes where it is on its loop, so the
  planner knows where it will be at each moment of the walk and can wait a
  few seconds for it to walk away instead of going the long way round;
* routes tried: the direct navmesh path, paths through points around each
  elite that blocks it, and any operator-recorded corridor that fits.

The plan is the route with the least travel plus waiting time that never
comes inside an elite's range. plan.explain() says in plain words what it
does and how close each elite gets.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import cos, hypot, pi, sin
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.crowd_model import FIGHT_SECONDS
from wotlkbuddy.navigation.patrol_model import (MARGIN, MAX_AGGRO, MAX_WANDER, PHASE_STEP, SIGHT_YARDS, Patrol,
                                                Standing)

RUN_YARDS = 7.0             # player run speed
SAMPLE_YARDS = 2.0
WAIT_STEP = 2.0             # seconds between start times tried
RING_ANGLES = 12
# How far he can drift off a planned line: travel's waypoint arrival radius
# is 1.8 yards. A route may pass an elite at his aggro range plus this.
PATH_FOLLOW_YARDS = 2.0
# Game rule: no elite notices anyone farther than its largest aggro range
# plus its wander, so nothing past that can matter to a route.
REACH = MAX_AGGRO+MAX_WANDER+MARGIN


@dataclass
class Approach:
    name: str
    closest: float
    radius: float


@dataclass
class RoutePlan:
    path: tuple
    wait: float
    seconds: float
    approaches: list = field(default_factory=list)
    via: str = 'direct'
    lookout: bool = False
    fights: int = 0

    def explain(self):
        parts = []
        if self.lookout:
            parts.append('not sure where the patrol is on its loop, so first going to a safe spot '
                         'near the target to watch it; ')
        if self.wait >= 1:
            parts.append(f'waiting {self.wait:.0f} seconds for the patrol to move on, then ')
        walking = self.seconds-self.wait-FIGHT_SECONDS*self.fights
        parts.append(f'taking the {self.via} route ({walking:.0f} seconds of walking'
                     + (f', about {self.fights} fight{"s" if self.fights != 1 else ""} on the way)'
                        if self.fights else ', no fights expected)'))
        near = [a for a in self.approaches if a.closest < a.radius+40]
        if near:
            parts.append('; ' + ', '.join(
                f'{a.name} gets no closer than {a.closest:.0f} yards (notices at {a.radius:.0f})'
                for a in near))
        return ''.join(parts)


def samples(path):
    """(point, seconds from start) every SAMPLE_YARDS along a path."""
    out, elapsed = [(path[0], 0.0)], 0.0
    for a, b in zip(path, path[1:]):
        length = a.distance_to(b)
        steps = max(1, int(length/SAMPLE_YARDS))
        for k in range(1, steps+1):
            f = k/steps
            out.append((Vec3(a.x+(b.x-a.x)*f, a.y+(b.y-a.y)*f, a.z+(b.z-a.z)*f),
                        elapsed+length*f/RUN_YARDS))
        elapsed += length/RUN_YARDS
    return out


def length(path):
    return sum(a.distance_to(b) for a, b in zip(path, path[1:]))


def phases(threat, sightings, now):
    """Possible loop times of a patrol right now, from sightings; None if unknown.

    The loop and its timing come from the realm data, so a sighting never
    goes stale on its own: the newest one fixes the phase, and older ones
    that agree with it narrow it down. An older one that disagrees (the
    patrol was held up by a fight since) is ignored.
    """
    if not isinstance(threat, Patrol):
        return None
    seen = sorted(((stamp, point) for entry, point, stamp in sightings
                   if entry == threat.entry and stamp <= now and threat.clearance(point) <= 8),
                  key=lambda s: s[0], reverse=True)
    found = None
    for stamp, point in seen:
        here = [(p+now-stamp) % threat.period for p in threat.phases_near(point)]
        if not here:
            continue
        if found is None:
            found = here
            continue
        narrowed = [f for f in found if any(loop_gap(f, h, threat.period) <= PHASE_STEP for h in here)]
        if narrowed:
            found = narrowed
    return tuple(sorted(round(f, 1) for f in found)) if found else None


def loop_gap(a, b, period):
    d = abs(a-b) % period
    return min(d, period-d)


def nearby(threat, points, radius):
    """Only path samples that could ever be inside the threat's range."""
    if isinstance(threat, Patrol):
        centre, reach = threat.centre, threat.extent+radius+40
    else:
        centre, reach = threat.position, radius+40
    return [(p, t) for p, t in points if hypot(p.x-centre.x, p.y-centre.y) <= reach]


def closest_pass(threat, points, phase_list, wait, limit=0.0):
    """Closest the player comes to the threat: timed when the phase is known.

    Stops early (returning the offending gap) once a pass under `limit` is found.
    """
    best = float('inf')
    for p, t in points:
        if phase_list is None:
            gap = threat.clearance(p)
            best = min(best, gap)
        else:
            for phase in phase_list:
                q = threat.position_at(phase+wait+t)
                best = min(best, hypot(p.x-q.x, p.y-q.y))
        if best < limit:
            return best
    return best


def hostile_threat(threat, race):
    """Only elites that would attack this character count.

    Live 20261213-021044: Karos Razok, the Sepulcher bat handler (an elite
    of the Undercity faction), was 'avoided' by an Undead mage, and the
    planner gave up on every route out of the Sepulcher.
    """
    from wotlkbuddy.navigation.crowd_model import hostile_template
    if not threat.faction:
        return True
    if race:
        return hostile_template(threat.faction, race)
    # Race not seen yet: only elites hostile to both factions (monsters).
    return hostile_template(threat.faction, 'Scourge') and hostile_template(threat.faction, 'Human')


def threats_on(map_id, points, player_level, race=''):
    """Hostile elites whose own range (at this level) reaches any of the points."""
    from wotlkbuddy.navigation.patrol_model import closest_threats
    return [t for t, gap in closest_threats(map_id, list(points), REACH, aggro_only=True)
            if gap <= min(REACH, t.radius(player_level)) and hostile_threat(t, race)]


def seldom_there(threat, points):
    """An elite on a long round that only crosses his way: a hazard when he is seen, not before.

    Live 20261227-013107: a Wandering Protector who needs 16 minutes for his
    round through Ashenvale crosses the way west once. Four trips were turned
    back there; he was nowhere near. When he does come he is seen from 80
    yards, and the way is planned again round where he is.
    """
    return isinstance(threat, Patrol) and threat.seldom_at(points)


def evaluate(path, threats, player_level, sightings, now, max_wait, slack=0.0):
    """(wait, approaches) for the earliest safe start, or None.

    `slack` gives up part of the safety margin: MARGIN of it leaves exactly
    the game's aggro range (plus a stationary elite's wander), which is the
    hard limit; inside that he is noticed.
    """
    every = samples(path)
    timed, fixed = [], []
    for threat in threats:
        radius = threat.radius(player_level)-slack
        points = nearby(threat, every, radius)
        if not points:
            continue
        phase_list = phases(threat, sightings, now)
        if phase_list is None or isinstance(threat, Standing):
            if phase_list is None and seldom_there(threat, [p for p, _ in points if threat.clearance(p) < radius]):
                continue
            gap = closest_pass(threat, points, None, 0, radius)
            if gap < radius:
                return None
            fixed.append(Approach(threat.name, gap, radius))
        else:
            timed.append((threat, radius, phase_list, points))
    wait = 0.0
    while wait <= max_wait:
        approaches, ok = list(fixed), True
        for threat, radius, phase_list, points in timed:
            gap = closest_pass(threat, points, phase_list, wait, radius)
            if gap < radius:
                ok = False
                break
            approaches.append(Approach(threat.name, gap, radius))
        if ok:
            return wait, approaches
        wait += WAIT_STEP
    return None


def ring(threat, player_level):
    if isinstance(threat, Patrol):
        centre, reach = threat.centre, threat.extent+threat.radius(player_level)+4
    else:
        centre, reach = threat.position, threat.radius(player_level)+4
    return [Vec3(centre.x+reach*cos(2*pi*k/RING_ANGLES), centre.y+reach*sin(2*pi*k/RING_ANGLES),
                 centre.z) for k in range(RING_ANGLES)]


def _route(nav, map_id, points):
    out = []
    for a, b in zip(points, points[1:]):
        leg = _leg(nav, map_id, a, b)
        if leg is None:
            return None
        out.extend(leg if not out else leg[1:])
    return tuple(out) if len(out) >= 2 else None


def flat(a, b):
    return hypot(a.x-b.x, a.y-b.y)


def _leg(nav, map_id, a, b):
    """A navmesh path from a to b, joining partial answers.

    Detour answers a long query with a path that stops short (it searches a
    limited number of polygons); the next query from where it stopped goes
    on. Live 20261213-021044: one query from (677,1410) to the spiders came
    back short and the planner said 'no navmesh route' although a chained
    route of 1,212 yards existed. Only a query that gets no nearer is a
    real gap.
    """
    out, here = [], a
    while True:
        try:
            leg = list(nav.find_path(map_id, here, b) or ())
        except (OSError, RuntimeError, ValueError, TimeoutError):
            return None
        if not leg or flat(leg[0], here) > 6:
            return None
        out.extend(leg if not out else leg[1:])
        # Horizontal: a camp's height comes from the spawn table, not the
        # mesh (live replay: the spiders' camp at z=11 sits on mesh at z=21,
        # and every route to it was thrown away as 'no navmesh route').
        if flat(leg[-1], b) <= 6:
            return out
        if hypot(leg[-1].x-b.x, leg[-1].y-b.y) >= hypot(here.x-b.x, here.y-b.y)-1:
            return None
        here = leg[-1]


SIDE_OFFSETS = (40.0, 80.0)     # yards either side of the straight line


def side_routes(nav, map_id, origin, destination):
    """Routes bent out to either side, so a crowded middle can be skirted.

    A point beside the straight line, snapped to the navmesh, pulls the route
    toward the edge of the area (a hillside, a wall, the far bank) where
    fewer creatures stand; the crowd cost decides whether that is worth it.
    """
    dx, dy = destination.x-origin.x, destination.y-origin.y
    span = hypot(dx, dy)
    if span < 10:
        return []
    # Two short flanks fit between nearby patrols where a 40-yard offset
    # would put the relay farther away than the actual destination.
    offsets = (12., 24.) if span < 60 else SIDE_OFFSETS
    nx, ny = -dy/span, dx/span
    snap = getattr(nav, 'nearest_point', None)
    out = []
    for f in ((.5,) if span < 60 else (.5, .33, .67)):
        mx, my = origin.x+dx*f, origin.y+dy*f
        for side, word in ((1, 'left'), (-1, 'right')):
            for offset in offsets:
                want = Vec3(mx+nx*offset*side, my+ny*offset*side, origin.z+(destination.z-origin.z)*f)
                point = snap(map_id, want) if callable(snap) else want
                if point is None or hypot(point.x-want.x, point.y-want.y) > 12:
                    continue
                route = _route(nav, map_id, [origin, point, destination])
                if route:
                    out.append((f'{word}-side', route))
    return out


CAMP_LINK = 30.0                # fights this close together on the path are one camp


def camp_side_routes(nav, map_id, origin, destination, crowd, direct):
    """Routes past either end of the first camp the direct path walks into.

    side_routes bends at fixed shares of the trip, which on a long walk can
    be hundreds of yards from the camp. Live 20261222-014157: a line of Vile
    Fins on the Lordamere shore, 40 yards wide, a third of the way along.
    """
    hits, camp = set(), []
    points = [p for p, _ in samples(direct)]
    for index, point in enumerate(points):
        for spawn in set(crowd.fights([point]))-hits:
            if camp and min(hypot(spawn[1]-c[1], spawn[2]-c[2]) for c in camp) > CAMP_LINK:
                continue
            hits.add(spawn)
            camp.append(spawn)
            here = index
    if len(camp) < 2:
        return []
    cx, cy = (sum(c[k] for c in camp)/len(camp) for k in (1, 2))
    before, after = points[max(0, here-15)], points[min(len(points)-1, here+15)]
    dx, dy = after.x-before.x, after.y-before.y
    span = hypot(dx, dy)
    if span < 1:
        return []
    nx, ny = -dy/span, dx/span
    along = [(c[1]-cx)*nx+(c[2]-cy)*ny for c in camp]
    snap = getattr(nav, 'nearest_point', None)
    out = []
    for edge, side, word in ((max(along), 1, 'left'), (min(along), -1, 'right')):
        for clear in (20., 40.):
            shift = edge+side*clear
            want = Vec3(cx+nx*shift, cy+ny*shift, points[here].z)
            point = snap(map_id, want) if callable(snap) else want
            if point is None or hypot(point.x-want.x, point.y-want.y) > 12:
                continue
            route = _route(nav, map_id, [origin, point, destination])
            if route:
                out.append((f'{word}-side', route))
    return out


def lookout_plan(nav, map_id, origin, destination, threats, *, player_level, sightings, now, corridors,
                 crowd=None, race=''):
    """A route to a safe spot near the destination, to see the patrol from.

    Without a recent sighting a patrol could be anywhere on its loop, so a
    destination its loop passes near is never safe. A spot clear of the whole
    loop, as close to the destination as possible, lets the live census see
    the patrol; the next plan, made from there, knows its timing.
    """
    spots = []
    for threat in threats:
        for relay in ring(threat, player_level):
            if all(t.clearance(relay) >= t.radius(player_level) for t in threats):
                spots.append(relay)
    spots.sort(key=lambda p: hypot(p.x-destination.x, p.y-destination.y))
    for spot in spots[:4]:
        if hypot(spot.x-origin.x, spot.y-origin.y) < 10:
            return None     # already standing at the best lookout
        plan = plan_route(nav, map_id, origin, spot, player_level=player_level, sightings=sightings,
                          now=now, corridors=corridors, max_wait=0.0, _lookout=True, crowd=crowd,
                          race=race)
        if plan is not None:
            plan.lookout = True
            return plan
    return None


# Destinations the safe-ground search already found unreachable, per level.
NO_LONG_ROUTE = set()
# ...and how many times a search toward one ran out of its plan budget.
LONG_ROUTE_TIMEOUTS = {}


def long_plan(nav, map_id, origin, destination, *, player_level, race, crowd, log, budget=None):
    """A long trip over safe ground (navigation.long_route), as a RoutePlan."""
    from wotlkbuddy.navigation.long_route import INCOMPLETE, QUICK_LOOK, SHIFTS, long_route, plan_budget

    def refuse(path):
        points = [p for p, _ in samples(path)]
        hard = MARGIN-PATH_FOLLOW_YARDS
        for t in threats_on(map_id, points, player_level, race):
            close = [p for p in points if t.clearance(p) < t.radius(player_level)-hard]
            if close and not seldom_there(t, close):
                return t.name
        if crowd is not None and crowd.blocked(points):
            return 'camp'
        return None

    def cost(path):
        return crowd.cost([p for p, _ in samples(path)]) if crowd is not None else 0.0

    key = (map_id, round(origin.x/200), round(origin.y/200), round(destination.x/10),
           round(destination.y/10), player_level, len(getattr(crowd, 'closed', None) or ()) > 0)
    if key in NO_LONG_ROUTE:
        log(f'Long route: no safe way to this destination at level {player_level} '
            f'(the search already covered all reachable ground); not searching again')
        return None
    short_trip = {} if budget is None else {'max_expansions': QUICK_LOOK}
    limit = budget or plan_budget(origin.distance_to(destination))
    ends = monotonic()+limit
    found = None
    for shift in SHIFTS:
        left = ends-monotonic()
        if left < 1 or found is not None:
            break
        found = long_route(nav, map_id, origin, destination, refuse=refuse, cost=cost, log=log,
                           budget=left, shift=shift, **short_trip)
    if found is INCOMPLETE:
        # An unfinished search says nothing about the ground, so it is not
        # remembered as unreachable. Twice from the same spot is enough: the
        # next cycle would pay the same budget for the same nothing.
        LONG_ROUTE_TIMEOUTS[key] = LONG_ROUTE_TIMEOUTS.get(key, 0) + 1
        if LONG_ROUTE_TIMEOUTS[key] >= 2:
            NO_LONG_ROUTE.add(key)
            log(f'Long route: two searches ran out of time toward this destination; '
                f'not searching again at level {player_level}')
        return None
    if found is None:
        # Live 20261213-165915: the same 10-minute search, ending the same
        # way, ran again every cycle while he trod water in Lordamere Lake.
        # Nothing it depends on changes until he levels up.
        NO_LONG_ROUTE.add(key)
        return None
    path, seconds = found
    return RoutePlan(path, 0.0, seconds, [], 'long route over safe ground')


PAST_SAMPLES = (4, 14)          # that far beyond the camp, where the straight way is free again
PAST_SECONDS = 5.


def round_the_camp(nav, map_id, origin, direct, *, player_level, race, crowd, log):
    """Past the camp on the straight way, by free ground, and from there straight on; [(name, path)].

    Live 20261231-041716: Maggot Eye and two Mongrels stood on the way to the Agamand Mills. The search for
    free ground all the way there took 15 seconds and found none; to just beyond the camp there is a way of
    215 yards, found in a tenth of a second.
    """
    points = [p for p, _ in samples(direct)]
    camp = [i for i, p in enumerate(points) if crowd.blocked([p])]
    for beyond in PAST_SAMPLES if camp and camp[-1]+PAST_SAMPLES[0] < len(points) else ():
        there = min(camp[-1]+beyond, len(points)-1)
        plan = long_plan(nav, map_id, origin, points[there], player_level=player_level, race=race, crowd=crowd,
                         log=lambda _: None, budget=PAST_SECONDS)
        if plan is not None:
            log(f'Route planner: a way round {len(camp)*SAMPLE_YARDS:.0f} yards of camp, {length(plan.path):.0f} yards')
            return [('way round the camp', (*plan.path, *points[there+1:]))]
    return []


def leaving(path, spawn):
    """True when he already stands in this spawn's range and the way only leads out of it.

    Live 20261227-013107: he stopped 30 yards from two level 40 Astranaar
    guards, and every way out was then refused for starting beside them.
    """
    def off(p):
        return hypot(p.x-spawn[1], p.y-spawn[2])
    start = off(path[0])
    return start <= SIGHT_YARDS and min(off(p) for p, _ in samples(path)) >= start-1.


def best_candidate(candidates, threats, map_id, player_level, race, sightings, now, max_wait, crowd,
                   slack):
    best = None
    for via, path in candidates:
        walk = length(path)/RUN_YARDS
        limit = max_wait if max_wait is not None else max(
            (t.period for t in threats if isinstance(t, Patrol)), default=0.0)
        if best is not None and walk >= best.seconds:
            continue
        # Each candidate is checked against every elite it passes, not
        # only those beside the straight line.
        seen = threats+[t for t in threats_on(map_id, [p for p, _ in samples(path)], player_level, race)
                        if t not in threats]
        result = evaluate(path, seen, player_level, sightings, now, limit, slack)
        if result is None:
            continue
        wait, approaches = result
        on_path = crowd.fights([p for p, _ in samples(path)]) if crowd is not None else ()
        if crowd is not None and any(crowd.unwinnable(s) and not leaving(path, s) for s in on_path):
            continue   # a camp he could not survive (live 20261213-051047, Vile Fins)
        fights = len(on_path)
        total = walk+wait+FIGHT_SECONDS*fights
        if best is None or total < best.seconds:
            best = RoutePlan(path, wait, total, approaches, via, fights=fights)
    return best


def recorded_candidate(nav, map_id, origin, destination, points):
    """Origin -> recording -> destination, joining the recording where the mesh connects.

    A recorded point can sit on a scrap of navmesh that leads nowhere (the
    Silverpine track's south end, (1156,1805), reaches only 4 yards); the
    next few recorded points are tried instead.
    """
    ends = range(min(6, len(points)-1))
    route = next((r for k in ends if (r := _route(nav, map_id, [origin, points[k]]))), None)
    if route is None:
        return None
    first = next(k for k in ends if flat(route[-1], points[k]) <= 6)
    for k in ends:
        tail = _route(nav, map_id, [points[-1-k], destination])
        if tail:
            return route+tuple(points[first+1:len(points)-k])+tail[1:]
    return None


ENTRY_STEP = 6              # road points between two places tried for getting onto it


def road_entries(nav, map_id, origin, destination):
    """Other places to get onto a road, for when the nearest one lies past a camp."""
    from wotlkbuddy.navigation.roads import JOIN_YARDS, roads
    found = []
    for road in roads(map_id):
        near = [p for p in road if p.distance_to(origin) <= JOIN_YARDS]
        for p in sorted(near[::ENTRY_STEP], key=lambda p: p.distance_to(origin)):
            route = _route(nav, map_id, [origin, p, destination])
            if route:
                found.append(('road, joined farther along', route))
    return found


def plan_route(nav, map_id, origin, destination, *, player_level, sightings=(), now=0.0,
               corridors=(), log=lambda _: None, max_wait=None, _lookout=False, crowd=None, race='', local_only=False, search_seconds=None, passing=()):
    """The quickest safe route, or None when every option comes within an elite's range.

    `passing`: creatures far above him where they walk right now. Gone round like
    an elite, but they move on, so none is a reason for the long search.
    """
    from wotlkbuddy.navigation.roads import mostly_road
    if crowd is None and race:
        from wotlkbuddy.navigation.crowd_model import Crowd
        crowd = Crowd(map_id, player_level, race)
    direct = _route(nav, map_id, [origin, destination])
    threats = threats_on(map_id, direct or (origin, destination), player_level, race)
    if direct and mostly_road(map_id, direct):
        # Its spawns and patrols were checked when it was laid: nothing to search for.
        for ways in ([('road', direct)], road_entries(nav, map_id, origin, destination)):
            by_the_road = best_candidate(ways, threats+list(passing), map_id, player_level, race, sightings,
                                         now, max_wait, crowd, MARGIN-PATH_FOLLOW_YARDS)
            if by_the_road is not None:
                log('Route planner: ' + by_the_road.explain())
                return by_the_road
    candidates = []
    if direct:
        candidates.append(('direct', direct))
    for name, recorded in corridors:
        # Either way along the recording: out to a camp, or back from it.
        for points in (tuple(recorded), tuple(reversed(recorded))):
            joined = recorded_candidate(nav, map_id, origin, destination, points)
            if joined:
                candidates.append((f'recorded {name}', joined))
    for threat in (*threats, *passing):
        for relay in ring(threat, player_level):
            snapped = getattr(nav, 'nearest_point', None)
            point = snapped(map_id, relay) if callable(snapped) else relay
            if point is None or hypot(point.x-relay.x, point.y-relay.y) > 8:
                continue
            route = _route(nav, map_id, [origin, point, destination])
            if route:
                candidates.append((f'way round {threat.name}', route))
    if crowd is not None and direct:
        for via, route in (*side_routes(nav, map_id, origin, destination),
                           *camp_side_routes(nav, map_id, origin, destination, crowd, direct)):
            candidates.append((via, route))
    candidates.sort(key=lambda c: length(c[1]))
    pick = lambda slack: best_candidate(candidates, threats+list(passing), map_id, player_level, race, sightings, now,
                                        max_wait, crowd, slack)
    # The quickest route that stays outside every elite's real aggro range.
    # The extra safety margin only breaks ties: live 20261213-031527 took a
    # 233-second detour east to keep it, for a spot 150 yards away that the
    # direct way reached with the Son of Arugal never noticing him.
    padded, best = pick(0.0), (pick(MARGIN-PATH_FOLLOW_YARDS) if threats or passing else None)
    if padded is not None and (best is None or padded.seconds <= best.seconds):
        best = padded
    camp = not local_only and not _lookout and direct and crowd is not None and crowd.blocked([p for p, _ in samples(direct)])
    if best is None and camp:
        candidates = round_the_camp(nav, map_id, origin, direct, player_level=player_level, race=race, crowd=crowd, log=log)
        best = pick(MARGIN-PATH_FOLLOW_YARDS)
    if best is None and not local_only and not _lookout and (threats or camp):
        best = long_plan(nav, map_id, origin, destination, player_level=player_level, race=race,
                         crowd=crowd, log=log, budget=search_seconds)
    if best is None and not local_only and threats and not _lookout:
        best = lookout_plan(nav, map_id, origin, destination, threats, player_level=player_level,
                            sightings=sightings, now=now, corridors=corridors, crowd=crowd, race=race)
    if best is None and local_only:
        log('No clear local shortcut; keeping the mesh approach with patrol and encounter checks')
    elif best is None:
        log(f'Route planner: no route keeps clear of {", ".join(sorted({t.name for t in (*threats, *passing)}))}'
            if threats or passing else 'Route planner: no navmesh route')
    else:
        log('Route planner: ' + best.explain())
    return best
