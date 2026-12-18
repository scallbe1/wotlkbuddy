"""Rest where nothing will walk into the drink.

Live 20261218-175956: near Captain Melrache there were two static guards and
two patrols. Arlan killed one guard, then sat down to eat and drink where the
fight ended, 15-20 yards from the camp. A patrol walked into him, pulled the
second patrol and the guard, and he died fighting three Scarlets at once.

Before any rest, every live hostile within REST_SCAN yards is counted. If any
stands inside REST_CLEARANCE he first walks back along ground he has already
crossed (or a validated route away from them) to a spot clear of all of them
and of remembered patrol paths, and rests there.
"""
from wotlkbuddy.live.control import LiveControlError

REST_SCAN = 60.
REST_CLEARANCE = 32.   # detection (about 18y) plus a patrol's stride


def live_threats(state, where, driver):
    scan = getattr(driver, 'rest_threats', None)
    if not callable(scan):
        return ()
    from wotlkbuddy.live.world_position import observed_race_token, passive_creature
    race = observed_race_token(state)
    try:
        rows = scan(state, where.position, REST_SCAN)
    except Exception as exc:  # a failed scan must never block the rest itself
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return ()
    return tuple(m for m in rows if getattr(m, 'health', 1) and not passive_creature(m, race_token=race))


def rest_spot(state, where, threats, *, driver, nav, log):
    """A validated (map_id, point, path) clear of every threat, or None."""
    from wotlkbuddy.questing.hunt_terrain import retreat_candidates
    from wotlkbuddy.questing.hunt_routes import path_avoids_pack
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear, remembered_patrols
    from wotlkbuddy.live.world_travel import validate_nav_path
    points = [m.position for m in threats]
    anchors = getattr(getattr(driver, 'hunt_terrain', None), 'anchors', ())
    patrols = remembered_patrols(driver, where.map_id)
    for map_id, point in retreat_candidates(list(anchors), state, where, driver, nav, log):
        if map_id != where.map_id or not 6 <= where.position.distance_to(point) <= 90:
            continue
        if min(point.distance_to(p) for p in points) < REST_CLEARANCE:
            continue
        try:
            path = validate_nav_path(nav.find_path(map_id, where.position, point),
                                     where.position, point, max_distance=120, max_step=9)
        except (OSError, ValueError, RuntimeError, TimeoutError, LiveControlError):
            continue
        if path and path_avoids_pack(path, points, radius=15) and patrol_path_clear(path, patrols):
            return map_id, point, path
    return None


def withdraw_to_rest(state, *, location, driver, nav, log):
    """Walk out of reach of every live hostile before sitting down."""
    if state.player.in_combat or state.player.dead or nav is None:
        return state
    _, where = location()
    threats = live_threats(state, where, driver)
    near = [m for m in threats if m.position.distance_to(where.position) < REST_CLEARANCE]
    if not near:
        return state
    names = ', '.join(f'{m.entry} at {m.position.distance_to(where.position):.0f}y' for m in near)
    spot = rest_spot(state, where, threats, driver=driver, nav=nav, log=log)
    if spot is None:
        log(f'Rest: {len(near)} live hostile(s) within {REST_CLEARANCE:.0f}y ({names}) and no '
            'validated spot clear of them; resting here with defense armed')
        return state
    _, point, path = spot
    log(f'Rest: {len(near)} live hostile(s) within {REST_CLEARANCE:.0f}y ({names}); walking '
        f'{where.position.distance_to(point):.0f}y back to rest out of their reach')
    from wotlkbuddy.live.world_travel import follow_world_path
    from wotlkbuddy.questing.capture_session import smooth_walk
    report = follow_world_path(path, sample=location, max_seconds=60,
                               **smooth_walk(driver=driver, nav=nav, map_id=where.map_id, log=log))
    reason = getattr(report, 'stopped_reason', 'complete')
    if reason != 'complete':
        log(f'Rest: walk out of reach stopped ({reason}); resting where he stands')
    return location()[0]


def before_meal(state, driver, health_goal, mana_goal, capture):
    """Withdraw first when this meal will actually sit him down."""
    withdraw = getattr(driver, 'withdraw_before_rest', None)
    if not callable(withdraw) or getattr(driver, '_withdrawing_to_rest', False):
        return state
    res = state.resources
    hungry = state.player.health < health_goal*max(1, state.player.max_health)
    thirsty = res is not None and res.mana < mana_goal*max(1, res.max_mana)
    if not (hungry or thirsty):
        return state
    driver._withdrawing_to_rest = True
    try:
        withdraw(state)
    finally:
        driver._withdrawing_to_rest = False
    return capture()
