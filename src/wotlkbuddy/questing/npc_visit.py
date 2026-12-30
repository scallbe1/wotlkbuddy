"""Verified, attended Detour visit to a named NPC using local creature spawns.

No guessed straight lines or click-at-coordinate interactions. The observed
target GUID must contain the exact NPC creature template ID.
"""
from __future__ import annotations

from math import hypot
from time import monotonic, sleep as real_sleep
from typing import Callable

from wotlkbuddy.questing.interaction import navigate_with_status
from wotlkbuddy.questing.height_recovery import HeightRecovery
from wotlkbuddy.questing.worlddata import distance_world
from wotlkbuddy.live.chat_sync import say_again
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.transport_route import TransportRequired
from wotlkbuddy.questing.elevator_ride import elevator_source, walk_with_elevator
from wotlkbuddy.live.world_position import verified_live_position
from wotlkbuddy.live.world_travel import validate_nav_path, follow_world_path, report_needs_replan
from wotlkbuddy.questing.combat import creature_entry_from_guid
from wotlkbuddy.questing.dialog_cleanup import dismiss_quest_dialog
from wotlkbuddy.questing.patrol_hold import replans
from wotlkbuddy.questing.return_turnin import encounter_route_failure, height_route_failure
from wotlkbuddy.questing.hunt_routes import (unsafe_route_encounter, detour_around_encounters,
                                         EncounterRouteUnavailable)


def resolve_npc_spawn(spawns, world, npc_id, npc_name, radius, destination_hint,
                      object_giver=False):
    if object_giver and destination_hint is not None:
        # Game-object givers (wanted posters etc.) live in the gameobject
        # tables, not the creature spawn DB. The caller verified the profile
        # step's own coordinates; identity is then proven by exact-name
        # targeting at arrival, not by a creature row.
        return destination_hint
    matches = [spot for spot in spawns.find(npc_id, world.map_id, 100)
               if distance_world(world.position, spot.position) <= radius]
    if destination_hint is not None:
        # The source profile's NPC position was independently matched against
        # the spawn DB by the NPC catalog. Preserve that identity throughout
        # navigation instead of silently picking a different nearby spawn.
        matches = [spot for spot in matches
                   if distance_world(destination_hint, spot.position) <= 10]
    if not matches:
        raise LiveControlError(f'No verified nearby spawn of {npc_name} ({npc_id})')
    matches.sort(key=lambda spot: distance_world(
        destination_hint if destination_hint is not None else world.position,
        spot.position))
    dest = matches[0].position
    if any(distance_world(dest, other.position) > 10 for other in matches):
        raise LiveControlError(
            f'Multiple ambiguous locations for NPC {npc_name}; refusing to guess')
    return dest


class NpcTargetUnavailable(LiveControlError):
    """NPC could not be selected after a bounded verified visit."""


def verified_npc_route(raw,start,dest, *, map_id=None):
    """Unusable destination geometry is recoverable; invalid live state is not."""
    if elevator_source(raw, start, dest, map_id):
        return tuple(raw)
    try:
        return validate_nav_path(raw,start,dest,max_step=18.)
    except TransportRequired as exc:
        raise EncounterRouteUnavailable(str(exc)) from exc
    except (LiveControlError,ValueError) as exc:
        if any(marker in str(exc).lower() for marker in (
                'partial path','no usable bounded waypoint path',
                'path distance outside bounded travel limits',
                'unsupported vertical/off-mesh transition',
                'route has excessive waypoint count',
                'route starts away from the verified player position')):
            raise EncounterRouteUnavailable('NPC destination unavailable: '+str(exc)) from exc
        raise


def patrol_hazard_positions(awareness, state, measured):
    """Reuse live hostility and race-aware classification during a detour wait."""
    _, enemies, unknown = awareness.survey(state, measured, probe=False)
    return [m.position for m in (*enemies, *unknown)
            if abs(m.position.z-measured.z)<=8]


def bounded_position_jump(reason):
    """Only modest, explicitly measured forward jumps may be re-anchored once."""
    import re
    match = re.match(r'^Implausible world jump during forward movement: (\d+\.\d+)y in ', str(reason))
    return bool(match and 0 < float(match.group(1)) <= 40)


def confirm_stopped_position(sample, sleep, reason):
    state, measured = sample()
    if bounded_position_jump(reason):
        sleep(.25)
        state2, second = sample()
        if (state.player.dead or state.player.in_combat or state2.player.dead
                or state2.player.in_combat or measured.position.distance_to(second.position)>1.5):
            raise LiveControlError('Position did not stabilize after unexpected movement')
        return state2, second
    return state, measured


def _wait_for_patrol_route(*, driver, nav, map_id, dest, rejected, guard_retry,
                           supervise, sleep, log, previous_hazards=()):
    """Refresh patrols; do not repeat the expensive search for unchanged threats."""
    from wotlkbuddy.questing.npc_escape import hazards_changed
    raw=None
    replanned=False
    awareness=getattr(driver,'awareness',None)
    # Patrols are mobile. Wait briefly and refresh exact live
    # creature positions rather than blindly retry the route.
    if awareness is not None:
        log('No immediate safe detour; watching patrols for up to 12 seconds')
        for _ in range(6):
            guard_retry()
            for _tick in range(10):
                sleep(.2)
                state,measured=supervise()
            live=patrol_hazard_positions(awareness,state,measured)
            if not live:
                # Fresh stationary threat scan still runs before moving.
                raw=nav.find_path(map_id,measured.position,dest)
                if raw and abs(raw[0].z-measured.z)<=2.5:
                    raw=verified_npc_route(raw,measured.position,dest,map_id=map_id)
                    break
                raw=None
            elif not replanned and hazards_changed(previous_hazards,live):
                replanned=True
                raw=detour_around_encounters(nav,map_id,measured.position,dest,live,
                    rejected=rejected,guard=guard_retry,log=log,candidate_limit=8)
                if raw:
                    break
    return raw


def plan_npc_detour(driver,nav,map_id,measured,dest,hazards,rejected,guard,log,walk=None,supervise=None):
    if getattr(driver,'vendor_trip_active',False) is True:
        from wotlkbuddy.questing.vendor_egress import reverse_ingress_path,walk_local_escape
        if walk is not None and supervise is not None:
            raw=walk_local_escape(driver,nav,measured,dest,hazards,guard,walk,supervise,log)
            if raw:
                return raw
        terrain=getattr(driver,'hunt_terrain',None)
        raw=reverse_ingress_path(nav,measured,dest,getattr(terrain,'anchors',[]),hazards,guard)
        if raw:
            log('Vendor egress: using measured ingress terrain before continuing to merchant')
            return raw
        raise EncounterRouteUnavailable('Vendor exit blocked; try home or another merchant')
    raw=detour_around_encounters(nav,map_id,measured.position,dest,hazards,
        rejected=rejected,guard=guard,log=log,candidate_limit=18)
    if raw is None and walk is not None and supervise is not None:
        from wotlkbuddy.questing.npc_escape import retreat_from_blocked_visit
        retreat_from_blocked_visit(driver,nav,measured,hazards,guard,walk,supervise,log)
    return raw


def planned_npc_path(path, world, dest, driver, nav, capture, log):
    """Send NPC trips through the route planner, like quest-camp trips.

    A path past a gold-elite patrol is re-planned around it (elite timing);
    any other path may be bent along the side of a crowd when that is
    quicker than fighting through. Elevator routes stay as they are.
    """
    from wotlkbuddy.questing.elevator_ride import elevator_source
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear, route_patrols
    from wotlkbuddy.questing.planned_route import crowd_route, plan_patrol_route
    if elevator_source(path, world.position, dest, world.map_id) is not None:
        return path
    def guard(state):
        if state.player.dead or state.player.in_combat:
            raise EncounterRouteUnavailable('Combat or death while planning the NPC route')
    try:
        if not patrol_path_clear(path, route_patrols(driver, world.map_id)):
            planned = plan_patrol_route(nav, world, dest, driver, capture, guard, log)
        else:
            planned = crowd_route(nav, world, dest, path, driver, capture, guard, log)
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        log(f'Route planner skipped for this NPC trip: {exc}')
        return path
    if not planned:
        return path
    try:
        return verified_npc_route(planned, world.position, dest, map_id=world.map_id)
    except EncounterRouteUnavailable:
        return path


def visit_known_patrol(*,npc_name,npc_id,pid,capture,driver,nav,spawns,
                       world,owner,dest,sleep,now,world_position,travel,log,open_window=True):
    from wotlkbuddy.questing.npc_patrol import visit_patrolling_npc
    lookup=getattr(spawns,'patrol',None)
    points=lookup(npc_id,world.map_id,dest) if callable(lookup) else ()
    if not points:
        return None
    if getattr(driver,'awareness',None) is None:
        raise NpcTargetUnavailable(f'{npc_name}: verified server patrol requires live NPC awareness')
    log(f'{npc_name} ({npc_id}) does not stand still: he walks a {len(points)}-point patrol route')
    # Zixil walks from Tarren Mill to Southshore: never meet him beside its guards.
    from wotlkbuddy.questing.vendor_roads import enemies_at
    deadly=enemies_at(capture(),world.map_id)
    safe=tuple(p for p in points if deadly is None or not deadly(p))
    if len(safe)<len(points):
        log(f'{npc_name}: {len(points)-len(safe)} of those points are beside enemies far above his level; '
            'meeting him on the rest')
        points=safe
    if not points:
        raise NpcTargetUnavailable(f'{npc_name}: his whole route is beside enemies far above his level')
    def walk(point,budget,watch=False):
        return visit_npc(npc_name=npc_name,npc_id=npc_id,pid=pid,capture=capture,
            driver=driver,nav=nav,spawns=spawns,sleep=sleep,now=now,
            world_position=world_position,travel=travel,log=log,
            _waypoint=point,_travel_budget=budget,_patrol_watch=watch)
    def route_length(start,end):
        if start.distance_to(end)<=1.8:
            return start.distance_to(end)
        try:
            path=verified_npc_route(nav.find_path(world.map_id,start,end),start,end,map_id=world.map_id)
        except EncounterRouteUnavailable:
            return None
        return sum(a.distance_to(b) for a,b in zip(path,path[1:]))
    return run_patrol_with_status(driver,npc_name,lambda:visit_patrolling_npc(points=points,npc_name=npc_name,npc_id=npc_id,
        pid=pid,owner=owner,map_id=world.map_id,capture=capture,
        world_position=world_position,driver=driver,sleep=sleep,now=now,log=log,
        walk=walk,walk_search=lambda point,budget:walk(point,budget,True),
        walk_chase=lambda point,budget:walk(point,budget,'chase_open' if open_window else 'chase'),
        open_window=open_window,walk_intercept=lambda point,budget:walk(point,budget,'intercept'),
        route_length=route_length))


def time_for_the_walk(now,budget):
    """(state, where) -> when this walk has taken too long: `budget` after he last got anywhere.

    New ground and a fight won both count. Live 20261228-074748: five minutes of
    fights 580 yards from Gann Stonespire used up the time for the way to him.
    """
    from wotlkbuddy.questing.gameobject_quests import clock_per_leg
    leg,began,kills=clock_per_leg(now),[now()],[None]
    def until(state,where):
        won=getattr(state,'recent_kills',())
        if kills[0] is not None and won!=kills[0]:
            began[0]=now()
        kills[0]=won
        began[0]=leg(where.position,began[0])
        return began[0]+budget
    return until


def run_patrol_with_status(driver,npc_name,acquire):
    # One label for the whole pursuit, not three chat commands per replan.
    # Clear only after the interaction window is confirmed or pursuit fails.
    return navigate_with_status(driver,'npc',acquire,target=npc_name)


def walk_npc_path(path,budget,*,travel,sample,driver,nav,map_id,log,npc_id,patrol_watch,patrol_leg=False):
    scan=getattr(driver,'scan_hostiles',None)
    def patrol_scan(state,where,legs):
        from wotlkbuddy.questing.npc_patrol import nearby_npc,SIGHTING_REASON,patrol_intercept_required
        mob=nearby_npc(state,where,driver,npc_id)
        if patrol_intercept_required(mob,where,path[-1],path[0],patrol_watch):
            raise LiveControlError(SIGHTING_REASON)
        result=scan(state,where,legs) if callable(scan) else state
        # Combat, loot and drinking can consume enough time for the NPC to
        # leave the old destination. Read again before allowing further W.
        if patrol_watch in ('chase','chase_open','intercept'):
            current,position=sample()
            if not current.player.in_combat and patrol_intercept_required(
                    nearby_npc(current,position,driver,npc_id),position,path[-1],path[0],patrol_watch):
                raise LiveControlError(SIGHTING_REASON)
        return result
    return travel(path,max_seconds=budget,sample=sample,
        keyboard=getattr(driver,'keyboard',driver),stop_requested=driver.emergency_stop_requested,
        expected_quest_id=None,expected_map_id=map_id,
        can_traverse=lambda a,b:nav.segment_clear(map_id,a,b),
        replan_path=lambda a,b:nav.find_path(map_id,a,b),
        destination_status=None if patrol_leg or patrol_watch else getattr(driver,'set_navigation_destination',None),
        distance_status=None if patrol_leg or patrol_watch else getattr(driver,'set_navigation_distance',None),
        progress=log,on_aggro=getattr(driver,'on_aggro',None),
        on_threat=patrol_scan if patrol_watch else scan,
        waypoint_spacing=18.,continuous_forward=True,
        arrival_yards=1.0 if patrol_watch in ('chase_open','intercept') else 1.8,
        fast_observe=getattr(driver,'fast_travel_observe',None),threat_check_yards=3. if patrol_watch in ('chase','chase_open','intercept') else 6.,
        passive_route_scan=not (patrol_leg or patrol_watch))


def run_npc_leg(driver,npc_name,execute_visit,*,patrol_leg):
    if patrol_leg:
        return execute_visit()
    return navigate_with_status(driver,'npc',execute_visit,target=npc_name)


def prepare_npc_visit_dialog(first,world,*,capture,driver,pid,world_position,sleep,now,log):
    """Close the previous NPC's panel before planning another visit."""
    if first.dialog is not None and first.dialog.kind != 'none':
        first = dismiss_quest_dialog(capture=capture,driver=driver,
            expected_guid=first.player.guid,sleep=sleep,now=now,log=log)
        actual_pid,world=world_position(first)
        if actual_pid!=pid:
            raise LiveControlError('Active WoW PID changed during UI cleanup')
    return first,world


def visit_npc(
    *, npc_name: str, npc_id: int, pid: int, capture: Callable[[], ClientTelemetry],
    driver, nav, spawns, radius: float = 160,
    destination_hint=None, object_giver=False,
    sleep: Callable[[float], None] = real_sleep,
    now: Callable[[], float] = monotonic,
    world_position: Callable[[ClientTelemetry], tuple[int, object]] | None = None,
    travel: Callable[..., object] = follow_world_path,
    log: Callable[[str], None] = lambda _: None,
    _waypoint=None, _travel_budget: float = 450, _patrol_watch=False,
) -> ClientTelemetry:
    if not (npc_name and 0 < npc_id < 2**24 and 20 <= radius <= 600):
        raise ValueError('Invalid NPC identity/search radius')
    world_position = world_position or (
        lambda snap: verified_live_position(snap, pid=pid))
    first = capture()
    player = first.player
    if (first.truncated or not player.guid or player.dead or player.in_combat or
            first.resources is None or first.resources.class_token.upper() != 'MAGE'):
        raise LiveControlError('Need a living, noncombat Mage with verified telemetry')
    actual_pid, world = world_position(first)
    if actual_pid != pid:
        raise LiveControlError('Active WoW PID changed')
    if driver.emergency_stop_requested() or not driver.wow_is_foreground():
        raise LiveControlError('Escape pressed or WoW not foregrounded')
    first,world=prepare_npc_visit_dialog(first,world,capture=capture,driver=driver,
        pid=pid,world_position=world_position,sleep=sleep,now=now,log=log)
    dest = _waypoint if _waypoint is not None else resolve_npc_spawn(
        spawns, world, npc_id, npc_name, radius, destination_hint, object_giver=object_giver)
    if _waypoint is None:
        from wotlkbuddy.questing.hearth_travel import consider_hearth
        first,world=consider_hearth(first,world,dest,spawns=spawns,capture=capture,
            driver=driver,nav=nav,world_position=world_position,pid=pid,log=log,now=now,sleep=sleep)
        found = visit_known_patrol(npc_name=npc_name,npc_id=npc_id,pid=pid,capture=capture,
            driver=driver,nav=nav,spawns=spawns,world=world,owner=player.guid,dest=dest,
            sleep=sleep,now=now,world_position=world_position,travel=travel,log=log)
        if found is not None:
            return found
    if not nav.ping():
        raise LiveControlError('Navmesh helper not responding')
    if hypot(world.x-dest.x, world.y-dest.y) > (1.0 if _patrol_watch in ('chase_open','intercept') else 3) or abs(world.z-dest.z) > 5:
        path = verified_npc_route(nav.find_path(world.map_id, world.position, dest),
                                  world.position, dest, map_id=world.map_id)
        path = path if _waypoint is not None or _patrol_watch else planned_npc_path(path, world, dest, driver, nav, capture, log)
        log(f'Visiting {npc_name} ({npc_id}) via {len(path)-1} Detour legs')
        def sample():
            state = capture()
            if state.truncated or state.player.guid != player.guid:
                raise LiveControlError('Player identity changed during NPC visit')
            seen_pid, pos = world_position(state)
            if seen_pid != pid or pos.map_id!=world.map_id:
                raise LiveControlError('WoW PID or map changed during NPC visit')
            return state, pos
        def execute_visit():
            route=path
            deadline,until=now()+_travel_budget,time_for_the_walk(now,_travel_budget)
            encounter_replans=0
            height_recovery=HeightRecovery(world.position,dest)
            rejected=[]
            # All planning and patrol waits are supervised. An attack
            # invalidates the route search; defend now and re-anchor later.
            from wotlkbuddy.questing.hunt_routes import RouteCombatInterrupted
            def supervise():
                if driver.emergency_stop_requested() or not driver.wow_is_foreground():
                    raise LiveControlError('Escape pressed or WoW lost focus during encounter detour')
                state,where=sample()
                if state.player.dead:
                    raise LiveControlError('Verified death during encounter detour')
                if state.player.in_combat:
                    raise RouteCombatInterrupted('Aggro/combat detected during encounter detour')
                return state,where
            def defend_and_replan():
                state,where=sample()
                if state.player.dead:
                    raise LiveControlError('Verified death during encounter detour')
                if state.player.in_combat:
                    handler=getattr(driver,'on_aggro',None)
                    if not callable(handler):
                        raise LiveControlError('Aggro/combat detected; defensive handler unavailable or route fight budget exhausted')
                    log('Aggro during NPC route planning/wait; immediately defending before replanning')
                    handler(state)
                    state,where=supervise()
                raw=nav.find_path(world.map_id,where.position,dest)
                if not raw or abs(raw[0].z-where.z)>2.5:
                    raise EncounterRouteUnavailable('NPC replan does not start on measured floor')
                return verified_npc_route(raw,where.position,dest,map_id=world.map_id)
            while True:
                remaining=(deadline:=until(*sample()))-now()
                if remaining<15:
                    raise EncounterRouteUnavailable(f'NPC visit to {npc_name} exhausted travel time budget')
                try:
                    supervise()
                except RouteCombatInterrupted:
                    route=defend_and_replan()
                    continue
                def walk(p,t):
                    return walk_npc_path(p,t,travel=travel,sample=sample,driver=driver,nav=nav,
                        map_id=world.map_id,log=log,npc_id=npc_id,patrol_watch=_patrol_watch,patrol_leg=_waypoint is not None)
                result=walk_with_elevator(
                    route, sample=sample, walk=walk,
                    nav=nav, destination=dest, map_id=world.map_id,
                    keyboard=getattr(driver,'keyboard',driver), pid=pid,
                    owner=player.guid, remaining=remaining, log=log, now=now)
                reason=result.stopped_reason
                if reason=='complete':
                    return result
                if _waypoint is not None:
                    from wotlkbuddy.questing.npc_patrol import PatrolSighting, PatrolTravelTimeout, SIGHTING_REASON
                    if reason == SIGHTING_REASON and _patrol_watch:
                        raise PatrolSighting(reason)
                    if reason == 'World navigation time limit reached':
                        raise PatrolTravelTimeout(reason)
                blocked=unsafe_route_encounter(reason)
                encounter=blocked or report_needs_replan(result) or encounter_route_failure(reason) or (encounter_replans == 0 and bounded_position_jump(reason))
                if not encounter and not height_route_failure(reason):
                    raise LiveControlError(f'NPC visit to {npc_name} stopped: {reason}')
                state,measured=confirm_stopped_position(sample,sleep,reason)
                if (state.player.dead or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
                    raise LiveControlError(f'Unsafe state after interrupted NPC route: {reason}')
                if state.player.in_combat or rested_for_pack(reason,state,driver,capture,log):
                    route=defend_and_replan()
                    continue
                if encounter:
                    encounter_replans=replans(driver,encounter_replans,measured.position)
                    if encounter_replans>12:
                        raise EncounterRouteUnavailable(f'NPC visit to {npc_name} exhausted encounter replan budget: {reason}')
                    log(f'Encounter displacement recovery {encounter_replans}/12; retaining NPC {npc_name}')
                else:
                    if not height_recovery.record(measured.position):
                        raise EncounterRouteUnavailable(f'NPC visit to {npc_name} repeated height/floor mismatch without progress: {reason}')
                    log(f'Height recovery {height_recovery.attempts}: {height_recovery.best_remaining:.1f}y best remaining; {height_recovery.stagnant}/3 stagnant')
                if hypot(measured.x-dest.x,measured.y-dest.y)<=3 and abs(measured.z-dest.z)<=5:
                    return result  # final exact arrival and identity guard below
                log(f'Replanning NPC route from actual XYZ ({measured.x:.2f},{measured.y:.2f},{measured.z:.2f}) '
                    f'to {npc_name} ({dest.x:.2f},{dest.y:.2f},{dest.z:.2f})')
                if blocked:
                    if len(route)>1:
                        rejected.append(route[1])
                    def guard_retry():
                        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
                            raise LiveControlError('Escape pressed or WoW lost focus during encounter detour')
                        supervise()
                        if now()>=deadline-15:
                            raise EncounterRouteUnavailable(f'NPC visit to {npc_name} exhausted detour time')
                    hazards=[p for p,t in getattr(driver,'dangerous_hunt_positions',[]) if monotonic()-t<90]
                    if not hazards:
                        raise EncounterRouteUnavailable(f'NPC visit to {npc_name}: blocking encounter has no verified positions')
                    try:
                        raw=plan_npc_detour(driver,nav,world.map_id,measured,dest,hazards,rejected,guard_retry,log,walk=walk,supervise=supervise)
                        supervise()
                        if raw is None:
                            raw=_wait_for_patrol_route(
                                driver=driver,nav=nav,map_id=world.map_id,dest=dest,
                                rejected=rejected,guard_retry=guard_retry,
                                supervise=supervise,sleep=sleep,log=log,previous_hazards=hazards)
                            supervise()
                            if raw is None:
                                raise EncounterRouteUnavailable(f'NPC visit to {npc_name}: no safe detour around observed pack after patrol wait')
                    except RouteCombatInterrupted:
                        route=defend_and_replan()
                        continue
                    route=raw
                    continue
                raw=nav.find_path(world.map_id,measured.position,dest)
                if not raw or abs(raw[0].z-measured.z)>2.5:
                    raise EncounterRouteUnavailable('NPC replan does not start on measured floor')
                route=verified_npc_route(raw,measured.position,dest,map_id=world.map_id)
        run_npc_leg(driver,npc_name,execute_visit,patrol_leg=_waypoint is not None)

    after = capture()
    after_pid, at = world_position(after)
    if (after_pid != pid or at.map_id!=world.map_id or after.truncated or after.player.guid != player.guid or
            after.player.dead or after.player.in_combat or
            hypot(at.x-dest.x, at.y-dest.y) > 7 or
            (abs(at.z-dest.z) > 5 and _waypoint is None)):   # a leg's height is the mesh's, 5.3 yards off on a slope
        raise LiveControlError('NPC arrival/character state not confirmed')
    if _waypoint is not None:
        return after
    return _visit_arrival_tail(npc_name, npc_id, after, player, capture, driver, sleep, now, log, object_giver, pid, dest, world_position)


def rested_for_pack(reason,state,driver,capture,log):
    """True when the walk stopped only for want of health or mana and he has filled up.

    Live 20261227-194221: on the way to Ruul the camp ahead asked for a rest;
    he looked for a way round it instead, found no positions and gave the trip up.
    """
    player,resources=state.player,state.resources
    if ('resource-gated' not in reason or resources is None
            or (player.health>=.95*player.max_health and resources.mana>=.9*resources.max_mana)):   # what the pack asks
        return False
    from wotlkbuddy.questing.gameobject_quests import rest_before_pack
    rest_before_pack(state,driver=driver,capture=capture,log=log)
    return True


def _hover_confirmed(snapshot, name):
    return (getattr(snapshot, 'mouse_world_name', '') or '').casefold() == name.casefold()


def _click_hovered_object(mouse, capture, name, sleep, log, now):
    """Last attempt, aimed the way the gatherer aims: move the real cursor
    until the mouseover tooltip carries this object's exact name twice, then
    right-click it. Interact keys aim at whoever is nearest; a verified
    tooltip hover aims at exactly one object."""
    from wotlkbuddy.live.world_mouse import world_mouse_probe_points
    log(f'Object cursor click: probing for {name!r} tooltip')
    for point in world_mouse_probe_points():
        mouse.move(*point)
        sleep(.5)
        if not _hover_confirmed(capture(), name):
            continue
        sleep(.35)
        if not _hover_confirmed(capture(), name):
            continue
        mouse.right_click()
        deadline = now() + 3
        while now() < deadline:
            state = capture()
            if (state.dialog is not None and
                    state.dialog.kind in ('quest', 'gossip', 'greeting', 'detail')):
                log(f'Object dialog opened (cursor click on {name!r})')
                return state
            sleep(.3)
        log('Object cursor click opened no dialog; deferring this giver')
        return None
    log(f'Object cursor click found no {name!r} tooltip in the safe frame area')
    return None


LOOK_FROM = 3.          # yards: any closer and the character hides it on the screen
STEP_BACK_SECONDS = .5  # about two yards


def look_at_object(point, *, capture, driver, world_position, sleep, log):
    """Turn to the object, from a step back when he stands on top of it.

    Live 20261223-190419: he walked to within a yard of the Dangerous! poster,
    faced wherever he had stopped, and swept the cursor over a view without
    it for 20 seconds, until the operator turned him.
    """
    from types import SimpleNamespace
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    from wotlkbuddy.questing.gameobject_quests import face_object
    def turn():
        return face_object(capture(), SimpleNamespace(position=point), capture=capture, driver=driver,
                           world_position=world_position, guard=lambda _: None, log=log)
    state = turn()
    at = world_position(state)[1].position
    if hypot(at.x-point.x, at.y-point.y) < LOOK_FROM:
        backward_pulse(driver, sleep, STEP_BACK_SECONDS)
        turn()


def open_object_giver_dialog(capture, driver, sleep, now, log,
                             name=None, mouse=None, look=None):
    """Open a game-object quest giver with the interact key: an object has
    no UnitName and /targetexact may not match it at all, so standing at its
    coordinates and pressing interact is the click, and the dialog that
    follows is the identity proof (the accept pass matches quest ids).
    Interact only aims inside the facing cone, so a direct miss is retried
    as one full turn with interact taps sweeping every direction; when the
    keys still fail, the cursor itself aims and clicks (the operator's client does
    not let the poster's interact key land at all). When the object's place
    is known (`look`) he faces it first, and the full turn, which would only
    lose it again, is left out."""
    sweep = getattr(driver, 'sweep_turn_and_interact', None)
    if look is not None:
        try:
            look()
        except LiveControlError as exc:
            log(f'Could not turn to {name!r} first: {exc}')
            look = None
    for attempt in (1, 2) if look is None else (1,):
        if attempt == 2 and sweep is not None:
            log('Object interact sweep: turning once while tapping interact')
            sweep()
        else:
            driver.interact()
        deadline = now() + 3
        final = None
        while now() < deadline:
            sleep(.4)
            s = capture()
            if s.truncated:
                final = s
                continue
            if (s.dialog is not None and
                    s.dialog.kind in ('quest', 'gossip', 'greeting', 'detail')):
                log(f'Object dialog opened (interact attempt {attempt})')
                return s
            final = s
        player = getattr(final, 'player', None)
        log('Object interact attempt ' + str(attempt) +
            ' opened no dialog (client target: ' +
            (getattr(player, 'target_name', '') or 'none') + ' / ' +
            (getattr(player, 'target_guid', '') or 'none') + ')')
    if name and mouse is not None:
        try:
            return _click_hovered_object(mouse, capture, name, sleep, log, now)
        except (OSError, ValueError, LiveControlError) as exc:
            log(f'Object cursor click unavailable: {exc}')
    return None


def _visit_arrival_tail(npc_name, npc_id, after, player, capture, driver,
                        sleep, now, log, object_giver, pid=None, dest=None, world_position=None):
    if object_giver:
        mouse = None
        if pid is not None:
            try:
                from wotlkbuddy.live.world_mouse import WorldObjectMouse
                mouse = WorldObjectMouse(pid=pid)
            except OSError:
                mouse = None
        opened = open_object_giver_dialog(capture, driver, sleep, now, log,
                                          name=npc_name, mouse=mouse,
                                          look=None if dest is None else lambda: look_at_object(
                                              dest, capture=capture, driver=driver, sleep=sleep,
                                              world_position=world_position, log=log))
        return after if opened is None else opened
    return target_npc(npc_name, npc_id, player.guid, capture, driver, sleep, now, log)


def target_npc(npc_name, npc_id, owner, capture, driver, sleep, now, log, *, timeout=7.):
    log(f'Targeting {npc_name} (entry {npc_id})')
    driver.chat('/targetexact ' + npc_name)
    start, again = now(), False
    while now() < start + timeout:
        sleep(.05)
        s = capture()
        if (s.truncated or s.player.guid != owner or s.player.dead or
                s.player.in_combat or driver.emergency_stop_requested() or
                not driver.wow_is_foreground()):
            raise LiveControlError('Unsafe player state while targeting NPC')
        if s.player.target_name == npc_name and \
                creature_entry_from_guid(s.player.target_guid) == npc_id:
            log(f'Target confirmed: {npc_name}')
            return s
        if not again and now() >= start + timeout/2:
            again = True
            say_again(driver, capture, '/targetexact ' + npc_name, log, sleep=sleep)
            start = now()-timeout/2
    raise NpcTargetUnavailable(f'NPC {npc_name} entry {npc_id} not verified after targeting')
