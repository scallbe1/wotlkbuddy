"""Fly known flight paths when they beat walking, as CopilotBuddy does.

Discovery already learns flight paths and records them per character. This
is the half that uses them: before a long same-map trip, compare the walk
with walk-to-flightmaster + flight + walk-from-landing (travel_choices). When
flying saves at least a minute, walk to the source flightmaster, open the
exact live taxi map, book only the verified affordable node and ride.

Anything ambiguous falls back to walking: an unknown node, no single spawn at
the source, a taxi map that does not show the destination, or a booking that
does not board. A failed booking is not repeated for 5 minutes.
"""
from time import monotonic, sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError

# CopilotBuddy (FlightPaths.ShouldTakeFlightpath): fly when the full trip
# beats the walk by more than 30 seconds.
MIN_SAVING_SECONDS = 30.
BOARDING_SECONDS = 25.
FARE_RESERVE = 100
RETRY_SECONDS = 300.  # CopilotBuddy blacklists an unreachable flight master for 5 minutes


def flight_context(driver, map_id):
    """(network, masters, known, db) when two or more nodes on this map are known."""
    memo = getattr(driver, 'flight_memo', None)
    if not isinstance(memo, dict):
        return None
    catalog = memo.get('catalog')
    db = memo.get('db')
    known = memo.get('known') or set()
    if catalog is None or db is None:
        return None
    network, masters = catalog
    on_map = [n for n in known if n in network.nodes and network.nodes[n].map_id == map_id]
    if len(on_map) < 2:
        return None
    return network, masters, frozenset(known), db, memo


def travel_note(driver, log, text):
    """Every walk/fly/hearth decision is logged; a repeat of the same line is not."""
    if getattr(driver, 'last_travel_note', None) != text:
        try:
            driver.last_travel_note = text
        except AttributeError:
            pass
        log(text)


def plan_flight(state, world, destination, *, driver, nav, log):
    """The best flight TransportChoice, or None to walk."""
    from wotlkbuddy.live.faction_catalog import character_team
    from wotlkbuddy.questing.transport_choices import choose_transport, travel_choices
    from wotlkbuddy.questing.hearth_travel import RUN_YARDS_PER_SECOND, route_danger
    # Not a distance rule: even a straight walk this short is quicker than
    # boarding a flight and saving the required margin, so skip the path work.
    yards = world.position.distance_to(destination)
    if yards/RUN_YARDS_PER_SECOND <= BOARDING_SECONDS+MIN_SAVING_SECONDS:
        travel_note(driver, log, f'Travel: walking {yards:.0f} yards (too short for a flight to save time)')
        return None
    context = flight_context(driver, world.map_id)
    if context is None:
        travel_note(driver, log, f'Travel: walking {yards:.0f} yards (' + (
            'he knows fewer than two flight paths on this continent' if getattr(driver, 'flight_memo', None)
            else 'known flight paths not loaded yet') + ')')
        return None
    network, _, known, _, memo = context
    if monotonic() < memo.get('flight_retry', 0):
        travel_note(driver, log, f'Travel: walking {yards:.0f} yards (the last flight attempt just failed)')
        return None
    team = character_team(state)
    cash = getattr(getattr(state, 'resources', None), 'money_copper', None)
    if team is None or cash is None:
        travel_note(driver, log, f'Travel: walking {yards:.0f} yards (faction or money not read yet)')
        return None
    try:
        choices = travel_choices(nav, network, map_id=world.map_id, origin=world.position,
                                 destination=destination, known=known, team=team, cash=cash,
                                 reserve=FARE_RESERVE, boarding_seconds=BOARDING_SECONDS,
                                 danger=route_danger(state, world.map_id))
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        log(f'Flight travel: comparison unavailable: {exc}')
        return None
    best = choose_transport([c for c in choices if c.mode in ('walk', 'flight')],
                            minimum_saving=MIN_SAVING_SECONDS)
    walk = next((c for c in choices if c.mode == 'walk'), None)
    flight = next((c for c in choices if c.mode == 'flight'), None)
    if flight is None:
        walking = f'{walk.seconds:.0f}s' if walk else 'no complete walk route'
        travel_note(driver, log, f'Travel: walking ({walking}); no known flight helps this trip')
    if flight is not None:
        src, dst = network.nodes[flight.source_id], network.nodes[flight.destination_id]
        walking = f'walk {walk.seconds:.0f}s' if walk else 'no complete walk route'
        log(f'Flight travel: {walking}; {src.name} -> {dst.name} est. {flight.seconds:.0f}s, fare {flight.price}c; '
            f'{"flying" if best is flight else f"walking (saves under {MIN_SAVING_SECONDS:.0f}s)"}')
    return best if best is not None and best.mode == 'flight' else None


def consider_flight(initial, world, destination, *, capture, driver, nav, world_position, pid, log,
                    sleep=real_sleep, been=()):
    """Fly when it clearly beats walking, and on from there when that does too; a fresh (state, world).

    Live 20261229-004432: from the Crossroads he walked 5200 yards to Freewind Post, with the
    flight to Camp Taurajo known, 1500 yards nearer.
    """
    from wotlkbuddy.questing.flightpath_discovery import visit_possible
    if not visit_possible(initial):
        return initial, world
    choice = plan_flight(initial, world, destination, driver=driver, nav=nav, log=log)
    if choice is None or choice.destination_id in been:
        return initial, world
    network, masters, _, db, memo = flight_context(driver, world.map_id)
    source, target = network.nodes[choice.source_id], network.nodes[choice.destination_id]
    stopped = []
    while True:
        try:
            state, where = fly(initial, source, target, network=network, masters=masters, db=db,
                               capture=capture, driver=driver, nav=nav, world_position=world_position,
                               pid=pid, log=log, sleep=sleep)
            break
        except LiveControlError as exc:
            current = capture()
            if (current.player.dead or current.player.guid != initial.player.guid
                    or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
                raise
            _, where = world_position(current)
            if going_on(exc, current, where.position, stopped):
                # Live 20261228-055726: a step down on the way back to Doras, and he walked 3000 yards instead.
                log(f'Flight travel: {exc}; going on to the flight master from here')
                stopped.append(where.position)
                initial = current
                continue
            memo['flight_retry'] = monotonic() + RETRY_SECONDS
            log(f'Flight travel: walking instead ({exc})')
            return current, where
    if where.map_id != world.map_id:
        raise LiveControlError('Flight landed on another map')
    return consider_flight(state, where, destination, capture=capture, driver=driver, nav=nav,
                           world_position=world_position, pid=pid, log=log, sleep=sleep,
                           been=(*been, choice.source_id, choice.destination_id))


def going_on(exc, state, here, stopped):
    """Only the walk to the flight master was broken off, and not where it was before."""
    from wotlkbuddy.questing.hunt_routes import recoverable_hunt_failure
    return (recoverable_hunt_failure(exc) and not state.player.in_combat
            and all(here.distance_to(p) > 3. for p in stopped))


def sell_before_boarding(driver, log):
    """Bags nearly full and a merchant next door: sell before the trip. True when he went there."""
    sell = getattr(driver, 'sell_in_passing', None)
    if not callable(sell) or getattr(driver, 'vendor_trip_active', False) is True:
        return False
    try:
        return sell() is not None
    except LiveControlError as exc:
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise
        log(f'Selling before the flight put off ({exc})')
        return True


def fly(initial, source, target, *, network, masters, db, capture, driver, nav, world_position,
        pid, log, sleep=real_sleep):
    from wotlkbuddy.questing.flightmasters import flightmaster_for_node
    from wotlkbuddy.questing.flightpath_discovery import (LOCAL_YARDS, close_taxi_map,
                                                          open_taxi_map)
    from wotlkbuddy.questing.npc_visit import visit_npc
    from wotlkbuddy.questing.service_travel import visit_service_npc
    from wotlkbuddy.questing.taxi_execution import book_and_ride
    _, where = world_position(initial)
    candidate = flightmaster_for_node(masters, db, source, approach_from=where.position)
    if candidate is None:
        raise LiveControlError(f'no single flightmaster spawn at {source.name}')
    master, owner = candidate.master, initial.player.guid
    log(f'Flight travel: walking {candidate.approach_yards:.0f}y to {master.name} at {source.name}')
    call = dict(npc_name=master.name, npc_id=master.entry, pid=pid, capture=capture, driver=driver, nav=nav,
                spawns=db, destination_hint=candidate.spawn.position, log=log)
    far = dict(call, visit=visit_npc, inn=False)        # he is about to fly off
    if candidate.approach_yards > LOCAL_YARDS:
        arrived = visit_service_npc(**far)
    else:
        arrived = visit_npc(radius=LOCAL_YARDS, **call)
    from wotlkbuddy.questing.teleport import in_the_city
    errand = in_the_city(cap=capture, driver=driver, location=lambda: (s := capture(), world_position(s)[1]),
                         pid=pid, nav=nav, db=db, log=log)
    if sell_before_boarding(driver, log) or errand:
        arrived = visit_service_npc(**far)     # back to the flightmaster
    opened = open_taxi_map(arrived, master, capture=capture, driver=driver, owner=owner, sleep=sleep)
    if opened is None:
        close_taxi_map(master, capture=capture, driver=driver, owner=owner, log=log, sleep=sleep)
        raise LiveControlError(f'{master.name}: taxi map not verified')
    try:
        return book_and_ride(source=source, destination=target, expected_guid=owner, capture=capture,
                             driver=driver, world_position=world_position, log=log,
                             reserve=FARE_RESERVE, sleep=sleep)
    except LiveControlError:
        state = capture()
        if getattr(state.taxi, 'visible', False) and not state.taxi.riding:
            close_taxi_map(master, capture=capture, driver=driver, owner=owner, log=log, sleep=sleep)
        raise
