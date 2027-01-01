"""Stage long, verified town-service journeys using existing Detour travel."""
from functools import partial
from time import monotonic, sleep as real_sleep

from wotlkbuddy.questing.defense import guard_defense, fresh_defense
from wotlkbuddy.questing.elevator_ride import (MAX_RIDES, RIDE_TRIES, WAIT_MARGIN, elevator_source,
                                              ride_elevator)
from wotlkbuddy.questing.hearth import (BIND_PROXIMITY_RADIUS, HearthRideUnavailable,
                                     bind_hearth_at_innkeeper, bind_matches_inn,
                                     town_innkeeper)
from wotlkbuddy.questing.hunt_navigation import navigate_hunt
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.questing.npc_catalog import MAX_SERVICE_RADIUS, _verified_spawn, nearby_service_npcs
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_position import verified_live_position
from wotlkbuddy.live.world_travel import follow_world_path

SERVICE_RADIUS = 1800
# Class trainers live in capital cities. Owed spells are worth a long walk:
# from Ambermill the Undercity trainer is ~2,400 yards away.
TRAINER_RADIUS = MAX_SERVICE_RADIUS
LOCAL_RADIUS = 600
NEW_GROUND_YARDS = 40       # this far from every earlier stop is ground he had not covered


def service_candidates(*,profile,spawns,origin,map_id,role,profiles_root,
                       catalog=nearby_service_npcs):
    """Prefer local services; broaden same-map search only when necessary."""
    args=dict(profile=profile,spawns=spawns,origin=origin,map_id=map_id,
              role=role,profiles_root=profiles_root)
    return (catalog(**args,radius=LOCAL_RADIUS) or
            catalog(**args,radius=SERVICE_RADIUS) or
            (catalog(**args,radius=TRAINER_RADIUS) if role=='train' else ()))


AT_THE_LIFT_YARDS = 8.


def next_lift(nav,where,dest,log):
    """(where to walk now, the lift to ride there or None): a long trip up to Thunder Bluff goes by its lift."""
    find=getattr(nav,'find_path',None)
    try:
        raw=find(where.map_id,where.position,dest) if callable(find) else None
        crossing=elevator_source(raw,where.position,dest,where.map_id)
    except (OSError,RuntimeError,TypeError,ValueError,TimeoutError):
        crossing=None
    if crossing is None:
        return dest,None
    foot=crossing.elevator.landing(crossing.approach,crossing.approach.z,WAIT_MARGIN)
    log(f'The way there rides elevator {crossing.elevator.entry}, z {crossing.start.z:.0f} to {crossing.end.z:.0f}; '
        f'its stop is {where.position.distance_to(foot):.0f} yards away')
    return foot,crossing


def lift_seconds(crossing):
    return crossing.elevator.period_ms/1000*RIDE_TRIES*2+20


def visit_service_npc(*,npc_name,npc_id,pid,capture,driver,nav,spawns,
                      destination_hint,visit,log,now=monotonic,sleep=real_sleep,
                      world_position=None,transit=navigate_hunt,service=None,ride=ride_elevator,
                      inn=True):
    """Resolve the real spawn, approach in verified legs, then use normal NPC UI.

    ``service`` runs against the visit result BEFORE the hearthstone side
    trip, so the actual service (trainer/vendor work) never waits behind a
    bind walk and a bind failure can no longer interrupt it mid-visit.
    ``inn=False``: no such side trip, he leaves from here."""
    world_position=world_position or (lambda s:verified_live_position(s,pid=pid))
    first=capture()
    owner=first.player.guid
    guard=partial(guard_defense,guid=owner,driver=driver)
    guard(first)
    if not owner or first.player.in_combat:
        raise LiveControlError('Safe living player required before service travel')
    actual,where=world_position(first)
    if actual!=pid:
        raise LiveControlError('WoW PID changed before service travel')
    map_id=where.map_id
    dest=_verified_spawn(spawns,entry=npc_id,map_id=map_id,origin=where.position,
                         anchor=destination_hint,radius=TRAINER_RADIUS)
    if dest is None:
        raise EncounterRouteUnavailable(f'No verified service spawn of {npc_name} ({npc_id}) within {TRAINER_RADIUS} yards')
    from wotlkbuddy.questing.quest_notes import on_the_way
    on_the_way(log,npc_name,dest)
    fresh=partial(fresh_defense,guard=guard,sleep=sleep,capture=capture,driver=driver)
    memory=getattr(driver,'hearth_memory',None)
    from wotlkbuddy.questing.hearth_travel import consider_hearth
    state,where=consider_hearth(first,where,dest,spawns=spawns,capture=capture,
        driver=driver,nav=nav,world_position=world_position,pid=pid,log=log,now=now,sleep=sleep)
    guard(state)
    been,rides=[],0
    while True:   # each leg must gain ground; that, not a clock, ends a stuck trip
        actual,where=world_position(state)
        if actual!=pid or where.map_id!=map_id or state.player.guid!=owner:
            raise LiveControlError('Player identity/map changed during service travel')
        distance=where.position.distance_to(dest)
        if distance<=LOCAL_RADIUS:
            result=visit(npc_name=npc_name,npc_id=npc_id,pid=pid,capture=capture,
                         driver=driver,nav=nav,spawns=spawns,radius=LOCAL_RADIUS,
                         destination_hint=dest,log=log)
            if service is not None:
                result=service(result)
            if not inn:
                return result
            def retarget():
                return visit(npc_name=npc_name,npc_id=npc_id,pid=pid,
                    capture=capture,driver=driver,nav=nav,spawns=spawns,
                    radius=LOCAL_RADIUS,destination_hint=dest,log=log)
            return after_town_service(result,memory=memory,map_id=map_id,
                spawns=spawns,capture=capture,driver=driver,
                world_position=world_position,guard=guard,log=log,now=now,
                sleep=sleep,retarget=None if service is not None else retarget,
                nav=nav)
        log(f'Town service travel: {npc_name} ({npc_id}), {distance:.1f}y remaining; using verified staged route')
        aim,crossing=next_lift(nav,where,dest,log)
        if crossing is not None and where.position.distance_to(aim)<=AT_THE_LIFT_YARDS:
            rides+=1
            if rides>MAX_RIDES:
                raise EncounterRouteUnavailable(f'Town service route to {npc_name} keeps asking for lifts')
            ride(crossing=crossing,keyboard=driver.keyboard,pid=pid,owner=owner,
                 seconds=lift_seconds(crossing),log=log)
            state=capture()
            guard(state)
            continue
        state=transit(state,aim,camp_transit=True,pid=pid,guid=owner,quest_id=None,
            capture=capture,driver=driver,nav=nav,world_position=world_position,
            guard=guard,fresh=fresh,travel=follow_world_path,max_seconds=450,
            now=now,started=now(),log=log)      # the clock is for one leg; a trip takes as long as it takes
        guard(state)
        if state.player.in_combat:
            state=driver.on_aggro(state)
            guard(state)
        actual,after=world_position(state)
        if actual!=pid or after.map_id!=map_id:
            raise LiveControlError('WoW PID/map changed during service travel')
        # A road may lead away from the goal first: Splintertree to Orgrimmar
        # goes through the Barrens. New ground is progress too.
        been.append(where.position)
        if (distance-after.position.distance_to(dest)<5
                and min(after.position.distance_to(p) for p in been)<NEW_GROUND_YARDS):
            raise EncounterRouteUnavailable(f'Town service route to {npc_name} did not make measured progress')


def after_town_service(state,*,memory,map_id,spawns,capture,driver,
                       world_position,guard,log,now,sleep,retarget=None,nav=None):
    """Refresh the hearth bind at an innkeeper standing beside the service.

    Fail-open: a bind problem never undoes the completed vendor, trainer or
    quest visit; it only means the stone stays where it was. The bind walk
    retargets the player, so after any bind attempt the caller's service NPC
    is retargeted (``retarget``) to leave the interaction sequence intact.
    """
    if memory is None or state.player.in_combat:
        return state
    try:
        _actual,here=world_position(state)
        from wotlkbuddy.questing.teleport import city_at
        from wotlkbuddy.questing.hearth import FAR_CITIES
        if getattr(state.hearth,'bind_name','') and (
                city_at(here.map_id,here.position) or (getattr(state.player,'zone_name',None) or '').lower() in FAR_CITIES):
            return state        # the stone stays beside his quests; for the capitals a mage has teleports
        inn=town_innkeeper(spawns,origin=here.position,map_id=map_id,
                           radius=BIND_PROXIMITY_RADIUS)
        if inn is None or memory.get('bind_entry')==inn['entry']:
            return state
        from wotlkbuddy.questing.hearth import inn_too_low
        low=inn_too_low(inn['entry'],state.player.level)
        if low is not None:
            log(f'Town service done; not binding the hearthstone at {inn["name"]}: '
                f'its town is level {low}, too far below level {state.player.level}')
            return state
        # Live telemetry already reports this inn's expected town: the stone
        # is provably set beside the quests, so a walk to re-bind is waste.
        if bind_matches_inn(state.hearth, inn['entry']):
            memory['bind_entry'] = inn['entry']
            memory['bind_map'] = map_id
            return state
        log(f'Town service done: walking to {inn["name"]} (entry {inn["entry"]}) to set the hearthstone')
        try:
            if nav is not None:
                # Binding needs real proximity: /targetexact reaches through
                # walls but interact does not, so walk to the innkeeper first.
                from wotlkbuddy.questing.npc_visit import visit_npc
                state=visit_npc(npc_name=inn['name'],npc_id=inn['entry'],
                    pid=_actual,capture=capture,driver=driver,nav=nav,
                    spawns=spawns,radius=BIND_PROXIMITY_RADIUS,
                    destination_hint=inn['position'],log=log)
            state=bind_hearth_at_innkeeper(npc_name=inn['name'],npc_id=inn['entry'],
                map_id=map_id,memory=memory,capture=capture,driver=driver,
                log=log,now=now,sleep=sleep)
        except (HearthRideUnavailable,LiveControlError) as exc:
            log(f'Hearthstone bind skipped: {exc}')
            guard(state)
        if retarget is not None:
            state=retarget()
        return state
    except (HearthRideUnavailable,LiveControlError) as exc:
        log(f'Hearthstone bind skipped: {exc}')
        guard(state)
        return state
