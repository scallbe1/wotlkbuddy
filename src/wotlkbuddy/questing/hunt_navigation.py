"""Bounded quest-camp travel and verified route recovery."""
from __future__ import annotations

from math import hypot, inf

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.interaction import navigate_with_status
from wotlkbuddy.questing.height_recovery import HeightRecovery
from wotlkbuddy.questing.patrol_hold import replans
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError, TurnInterrupted
from wotlkbuddy.live.world_travel import validate_nav_path, report_needs_replan, interruption_kind, invalidate_turn_cache
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable, encounter_displaced_route, turn_feedback_failed


def travel_with_turn_recovery(travel,legs,*,keyboard,**kwargs):
    """Invalidate stale steering calibration before the next measured route."""
    from types import SimpleNamespace
    try:
        report=travel(legs,keyboard=keyboard,**kwargs)
    except LiveControlError as exc:
        # Initial calibration runs before world_travel's report handler.
        if not isinstance(exc,TurnInterrupted) and not turn_feedback_failed(exc):
            raise
        report=SimpleNamespace(stopped_reason=str(exc),interruption=interruption_kind(exc))
    if getattr(report,'interruption',None)=='turn' or turn_feedback_failed(report.stopped_reason):
        invalidate_turn_cache(keyboard)
    return report


def verify_replan_position(state,world_position,pid,guid,map_id):
    observed_pid,measured=world_position(state)
    if (observed_pid!=pid or measured.map_id!=map_id or
            measured.player_guid.lower()!=guid.lower()):
        raise LiveControlError('Navigation stopped: map/GUID/PID changed before route replan')
    return measured


CAMP_PARTIAL_GAIN_YARDS = 25.0


def camp_transit_legs(path, position, dest, last_partial_gap, validate, log,
                      *, max_step=18.0):
    """Validate a camp route, accepting a verified partial prefix once gained.

    Detour's mesh can end short of a distant camp (wall, bridge, mesh seam)
    while every reachable corner still shortens the trip.  Walking that
    prefix and re-planning from the measured endpoint is a real route; a
    second plan that fails to close the gap by a meaningful margin proves a
    genuine mesh obstruction.  That typed failure defers the quest like any
    other route obstruction instead of stalling every later cycle.
    """
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    try:
        legs = validate(path, position, dest, max_step=max_step)
        return legs, None
    except LiveControlError as exc:
        if 'partial path' not in str(exc) or len(path) < 2:
            raise
    endpoint = path[-1]
    gap = endpoint.distance_to(dest)
    remaining = hypot(position.x - dest.x, position.y - dest.y)
    approaching = hypot(endpoint.x - dest.x, endpoint.y - dest.y)
    if approaching >= remaining:
        raise EncounterRouteUnavailable(
            'Navmesh route does not reach the quest destination (partial path)')
    if last_partial_gap is not None and gap > last_partial_gap - CAMP_PARTIAL_GAIN_YARDS:
        raise EncounterRouteUnavailable(
            'Navmesh mesh gap short of the quest destination stops shrinking; '
            'route needs a different approach')
    legs = validate(path, position, endpoint, max_step=max_step)
    log(f'Partial mesh route toward camp: verified prefix ends {gap:.0f}y from '
        f'destination; walking it and re-planning from there')
    return legs, gap


def verified_arrival(world,dest,remaining_xy,precise):
    if remaining_xy >= (1.0 if precise else 4):
        return False
    if abs(world.z-dest.z) > (1.5 if precise else 5):
        raise LiveControlError(
            'Camp reached in XY but player and camp are on '
            'different heights/floors; refusing to claim arrival')
    return True


def preserved_route_interrupted(report):
    return (report_needs_replan(report) or encounter_displaced_route(report.stopped_reason)
            or 'height/floor' in report.stopped_reason)


def verify_patrol_clearance(legs,driver,map_id):
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear,remembered_patrols,route_patrols
    from wotlkbuddy.questing.planned_route import active_plan
    if legs and active_plan(driver,map_id,legs[0]) is not None:
        return
    hazards=remembered_patrols(driver,map_id) if getattr(driver,'hunt_patrol_watch',False) is True else route_patrols(driver,map_id)
    if not patrol_path_clear(legs,hazards):
        raise LiveControlError('Unsafe encounter: remembered elite patrol near route; detour or defer')


def announce_hunt_route(legs,driver,map_id,log,height_replans,height_limit,camp_transit):
    verify_patrol_clearance(legs,driver,map_id)
    log(f'Detour approaching target location via {len(legs)-1} longer legs'
        + (f' (height replan {height_replans}; progress-based)' if camp_transit and height_replans
           else f' (height replan {height_replans}/{height_limit})' if height_replans else ''))


def toward_recorded_corridor(nav,world,dest,patrols,log,max_distance):
    """Legs to the entry of an operator-recorded corridor that serves `dest`.

    The corridor itself is only joinable within 25 yards, so from far away the
    planner never used it and gave up on the elite patrol instead. Walking to
    its entry first (a normal mesh route, patrol-checked) makes the next plan,
    made from the entry, follow the recording to the camp.
    """
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear
    from wotlkbuddy.questing.recorded_corridors import corridor_entry
    found=corridor_entry(world.map_id,world.position,dest)
    if found is None:
        return None
    name,entry=found
    try:
        legs=validate_nav_path(nav.find_path(world.map_id,world.position,entry),
                               world.position,entry,max_step=18.0,max_distance=max_distance)
    except (LiveControlError,OSError,ValueError,RuntimeError,TimeoutError):
        return None
    if patrols and not patrol_path_clear(legs,patrols):
        return None
    log(f'Heading to the start of recorded corridor {name} '
        f'({world.position.distance_to(entry):.0f}y) to reach the camp past the patrol')
    return legs


PACK_CROSSING_YARDS = 20.


def prefer_recorded_over_pack_line(legs, driver):
    """True when a route the mesh returned happily walks into a refused pack.

    Recorded corridors were consulted only when the direct route was incomplete,
    which is the wrong comparison: a navmesh line to a named individual is always
    complete, and the reason he cannot use it is the group standing in it. Live
    20261217-110002, Captain Vachon: twenty-nine direct navmesh plans, a
    demonstrated corridor thirteen yards away, no swap, nothing ever incomplete.
    """
    from wotlkbuddy.questing.hunt_routes import path_avoids_pack
    # Only a named individual is worth the long way round: for an ordinary kill
    # count, walking past a group and pulling it later is fine, and #748 showed
    # what a broader trigger costs -- hazard memory is populated on nearly every
    # hunt route, so thirty-six navigation tests changed at once.
    if not isinstance(getattr(driver, 'entrance_approach_guid', None), str):
        return False
    hazards = [pos for pos, _ in getattr(driver, 'dangerous_hunt_positions', ())]
    return bool(hazards) and bool(legs) and not path_avoids_pack(
        legs, hazards, radius=PACK_CROSSING_YARDS)


NAMED_CORRIDOR_REACH = 60.  # a corridor ending farther from the creature does not serve it
NAMED_JOIN_REACH = 120.     # from farther out, ordinary travel brings him closer first


def named_target(driver, map_id):
    """The named creature being approached: the entrance model's target, or
    the single realm spawn of the current kill objective."""
    guard_path = getattr(driver, 'entrance_guard_path', ())
    if isinstance(guard_path, (tuple, list)) and guard_path:
        return guard_path[-1]
    named = getattr(driver, 'named_objective', None)
    if not (isinstance(named, tuple) and len(named) == 2 and isinstance(named[0], int)):
        return None
    entry, spawns = named
    try:
        found = spawns.find(entry, map_id, limit=2)
    except (AttributeError, TypeError, ValueError, OSError):
        return None
    # Exactly one realm spawn: a named individual, not a kill count.
    return found[0].position if len(found) == 1 else None


def recorded_toward_named(nav, world, driver, capture, guard, log, max_distance):
    """Legs along the operator's recorded corridor to the named creature.

    The operator walked the way round; he follows it point by point from
    where he joins it to its point nearest the creature, fighting what stands
    on it as he goes. Live 20261217-220439: matched against the camp centre,
    the corridor was never walked, and the entrance model then spent eighteen
    attempts on the mesh line into the group behind Captain Vachon.
    """
    from wotlkbuddy.questing.recorded_corridors import track_toward
    target = named_target(driver, world.map_id)
    if target is None:
        return None
    found = track_toward(world.map_id, world.position, target, NAMED_CORRIDOR_REACH)
    if found is None:
        return None
    name, track = found
    join = track[0]
    if world.position.distance_to(join) > NAMED_JOIN_REACH:
        return None
    if world.position.distance_to(join) <= 2.:
        legs = (world.position, *track[1:]) if len(track) > 1 else (world.position, join)
    else:
        try:
            connector = validate_nav_path(nav.find_path(world.map_id, world.position, join),
                                          world.position, join, max_step=5.,
                                          max_distance=max_distance)
        except (LiveControlError, OSError, ValueError, RuntimeError, TimeoutError):
            return None
        legs = (*connector, *track[1:])
    log(f'Following recorded corridor {name}: joining {world.position.distance_to(join):.0f}y away, '
        f'then {len(track) - 1} recorded steps to ({track[-1].x:.0f}, {track[-1].y:.0f}), '
        f'{track[-1].distance_to(target):.0f}y from the objective; fighting what stands on it')
    driver.hunt_recorded_corridor = driver.hunt_named_corridor = True
    return legs


def plan_hunt_legs(world,dest,approach_path,preserve_approach,camp_transit,
                   precise,last_partial_gap,nav,driver,capture,guard,log):
    from wotlkbuddy.questing.elite_avoidance import route_patrols,patrol_path_clear
    from wotlkbuddy.questing.patrol_route_policy import patrol_aware_bypass
    max_distance=inf   # no trip-length cap (the operator: no invented limits)
    from wotlkbuddy.questing.recorded_corridors import plan_recorded_passage
    driver.hunt_recorded_corridor = driver.hunt_named_corridor = False
    path = approach_path if approach_path is not None else nav.find_path(
        world.map_id, world.position, dest)
    def local_recording():
        if approach_path is not None or preserve_approach:
            return None
        recorded = plan_recorded_passage(nav, world, dest, driver, capture, guard,
                                         log, max_distance=max_distance)
        if recorded is not None:
            driver.hunt_recorded_corridor = True
        return recorded
    bypassed = False
    named = (None if preserve_approach or named_target(driver, world.map_id) is None else
             recorded_toward_named(nav, world, driver, capture, guard, log, max_distance))
    try:
        if named is not None:
            # The operator's way round outranks any mesh line to a named
            # creature it serves, interrupted or not: after a fight half way
            # round, a replan toward the next mesh step would cut back across.
            legs, bypassed = named, True
        elif camp_transit:
            legs, last_partial_gap = camp_transit_legs(
                path, world.position, dest, last_partial_gap,
                validate_nav_path, log, max_step=5.0 if precise else 18.0)
        else:
            legs = validate_nav_path(path, world.position, dest,
                max_step=5.0 if precise else 18.0, max_distance=max_distance)
            if not preserve_approach and prefer_recorded_over_pack_line(legs, driver):
                # The demonstrated way around the group outranks a direct line
                # through it, even though the direct line validates.
                log(f'Direct route crosses a group he refused to pull '
                    f'({len(getattr(driver, "dangerous_hunt_positions", ()))} positions); '
                    'using the recorded passage instead')
                try:
                    recorded = local_recording()
                except (LiveControlError, OSError, ValueError, RuntimeError, TimeoutError):
                    recorded = None
                if recorded is not None:
                    legs = recorded
                    driver.hunt_recorded_corridor = True
                else:
                    log('No recorded corridor serves this objective from here; '
                        'keeping the mesh approach')
    except LiveControlError as exc:
        if preserve_approach or not any(word in str(exc).lower() for word in
                ('partial path', 'navmesh', 'mesh gap', 'vertical transport')):
            raise
        legs = local_recording()
        if legs is None:
            legs = toward_recorded_corridor(nav,world,dest,route_patrols(driver,world.map_id),
                                            log,max_distance)
        if legs is None:
            log('Direct mesh route incomplete; searching connected alternate relays before deferring')
            legs = patrol_aware_bypass(nav,world,dest,driver,capture,guard,log,max_distance=max_distance)
            if legs is None:
                raise exc
        last_partial_gap = None
        bypassed = True
    patrols = route_patrols(driver,world.map_id)
    if not bypassed and not preserve_approach and approach_path is None:
        from wotlkbuddy.questing.planned_route import crowd_route
        if camp_transit:
            # Compare only the segment we will actually walk. Keep the original
            # route for mandatory patrol checks when there is no better flank.
            from wotlkbuddy.questing.return_turnin import delivery_legs
            segments = delivery_legs(legs)
            if segments:
                first = segments[0]
                skirted = crowd_route(nav,world,first[-1],first,driver,capture,guard,log,segment_only=True)
                if skirted is not None:
                    legs = skirted  # recheck patrols and retain any partial-route progress
        else:
            skirted = crowd_route(nav,world,dest,legs,driver,capture,guard,log)
            if skirted is not None:
                legs, last_partial_gap, bypassed = skirted, None, True
    if not bypassed and not preserve_approach:
        blocked = bool(patrols and not patrol_path_clear(legs,patrols))
        if blocked or last_partial_gap is not None:
            recorded = local_recording()
            if recorded is not None:
                legs, last_partial_gap, blocked = recorded, None, False
        if blocked or last_partial_gap is not None:
            toward = toward_recorded_corridor(nav,world,dest,patrols,log,max_distance)
            if toward is not None:
                legs, last_partial_gap, blocked = toward, None, False
        if blocked:
            bypass = patrol_aware_bypass(nav,world,legs[-1],driver,capture,guard,log,max_distance=max_distance)
            if bypass is None:
                raise EncounterRouteUnavailable('Unsafe encounter: no verified bypass of realm elite patrol')
            legs = bypass
    if camp_transit:
        from wotlkbuddy.questing.return_turnin import delivery_legs
        segments=delivery_legs(legs)
        if not segments:
            raise LiveControlError('No complete verified route to distant quest camp')
        legs=segments[0]
        log(f'Distant camp transit: first of {len(segments)} validated segments; '
            f'final camp XYZ ({dest.x:.2f},{dest.y:.2f},{dest.z:.2f})')
    return legs,last_partial_gap


def travel_hunt_legs(legs,world,driver,nav,capture,guard,world_position,travel,
                     quest_id,max_seconds,now,started,log,precise,preserve_approach,
                     remaining_xy,height_replans,height_limit,camp_transit):
    from wotlkbuddy.questing.patrol_route_policy import requires_patrol_watch, verify_watched_departure
    recorded=getattr(driver,'hunt_recorded_corridor',False) is True
    watched=not preserve_approach and requires_patrol_watch(driver,world,legs)
    prior=getattr(driver,'hunt_patrol_watch',False)
    driver.hunt_patrol_watch=watched
    try:
        if watched or recorded:
            if not callable(getattr(driver,'scan_hostiles',None)):
                raise LiveControlError('Unsafe encounter: patrol watch scanner unavailable')
            state=capture()
            guard(state)
            verify_watched_departure(driver,state,world)
        announce_hunt_route(legs,driver,world.map_id,log,height_replans,height_limit,camp_transit)
        # Long trips keep moving too; only recorded/watched/precise legs step carefully.
        smooth=not recorded and not watched and not preserve_approach and (not precise or (len(legs)>=4 and remaining_xy>=15))
        kb=getattr(driver,'keyboard',driver)
        def sample():
            snap=capture()
            guard(snap)
            _,pos=world_position(snap)
            return snap,pos
        return navigate_with_status(driver,'enemies',lambda:travel_with_turn_recovery(
            travel,legs,sample=sample,keyboard=kb,
            stop_requested=driver.emergency_stop_requested,expected_quest_id=quest_id,
            expected_map_id=world.map_id,max_seconds=max(15,max_seconds-(now()-started)),
            can_traverse=lambda a,b:nav.segment_clear(world.map_id,a,b),
            replan_path=None if recorded or preserve_approach or watched else lambda a,b:nav.find_path(world.map_id,a,b),
            destination_status=getattr(driver,'set_navigation_destination',None),
            distance_status=getattr(driver,'set_navigation_distance',None),
            progress=log,on_aggro=getattr(driver,'on_aggro',None),
            on_threat=getattr(driver,'scan_hostiles',None),
            waypoint_spacing=5. if recorded or precise or watched else 18.,
            continuous_forward=smooth,arrival_yards=1. if recorded or precise or watched else 1.8,
            fast_observe=getattr(driver,'fast_travel_observe',None),
            threat_check_yards=3. if recorded or watched else 6. if precise else 14.,
            max_recoveries=0 if recorded or watched else 4,passive_route_scan=smooth))
    finally:
        driver.hunt_patrol_watch=prior


def navigate_hunt(s: ClientTelemetry, dest: Vec3, *, camp_transit=False, approach_path=None, preserve_approach=False,
                  pid, guid, quest_id, capture, driver, nav, world_position,
                  guard, fresh, travel, max_seconds, now, started, log) -> ClientTelemetry:
    """Follow Detour; replan from measured XYZ while a distant camp gets closer.

    A route that reaches an XY waypoint on the wrong floor is invalid.
    Never keep walking that route or relax its Z tolerance. A new
    navmesh query from the verified current floor requires meaningful
    progress. Encounter displacement has a separate bounded retry budget.
    """
    height_replans = 0
    displacement_replans = 0
    height_limit = 1
    camp_recovery = None
    last_partial_gap = None
    precise = approach_path is not None
    if preserve_approach and not precise:
        raise ValueError('Route preservation requires a prevalidated approach')
    while True:
        if now()-started >= max_seconds:
            from wotlkbuddy.questing.hunt_telemetry import HuntSliceExpired
            raise HuntSliceExpired(guid, quest_id, 'Quest travel time budget exhausted during navigation')
        _pid, world = world_position(s)
        if _pid != pid:
            raise LiveControlError('Active WoW PID changed')
        if camp_transit and camp_recovery is None:
            camp_recovery = HeightRecovery(world.position, dest, max_stagnant=0, min_progress=5.)
        remaining_xy = hypot(world.x-dest.x, world.y-dest.y)
        if verified_arrival(world,dest,remaining_xy,precise):
            return s
        legs,last_partial_gap=plan_hunt_legs(world,dest,approach_path,preserve_approach,
            camp_transit,precise,last_partial_gap,nav,driver,capture,guard,log)
        approach_path=None
        report=travel_hunt_legs(legs,world,driver,nav,capture,guard,world_position,travel,
            quest_id,max_seconds,now,started,log,precise,preserve_approach,
            remaining_xy,height_replans,height_limit,camp_transit)
        out = fresh(s)
        if report.stopped_reason == 'complete':
            return out
        if preserve_approach and preserved_route_interrupted(report):
            verify_replan_position(out,world_position,pid,guid,world.map_id)
            log('Static collision route interrupted; returning measured position for fresh planning')
            return out
        if report_needs_replan(report) or encounter_displaced_route(report.stopped_reason):
            if out.player.in_combat:
                return out
            verify_replan_position(out,world_position,pid,guid,world.map_id)
            if displacement_replans>=8:
                raise EncounterRouteUnavailable('Encounter displacement retry budget exhausted; refresh objective next cycle')
            displacement_replans = replans(driver, displacement_replans)
            log(f'Route interrupted ({report.stopped_reason}); replanning from measured XYZ ({displacement_replans}/8)')
            s=out
            continue
        if 'Aggro/combat detected' in report.stopped_reason and out.player.in_combat:
            log('Interrupted by combat; checking creature identity before fighting')
            return out
        if (out.player.in_combat or
                'height/floor' not in report.stopped_reason or
                (not camp_transit
                 and height_replans >= height_limit)):
            raise LiveControlError('Navigation stopped: '+report.stopped_reason)
        measured = verify_replan_position(out,world_position,pid,guid,world.map_id)
        new_remaining = hypot(measured.x-dest.x, measured.y-dest.y)
        progress_xy = remaining_xy - new_remaining
        if progress_xy < 5 or (camp_recovery is not None and not camp_recovery.record(measured.position)):
            raise LiveControlError(
                'Navigation stopped: '+report.stopped_reason+
                f'; only {progress_xy:.1f}y closer to destination, '
                'refusing to retry without meaningful progress')
        height_replans += 1
        log(f'Detour height/floor disagreement after moving '
            f'{progress_xy:.1f}y closer: player XYZ '
            f'({measured.x:.2f},{measured.y:.2f},{measured.z:.2f}); '
            + ('recalculating from measured player floor; destination progress retained'
               if camp_transit else 'recalculating once from the measured player floor'))
        s = out

