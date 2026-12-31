"""Bounded hunt-route retry state and patrol recovery coordination."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from math import hypot
from wotlkbuddy.questing.route_diagnostics import watch_spawn_route

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_routes import (
    alternate_hunt_routes, recoverable_hunt_failure, encounter_displaced_route, EncounterRouteUnavailable,
    RouteCombatInterrupted, detour_around_encounters)
from wotlkbuddy.questing.hunt_search import next_unvisited_spawn
from wotlkbuddy.questing.hunt_terrain import HuntTerrain
from wotlkbuddy.questing.elite_avoidance import remembered_patrols,patrol_path_clear,route_patrols
from wotlkbuddy.questing.elite_evacuation import EliteEvacuation
from wotlkbuddy.live.control import LiveControlError


def share_retreat_budget(driver, routes, quest_id):
    """Give the retreat budget to the objective, not to one attempt at it.

    A hunt builds its route state once, so a retry arrived with a fresh
    allowance. Live Arlan 20261217-020620 gave ground four times -- 58.7 yards
    each -- outside one house door while working Maggot Eye.
    """
    key=str(quest_id or '')
    ledger=getattr(driver,'hunt_retreats_used',None)
    if not isinstance(ledger,dict):
        ledger={}
        driver.hunt_retreats_used=ledger
    routes.retreat_ledger=ledger
    routes.retreat_key=key
    routes.tactical_retreats=max(routes.tactical_retreats,ledger.get(key,0))
    return routes


def record_retreat(routes):
    """Count the ground given, and remember it for the next attempt."""
    routes.tactical_retreats+=1
    if routes.retreat_key:
        routes.retreat_ledger[routes.retreat_key]=routes.tactical_retreats


@dataclass
class HuntRouteState:
    recently_visited: dict[tuple[int, int, int], int] = field(default_factory=dict)
    failed_navigation: dict[tuple[int, int, int], LiveControlError] = field(default_factory=dict)
    navigation_mismatches: int = 0
    route_replans: int = 0
    refresh_rounds: int = 0
    force_spawn_search: bool = False
    staging_visited: list[Vec3] = field(default_factory=list)
    required_waits: int = 0
    structured_attempts: int = 0
    tactical_retreats: int = 0
    retreat_ledger: dict = field(default_factory=dict)
    retreat_key: str = ''
    retreat_origins: list[Vec3] = field(default_factory=list)
    terrain: HuntTerrain = field(default_factory=HuntTerrain)
    height_attempts: dict = field(default_factory=dict)
    access_attempts: dict = field(default_factory=dict)
    access_total: dict = field(default_factory=dict)
    resource_gate_waits: dict = field(default_factory=dict)
    local_pull_attempts: dict[str, int] = field(default_factory=dict)
    encounter_refusals: dict[str, int] = field(default_factory=dict)
    straight_tries: dict = field(default_factory=dict)
    refused_at: tuple = ()      # (where he stood, how many times in a row)

    def same_answer(self, where):
        """How often in a row he was refused on this very spot."""
        from wotlkbuddy.questing.patrol_hold import SAME_SPOT_YARDS
        spot, tries = self.refused_at or (where, 0)
        self.refused_at = (spot, tries+1) if spot.distance_to(where) <= SAME_SPOT_YARDS else (where, 1)
        return self.refused_at[1]


def wait_for_patrol_refresh(driver,sleep):
    update=getattr(driver,'set_work_status',None)
    if callable(update):
        update('patrol')
    try:
        sleep(8)
    finally:
        if callable(update):
            update('clear')


def select_spawn_goal(s, *, routes, nearby, spec, allowed_sources, expected,
                      collect_items, rest, sleep, unhittable_guids,
                      unhittable_positions, log, driver=None):
    """Refresh transient exclusions within the existing limit, retaining failed routes."""
    if not nearby and routes.refresh_rounds<2:
        routes.refresh_rounds+=1
        log('Local hunting sites exhausted; resting and expanding the profile-constrained search')
        s=rest(s)
        wait_for_patrol_refresh(driver,sleep)
        routes.recently_visited.clear()
        unhittable_guids.clear()
        unhittable_positions.clear()
        return None
    if not nearby:
        if routes.failed_navigation:
            from wotlkbuddy.questing.hunt_height_staging import is_height_failure
            error=list(routes.failed_navigation.values())[-1]
            if all('backtracked but fresh detour route unavailable:' in str(e).lower() for e in routes.failed_navigation.values()):
                raise EncounterRouteUnavailable('Verified hunting corridors exhausted; refresh terrain next cycle') from error
            if all(is_height_failure(e) for e in routes.failed_navigation.values()):
                raise EncounterRouteUnavailable('Quest hunt height/floor approaches exhausted; refresh live terrain and patrols next cycle: '+str(error)) from error
            raise error
        raise LiveControlError(
            f'No verified nearby creature spawns or bounded reference '
            f'search locations for XML sources {allowed_sources} '
            f'of item {spec.entry}' if collect_items
            else f'No validated local spawn for objective mob {expected}')
    # Limit repeat failures at one spawn. Respawns are not immediate.
    from wotlkbuddy.questing.loners import lone_sites
    goal = next_unvisited_spawn(lone_sites(driver, s, nearby, log), routes.recently_visited)
    if goal is None:
        if routes.refresh_rounds<2:
            routes.refresh_rounds+=1
            log('All nearby spawn approaches tried; waiting for patrol changes and expanding search')
            s=rest(s)
            wait_for_patrol_refresh(driver,sleep)
            routes.recently_visited.clear()
            unhittable_guids.clear()
            unhittable_positions.clear()
            return None
        if routes.failed_navigation:
            raise list(routes.failed_navigation.values())[-1]
        raise LiveControlError('No new spawn positions within safe search radius after alternate searches')
    return goal


RECORDED_ROUTE_ASK_AT = 3


def recorded_route_request(key, refusals):
    """Ask the operator for a route, once, when patience has clearly failed.

    Three encounter refusals at the same spawn means the machine has tried what
    it knows. A human watching the walk knows whether a ramp exists; the bot
    only knows that every route it can produce crosses something it will not
    fight. The ask is printed once at the threshold so it cannot become noise.
    """
    if refusals != RECORDED_ROUTE_ASK_AT:
        return None
    return (f'No safe walk to {key} after {refusals} encounter refusals. '
            'If this objective matters, record the route you would walk '
            '(record-demo, then tools/demo_to_corridor.py) and the planner will use it')


def handle_spawn_failure(exc, *, routes, key, allowed_sources, capture,
                         guard, world_position, pid, world, log, clear_remaining_aggro=None):
    """Classify a failed approach only after re-verifying live state."""
    # The low-level world follower already released all movement keys
    # on a heading mismatch. Do NOT relax that collision/telemetry
    # guard. Recheck identity, map and actual position, then exclude
    # this spawn for the remainder of the session. The outer loop can
    # search other verified, navmesh-routed spawn candidates.
    height_failure = ('height/floor' in str(exc) or
                      'different heights/floors' in str(exc))
    unsafe_encounter=('unsafe encounter:' in str(exc).lower() or 'possible pack' in str(exc).lower())
    incomplete_route=any(marker in str(exc).lower() for marker in (
        'partial path', 'no usable bounded waypoint path', 'no complete verified route to distant quest camp'))
    if isinstance(exc,EliteEvacuation) or not recoverable_hunt_failure(exc):
        raise exc
    s = capture()
    guard(s)
    current_pid, current_world = world_position(s)
    if current_pid != pid or current_world.map_id != world.map_id:
        raise LiveControlError('Cannot verify map/PID after interrupted navigation') from exc
    if s.player.in_combat:
        if clear_remaining_aggro is None:
            raise LiveControlError('Combat began during off-axis navigation; refusing alternate routing') from exc
        log('Combat interrupted route planning; defending before resuming the same objective')
        s=clear_remaining_aggro(s)
        guard(s)
        current_pid,current_world=world_position(s)
        if current_pid!=pid or current_world.map_id!=world.map_id:
            raise LiveControlError('Cannot verify map/PID after interrupted navigation') from exc
        if s.player.in_combat:
            raise LiveControlError('Aggro unresolved before starting quest phase') from exc
        routes.recently_visited.pop(key,None)
        return
    if 'combat or death present; navigation is not a combat routine' in str(exc).lower():
        routes.recently_visited.pop(key,None)
        log('Combat ended before route retry; refreshing objective without excluding spawn')
        return
    if encounter_displaced_route(exc):
        routes.recently_visited.pop(key,None)
        raise EncounterRouteUnavailable('Encounter displaced route; refreshing same objective from current position') from exc
    if 'resource-gated corridor pack' in str(exc).lower():
        # The pack only blocked current resources; the realm links no
        # assists there. Recovering in place is cheaper than a threat memo
        # that rejects every alternate route (run 20261129: one low-mana
        # AVOID closed 12 alternates and forced a 26y retreat). Two bounded
        # waits, then fall through to the normal unsafe-pack rerouting.
        waits=routes.resource_gate_waits.get(key,0)+1
        routes.resource_gate_waits[key]=waits
        if waits<=2:
            routes.recently_visited[key]=0
            log(f'Resource-gated pack near {key}; recovering in place '
                f'(attempt {waits}/2), then retrying the same objective')
            return
    # Live 20261227-212924: 511 refusals at one Laughing Sister beside a level 40 Sentinel,
    # with twenty others standing free: after three it is another one's turn.
    refusals = routes.encounter_refusals.get(key,0)+unsafe_encounter
    # The same spot gives the same answer, whichever spawn he is after. Live 20261231-041716: 50 times in
    # three minutes in front of Maggot Eye, three for each spawn at the mills.
    here = routes.same_answer(Vec3(current_world.x,current_world.y,current_world.z)) if unsafe_encounter else 0
    routes.recently_visited[key] = 0 if unsafe_encounter and len(allowed_sources)==1 and refusals<RECORDED_ROUTE_ASK_AT and here<2 else 2
    if unsafe_encounter:
        from wotlkbuddy.questing.patrol_hold import SAME_SPOT_TRIES
        if here > SAME_SPOT_TRIES:
            raise EncounterRouteUnavailable('No way on from here: a camp he cannot fight stands on it') from exc
        routes.route_replans+=1
        routes.force_spawn_search=True
        routes.encounter_refusals[key]=refusals
        log(f'Unsafe pack near spawn {key}; planning another quest route from live position')
        ask=recorded_route_request(key,refusals)
        if ask:
            log(ask)
        return
    routes.failed_navigation[key] = exc
    if 'backtracked but fresh detour route unavailable:' in str(exc).lower():
        routes.force_spawn_search=True
        routes.navigation_mismatches+=1
        log(f'Blocked corridor near {key}; excluding failed approach and reassessing from measured position')
        if routes.navigation_mismatches>=2:
            raise EncounterRouteUnavailable('Repeated blocked hunting corridors; defer objective and refresh safe routes') from exc
        return
    if incomplete_route:
        log(f'Incomplete Detour route to spawn {key}; selecting another verified quest location')
        return
    if height_failure:
        log(f'Excluding wrong-floor spawn {key}; selecting another verified candidate')
        return
    routes.navigation_mismatches += 1
    log(f'Off-axis movement near spawn {key}; actual player position='
        f'({current_world.x:.2f},{current_world.y:.2f},{current_world.z:.2f}). '
        f'Excluding this spawn; alternative-route attempt '
        f'{routes.navigation_mismatches}/2')
    if routes.navigation_mismatches >= 2:
        raise LiveControlError(
            'Two off-axis navigation failures; stopped to avoid repeated '
            'indoor/collision routing: ' + str(exc)
        ) from exc
    return


def tactical_navigate(driver,navigate,state,destination,path,kind):
    prior=getattr(driver,'hunt_travel_kind',None)
    driver.hunt_travel_kind=kind
    try:
        return navigate(state,destination,approach_path=path)
    finally:
        driver.hunt_travel_kind=prior


SEARCH_CHECK_SECONDS=.5    # live safety check interval during the search


def search_remote_hunt_alternative(*,routes,world,nearby,hazards,nav,supervise,
                                   capture,guard,clear_remaining_aggro,driver=None,log=lambda _:None):
    """Search remaining staging locations under the same live guard."""
    from time import monotonic
    started=monotonic()
    fought=0.
    update=getattr(driver,'set_work_status',None)
    last=[0.]
    def watched():
        # Live: a full telemetry check before every one of ~400 mesh queries
        # made one search take over a minute. Check at most twice a second.
        if monotonic()-last[0]>=SEARCH_CHECK_SECONDS:
            last[0]=monotonic()
            supervise()
    def progress(done,total):
        if callable(update):
            update('routes',done,total)
    try:
        candidates=[p for p in nearby if routes.recently_visited.get((round(p.x),round(p.y),round(p.z)),0)<2][:6]
        alternatives=alternate_hunt_routes(nav,world.map_id,world.position,candidates,hazards,
            routes.recently_visited,excluded_staging=routes.staging_visited,guard=watched,progress=progress,
            patrol_hazards=route_patrols(driver,world.map_id))
        supervise()
        if alternatives:
            return alternatives[0],False
    except RouteCombatInterrupted:
        current=capture()
        guard(current)
        if current.player.in_combat:
            began=monotonic()
            clear_remaining_aggro(current)
            fought=monotonic()-began
        return None,True
    finally:
        if callable(update):
            update('clear')
        log(f'Alternate firing-position search finished after {monotonic()-started-fought:.1f}s'
            + (f' (plus {fought:.0f}s fighting)' if fought else ''))
    # An exhaustive search from the same position will not improve by
    # blacklisting one remote spawn at a time. Refresh live patrols instead.
    raise EncounterRouteUnavailable('No verified alternate corridor; reobserve patrols before retry')


def meaningful_hunt_staging(origin,staging,visited):
    """An alternate search must produce a new, meaningful firing location."""
    return (hypot(origin.x-staging.x,origin.y-staging.y)>=8 and
            all(staging.distance_to(point)>=5 for point in visited))


def follow_local_hunt_bypass(*,routes,world,staging,path,driver,navigate,
                             capture,guard,world_position,clear_remaining_aggro,log,
                             spawn_key=None):
    current=capture()
    guard(current)
    if current.player.in_combat:
        raise RouteCombatInterrupted('Aggro/combat detected during route retry')
    routes.staging_visited.append(staging)
    if spawn_key is not None:
        routes.recently_visited[spawn_key]=routes.recently_visited.get(spawn_key,0)+1
    log('Verified alternate corridor; following the actual detour path')
    out=tactical_navigate(driver,navigate,current,staging,path,'detour')
    guard(out)
    if out.player.in_combat:
        clear_remaining_aggro(out)
    else:
        _,measured=world_position(out)
        if measured.position.distance_to(world.position)<2:
            log('Alternate corridor produced no movement; excluding this staging point')
    # Reobserve actual enemies even if the route returned early. The staging
    # point is consumed, so no-op arrivals cannot repeat on the next scan.
    routes.force_spawn_search=False
    return None,True


def retreat_improves_clearance(origin,point,hazards):
    """A breadcrumb is not an escape if it returns toward the nearest pack."""
    nearby=[h for h in hazards if abs(h.z-origin.z)<=8 and origin.distance_to(h)<=65]
    if not nearby:
        return False
    return min(point.distance_to(h) for h in nearby) >= min(origin.distance_to(h) for h in nearby)+3


def recorded_corridor_legs(nav,world,staging,driver,capture,guard,log):
    """The operator's recorded safe track, if it serves this camp.

    Live 20261212-213558: Tras reached (987,1483), 360 yards from the start
    of the recorded Silverpine track that leads to the spiders, but the retry
    planner here only tried its own detours; all 15 were refused for the Son
    of Arugal's loop, and the track was never used. The first planner already
    used the track; this one now tries it first too.
    """
    from wotlkbuddy.questing.elite_avoidance import route_patrols
    from wotlkbuddy.questing.hunt_navigation import toward_recorded_corridor
    from wotlkbuddy.questing.hunt_navigation import recorded_toward_named
    from wotlkbuddy.questing.recorded_corridors import plan_recorded_passage
    legs=recorded_toward_named(nav,world,driver,capture,guard,log,float('inf'))
    if legs:
        return legs
    legs=plan_recorded_passage(nav,world,staging,driver,capture,guard,log,max_distance=float('inf'))
    if legs:
        driver.hunt_recorded_corridor=True
        return legs
    return toward_recorded_corridor(nav,world,staging,route_patrols(driver,world.map_id),log,float('inf'))


def find_hunt_alternative(s, *, routes, world, staging, nearby, hazards, driver,
                          nav, capture, guard, world_position, pid,
                          clear_remaining_aggro, navigate, log, spawn_key=None):
    """Search once from measured ground, then try a real corridor detour."""
    def supervise():
        current=capture()
        guard(current)
        current_pid,where=world_position(current)
        if current_pid!=pid or where.map_id!=world.map_id:
            raise LiveControlError('Map/PID changed during alternate hunt search')
        if current.player.in_combat:
            raise RouteCombatInterrupted('Aggro/combat detected during route retry')
    log(f'Alternate hunt planning: {len(nearby)} spawn candidates, {len(hazards)} remembered threats')
    try:
        supervise()
        legs=recorded_corridor_legs(nav,world,staging,driver,capture,guard,log)
        if legs:
            return follow_local_hunt_bypass(routes=routes,world=world,staging=legs[-1],
                path=legs,driver=driver,navigate=navigate,capture=capture,guard=guard,
                world_position=world_position,clear_remaining_aggro=clear_remaining_aggro,
                log=log,spawn_key=spawn_key)
        log('Checking local bypass before searching distant spawn staging positions')
        if meaningful_hunt_staging(world.position,staging,routes.staging_visited):
            path=detour_around_encounters(nav,world.map_id,world.position,staging,hazards,
                guard=supervise,log=log,max_distance=float('inf'),avoid_radius=15.,candidate_limit=12,
                patrol_hazards=route_patrols(driver,world.map_id))
            supervise()
            if path:
                return follow_local_hunt_bypass(routes=routes,world=world,staging=staging,
                    path=path,driver=driver,navigate=navigate,capture=capture,guard=guard,
                    world_position=world_position,clear_remaining_aggro=clear_remaining_aggro,
                    log=log,spawn_key=spawn_key)
        else:
            log('Local staging point too close or already tried; checking retreat before remote search')
    except RouteCombatInterrupted:
        current=capture()
        guard(current)
        if current.player.in_combat:
            log('Combat interrupted alternate search; defending before quest work')
            clear_remaining_aggro(current)
        return None,True
    except LiveControlError as exc:
        if isinstance(exc,EliteEvacuation) or not recoverable_hunt_failure(exc):
            raise
        current=capture()
        guard(current)
        if current.player.in_combat:
            clear_remaining_aggro(current)
            return None,True
        log('Intermediate detour interrupted: '+str(exc))
        _,measured=world_position(current)
        if measured.position.distance_to(world.position)>2:
            return None,True
        update=getattr(driver,'set_navigation_status',None)
        if callable(update):
            update('planning')
    # The destination may be behind a pack, but a short retreat can change
    # the approach angle. Never discard measured obstacles to force a route.
    from wotlkbuddy.questing.hunt_terrain import retreat_candidates
    from wotlkbuddy.questing.hunt_routes import path_avoids_pack
    from wotlkbuddy.live.world_travel import validate_nav_path
    current=capture()
    guard(current)
    if current.player.in_combat:
        clear_remaining_aggro(current)
        return None,True
    _,where=world_position(current)
    # Only a currently remembered hostile obstruction justifies this retreat.
    retreat_options=(retreat_candidates(routes.terrain.anchors,current,where,driver,nav,log)
                     if hazards and routes.tactical_retreats<2 else ())
    for map_id,point in retreat_options:
        if routes.tactical_retreats>=2:
            break
        try:
            supervise()
            if map_id!=where.map_id or not 8<=where.position.distance_to(point)<=65:
                continue
            path=validate_nav_path(nav.find_path(map_id,where.position,point),
                where.position,point,max_distance=90,max_step=9)
            supervise()
            if not path_avoids_pack(path,hazards,radius=15) or not patrol_path_clear(path,remembered_patrols(driver,map_id)):
                continue
            if any(point.distance_to(p)<5 for p in (*routes.staging_visited,*routes.retreat_origins)):
                continue
            if not retreat_improves_clearance(where.position,point,hazards):
                continue
            routes.retreat_origins.append(where.position)
            log(f'Changing approach: retreating {where.position.distance_to(point):.1f}y along a verified route')
            routes.staging_visited.append(point)
            record_retreat(routes)
            out=tactical_navigate(driver,navigate,capture(),point,path,'retreat')
            if out.player.in_combat:
                clear_remaining_aggro(out)
            routes.force_spawn_search=False
            return None,True
        except RouteCombatInterrupted:
            current=capture()
            guard(current)
            if current.player.in_combat:
                clear_remaining_aggro(current)
            return None,True
        except LiveControlError as exc:
            if isinstance(exc,EliteEvacuation) or not recoverable_hunt_failure(exc):
                raise
            log('Retreat candidate blocked: '+str(exc))
            current=capture()
            guard(current)
            if current.player.in_combat:
                clear_remaining_aggro(current)
                return None,True
            if world_position(current)[1].position.distance_to(where.position)>2:
                return None,True
            update=getattr(driver,'set_navigation_status',None)
            if callable(update):
                update('planning')
        except (OSError,ValueError,RuntimeError,TimeoutError):
            continue
    return search_remote_hunt_alternative(routes=routes,world=world,nearby=nearby,
        hazards=hazards,nav=nav,supervise=supervise,capture=capture,guard=guard,
        clear_remaining_aggro=clear_remaining_aggro,driver=driver,log=log)


def remote_transit_waypoint(nav,world,destination,*,limit=180.):
    """Use an existing route corner for local obstacle avoidance on a long trip."""
    from wotlkbuddy.questing.hunt_navigation import camp_transit_legs
    from wotlkbuddy.live.world_travel import validate_nav_path
    raw=nav.find_path(world.map_id,world.position,destination)
    path,_=camp_transit_legs(raw,world.position,destination,None,
                            validate_nav_path,lambda _:None,max_step=9.)
    distance=0.
    point=path[0]
    for a,b in zip(path,path[1:]):
        step=a.distance_to(b)
        if distance+step>limit:
            break
        distance+=step
        point=b
    if distance<8:
        raise EncounterRouteUnavailable('Remote camp transit has no meaningful verified prefix')
    return point


def remote_camp_bypass(s,*,routes,world,goal,hazards,driver,nav,navigate,
                       capture,guard,world_position,pid,clear_remaining_aggro,log):
    """Resolve nearby threats against a route prefix, never the remote spawn."""
    from wotlkbuddy.questing.hunt_routes import detour_around_encounters
    def supervise():
        current=capture()
        guard(current)
        actual,where=world_position(current)
        if actual!=pid or where.map_id!=world.map_id:
            raise LiveControlError('Map/PID changed during distant camp transit planning')
        if current.player.in_combat:
            raise RouteCombatInterrupted('Aggro/combat detected during route retry')
    try:
        supervise()
        point=remote_transit_waypoint(nav,world,goal.position)
        log(f'Distant camp blocked locally: planning a {world.position.distance_to(point):.1f}y route prefix; retaining final camp destination')
        # The elite-aware planner first (live 20261213-001917: the fixed
        # 50-yard buffer round the wandering Son of Arugal on the road refused
        # all 12 detours and the quest was parked); then the old detour search.
        from wotlkbuddy.questing.planned_route import plan_patrol_route
        # Plan the whole way to the camp, not a 180-yard prefix. Normal packs
        # on the way are fought (live 20261213-021044: one remembered pack
        # kept the planner switched off and the 12-spot local detour search
        # failed every cycle from the same spot).
        path=plan_patrol_route(nav,world,goal.position,driver,capture,guard,log)
        if path:
            point=path[-1]
        path=path or detour_around_encounters(nav,world.map_id,world.position,point,hazards,
            guard=supervise,log=log,max_distance=float('inf'),avoid_radius=15.,candidate_limit=12,
            patrol_hazards=route_patrols(driver,world.map_id))
        supervise()
        if not path:
            raise EncounterRouteUnavailable('No verified distant camp transit prefix around local threats')
        out=tactical_navigate(driver,navigate,capture(),point,path,'detour')
        guard(out)
        if out.player.in_combat:
            clear_remaining_aggro(out)
        else:
            _,measured=world_position(out)
            if measured.position.distance_to(world.position)<5.:
                raise EncounterRouteUnavailable('Distant camp transit bypass made no measured progress')
        routes.force_spawn_search=False
        routes.route_replans=0
    except RouteCombatInterrupted:
        current=capture()
        guard(current)
        if current.player.in_combat:
            clear_remaining_aggro(current)
    except LiveControlError as exc:
        if isinstance(exc,EncounterRouteUnavailable) or not recoverable_hunt_failure(exc):
            raise
        raise EncounterRouteUnavailable('Distant camp transit blocked; refresh local corridor: '+str(exc)) from exc


def measured_spawn_move(capture,guard,world_position,pid,world):
    """Require actual displacement before retrying a height/floor failure."""
    try:
        after_state=capture()
        guard(after_state)
        observed_pid,after_where=world_position(after_state)
        return (observed_pid==pid and after_where.map_id==world.map_id and
                after_where.position.distance_to(world.position)>2.)
    except LiveControlError:
        return False


def in_the_open(nav,map_id,staging,spawn):
    """The stand-off point, or the spawn itself when rock or a wall lies between the two.

    Live 20261223-153853: a Ravenclaw Guardian stands in a cave. The point 32
    yards short of it was inside the hill, so no route was ever found, and he
    went to the foot of the hill instead of to the mouth on the other side.
    """
    try:
        path=nav.find_path(map_id,staging,spawn)
        if (path and path[0].distance_to(staging)<=8 and path[-1].distance_to(spawn)<=4 and
                sum(a.distance_to(b) for a,b in zip(path,path[1:]))<=2.5*staging.distance_to(spawn)+10):
            return staging
        ground=nav.nearest_point(map_id,spawn)
    except (AttributeError,OSError,RuntimeError,TimeoutError,TypeError,ValueError):
        return staging
    return spawn if ground is not None and ground.distance_to(spawn)<=4 else staging


ISLAND_YARDS = 100.


def on_the_way(nav,map_id,origin,staging,spawn,stand_off):
    """The stand-off point, or one on the way to the spawn when it is much farther to walk to than the spawn itself.

    Live 20261231-054609: Captain Perrine is a plain walk of 734 yards from Brill. The point 32 yards short of
    him is a ledge that hangs together only with the Undercity: 1,853 yards, and he took the lift down.
    """
    def walk(path):
        return sum(a.distance_to(b) for a,b in zip(path,path[1:]))
    try:
        there=nav.find_path(map_id,origin,spawn)
        if not there or there[-1].distance_to(spawn)>4:
            return staging
        short=nav.find_path(map_id,origin,staging)
    except (AttributeError,OSError,RuntimeError,TimeoutError,TypeError,ValueError):
        return staging
    if short and short[-1].distance_to(staging)<=8 and walk(short)<=walk(there)+ISLAND_YARDS:
        return staging
    points=[p for p in there if p.distance_to(spawn)>=min(stand_off,origin.distance_to(spawn)/2)]
    return points[-1] if points else spawn


STRAIGHT_TRIES = 3


def straight_on(s, routes, key, distance, log):
    """Go the direct way although enemies were refused on it lately.

    The walk clears them one fight at a time, and most refusals ('two would
    come', 'rest first') are over in seconds. Live 20261224-192410, Durnholde
    Keep: three such spots, remembered for 90 seconds, sent him up and down
    the only ramp for two minutes, 'changing approach'. Another way is looked
    for after three tries without a kill or five yards gained.
    """
    kills=frozenset(row[1] for row in getattr(s,'recent_kills',()) or ())
    tries,nearest,seen=routes.straight_tries.get(key,(0,distance,kills))
    if kills-seen or distance<=nearest-5.:
        tries=0
    if tries>=STRAIGHT_TRIES:
        routes.straight_tries[key]=(0,min(nearest,distance),kills|seen)
        return False
    routes.straight_tries[key]=(tries+1,min(nearest,distance),kills|seen)
    log(f'Enemies on the way are fought as he comes to them; going straight on ({tries+1}/{STRAIGHT_TRIES} '
        'without a kill or ground gained, then another way)')
    return True


@watch_spawn_route
def run_spawn_route(s, *, routes, goal, nearby, world, reference_only, remote_camp,
                    allowed_sources, driver, nav, now, rest, fresh,
                    clear_remaining_aggro, navigate, capture, guard,
                    world_position, pid, drain_travel_corpses, log,spawns=None):
    """Attempt one bounded spawn approach, then return for a fresh hunt iteration."""
    from wotlkbuddy.questing.hearth_travel import consider_hearth
    before=world.position
    s,world=consider_hearth(s,world,goal.position,spawns=spawns,capture=capture,
        driver=driver,nav=nav,world_position=world_position,pid=pid,log=log,now=now)
    if world.position.distance_to(before)>2.:
        guard(s)
        return  # Refresh goal and threats from the new origin.
    key=(round(goal.x),round(goal.y),round(goal.z))
    from wotlkbuddy.questing.hunt_height_staging import floats_above,recover_height_staging
    if floats_above(s,world,goal.position):
        goal=replace(goal,z=world.position.z)   # over a spawn on the lake bed, not down to it
    def retry_height():
        return recover_height_staging(goal,routes=routes,driver=driver,nav=nav,
            capture=capture,guard=guard,world_position=world_position,pid=pid,
            map_id=world.map_id,navigate=navigate,now=now,
            clear_remaining_aggro=clear_remaining_aggro,log=log)
    hazards=[p for p,t in getattr(driver,'dangerous_hunt_positions',[]) if now()-t<90]
    elites=remembered_patrols(driver,world.map_id)
    hazards=list(dict.fromkeys((*hazards,*elites)))
    if hazards and not elites and not remote_camp and straight_on(
            s,routes,key,world.position.distance_to(goal.position),log):
        hazards=[]
    if remote_camp and world.position.distance_to(goal.position)>600 and hazards:
        return remote_camp_bypass(s,routes=routes,world=world,goal=goal,hazards=hazards,
            driver=driver,nav=nav,navigate=navigate,capture=capture,guard=guard,
            world_position=world_position,pid=pid,clear_remaining_aggro=clear_remaining_aggro,log=log)
    from wotlkbuddy.questing.camp_access import local_floor_access,recover_camp_access,staging_needs_recovery
    def retry_access():
        return recover_camp_access(goal,routes=routes,driver=driver,nav=nav,
            capture=capture,guard=guard,world_position=world_position,pid=pid,
            map_id=world.map_id,navigate=navigate,now=now,
            clear_remaining_aggro=clear_remaining_aggro,log=log)
    if len(allowed_sources)==1 and local_floor_access(world.position,goal.position) and retry_access():
        return
    if key in routes.height_attempts:
        if retry_height():
            return
        routes.recently_visited[key]=2
        routes.failed_navigation[key]=LiveControlError('Alternate height/floor staging exhausted')
        return
    if not remote_camp and len(allowed_sources)==1 and routes.route_replans>=2:
        from wotlkbuddy.questing.structured_approach import explore_required_approach
        if explore_required_approach(s,routes=routes,goal=goal,world=world,
                driver=driver,nav=nav,navigate=navigate,capture=capture,guard=guard,
                world_position=world_position,clear_remaining_aggro=clear_remaining_aggro,
                drain_travel_corpses=drain_travel_corpses,log=log):
            return
    dx,dy = world.x-goal.x,world.y-goal.y
    d = hypot(dx,dy)
    if d < 0.1:
        routes.recently_visited[key]=2
        return
    stand_off=min(32.,max(0.,d-12.)) if getattr(driver,'awareness',None) else min(10.,max(0.,d-12.))
    staging = (goal.position if reference_only and remote_camp else
               in_the_open(nav,world.map_id,Vec3(goal.x+dx/d*stand_off,goal.y+dy/d*stand_off,goal.z),goal.position))
    if staging!=goal.position:
        staging=on_the_way(nav,world.map_id,world.position,staging,goal.position,stand_off)
    if (not remote_camp and not hazards and meaningful_hunt_staging(world.position,staging,())
            and staging_needs_recovery(nav,world,staging)):
        log('Generated stand-off is not connected; checking actual mesh firing positions before contour planning')
        if retry_access():
            return
    if not hazards and routes.route_replans:
        log('No remembered enemy obstruction; resuming normal spawn navigation rather than retreating')
        routes.route_replans=0
    if hazards:
        from wotlkbuddy.questing.interaction import navigate_with_status
        alternative,handled=navigate_with_status(driver,'planning',lambda:find_hunt_alternative(
            s,routes=routes,world=world,staging=staging,
            nearby=nearby,hazards=hazards,driver=driver,nav=nav,capture=capture,guard=guard,
            world_position=world_position,pid=pid,clear_remaining_aggro=clear_remaining_aggro,
            navigate=navigate,log=log,spawn_key=key))
        if handled:
            return
        goal,staging=alternative
        key=(round(goal.x),round(goal.y),round(goal.z))
        log(f'Alternate hunting plan: entry {goal.entry}, ranged staging {staging.distance_to(goal.position):.1f}y from spawn; avoiding {len(hazards)} recent danger points')
    # Route search is synchronous; an enemy can reach us while it runs.
    s=capture()
    guard(s)
    if s.player.in_combat:
        log('Combat began during alternate route selection; defending before navigation')
        clear_remaining_aggro(s)
        routes.recently_visited.pop(key,None)
        return
    if not meaningful_hunt_staging(world.position,staging,()):
        routes.recently_visited[key]=2
        log('Already at this spawn search area; selecting another candidate')
        return
    routes.recently_visited[key]=routes.recently_visited.get(key,0)+1
    routes.staging_visited.append(staging)
    try:
        s = navigate(s, staging, camp_transit=remote_camp)
    except LiveControlError as exc:
        from wotlkbuddy.questing.camp_access import terrain_access_failure
        from wotlkbuddy.questing.hunt_height_staging import is_height_failure
        if terrain_access_failure(exc) and (not is_height_failure(exc) or measured_spawn_move(capture,guard,world_position,pid,world)) and retry_access():
            return
        if isinstance(exc,EncounterRouteUnavailable):
            routes.recently_visited.pop(key,None)
            raise
        from wotlkbuddy.questing.hunt_height_staging import is_height_failure
        if not reference_only and is_height_failure(exc) and retry_height():
            return
        handle_spawn_failure(exc, routes=routes, key=key, allowed_sources=allowed_sources,
                             capture=capture, guard=guard, world_position=world_position,
                             pid=pid, world=world, log=log, clear_remaining_aggro=clear_remaining_aggro)
        return

    if s.player.in_combat:
        s = clear_remaining_aggro(s)
        return
    s=drain_travel_corpses(s)
    announce_spawn_arrival(s,world_position,remote_camp,reference_only,staging,goal,routes,key,log)


def announce_spawn_arrival(s,world_position,remote_camp,reference_only,staging,goal,routes,key,log):
    if remote_camp:
        _,arrived=world_position(s)
        if arrived.position.distance_to(staging)>8:
            # The first verified segment is not arrival at a camp.
            # Re-evaluate live threats and remaining route on next pass.
            routes.recently_visited.pop(key,None)
            log(f'Continuing toward quest camp; {arrived.position.distance_to(staging):.1f}y remain')
            return
    if reference_only:
        log(f'At source-labeled search area for creature {goal.entry}; '
            'looking for live NPC by exact entry/GUID, '
            'not trusting location as spawn proof')
    else:
        log(f'At candidate spawn for {goal.entry}; will recheck targets')
        from wotlkbuddy.questing.goal_commitment import note_close_to_objective
        note_close_to_objective(getattr(s.player, "guid", None))

