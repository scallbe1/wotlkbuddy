"""Let a patrol come to the pull instead of walking into its path.

Live 20261218-183533: Arlan walked up to 33 yards from Captain Melrache
while a Scarlet Friar patrol was 23 yards away; it walked into him, a
Neophyte joined, and he died. The patrol should have been pulled as it
walked past, from where he stood, with a step back if it was going to bring
company.

Before each advance the threat scan now looks for patrols (movement he has
seen, or a realm waypoint route) whose position or route lies within
HOLD_REACH of where he is about to walk. If there is one he stops and
watches it for up to HOLD_SECONDS:

* it comes into Fireball range and would fight alone (or with one partner):
  it becomes the next pull, and the scan pulls it from where he stands;
* it would bring more than that to where he stands: he steps back out of
  everyone's reach first;
* it walks away from his route: he carries on;
* it disappears or the hold times out: he carries on, and says so.
"""
from time import monotonic

HOLD_REACH = 25.
LOOK_YARDS = 50.
PULL_RANGE = 33.
HOLD_SECONDS = 30.
AHEAD_YARDS = 35.
REHOLD_SECONDS = 25.


def route_ahead(origin, path, limit=AHEAD_YARDS):
    points, travelled, last = [], 0., origin
    for p in path:
        travelled += last.distance_to(p)
        if travelled > limit:
            break
        points.append(p)
        last = p
    return points or list(path[:1])


def reach_to_route(driver, map_id, mob, spots):
    from wotlkbuddy.questing.isolation import route_legs, _segment_gap
    gap = min(mob.position.distance_to(p) for p in spots)
    for a, b in route_legs(driver, map_id, mob.entry):
        gap = min(gap, *(_segment_gap(p, a, b) for p in spots))
    return gap


def patrols_in_the_way(driver, map_id, enemies, origin, spots, player=None):
    from wotlkbuddy.questing.isolation import is_patrol
    from wotlkbuddy.questing.encounter import gray_to
    recent = getattr(driver, 'patrol_hold_released', None) or {}
    out = []
    for m in enemies:
        if (m.position.distance_to(origin) > LOOK_YARDS or not is_patrol(driver, map_id, m)
                or (player is not None and gray_to(player, m))
                or monotonic() - recent.get(m.guid, -1e9) < REHOLD_SECONDS):
            continue
        if reach_to_route(driver, map_id, m, (origin, *spots)) <= HOLD_REACH:
            out.append(m)
    return sorted(out, key=lambda m: m.position.distance_to(origin))


def release(driver, guid):
    memory = getattr(driver, 'patrol_hold_released', None)
    if not isinstance(memory, dict):
        memory = {}
        driver.patrol_hold_released = memory
    memory[guid] = monotonic()


def hold_for_patrol(state, *, driver, player_position, path_ahead, fresh, log, now=monotonic):
    """Stop and let a nearby patrol come to a clean pull. Returns the newest state."""
    from wotlkbuddy.questing.isolation import (MAX_ENGAGED, forecast, note_positions,
                                               remember_choice)
    awareness = getattr(driver, 'awareness', None)
    if (awareness is None or state.player.in_combat or not path_ahead
            or getattr(driver, 'hunt_travel_kind', None) == 'retreat'
            or getattr(driver, '_withdrawing_to_rest', False)):
        return state
    where = player_position
    origin, map_id = where.position, where.map_id
    spots = route_ahead(origin, list(path_ahead))
    try:
        state, enemies, _ = awareness.survey(state, where, probe=False)
    except Exception as exc:  # a failed read never stops travel by itself
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return state
    note_positions(driver, enemies)
    waiting = patrols_in_the_way(driver, map_id, enemies, origin, spots, state.player)
    if not waiting or state.player.in_combat:
        return state
    patrol = waiting[0]
    name = getattr(patrol, 'name', None) or patrol.entry
    log(f'Patrol ahead: {name} {patrol.guid} {patrol.position.distance_to(origin):.0f}y away '
        f'crosses where he is walking; holding here to pull it as it comes, not walking into it')
    deadline, last_gap, receding = now() + HOLD_SECONDS, None, 0
    while now() < deadline:
        state = fresh(state, .5)
        if state.player.in_combat:
            return state
        state, enemies, _ = awareness.survey(state, where, probe=False)
        if state.player.in_combat:
            return state
        note_positions(driver, enemies)
        current = next((e for e in enemies if e.guid == patrol.guid), None)
        if current is None:
            missing = getattr(driver, '_patrol_missing', 0) + 1
            driver._patrol_missing = missing
            if missing < 4:
                continue
            driver._patrol_missing = 0
            log(f'Patrol {name} out of sight for 2s; carrying on')
            release(driver, patrol.guid)
            return state
        driver._patrol_missing = 0
        gap = current.position.distance_to(origin)
        fight = forecast(current, enemies, origin, player=state.player, driver=driver, map_id=map_id)
        if gap <= PULL_RANGE and fight.count <= MAX_ENGAGED:
            remember_choice(driver, current)
            log(f'Patrol {name} {gap:.0f}y away and would fight '
                f'{"alone" if fight.count == 1 else "with one other"}; pulling it from here')
            return state
        if gap <= PULL_RANGE + 8 and fight.count > MAX_ENGAGED:
            withdraw = getattr(driver, 'withdraw_before_rest', None)
            log(f'Patrol {name} would bring company here ({", ".join(fight.reasons)}); '
                'stepping back before it arrives')
            if callable(withdraw):
                driver._withdrawing_to_rest = True
                try:
                    return withdraw(state)
                finally:
                    driver._withdrawing_to_rest = False
            return state
        receding = receding + 1 if last_gap is not None and gap > last_gap + .3 else 0
        last_gap = gap
        if receding >= 3 and reach_to_route(driver, map_id, current, spots) > HOLD_REACH:
            log(f'Patrol {name} walking away from his route ({gap:.0f}y); carrying on')
            release(driver, patrol.guid)
            return state
    log(f'Patrol {name}: no clean pull after {HOLD_SECONDS:.0f}s of watching; carrying on with defense armed')
    release(driver, patrol.guid)
    return state


SAFE_GAP = 22.        # never walk this close to a live hostile he is not fighting
STEP_AHEAD = 15.      # scans come every few yards; judge only the next stretch
BOUNDARY_WAIT = 30.


def blockers(driver, state, enemies, origin, spots):
    """Live enemies that walking the next stretch would pull, outside the target group."""
    from wotlkbuddy.questing.encounter import ASSIST_YARDS, gray_to
    quest = set(getattr(driver, 'active_quest_entries', ()) or ())
    targets = [e for e in enemies if e.entry in quest]
    out = []
    for m in enemies:
        if gray_to(state.player, m) or m.entry in quest:
            continue
        if any(t.position.distance_to(m.position) <= ASSIST_YARDS for t in targets):
            continue   # the objective's own guard: its pull plan (with a sheep) handles it
        if min(m.position.distance_to(p) for p in (origin, *spots)) < SAFE_GAP:
            out.append(m)
    return out


def weak(player, mobs):
    return all(m.classification in ('normal', 'unknown') and m.level is not None
               and m.level <= player.level - 4 for m in mobs)


def camp_boundary(state, *, driver, player_position, path_ahead, fresh, log, now=monotonic):
    """Do not walk into a camp: pull what stands in the way one fight at a time.

    Live 20261218-190850: the corridor scan kept 'deferring' the Friar and the
    Vanguard as off the route and walked on until four Scarlets, two of them
    healers, were on him. Now any live enemy within SAFE_GAP of the next
    stretch stops the walk. The inventory names the enemy he can fight alone
    or in a pair from here and the scan pulls it; patrols are waited for; only
    a weak group (four or more levels below him) is walked past as before.
    """
    from wotlkbuddy.questing.isolation import (describe, isolated_choice, note_positions,
                                               remember_choice, is_patrol)
    from wotlkbuddy.live.control import LiveControlError
    awareness = getattr(driver, 'awareness', None)
    if (awareness is None or state.player.in_combat or not path_ahead
            or getattr(driver, 'hunt_travel_kind', None) == 'retreat'
            or getattr(driver, '_withdrawing_to_rest', False)):
        return state
    where = player_position
    origin, map_id = where.position, where.map_id
    spots = route_ahead(origin, list(path_ahead), STEP_AHEAD)
    deadline, announced = now() + BOUNDARY_WAIT, False
    while True:
        try:
            state, enemies, _ = awareness.survey(state, where, probe=False)
        except Exception as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            return state
        if state.player.in_combat:
            return state
        note_positions(driver, enemies)
        blocking = blockers(driver, state, enemies, origin, spots)
        if not blocking or weak(state.player, blocking):
            return state
        failed = {g for g, (n, t) in (getattr(driver, 'camp_pull_failures', None) or {}).items()
                  if n >= 3 and now() - t < 120}
        reachable = [e for e in enemies if e.position.distance_to(origin) <= 33 and e.guid not in failed]
        pick = isolated_choice(reachable, origin, player=state.player, driver=driver, map_id=map_id,
                               exclude=()) if reachable else None
        if pick is not None:
            # Forecast against everything seen, not only what is in range.
            from wotlkbuddy.questing.isolation import forecast
            pick = forecast(pick.chosen, enemies, origin, player=state.player, driver=driver, map_id=map_id)
        if not announced:
            log('Camp ahead: ' + '; '.join(describe(m, driver, map_id, origin) for m in
                sorted(enemies, key=lambda m: m.position.distance_to(origin))))
            announced = True
        if pick is not None and pick.count <= 2:
            remember_choice(driver, pick.chosen)
            driver.camp_pull_pending = pick.chosen.guid
            log(f'Camp ahead: not walking on with {len(blocking)} in the way; pulling '
                f'{getattr(pick.chosen, "name", None) or pick.chosen.entry} from here '
                f'({pick.count} in that fight)')
            return state
        moving = any(is_patrol(driver, map_id, m) for m in enemies)
        if now() >= deadline or not moving:
            raise LiveControlError(
                'Unsafe encounter: camp ahead has no pull of two or fewer from here ('
                + ', '.join(getattr(m, 'name', None) or str(m.entry) for m in blocking) + ')')
        state = fresh(state, .5)
        if state.player.in_combat:
            return state


def before_advance(driver, state, player_position, path_ahead, fresh, log):
    """Realm route gate, patrol hold, then the camp boundary: checks before a step."""
    from wotlkbuddy.questing.elite_avoidance import gate_realm_route
    gate_realm_route(driver, state, player_position, path_ahead)
    state = hold_for_patrol(state, driver=driver, player_position=player_position,
                            path_ahead=path_ahead, fresh=fresh, log=log)
    if state.player.in_combat:
        return state
    return camp_boundary(state, driver=driver, player_position=player_position,
                         path_ahead=path_ahead, fresh=fresh, log=log)


def require_camp_pull(driver, state, log):
    """End of a threat scan: the camp pull it was told to make must have happened.

    Otherwise the walk would carry him into the camp (the old 'deferring pull
    and continuing Detour'). A kill of that enemy, or any fight, counts.
    """
    from wotlkbuddy.live.control import LiveControlError
    guid = getattr(driver, 'camp_pull_pending', None)
    if guid is None:
        return state
    driver.camp_pull_pending = None
    killed = {g for _, g, _ in getattr(state, 'recent_kills', ()) or ()}
    if guid in killed or getattr(driver, 'engaged_target_guid', None) == guid:
        return state
    driver.isolation_choice = None
    failures = getattr(driver, 'camp_pull_failures', None)
    if not isinstance(failures, dict):
        failures = {}
        driver.camp_pull_failures = failures
    count, _ = failures.get(guid, (0, 0.))
    failures[guid] = (count + 1, monotonic())
    log(f'Camp ahead: could not open on {guid} from here; not walking into the camp')
    raise LiveControlError('Unsafe encounter: camp pull not made from this position; not advancing into the camp')
