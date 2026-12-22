"""Fight one at a time: move to where only one comes, or wait until it is so.

The operator (20261222), who climbed Fenris Keep at 19 where the bot died at
21: 'I was very careful to isolate every enemy possible.' In his recording he
never pulls from the open: he takes the near enemy first, from ground he has
cleared, with a wall between him and the next patrol. So before a pull that
would bring two or more is accepted:

* ground he has just walked is tried first: the nearest point, up to
  BACK_YARDS back, from which one of the enemies in the way comes alone;
* if only a patrol's walk past spoils it, he goes out of its sight, lets it
  pass, and comes back to pull in the gap;
* otherwise the old rules decide (two at once only with a potion, and so on).
"""
from time import monotonic

BACK_YARDS = 22.
SPOT_STEP = 3.
HIDE_SECONDS = 50.      # longer than one lap of most indoor patrols
TRY_AGAIN_SECONDS = 120.
LOOK_SECONDS = 3.
GAP_OPEN_SECONDS = 8.   # to walk back and open, once he has waited for the patrol to pass
SHOT_YARDS = 33.
REPLAN = 'Threat scan changed player position; fresh Detour replan is required'


def trail_paths(driver, map_id, origin):
    """[origin, ... spot] back over his own steps, nearest first."""
    from wotlkbuddy.questing.isolation import TRAIL_GAP
    trail = [p for m, p in getattr(driver, 'trail', None) or () if m == map_id]
    if not trail or trail[-1].distance_to(origin) > TRAIL_GAP:
        return []
    out, path, walked, offered = [], [origin], 0., 0.
    for point in reversed(trail):
        gap = path[-1].distance_to(point)
        if gap < .5:
            continue
        walked += gap
        if gap > TRAIL_GAP or walked > BACK_YARDS:
            break
        path.append(point)
        if walked - offered >= SPOT_STEP:
            offered = walked
            out.append(tuple(path))
    return out


def tried(driver, what, mob, stamp):
    """Did he go back, or wait, for this enemy a moment ago? Remembers it otherwise."""
    memory = getattr(driver, 'ground_tried', None)
    if not isinstance(memory, list):
        memory = driver.ground_tried = []
    memory[:] = [row for row in memory if stamp - row[0] < TRY_AGAIN_SECONDS]
    if any(row[1:] == (what, mob.guid) for row in memory):
        return True
    memory.append((stamp, what, mob.guid))
    return False


def alone_from(spot, wanted, enemies, *, player, driver, map_id):
    """The enemy in the way that would come alone to this spot, or None."""
    from wotlkbuddy.questing.isolation import forecast, isolated_choice
    near = [m for m in wanted if m.position.distance_to(spot) <= SHOT_YARDS]
    for _ in range(len(near)):
        pick = isolated_choice(near, spot, player=player, driver=driver, map_id=map_id, limit=lambda group: 1)
        if pick is None:
            return None
        if forecast(pick.chosen, enemies, spot, player=player, driver=driver, map_id=map_id).count == 1:
            return pick.chosen
        near = [m for m in near if m.guid != pick.chosen.guid]
    return None


def only_a_passing_patrol(wanted, enemies, spot, *, player, driver, map_id):
    """The enemy that would come alone if no patrol were about to walk past, or None."""
    from wotlkbuddy.questing.isolation import forecast
    from wotlkbuddy.questing.patrol_walk import on_its_loop
    from wotlkbuddy.questing.sight import no_shot
    for m in sorted(wanted, key=lambda m: m.position.distance_to(spot)):
        if m.position.distance_to(spot) > SHOT_YARDS or no_shot(map_id, spot, m.position):
            continue
        f = forecast(m, enemies, spot, player=player, driver=driver, map_id=map_id)
        if f.joiners and not on_its_loop(driver, map_id, m) and all(
                on_its_loop(driver, map_id, j) or 'that patrol' in why for j, why in zip(f.joiners, f.reasons)):
            return m
    return None


def hidden(spot, enemies, *, player, driver, map_id):
    """Nobody notices him here, and no patrol will before the next one has passed."""
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.isolation import notice_yards
    from wotlkbuddy.questing.patrol_walk import coming
    from wotlkbuddy.questing.sight import visible_gap
    return all(gray_to(player, m) or (
        visible_gap(map_id, m.position, (spot,)) > notice_yards(player, m) + 1.
        and coming(driver, map_id, m, spot, notice_yards(player, m) + 1., within=HIDE_SECONDS) is None)
        for m in enemies)


def walk(driver, state, path, fresh, log):
    driver._withdrawing_to_rest = True      # no camp check on the way back over cleared ground
    try:
        report = driver.walk_ground(path)
    finally:
        driver._withdrawing_to_rest = False
    reason = getattr(report, 'stopped_reason', 'complete')
    if reason != 'complete':
        log(f'One at a time: the walk there stopped ({reason})')
    return fresh(state)


def due(driver, origin, stamp):
    """One look every LOOK_SECONDS from the same place: the camp check polls twice a second."""
    last = getattr(driver, 'ground_looked', None)
    if last and stamp - last[0] < LOOK_SECONDS and last[1].distance_to(origin) <= 1.:
        return False
    driver.ground_looked = (stamp, origin)
    return True


def replan(state):
    """He stands somewhere else now: the caller plans again from there."""
    from wotlkbuddy.live.control import LiveControlError
    if state.player.in_combat:
        return state
    raise LiveControlError(REPLAN)


def one_at_a_time(state, *, driver, wanted, enemies, origin, map_id, fresh, log, now=monotonic):
    """Better ground for a single pull. Returns the state unchanged when there is none."""
    if not callable(getattr(driver, 'walk_ground', None)) or not wanted or not due(driver, origin, now()):
        return state
    known = dict(player=state.player, driver=driver, map_id=map_id)
    label = lambda m: getattr(m, 'name', None) or m.entry
    paths = trail_paths(driver, map_id, origin)
    for path in paths:
        mob = alone_from(path[-1], wanted, enemies, **known)
        if mob is not None and not tried(driver, 'back', mob, now()):
            log(f'One at a time: more than one would come to this spot; {label(mob)} comes alone '
                f'{origin.distance_to(path[-1]):.0f}y back, pulling from there')
            return replan(walk(driver, state, path, fresh, log))
    mob = only_a_passing_patrol(wanted, enemies, origin, **known)
    path = mob and next((p for p in paths if hidden(p[-1], enemies, **known)), None)
    if not path or tried(driver, 'wait', mob, now()):
        return state
    log(f'One at a time: a patrol is about to walk past while he fights {label(mob)}; waiting '
        f'{origin.distance_to(path[-1]):.0f}y back, out of its sight, until it has gone by')
    state = walk(driver, state, path, fresh, log)
    return replan(wait_for_the_gap(state, mob, wanted, origin, path, map_id, driver, fresh, log, now))


def wait_for_the_gap(state, mob, wanted, origin, path, map_id, driver, fresh, log, now):
    from wotlkbuddy.questing.isolation import forecast, note_positions
    started = now()
    while now() - started < HIDE_SECONDS and not state.player.in_combat:
        state, where = driver.rest_location()
        state, enemies, _ = driver.awareness.survey(state, where, probe=False)
        note_positions(driver, enemies)
        current = next((m for m in enemies if m.guid == mob.guid), None)
        if current is None or state.player.in_combat:
            break
        known = dict(player=state.player, driver=driver, map_id=map_id)
        in_the_way = [m for m in enemies if any(m.guid == w.guid for w in wanted)]
        if alone_from(where.position, in_the_way, enemies, **known):
            log('One at a time: one of them comes alone to this spot now')
            return state
        if forecast(current, enemies, origin, **known).count == 1:
            driver.gap_open_until = monotonic() + GAP_OPEN_SECONDS
            log(f'One at a time: the patrol has gone by ({now()-started:.0f}s); going back to pull')
            return walk(driver, state, tuple(reversed(path)), fresh, log)
        state = fresh(state, .5)
    return state
