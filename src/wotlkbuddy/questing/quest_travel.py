"""Travel-aware catch-up with complete routes and existing guarded NPC visits."""
from math import hypot, inf
from time import monotonic

from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable, path_avoids_pack
from wotlkbuddy.questing.return_turnin import delivery_legs
from wotlkbuddy.questing.missed_quests import recovery_locality_band
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path

DISCOVERY_RADIUS = 4000
PATH_BUDGET = float('inf')   # no trip-length cap


def guard_quest_travel(location, driver, owner, map_id):
    state, world = location()
    if (state.truncated or state.player.guid != owner or world.map_id != map_id
            or state.player.dead or state.player.in_combat or len(state.quests) >= 23
            or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
        raise LiveControlError('Unsafe state during quest discovery travel')
    return state, world


def complete_quest_route(nav, world, destination):
    """The way there, over its lifts."""
    from wotlkbuddy.questing.elevator_ride import elevator_source
    raw = nav.find_path(world.map_id, world.position, destination)
    if not raw or abs(raw[0].z - world.position.z) > 2.5:
        raise EncounterRouteUnavailable('Quest route starts on an unverified floor')
    # Live 20261229-221338: from Freewind Post, up on its pillar, there was 'no route' to any quest giver.
    if elevator_source(raw, world.position, destination, world.map_id) is not None:
        if hypot(raw[-1].x-destination.x, raw[-1].y-destination.y) > 6:
            raise EncounterRouteUnavailable('The way by lift does not reach the quest destination')
        return tuple(raw)
    return validate_nav_path(raw, world.position, destination, max_step=18,
                             max_distance=PATH_BUDGET)


def choose_recovery_route(candidates, *, nav, world, guard, hazards=(), now=monotonic,
                          log=lambda _message: None):
    """Compare actual path lengths among eligible quests, with bounded planning.

    Every rejected candidate is logged so a persistent refusal (for example
    one distant quest giver never being visited) is diagnosable from the
    run log instead of looking like the NPC is ignored.
    """
    ranked = []
    deadline = now() + 12
    for index, offer in enumerate(candidates[:8]):
        guard()
        if now() >= deadline:
            log(f'Quest catch-up: route planning deadline reached with '
                f'{len(candidates[:8]) - index} candidate(s) unplanned')
            break
        if world.position.distance_to(offer.giver.position) <= 3:
            length = 0
        else:
            try:
                path = complete_quest_route(nav, world, offer.giver.position)
            except (LiveControlError, OSError, ValueError, RuntimeError, TimeoutError) as exc:
                log(f'Quest catch-up: no route to {offer.giver.name} '
                    f'(entry {offer.giver.entry}): {exc}')
                guard()  # Player state failures must never be swallowed as a bad route.
                if offer.giver.distance > DISCOVERY_RADIUS:     # another zone: a flight may lead there
                    ranked.append((recovery_locality_band(offer.giver.distance), offer.zone_rank, offer.level_rank,
                                   offer.giver.distance, index, offer))
                continue
            guard()
            if not path_avoids_pack(path, hazards):
                log(f'Quest catch-up: route to {offer.giver.name} '
                    f'(entry {offer.giver.entry}) crosses an observed unsafe pack')
                continue
            length = sum(a.distance_to(b) for a, b in zip(path, path[1:]))
        ranked.append((recovery_locality_band(length), offer.zone_rank, offer.level_rank, length, index, offer))
    if not ranked:
        return None
    ranked.sort(key=lambda row:row[:-1])
    for index,(band,zone,level,length,_,offer) in enumerate(ranked):
        log(f'Quest catch-up {"SELECTED" if index==0 else "NOT SELECTED"}: '
            f'{offer.giver.name}, quests {sorted(offer.quest_ids)}, '
            f'route {length:.1f}y, locality band {band}, profile zone rank {zone}, '
            f'quest level rank {level}; order: locality > zone > level > route length')
    return ranked[0][-1]


def plan_recovery_offer(candidates, *, location, driver, nav, state, world, now=monotonic,
                        log=lambda _message: None):
    if not candidates:
        return None
    def guard():
        _, observed = guard_quest_travel(location, driver, state.player.guid, world.map_id)
        if observed.position.distance_to(world.position) > 3:
            raise EncounterRouteUnavailable('Player moved during quest route comparison')
    hazards = [p for p, timestamp in getattr(driver, 'dangerous_hunt_positions', [])
               if now() - timestamp < 90]
    try:
        return choose_recovery_route(candidates, nav=nav, world=world, guard=guard,
                                     hazards=hazards, now=now, log=log)
    except EncounterRouteUnavailable as exc:
        log(f'Quest catch-up: route comparison aborted: {exc}')
        raise


def quickest_start(state, world, destination, *, location, driver, nav, now, capture=None, spawns=None, pid=0,
                   log=lambda _: None, **_kwargs):
    """By air, Hearthstone or portal first when that is quicker.

    Live 20261228-144543: 4800 yards on foot from the Crossroads to Piznik in Stonetalon,
    eleven minutes, with the flight to Sun Rock Retreat known.
    """
    if capture is None or world.position.distance_to(destination) <= 600:
        return
    from wotlkbuddy.questing.hearth_travel import fastest_start
    from wotlkbuddy.live.world_position import verified_live_position
    if getattr(state, 'dialog', None) is not None and state.dialog.kind != 'none':
        # Live 20270101-182339: with the last quest giver's window still open no flight is booked.
        from wotlkbuddy.questing.dialog_cleanup import dismiss_quest_dialog
        state = dismiss_quest_dialog(capture=capture, driver=driver, expected_guid=state.player.guid, log=log)
    fastest_start(state, world, destination, driver=driver, log=log, spawns=spawns, capture=capture, nav=nav,
                  world_position=lambda s: verified_live_position(s, pid=pid), pid=pid, now=now)


def to_the_lift(nav, world, destination, *, driver, owner, pid, log, ride):
    """None without a lift on the way; else his stop to walk to, or True when he has just ridden it."""
    from wotlkbuddy.questing.service_travel import AT_THE_LIFT_YARDS, lift_seconds, next_lift
    foot, crossing = next_lift(nav, world, destination, log)
    if crossing is None or world.position.distance_to(foot) > AT_THE_LIFT_YARDS:
        return foot if crossing is not None else None
    ride(crossing=crossing, keyboard=driver.keyboard, pid=pid, owner=owner, seconds=lift_seconds(crossing), log=log)
    return True


def visit_remote_quest_giver(giver, *, location, driver, nav, visit, now=monotonic, ride=None, **kwargs):
    """Follow bounded local legs; only the final normal visit may target an NPC."""
    state, world = location()
    owner, map_id = state.player.guid, world.map_id
    from wotlkbuddy.questing.quest_notes import on_the_way
    on_the_way(kwargs.get('log', lambda _: None), giver.name, giver.position)
    quickest_start(state, world, giver.position, location=location, driver=driver, nav=nav, now=now, **kwargs)
    from wotlkbuddy.questing.elevator_ride import MAX_RIDES, ride_elevator
    left, rides = inf, 0
    while True:
        deadline = now() + 450      # for one leg, not for the whole trip
        _, world = guard_quest_travel(location, driver, owner, map_id)
        distance = world.position.distance_to(giver.position)
        remaining = deadline - now()
        if remaining < 15:
            raise EncounterRouteUnavailable('Quest discovery travel budget exhausted')
        if distance <= 3:
            return visit(npc_name=giver.name, npc_id=giver.entry, driver=driver, nav=nav,
                         radius=600, destination_hint=giver.position, _travel_budget=remaining,
                         now=now, **kwargs)
        foot = to_the_lift(nav, world, giver.position, driver=driver, owner=owner, pid=kwargs.get('pid', 0),
                           log=kwargs.get('log', lambda _: None), ride=ride or ride_elevator)
        if foot is True:
            left, rides = inf, rides+1
            if rides > MAX_RIDES:
                raise EncounterRouteUnavailable('The way to the quest giver keeps asking for lifts')
            continue
        try:
            path = complete_quest_route(nav, world, foot or giver.position)
        except (LiveControlError, OSError, ValueError, RuntimeError, TimeoutError) as exc:
            guard_quest_travel(location, driver, owner, map_id)
            raise EncounterRouteUnavailable(f'No complete route to remote quest giver: {exc}') from exc
        guard_quest_travel(location, driver, owner, map_id)
        hazards = [p for p, timestamp in getattr(driver, 'dangerous_hunt_positions', [])
                   if now() - timestamp < 90]
        if not path_avoids_pack(path, hazards):
            raise EncounterRouteUnavailable('Remote quest route crosses an observed unsafe pack')
        remaining = deadline - now()
        if remaining < 15:
            raise EncounterRouteUnavailable('Quest discovery planning exhausted travel budget')
        length = sum(a.distance_to(b) for a, b in zip(path, path[1:]))
        if length >= left:
            raise EncounterRouteUnavailable('The way to the quest giver gets no shorter')
        left = length
        if foot is None and distance <= 600 and length <= 700:
            return visit(npc_name=giver.name, npc_id=giver.entry, driver=driver, nav=nav,
                         radius=600, destination_hint=giver.position, _travel_budget=remaining,
                         now=now, **kwargs)
        waypoint = delivery_legs(path)[0][-1]
        visit(npc_name=giver.name, npc_id=giver.entry, driver=driver, nav=nav,
              _waypoint=waypoint, _travel_budget=remaining, now=now, **kwargs)
        _, arrived = guard_quest_travel(location, driver, owner, map_id)
        if hypot(arrived.position.x-waypoint.x, arrived.position.y-waypoint.y) > 7:
            raise EncounterRouteUnavailable('Quest travel leg endpoint not confirmed')

