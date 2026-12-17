"""Map-scoped operator-demonstrated corridors; never bypass patrol or mesh checks."""
from functools import lru_cache
from pathlib import Path

from wotlkbuddy.questing.elite_avoidance import patrol_path_clear
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.profiles.quest import MoveTo, read_quest_profile

JOIN_RADIUS = 25.
MIN_PASSAGE = 12.
# The camp a corridor serves is rarely within 25 yards of its last point: the
# Silverpine contour ends at y 1996 while the Skittering Blood hotspots spread
# 60-260 yards east of it. The exit leg is mesh-, patrol- and segment-checked
# like every connector, so it may be longer than the entry join.
EXIT_RADIUS = 140.
CONNECTOR_MAX = 180.


@lru_cache(maxsize=8)
def recorded_corridors(map_id):
    # Map ID is encoded in the packaged data directory, not inferred from XYZ.
    directory = Path(__file__).parent / 'corridors' / str(map_id)
    for_file = []
    for source in sorted(directory.glob('*.xml')):
        profile = read_quest_profile(source)
        if not all(isinstance(action, MoveTo) for action in profile.actions):
            raise ValueError(f'Non-movement action in recorded corridor {source}')
        points = tuple(action.location for action in profile.actions)
        if len(points) < 2 or any(a.distance_to(b) > 5. for a, b in zip(points, points[1:])):
            raise ValueError(f'Discontinuous recorded corridor {source}')
        for_file.append((profile.name, points))
    return tuple(for_file)


def nearby_passage(points, origin, destination):
    entry = min(range(len(points)), key=lambda i: origin.distance_to(points[i]))
    exit = min(range(len(points)), key=lambda i: destination.distance_to(points[i]))
    if (origin.distance_to(points[entry]) > JOIN_RADIUS or
            destination.distance_to(points[exit]) > EXIT_RADIUS or
            points[entry].distance_to(points[exit]) < MIN_PASSAGE):
        return ()
    if entry < exit:
        return points[entry:exit+1]
    return tuple(reversed(points[exit:entry+1]))


def corridor_entry(map_id, origin, destination):
    """The recorded corridor end to walk to first, when the corridor serves
    `destination` but `origin` is too far away to join it directly.

    Returns (corridor name, entry point) or None. The entry is the corridor end
    nearer to `origin` (at least MIN_PASSAGE from where the corridor meets the
    destination): the side he is coming from. Choosing the end farther from the
    camp sent him from the south toward the track's north end (1163,1996),
    walking round the patrol the track exists to avoid.
    """
    best = None
    for name, points in recorded_corridors(map_id):
        exit = min(range(len(points)), key=lambda i: destination.distance_to(points[i]))
        if destination.distance_to(points[exit]) > EXIT_RADIUS:
            continue
        if min(origin.distance_to(p) for p in points) <= JOIN_RADIUS:
            continue  # already joinable: nearby_passage handles it
        ends = [p for p in (points[0], points[-1]) if p.distance_to(points[exit]) >= MIN_PASSAGE]
        if not ends:
            continue
        entry = min(ends, key=origin.distance_to)
        # Already on the camp's side: walking back to the start would only
        # cross the patrol twice (live 20261213-031527: at the spiders, 12
        # yards from the next one, he walked 200 yards back to the start).
        if origin.distance_to(destination) <= entry.distance_to(destination):
            continue
        if best is None or origin.distance_to(entry) < origin.distance_to(best[1]):
            best = (name, entry)
    return best


ARRIVED = 6.  # within this of the corridor's end he is already past it


def corridor_end_near(map_id, target):
    """(corridor name, the point on it nearest `target`) for a corridor that
    serves `target`, or None.

    The entrance model navigates one mesh step at a time toward a named
    creature, so the destination it hands the planner is the next step, never
    the creature. Matching corridors against that step finds the corridor's
    nearest point beside its own entry (Captain Vachon, live
    20261217-210322: entry and exit 3 yards apart, under the 12-yard minimum),
    and the demonstrated way round the tower was never walked.
    """
    best = None
    for name, points in recorded_corridors(map_id):
        end = min(points, key=target.distance_to)
        if target.distance_to(end) > EXIT_RADIUS:
            continue
        if best is None or target.distance_to(end) < target.distance_to(best[1]):
            best = (name, end)
    return best


def track_toward(map_id, origin, target, reach):
    """(corridor name, its points from where he joins to its point nearest
    `target`) for a recorded corridor that reaches within `reach` of a named
    creature, or None.

    The recording is walked in the direction that ends beside the creature,
    joining at the point of that stretch nearest to him. Matching the corridor
    against the camp centre instead (live 20261217-220439, Captain Vachon)
    picked the corridor's far end as its 'start' and walked a straight mesh
    line to it across the back of the tower, never the operator's way round.
    """
    best = None
    for name, points in recorded_corridors(map_id):
        exit_i = min(range(len(points)), key=lambda i: target.distance_to(points[i]))
        if target.distance_to(points[exit_i]) > reach:
            continue
        if exit_i < len(points) - 1 - exit_i:
            points, exit_i = tuple(reversed(points)), len(points) - 1 - exit_i
        track = points[:exit_i + 1]
        # Past the end toward the creature, the corridor has nothing more to give.
        if origin.distance_to(target) <= track[-1].distance_to(target) + ARRIVED:
            continue
        join = min(range(len(track)), key=lambda i: origin.distance_to(track[i]))
        if best is None or track[-1].distance_to(target) < best[1][-1].distance_to(target):
            best = (name, track[join:])
    return best


def connector(nav, map_id, a, b, check):
    if a == b:
        return (a,)
    check()
    try:
        raw = nav.find_path(map_id, a, b)
        if not raw or raw[0].distance_to(a) > 1. or raw[-1].distance_to(b) > 1.:
            return None
        path = validate_nav_path((a, *raw, b), a, b, max_step=5., max_distance=CONNECTOR_MAX)
    except (LiveControlError, OSError, ValueError, RuntimeError, TimeoutError):
        return None
    check()
    return path


def verified_passage(nav, map_id, origin, destination, hazards, *, check, log, max_distance):
    """Use contiguous recorded points in either direction, with native connectors.

    A recording proves prior traversal only. Native segment validation and the
    current union of static and observed patrol exclusions remain mandatory.
    """
    for name, points in recorded_corridors(map_id):
        passage = nearby_passage(points, origin, destination)
        if not passage or not patrol_path_clear((origin, *passage, destination), hazards):
            continue
        first = connector(nav, map_id, origin, passage[0], check)
        last = connector(nav, map_id, passage[-1], destination, check)
        if not first or not last:
            continue
        try:
            route = validate_nav_path((*first, *passage[1:], *last[1:]),
                                      origin, destination, max_step=5.,
                                      max_distance=max_distance)
        except LiveControlError:
            continue
        if not patrol_path_clear(route, hazards):
            continue
        clear = getattr(nav, 'segment_clear', None)
        if not callable(clear):
            continue
        for a, b in zip(route, route[1:]):
            check()
            try:
                safe = clear(map_id, a, b) is True
            except (OSError, ValueError, RuntimeError, TimeoutError):
                safe = False
            if not safe:
                break
        else:
            check()
            log(f'Recorded corridor selected: {name}; {len(route)-1} mesh-checked legs')
            return route
    return None


def plan_recorded_passage(nav, world, dest, driver, capture, guard, log, *, max_distance):
    from wotlkbuddy.questing.elite_avoidance import route_patrols
    from wotlkbuddy.questing.patrol_route_policy import verify_watched_departure
    if getattr(driver, 'hunt_travel_kind', None) == 'elite_evacuation':
        return None
    if not recorded_corridors(world.map_id):
        return None
    # Only a local, already-selected destination can qualify; never attract travel.
    def check():
        state = capture()
        guard(state)
        if state.player.in_combat:
            raise LiveControlError('Unsafe encounter: combat during recorded corridor planning')
    if not any(nearby_passage(points, world.position, dest)
               for _, points in recorded_corridors(world.map_id)):
        return None
    if not callable(getattr(driver, 'patrol_observe', None)) or not callable(
            getattr(driver, 'scan_hostiles', None)):
        return None  # Never prefer a recorded passage without live threat observation.
    state = capture()
    guard(state)
    if state.player.in_combat:
        raise LiveControlError('Unsafe encounter: combat before recorded corridor planning')
    verify_watched_departure(driver, state, world)
    route = verified_passage(nav, world.map_id, world.position, dest,
                             route_patrols(driver, world.map_id), check=check, log=log,
                             max_distance=max_distance)
    if route:
        state = capture()
        guard(state)
        if state.player.in_combat:
            raise LiveControlError('Unsafe encounter: combat before recorded corridor departure')
        verify_watched_departure(driver, state, world)
        if patrol_path_clear(route, route_patrols(driver, world.map_id)):
            return route
    return None

